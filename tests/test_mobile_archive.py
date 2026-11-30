"""Mobile paging and public radio evidence on a disposable SQLite archive."""
import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from onair_archive import Archive
from onair_channels import PUBLIC_KEY
import onair_mobile_archive as mobile
from onair_mqtt import build_packet
from onair_web import app
from test_assets import request

BASE = 1796000000
HIDDEN = 'aa' * 32


def make_archive(folder):
    archive = Archive(Path(folder) / 'mobile.sqlite3')
    archive.close()
    return archive


def put(archive, packets):
    with archive.connect() as db:
        archive._write(db, packets)
        last = db.execute('SELECT max(id) FROM packets').fetchone()[0]
    return list(range(last - len(packets) + 1, last + 1))


def reception(seconds, text='Mira: Hallo', *, hops='', size=1, tag='FACE', observer=None,
              direction='rx', version=0, missing_path=False):
    plaintext = bytes.fromhex('0102030400') + text.encode()
    plaintext += b'\0' * (-len(plaintext) % 16)
    encryptor = Cipher(algorithms.AES(PUBLIC_KEY), modes.ECB()).encryptor()
    ciphertext = encryptor.update(plaintext) + encryptor.finalize()
    payload = (hashlib.sha256(PUBLIC_KEY).digest()[:1]
               + hmac.digest(PUBLIC_KEY.ljust(32, b'\0'), ciphertext, 'sha256')[:2] + ciphertext)
    header = 0x15 | (version << 6)
    path_length = ((size - 1) << 6) | (len(hops) // (2 * size))
    packet = build_packet(dict(raw=f'{header:02x}{path_length:02x}{hops}{payload.hex()}',
                               hash=tag, origin_id=observer, direction=direction, time='08:00:00'))
    at = datetime.fromtimestamp(BASE + seconds, timezone.utc).isoformat()
    packet = replace(packet, received_at=at).to_dict()
    if version:
        # A pre-decoded record tests identity across versions even though
        # today's decoder only publishes version 0 text.
        packet['decoded'].update(group_channel='Public', group_text=text)
    if missing_path:
        del packet['decoded']['hash_size']
    return packet


def ignored(archive):
    with archive.connect() as db, db:
        db.execute('INSERT INTO repeater_admin(public_key,ignored) VALUES(?,1)', (HIDDEN,))


class MobileArchiveTests(unittest.TestCase):
    def setUp(self):
        self.archive = make_archive(self.enterContext(tempfile.TemporaryDirectory()))

    def page(self, cursor=None):
        return self.archive.mobile_messages('Public', cursor)

    def test_groups_use_inclusive_anchored_windows_and_public_packet_rule(self):
        ignored(self.archive)
        without_path_hex = reception(30, hops='bc', tag='1234')
        del without_path_hex['decoded']['path_hex']
        ids = put(self.archive, [
            reception(-10, observer=HIDDEN),
            reception(0, hops='bc', observer='11' * 32),
            reception(30, hops='bc', tag=None, observer='11' * 32),
            without_path_hex,
            reception(10, hops='bcbc', size=2, tag='FACE'),
            reception(9, hops='aa'),  # possibly ignored repeater
            reception(11, direction='tx'),
            reception(12, text='Jaro: Hashkollision'),
            reception(13, version=1),
            reception(60, hops='d9'),
            reception(65, missing_path=True),
        ])
        groups = {row['id']: row for row in self.page()['items']}
        self.assertEqual(set(groups), {ids[1], ids[7], ids[8], ids[9]})
        first = groups[ids[1]]
        self.assertEqual((first['first_received'], first['last_received']), (BASE, BASE + 30))
        self.assertEqual((first['receptions'], first['paths']), (4, 2))
        self.assertTrue(first['receptions_complete'] and first['paths_complete'])
        last = groups[ids[9]]
        self.assertEqual((last['receptions'], last['paths']), (2, 1))
        self.assertTrue(last['receptions_complete'])
        self.assertFalse(last['paths_complete'])

    def test_page_boundary_and_watermark_with_nonchronological_ids(self):
        ids = put(self.archive, [reception(30), reception(90, 'Mira: Zweite'),
                                 reception(0), reception(20), reception(200, 'Mira: Dritte')])
        with patch.object(mobile, 'PAGE_LIMIT', 1):
            first = self.page()
            put(self.archive, [reception(91, 'Mira: Zweite'), reception(300, 'Neue Nachricht')])
            second = self.page(first['next_cursor'])
            third = self.page(second['next_cursor'])
        self.assertEqual([page['items'][0]['id'] for page in (first, second, third)],
                         [ids[4], ids[2], ids[1]])
        self.assertEqual(second['items'][0]['receptions'], 3)
        self.assertEqual(third['items'][0]['receptions'], 1)
        self.assertIsNone(third['next_cursor'])

    def test_limited_search_resumes_in_both_directions_and_reports_lower_bounds(self):
        # No gap >30 s in this chain. There are two receptions in each
        # anchored 30 s window, with another group starting 40 s later.
        ids = put(self.archive, [reception(i * 20) for i in range(24)])
        with (patch.object(mobile, 'BATCH', 3), patch.object(mobile, 'SCAN_BUDGET', 10),
              patch.object(mobile, 'COUNT_BUDGET', 0)):
            items, cursor, limited = [], None, []
            for _ in range(200):
                page = self.page(cursor)
                limited.append(page['search_limited'])
                items.extend(page['items'])
                cursor = page['next_cursor']
                if not cursor:
                    break
        self.assertIsNone(cursor)
        self.assertIn(True, limited)
        self.assertEqual([item['id'] for item in items], ids[::2][::-1])
        self.assertTrue(all(item['receptions'] == 1 and not item['receptions_complete']
                            and not item['paths_complete'] for item in items))

    def test_hidden_rows_do_not_create_an_extra_page(self):
        ignored(self.archive)
        put(self.archive, [reception(0, observer=HIDDEN), reception(40)])
        with patch.object(mobile, 'PAGE_LIMIT', 1):
            first = self.page()
        self.assertEqual(len(first['items']), 1)
        self.assertIsNone(first['next_cursor'])

    def test_http_contract_and_policy_revision(self):
        put(self.archive, [reception(0), reception(45)])
        self.enterContext(patch.object(app.state, 'archive', self.archive, create=True))
        self.enterContext(patch('onair_channels.CHANNELS', {'Public': PUBLIC_KEY, '#Leer': PUBLIC_KEY}))

        def get(**params):
            return asyncio.run(request(app, '/api/archive/messages?' + urlencode(params)))

        with patch.object(mobile, 'PAGE_LIMIT', 1):
            status, headers, body = get(channel='Public')
        self.assertEqual((status, headers['cache-control']), (200, 'no-store'))
        result = json.loads(body)
        self.assertEqual(set(result['items'][0]),
                         {'id', 'first_received', 'last_received', 'text', 'receptions',
                          'receptions_complete', 'paths', 'paths_complete'})
        cursor = result['next_cursor']
        self.assertEqual(get(channel='#Leer', cursor=cursor)[0], 409)
        self.assertEqual(get(channel='Public', cursor='invalid')[0], 409)
        self.assertEqual(get(channel='Unknown')[0], 404)
        self.assertEqual(json.loads(get(channel='#Leer')[2]),
                         dict(items=[], next_cursor=None, search_limited=False))
        ignored(self.archive)
        self.assertEqual(get(channel='Public', cursor=cursor)[0], 409)
