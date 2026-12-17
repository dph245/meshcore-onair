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
from onair_admin_repeaters import DEFAULT_SETTINGS, save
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

    def test_ignored_collision_partner_does_not_hide_flood_reception(self):
        token = HIDDEN[:6]
        active = token + 'b' * 58
        older, route, _ = put(self.archive, [
            reception(0, hops=token, size=3),
            reception(1, hops=token, size=3),
            reception(2, hops=token, size=3, observer=HIDDEN),
        ])
        ignored(self.archive)
        self.assertEqual(self.page()['items'], [])
        with self.archive.connect() as db, db, patch('onair_admin_repeaters.time.time', return_value=BASE + 1):
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT INTO manual_nodes VALUES (?,?,52,10,?,0,0)', (active, 'Aktiv', 'Test'))
            db.execute('INSERT INTO manual_nodes VALUES (?,?,52,10,?,0,0)', (HIDDEN, 'Alt', 'Test'))
            db.execute('DELETE FROM repeater_admin WHERE public_key=?', (HIDDEN,))
            save(db, HIDDEN, dict(DEFAULT_SETTINGS, ignored=True), 'test', None)
        item, = self.page()['items']
        self.assertEqual(item['id'], older)
        detail = self.archive.mobile_receptions('Public', older, item['detail_cursor'])
        self.assertEqual([row['id'] for row in detail['items']], [older, route])
        self.assertEqual(detail['items'][0]['ambiguous_hops'], [token])
        self.assertNotIn('ambiguous_hops', detail['items'][1])
        self.assertEqual(detail['hops'][token], dict(state='resolved', name='Aktiv'))
        topology = self.archive.mobile_propagation('Public', older, item['detail_cursor'], topology=True)
        self.assertEqual([path['hops'] for path in topology['paths']], [[f'ambiguous:{token.upper()}'], [0]])

        hints = self.archive.mobile_propagation('Public', older, item['detail_cursor'],
                                                topology=True, candidates=True)
        self.assertEqual(hints['candidates'], {token.upper(): [dict(name='Aktiv', prefix=token.upper())]})

    def test_propagation_maps_only_public_adjacent_hops_at_reception_time(self):
        a, b, observer = 'ab12' + '00' * 30, 'bc12' + '00' * 30, 'dd' * 32
        ambiguous = ['cd12' + str(i) * 60 for i in (1, 2)]
        unknown_location = 'de12' + '00' * 30
        for key, latitude, kind, second in [(a, 52, 2, -5), (b, 53, 2, -5),
                                            (observer, 54, 1, -5), (unknown_location, 55, 2, 20),
                                            *((key, 56, 2, -5) for key in ambiguous)]:
            packet = reception(second)
            packet['decoded'].update(payload_name='ADVERT', payload_type=4, advert=dict(
                signature_status='Gültig', public_key=key, name=key[:4], node_type=kind,
                latitude=latitude, longitude=10, timestamp=BASE + second))
            put(self.archive, [packet])
        with self.archive.connect() as db, db:
            db.execute('''INSERT INTO repeater_admin(public_key,latitude,longitude,valid_from,approximate,note)
                VALUES(?,52.5,10,?,1,'Intern')''', (a, BASE + 1))
        route = 'ab12bc12'
        ids = put(self.archive, [
            dict(reception(0, hops=route, size=2, observer=observer), rssi=-98, snr=0),
            dict(reception(1, hops=route, size=2, observer=observer), rssi=-90, source_at=BASE - 60),
            dict(reception(2, hops='ab12ef12cd12de12bc12', size=2, observer=observer), snr=2),
            dict(reception(3, hops='ab12ef12', size=2, observer=observer), snr=3),
            dict(reception(4, observer=observer), snr=9),
            reception(5, hops='aaaa', size=2, observer=observer),
            reception(6, hops=route, size=2, observer=HIDDEN),
            reception(7, 'Andere Nachricht', hops=route, size=2, observer=observer),
            reception(8, observer=observer, missing_path=True),
            reception(50, hops=route, size=2, observer=observer),
        ])
        ignored(self.archive)
        item = next(item for item in self.page()['items'] if item['id'] == ids[0])
        cursor = item['detail_cursor']
        self.enterContext(patch.object(app.state, 'archive', self.archive, create=True))
        url = f"/api/archive/messages/{ids[0]}/propagation?" + urlencode(dict(channel='Public', cursor=cursor))
        code, headers, body = asyncio.run(request(app, url))
        self.assertEqual((code, headers['cache-control']), (200, 'no-store'))
        result = json.loads(body)
        self.assertFalse(result['limited'])
        paths = result['paths']
        self.assertEqual([path['id'] for path in paths], [*ids[:5], ids[8]])
        single = self.archive.reception_map(ids[2])
        self.assertEqual(len(single['paths']), 1)
        self.assertEqual(single['paths'][0]['hops'][1:-1], ['unknown', 'ambiguous', 'missing_position'])
        self.assertNotIn('Intern', json.dumps(single))
        self.assertTrue(single['points'][0]['approximate'])
        original = result['points'][paths[0]['hops'][0]]
        moved = result['points'][paths[1]['hops'][0]]
        self.assertEqual((original['lat'], original['approximate'], moved['lat'], moved['approximate']),
                         (52, False, 52.5, True))
        self.assertEqual(paths[2]['hops'][1:-1], ['unknown', 'ambiguous', 'missing_position'])
        self.assertEqual({result['points'][path['observer']]['kind'] for path in paths}, {'observer'})
        self.assertEqual([path.get('signal') for path in paths], [[-98, 0], [-90, None], [None, 2], None, None, None])
        self.assertEqual([path['hops'] for path in paths[-2:]], [[], None])
        self.assertTrue(all(field.encode() not in body for field in (a, observer, 'Intern', 'raw_hex')))

        with patch.object(mobile, 'MAP_LIMIT', 2):
            capped = self.archive.mobile_propagation('Public', ids[0], cursor)
            self.assertTrue(capped['limited'])
            self.assertEqual([path['id'] for path in capped['paths']], ids[:2])
        with self.archive.connect() as db, db:
            db.execute('UPDATE repeater_admin SET ignored=1 WHERE public_key=?', (a,))
        self.assertEqual(asyncio.run(request(app, url))[0], 409)
        self.assertEqual(asyncio.run(request(app, url + '&renew=true'))[0], 409)

    def test_logical_topology_preserves_observations_without_claiming_unknown_identities(self):
        first, second = 'ab01' + '00' * 30, 'cd01' + '00' * 30
        with self.archive.connect() as db, db:
            db.executemany('''INSERT INTO nodes(public_key,name,advert_time,first_seen,last_seen,node_type)
                VALUES(?,?,0,0,0,2)''', [
                (first, 'Erster'), (second, 'Zweiter'),
                ('e100' + '00' * 30, 'Nord'), ('e101' + '00' * 30, 'Süd'),
            ])
        observer = '11' * 32
        loop = 'abcdababe1ffe1'
        ids = put(self.archive, [
            reception(0, hops='aa', observer=observer),
            dict(reception(1, hops=loop, observer=observer), source_at=BASE - 60),
            reception(1, hops='ab01cd01', size=2, observer=observer),
            reception(2, hops=loop, observer=observer),
            reception(3, observer=observer),
            reception(4, missing_path=True, observer=observer),
            dict(reception(5, observer='legacy-id'), origin='Legacy'),
        ])
        ignored(self.archive)
        anchor = self.page()['items'][0]
        self.assertEqual(anchor['id'], ids[1])
        self.enterContext(patch.object(app.state, 'archive', self.archive, create=True))
        url = f"/api/archive/messages/{ids[1]}/propagation?" + urlencode(
            dict(channel='Public', cursor=anchor['detail_cursor'], topology='true'))
        with patch.object(mobile, 'load_locations', side_effect=AssertionError('Geografische Abfrage')):
            code, headers, body = asyncio.run(request(app, url))
        self.assertEqual((code, headers['cache-control']), (200, 'no-store'))
        result = json.loads(body)
        self.assertEqual(set(result), {'text', 'nodes', 'paths', 'limited'})
        hints = json.loads(asyncio.run(request(app, url + '&candidates=true'))[2])
        self.assertEqual(hints.pop('candidates'), {'E1': [
            dict(name='Nord', prefix='E10000'), dict(name='Süd', prefix='E10100')]})
        self.assertEqual(hints, result)
        self.assertFalse(result['limited'])
        paths = result['paths']
        self.assertEqual([path['id'] for path in paths], ids[1:])
        self.assertEqual([path['received_at'] - BASE for path in paths], [1, 1, 2, 3, 4, 5])
        a, b = paths[1]['hops']
        self.assertEqual(paths[0]['hops'], [a, b, a, a, 'ambiguous:E1', 'unknown:FF', 'ambiguous:E1'])
        self.assertEqual(paths[2]['hops'], paths[0]['hops'])
        self.assertEqual(paths[3]['hops'], [])
        self.assertIsNone(paths[4]['hops'])
        self.assertEqual({path['observer'] for path in paths[:-1]}, {paths[0]['observer']})
        self.assertIsNone(paths[-1]['observer'])
        self.assertEqual(paths[-1]['observer_name'], 'Legacy')
        self.assertTrue(all(field.encode() not in body for field in (first, second, observer, HIDDEN, 'legacy-id')))

        with patch.object(mobile, 'MAP_LIMIT', 2):
            capped = json.loads(asyncio.run(request(app, url))[2])
        self.assertTrue(capped['limited'])
        self.assertEqual([path['id'] for path in capped['paths']], ids[1:3])
        with self.archive.connect() as db, db:
            db.execute('INSERT INTO repeater_admin(public_key,ignored) VALUES(?,1)', (first,))
        self.assertEqual(asyncio.run(request(app, url))[0], 409)
        self.assertEqual(asyncio.run(request(app, url + '&renew=true'))[0], 409)

    def test_live_refreshes_old_anchors_and_keeps_detail_paging_at_its_snapshot(self):
        ids = put(self.archive, [reception(0, observer='11' * 32), reception(1), reception(2),
                                 reception(3, 'Andere Nachricht')])
        initial = self.page()
        group = next(item for item in initial['items'] if item['id'] == ids[0])
        cursor = initial['live_cursor']
        detail = group['detail_cursor']
        with patch.object(mobile, 'DETAIL_LIMIT', 1):
            first = self.archive.mobile_receptions('Public', ids[0], detail)
            self.assertEqual(self.archive.mobile_live_messages('Public', cursor)['items'], [])
            changes = put(self.archive, [reception(30, tag=None, hops='bc'),
                                         reception(30.01), reception(31, text='Privat', observer=HIDDEN)])
            updates = self.archive.mobile_live_messages('Public', cursor)
            self.assertEqual({row['id']: (row['new'], row['receptions']) for row in updates['items']},
                             {ids[0]: (False, 4), changes[1]: (True, 1), changes[2]: (True, 1)})
            self.assertEqual(self.archive.mobile_live_messages('Public', updates['live_cursor'])['items'], [])
            live = self.archive.mobile_receptions('Public', ids[0], detail, live=True)
            self.assertEqual([item['id'] for item in live['items']], [changes[0]])
            self.assertEqual(live['message']['receptions'], 4)
            second = self.archive.mobile_receptions('Public', ids[0], first['next_cursor'])
            self.assertEqual(second['items'][0]['id'], ids[1])
            self.assertEqual(self.archive.mobile_receptions(
                'Public', ids[0], live['live_cursor'], live=True)['items'], [])

        ignored(self.archive)
        self.assertEqual(self.archive.mobile_activity(['Public', '#Leer']),
                         {'Public': BASE + 30.01, '#Leer': None})
        with self.assertRaises(mobile.StaleMobileCursor):
            self.archive.mobile_live_messages('Public', updates['live_cursor'])
        with self.assertRaises(mobile.StaleMobileCursor):
            self.archive.mobile_receptions('Public', ids[0], live['live_cursor'], live=True)
        renewed = self.archive.mobile_receptions('Public', ids[0], detail, renew=True)
        self.assertEqual(renewed['message']['receptions'], 4)
        hidden_cursor = next(item['detail_cursor'] for item in updates['items'] if item['id'] == changes[2])
        with self.assertRaises(mobile.StaleMobileCursor):
            self.archive.mobile_receptions('Public', changes[2], hidden_cursor, renew=True)

    def test_live_falls_back_on_large_gap_or_changed_anchor(self):
        put(self.archive, [reception(30)])
        old = self.page()['live_cursor']
        put(self.archive, [reception(0)])
        self.assertTrue(self.archive.mobile_live_messages('Public', old)['reset'])
        old = self.page()['live_cursor']
        put(self.archive, [reception(31 + i, str(i)) for i in range(mobile.BATCH + 1)])
        self.assertTrue(self.archive.mobile_live_messages('Public', old)['reset'])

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
                          'receptions_complete', 'paths', 'paths_complete', 'detail_cursor'})
        cursor = result['next_cursor']
        self.assertEqual(get(channel='#Leer', cursor=cursor)[0], 409)
        self.assertEqual(get(channel='Public', cursor='invalid')[0], 409)
        self.assertEqual(get(channel='Unknown')[0], 404)
        empty = json.loads(get(channel='#Leer')[2])
        empty_cursor = empty.pop('live_cursor')
        self.assertEqual(empty, dict(items=[], next_cursor=None, search_limited=False, latest=None))
        status, headers, body = get(channel='#Leer', cursor=empty_cursor, live='true')
        self.assertEqual((status, headers['cache-control'], json.loads(body)['items']), (200, 'no-store', []))
        status, headers, body = asyncio.run(request(app, '/api/mobile/activity?channel=Public'))
        self.assertEqual((status, headers['cache-control'], json.loads(body)),
                         (200, 'no-store', {'Public': BASE + 45}))
        ignored(self.archive)
        self.assertEqual(get(channel='Public', cursor=cursor)[0], 409)

    def test_receptions_preserve_anchor_and_chronological_pages(self):
        ignored(self.archive)
        observer = '1a' * 32
        with self.archive.connect() as db, db:
            db.executemany('''INSERT INTO nodes(public_key,name,advert_time,first_seen,last_seen,node_type)
                VALUES(?,?,0,0,0,?)''', [
                ('bc12' + '00' * 30, 'Nord', 2), ('bc34' + '00' * 30, 'Süd', 2),
                ('bd' + '00' * 31, 'Companion', 1), ('bc12' + '11' * 30, 'Companion', 1),
            ])
        forwarded = reception(30, hops='bc12bc34abcd', size=2, tag=None, observer=observer)
        forwarded.update(origin='Empfang Nord', rssi=-96, snr=0.0)
        ids = put(self.archive, [
            forwarded, reception(-10, observer=HIDDEN), reception(0, observer=observer),
            reception(12, hops='bcbdbc', observer=observer.upper(), tag='F00D'), reception(12, hops='bc'),
            reception(13, hops='aa'), reception(14, observer=HIDDEN), reception(15, direction='tx'),
            reception(16, 'Andere Payload'), reception(17, version=1), reception(30.01),
            reception(29.5, missing_path=True),
        ])
        groups = {group['id']: group for group in self.page()['items']}
        group = groups[ids[2]]
        put(self.archive, [reception(-1), reception(1)])
        with patch.object(mobile, 'DETAIL_LIMIT', 2):
            cursor = group['detail_cursor']
            pages = []
            while cursor:
                page = self.archive.mobile_receptions('Public', group['id'], cursor)
                pages.append(page)
                cursor = page['next_cursor']
                self.assertLessEqual(len(pages), 3)
        first, second, third = pages
        self.assertEqual([len(page['items']) for page in pages], [2, 2, 1])
        self.assertTrue(all(not page['search_limited'] for page in pages))
        self.assertNotIn('message', second)
        summary = first['message']
        self.assertEqual((summary['id'], summary['channel'], summary['text']), (ids[2], 'Public', 'Mira: Hallo'))
        self.assertEqual((summary['receptions'], summary['observers'], summary['paths']), (5, 1, 4))
        self.assertTrue(summary['receptions_complete'])
        self.assertFalse(summary['observers_complete'] or summary['paths_complete'])
        direct, ambiguous, _, missing, last = [row for page in pages for row in page['items']]
        self.assertEqual([row['id'] for row in (direct, ambiguous, second['items'][0], missing, last)],
                         [ids[index] for index in (2, 3, 4, 11, 0)])
        self.assertEqual([direct['origin_id'], ambiguous['origin_id'], last['origin_id']], [observer] * 3)
        self.assertEqual((direct['route'], direct['hops'], direct['rssi_dbm'], direct['snr_db']), ('direct', [], None, None))
        self.assertEqual((missing['route'], missing['hops']), ('unknown', None))
        self.assertEqual(ambiguous['hops'], ['bc', 'bd', 'bc'])
        self.assertEqual([first['hops'][prefix]['state'] for prefix in ambiguous['hops']],
                         ['ambiguous', 'unknown', 'ambiguous'])
        self.assertEqual((last['route'], last['received_at'], last['rssi_dbm'], last['snr_db']),
                         ('forwarded', BASE + 30, -96, 0))
        self.assertEqual(last['hops'], ['bc12', 'bc34', 'abcd'])
        self.assertEqual(list(third['hops'].values()),
                         [dict(state='resolved', name='Nord'), dict(state='resolved', name='Süd'),
                          dict(state='unknown', name=None)])
        self.assertNotIn('raw_hex', json.dumps(pages))
        self.assertNotIn('payload_hex', json.dumps(pages))
        self.assertNotIn(HIDDEN, json.dumps(pages))

    def test_reception_search_resumes_through_empty_pages(self):
        ids = put(self.archive, [reception(0)] + [reception(i, f'Andere Payload {i}') for i in range(1, 20)]
                  + [reception(20)])
        group = next(group for group in self.page()['items'] if group['id'] == ids[0])
        rows, empty = [], False
        cursor = group['detail_cursor']
        with (patch.object(mobile, 'COUNT_BUDGET', 2), patch.object(mobile, 'SCAN_BUDGET', 5),
              patch.object(mobile, 'DETAIL_LIMIT', 1)):
            for _ in range(10):
                page = self.archive.mobile_receptions('Public', group['id'], cursor)
                if 'message' in page:
                    self.assertEqual(page['message']['receptions'], 1)
                    self.assertFalse(page['message']['receptions_complete'])
                rows.extend(row['id'] for row in page['items'])
                cursor = page['next_cursor']
                if not cursor:
                    self.assertFalse(page['search_limited'])
                    break
                if not page['items']:
                    self.assertTrue(page['search_limited'])
                    empty = True
        self.assertIsNone(cursor)
        self.assertTrue(empty)
        self.assertEqual(rows, [ids[0], ids[-1]])

    def test_reception_http_cursors_are_bound_to_group_and_policy(self):
        ids = put(self.archive, [reception(0), reception(1), reception(60)])
        group = next(group for group in self.page()['items'] if group['id'] == ids[0])
        self.enterContext(patch.object(app.state, 'archive', self.archive, create=True))
        self.enterContext(patch('onair_channels.CHANNELS', {'Public': PUBLIC_KEY, '#Leer': PUBLIC_KEY}))
        token = group['detail_cursor']

        def get(ident=ids[0], channel='Public', cursor=token):
            path = f'/api/archive/messages/{ident}/receptions?'
            return asyncio.run(request(app, path + urlencode(dict(channel=channel, cursor=cursor))))

        with patch.object(mobile, 'DETAIL_LIMIT', 1):
            status, headers, body = get()
        next_cursor = json.loads(body)['next_cursor']
        self.assertEqual((status, headers['cache-control']), (200, 'no-store'))
        self.assertEqual(get(ident=ids[1])[0], 409)
        self.assertEqual(get(channel='#Leer')[0], 409)
        self.assertEqual(get(cursor='invalid')[0], 409)
        self.assertEqual(get(cursor=next_cursor)[0], 200)
        ignored(self.archive)
        self.assertEqual(get()[0], 409)
        self.assertEqual(get(cursor=next_cursor)[0], 409)
