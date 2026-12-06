"""Public surface checks with real wire payloads and disposable archives."""
import asyncio
from contextlib import suppress
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
import struct
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from starlette.websockets import WebSocket

from onair_archive import Archive
from onair_admin_repeaters import DEFAULT_SETTINGS, save
from onair_mqtt import build_packet
from onair_neighbors import distance_km
from onair_web import Dashboard, app, websocket
from test_archive_http import request
from test_trace import reception

HIDDEN_SIGNER, MOVED_SIGNER, VISIBLE_SIGNER = (
    Ed25519PrivateKey.from_private_bytes(bytes([seed]) * 32) for seed in (1, 2, 3)
)
HIDDEN, MOVED, VISIBLE = (key.public_key().public_bytes_raw().hex() for key in
                         (HIDDEN_SIGNER, MOVED_SIGNER, VISIBLE_SIGNER))
COLLISION = HIDDEN[:6] + 'f' * 58
HIDDEN_NAME = 'Vertraulicher Repeatername'
NOTE = 'Interne Notiz nur für die Verwaltung'
OLD_LAT, OLD_LON = 51.478129, 9.418372
NEW_LAT, NEW_LON = 53.815219, 11.126593
SECRET_LAT, SECRET_LON = 49.378129, 8.928721


def iso(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def signed_advert(signer, stamp, name, latitude, longitude):
    header = signer.public_key().public_bytes_raw() + int(stamp).to_bytes(4, 'little')
    appdata = b'\x92' + struct.pack('<ii', round(latitude * 1e6), round(longitude * 1e6)) + name.encode()
    raw = b'\x11\x00' + header + signer.sign(header + appdata) + appdata
    return replace(build_packet(dict(raw=raw.hex(), direction='rx', RSSI=-81)), received_at=iso(stamp))


def flood(stamp, hops, origin=VISIBLE):
    raw = '0d' + f'{0x80 + len(hops):02x}' + ''.join(key[:6] for key in hops) + '20314253'
    return replace(build_packet(dict(raw=raw, direction='rx', RSSI=-72,
                                     origin_id=origin, hash='FACE')), received_at=iso(stamp))


class PublicRepeaterTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.archive = Archive(Path(self.folder) / 'archive.sqlite3', interval=.01)
        self.archive.close()
        self.enterContext(patch.object(app.state, 'archive', self.archive, create=True))
        self.now = int(time.time())
        self.start = self.now - 550
        self.cutoff = self.now - 300
        self.hidden = signed_advert(HIDDEN_SIGNER, self.now - 570, HIDDEN_NAME, SECRET_LAT, SECRET_LON)
        self.before = signed_advert(MOVED_SIGNER, self.now - 500, 'Mobiler Repeater', OLD_LAT, OLD_LON)
        self.after = signed_advert(MOVED_SIGNER, self.now - 260, 'Mobiler Repeater', OLD_LAT + .001, OLD_LON)
        visible = signed_advert(VISIBLE_SIGNER, self.now - 560, 'Öffentlicher Repeater', 52, 10)
        with self.archive.connect() as db:
            self.archive._write(db, [p.to_dict() for p in (self.hidden, self.before, self.after, visible,
                                                          flood(self.now - 200, (MOVED, VISIBLE)),
                                                          flood(self.now - 195, (HIDDEN, VISIBLE)),
                                                          flood(self.now - 190, (VISIBLE, COLLISION)))])
            with db:
                db.execute('''INSERT INTO nodes
                    (public_key,name,advert_time,first_seen,last_seen,node_type,latitude,longitude,position_time)
                    VALUES (?, ?, ?, ?, ?, 2, 50, 8, ?)''', (COLLISION, 'Kollisionspartner', *((self.now - 350,) * 4)))
        self.trace_before = self.add_trace(self.cutoff - 1, 101, (MOVED, VISIBLE))
        self.trace_at = self.add_trace(self.cutoff, 102, (MOVED, VISIBLE))
        self.trace_hidden = self.add_trace(self.cutoff + 10, 103, (MOVED, VISIBLE, HIDDEN))
        self.trace_ambiguous = self.add_trace(self.cutoff + 20, 104, (COLLISION, VISIBLE), size=1)
        self.trace_observer = self.add_trace(self.cutoff + 21, 105, (MOVED, VISIBLE), observer=HIDDEN)
        self.add_discovery(HIDDEN)
        self.add_discovery(VISIBLE)
        self.rf_visible = self.add_rf(VISIBLE, [HIDDEN, MOVED])
        self.rf_hidden = self.add_rf(HIDDEN, [MOVED])

    def add_trace(self, stamp, tag, route, size=4, observer=VISIBLE):
        packet = reception(tag=tag, route=''.join(key[:size * 2] for key in route), snrs=(4, 5),
                           flags={1: 0, 4: 2}[size], observer=observer)
        packet['received_at'] = iso(stamp)
        with self.archive.connect() as db:
            self.archive._write(db, [packet])
            return db.execute('SELECT MAX(id) FROM packets').fetchone()[0]

    def add_discovery(self, key):
        packet = build_packet(dict(raw='2e00920033445566' + key, direction='rx', origin_id=VISIBLE))
        packet = replace(packet, received_at=iso(self.now - 180))
        with self.archive.connect() as db:
            self.archive._write(db, [packet.to_dict()])

    def add_rf(self, origin, keys):
        payload = dict(origin='RF Observer', origin_id=origin, total_neighbors=len(keys),
                       queried_neighbors=len(keys), neighbors=[dict(pubkey=key, snr=5) for key in keys])
        with self.archive.connect() as db:
            self.archive._write_rf_neighbors(db, dict(reception_id=origin, topic=f'meshcore/BER/{origin}/neighbors',
                received_at=iso(self.now - 100), payload=json.dumps(payload).encode(), qos=0, retain=False,
                dup=False, mid=0))
            return db.execute('SELECT MAX(id) FROM rf_neighbor_messages').fetchone()[0]

    def apply_policy(self, valid_from=None):
        with self.archive.connect() as db, db:
            db.execute('INSERT INTO repeater_admin (public_key,ignored,note) VALUES (?,1,?)', (HIDDEN, NOTE))
            db.execute('''INSERT INTO repeater_admin (public_key,latitude,longitude,valid_from,approximate,note)
                VALUES (?,?,?,?,1,?)''', (MOVED, NEW_LAT, NEW_LON, valid_from, NOTE))

    def api(self, path, expected=200, **query):
        async def direct(fn, **kwargs):
            return fn(**kwargs)
        with patch('fastapi.routing.run_in_threadpool', direct):
            status, headers, body = asyncio.run(request(path, **query))
        self.assertEqual(status, expected, (path, body))
        self.assertIn(headers.get(b'cache-control'), (b'no-store', b'private, no-cache'))
        return json.loads(body)

    def assert_private(self, result):
        serialized = json.dumps(result, ensure_ascii=False).casefold()
        for secret in (HIDDEN, HIDDEN_NAME, str(SECRET_LAT), str(SECRET_LON),
                       self.hidden.raw_hex, NOTE):
            self.assertNotIn(secret.casefold(), serialized)

    def raw_state(self):
        with self.archive.connect() as db:
            return {table: db.execute(f'SELECT * FROM {table}').fetchall() for table in
                    ('packets', 'nodes', 'trace_measurement', 'trace_sample', 'trace_observation',
                     'repeater_pairs', 'observer_receptions', 'rf_neighbor_messages')}

    def test_ignored_repeater_stays_private_in_archive_catalog_and_fixed_window(self):
        query = dict(identity=HIDDEN, start=self.now - 600, end=self.now)
        with patch('onair_archive.time.time', return_value=self.now + 86400):
            catalog = self.api('/api/repeaters', include_archived=True)
            self.assertIn(HIDDEN, {item['id'] for item in catalog['archived']})
            self.assertTrue(self.api('/api/repeater-history', **query)['items'])
            self.apply_policy()
            self.assert_private(self.api('/api/repeaters', include_archived=True))
            self.assertFalse(self.api('/api/repeater-history', compact=True, **query)['points'])

    def test_ignore_across_public_apis_and_previously_warmed_caches(self):
        window = dict(start=self.start, end=self.now)
        self.api('/api/repeater-neighbors/table')
        self.api('/api/repeater-neighbors/map')
        self.api('/api/repeater-neighbors/analysis', **window)
        self.api('/api/prefix-explorer')
        self.api('/api/map-traces', grouped=True, **window)
        self.assertEqual(self.archive.resolve(HIDDEN), HIDDEN_NAME)
        before = self.raw_state()
        self.apply_policy()
        routes = (
            ('/api/nodes', {}), ('/api/map-nodes', {}), ('/api/map-nodes', {'mesh_live': 'true'}),
            ('/api/repeaters', {}), ('/api/repeater-history', {'identity': HIDDEN}),
            ('/api/repeater-history', {'identity': HIDDEN[:6], 'compact': True}),
            ('/api/repeater-neighbors', {}), ('/api/repeater-neighbors/map', {}),
            ('/api/repeater-neighbors/table', {}), ('/api/repeater-neighbors/analysis', window),
            ('/api/routes/nodes', {}), ('/api/routes', {'start': MOVED, 'target': VISIBLE}),
            ('/api/prefix-explorer', {'prefix': HIDDEN[:6]}), ('/api/observer-comparison', {}),
            ('/api/archive', {}), ('/api/discovery', {}), ('/api/traces', {}),
            ('/api/map-traces', window), ('/api/map-traces', {**window, 'grouped': True}),
            ('/api/trace-links', window), ('/api/trace-links', {**window, 'compact': True}),
            ('/api/rf-neighbors/observers', {}),
            ('/api/rf-neighbors/reports', {'observer': VISIBLE}),
            (f'/api/rf-neighbors/reports/{self.rf_visible}', {'observer': VISIBLE}),
            ('/api/meshlive/replay', {}),
        )
        for path, query in routes:
            with self.subTest(path=path, query=query):
                self.assert_private(self.api(path, **query))
        for path, params in (
            (f'/api/map-traces/{self.trace_hidden}', {}),
            (f'/api/map-traces/{self.trace_ambiguous}', {}),
            (f'/api/trace-measurements/{self.trace_hidden}', {}),
            (f'/api/trace-measurements/{self.trace_observer}', {}),
            ('/api/rf-neighbors/reports', {'observer': HIDDEN}),
            (f'/api/rf-neighbors/reports/{self.rf_hidden}', {'observer': HIDDEN}),
        ):
            with self.subTest(path=path):
                self.assert_private(self.api(path, 404, **params))
        for query in ({'q': HIDDEN_NAME}, {'q': HIDDEN}, {'q': HIDDEN[:6], 'kind': 'ADVERT', 'limit': 1}):
            self.assertEqual(self.api('/api/archive', **query), {'items': [], 'next_before': None})

        normal = self.api('/api/map-nodes')
        self.assertIn(COLLISION, normal['map_repeater_keys'])
        self.assertIn(COLLISION, {n['public_key'] for n in normal['items']})
        self.assertFalse(self.api('/api/repeater-history', identity=HIDDEN)['items'])
        self.assertFalse(self.api('/api/repeater-history', identity=HIDDEN[:6], compact=True)['points'])
        rf = self.api(f'/api/rf-neighbors/reports/{self.rf_visible}', observer=VISIBLE)
        self.assertEqual([e['pubkey'] for e in rf['entries']], [MOVED])
        self.assertEqual(rf['entries'][0]['position'], 0)
        self.assertIsNone(rf['report']['total_neighbors'])
        self.assertIsNone(self.api('/api/rf-neighbors/reports', observer=VISIBLE)['items'][0]['queried_neighbors'])
        summary = self.api('/api/trace-links', **window)['summary']
        self.assertEqual((summary['measurements'], summary['receptions']), (2, 2))
        a, b = sorted((MOVED, VISIBLE))
        samples = self.api('/api/trace-links', **window, a=a, b=b)['items']
        self.assertEqual({s['measurement_id'] for s in samples}, {self.trace_before, self.trace_at})
        self.assertEqual(self.api('/api/trace-links', **window, a=min(HIDDEN, MOVED), b=max(HIDDEN, MOVED))['items'], [])
        self.assert_private(self.api('/api/routes', 400, start=HIDDEN, target=VISIBLE))
        self.assertEqual(self.raw_state(), before)
        self.assertEqual(self.archive.resolve(HIDDEN), HIDDEN_NAME)

        with self.archive.connect() as db, db:
            db.execute('UPDATE repeater_admin SET ignored=0 WHERE public_key=?', (HIDDEN,))
        self.assertIn(HIDDEN, json.dumps(self.api('/api/nodes')))
        self.assertNotIn(COLLISION, {n['public_key'] for n in self.api('/api/map-nodes')['items']})
        self.assertEqual(self.api('/api/trace-links', **window)['summary']['measurements'], 5)

    def test_dated_override_precedence_on_archive_map_trace_and_replay(self):
        self.apply_policy(self.cutoff)
        maps = [self.api('/api/map-nodes')['items'],
                self.api('/api/map-nodes', mesh_live=True)['nodes']]
        for items in maps:
            moved = next(row for row in items if row['public_key'] == MOVED)
            self.assertEqual((moved['latitude'], moved['longitude']), (NEW_LAT, NEW_LON))
            self.assertTrue(moved['approximate'])
        results = self.api('/api/archive', kind='ADVERT', q=MOVED)['items']
        latest, previous = [r['packet'] for r in results]
        self.assertEqual(previous['raw_hex'], self.before.raw_hex)
        self.assertEqual(previous['decoded']['advert']['latitude'], OLD_LAT)
        self.assertIsNone(latest['raw_hex'])
        self.assertIsNone(latest['decoded']['payload_hex'])
        self.assertIsNone(latest['decoded']['advert']['signature'])
        self.assertEqual(latest['decoded']['advert']['latitude'], NEW_LAT)
        self.assertNotIn(self.after.raw_hex, json.dumps(latest))
        for path, ident, expected in (
            ('/api/map-traces', self.trace_before, OLD_LAT),
            ('/api/map-traces', self.trace_at, NEW_LAT),
            ('/api/trace-measurements', self.trace_before, OLD_LAT),
            ('/api/trace-measurements', self.trace_at, NEW_LAT),
        ):
            hop = self.api(f'{path}/{ident}')['hops'][0]
            self.assertEqual(hop['position']['latitude'], expected)
            self.assertEqual(hop['position'].get('approximate'), True if expected == NEW_LAT else None)
        for compact in (True, False):
            result = self.api('/api/trace-links', start=self.start, end=self.now, compact=compact)
            link, = result['links']
            point = link['positions'][[n['public_key'] for n in link['endpoints']].index(MOVED)]
            self.assertEqual(point['latitude'], NEW_LAT)
            self.assertTrue(point['approximate'])
        a, b = sorted((MOVED, VISIBLE))
        dx = self.api('/api/repeater-neighbors/analysis', start=self.cutoff, end=self.now,
                      minimum=0, source=a, target=b)
        expected_distance = distance_km(dict(latitude=NEW_LAT, longitude=NEW_LON),
                                        dict(latitude=52, longitude=10))
        self.assertAlmostEqual(dx['link']['distance_min_km'], expected_distance)
        endpoint = next(node for node in (dx['link']['source'], dx['link']['target']) if node['id'] == MOVED)
        self.assertEqual(endpoint['latitude'], NEW_LAT)
        self.assertTrue(endpoint['approximate'])
        replay = self.api('/api/meshlive/replay')
        override, = replay['bootstrap']['position_overrides']
        self.assertEqual((override['public_key'], override['valid_from'], override['latitude']),
                         (MOVED, self.cutoff, NEW_LAT))
        after = next(e['packet']['decoded'] for e in replay['events']
                     if e['packet']['decoded'].get('advert', {}).get('public_key') == MOVED
                     and e['received'] >= self.cutoff)
        self.assertIsNone(after['payload_hex'])
        self.assertEqual(after['advert']['latitude'], NEW_LAT)
        self.assertTrue(after['advert']['approximate'])
        self.assert_private(replay)

    def test_public_archive_search_uses_projected_flood_labels(self):
        older = flood(self.now - 2, (COLLISION,))
        packet = flood(self.now, (COLLISION,))
        token = COLLISION[:6]
        stale = f'{HIDDEN_NAME}[{token}]'
        packet = replace(packet, decoded=dict(packet.decoded, hop_labels=[stale]), path=stale, last_hop=stale)
        with self.archive.connect() as db:
            self.archive._write(db, [older.to_dict(), packet.to_dict()])
            with db, patch('onair_admin_repeaters.time.time', return_value=self.now):
                db.execute('BEGIN IMMEDIATE')
                save(db, HIDDEN, dict(DEFAULT_SETTINGS, ignored=True), 'test', None)
        self.assertEqual(self.api('/api/archive', q=HIDDEN_NAME)['items'], [])
        items = self.api('/api/archive', q='Kollisionspartner', kind=packet.decoded['payload_name'])['items']
        self.assertTrue(items)
        self.assertEqual(items[0]['packet']['last_hop'], f'Kollisionspartner[{token}]')
        self.assertEqual(items[0]['packet']['raw_hex'], packet.raw_hex)
        self.assert_private(items)
        history = self.api('/api/archive', q=token, since=self.now - 2, until=self.now,
                           kind=packet.decoded['payload_name'])['items']
        self.assertEqual([row['packet']['last_hop'] for row in history],
                         [f'Kollisionspartner[{token}]', f'{token} · mehrdeutig'])

    def test_trace_collision_is_released_only_after_audited_ignore(self):
        before = self.add_trace(self.now - 23, 120, (COLLISION, VISIBLE), size=1)
        after = self.add_trace(self.now - 22, 121, (COLLISION, VISIBLE), size=1)
        with self.archive.connect() as db, db, patch('onair_admin_repeaters.time.time', return_value=self.now - 22):
            db.execute('BEGIN IMMEDIATE')
            save(db, HIDDEN, dict(DEFAULT_SETTINGS, ignored=True), 'test', None)
        self.api(f'/api/map-traces/{before}', 404)
        detail = self.api(f'/api/map-traces/{after}')
        self.assertEqual(detail['hops'][0]['public_key'], COLLISION)
        self.assert_private(detail)
        with self.archive.connect() as db:
            ids = dict(db.execute('SELECT packet_id,measurement_id FROM trace_observation'))
        self.api(f'/api/trace-measurements/{ids[before]}', 404)
        after_measurement = self.api(f'/api/trace-measurements/{ids[after]}')
        self.assertEqual(after_measurement['hops'][0]['public_key'], COLLISION)
        self.assertEqual(self.api('/api/trace-links', start=self.now - 23, end=self.now)['summary']['measurements'], 1)

    def test_uncorrelatable_wire_payloads_and_manual_entry(self):
        self.apply_policy()
        manual = '88' * 32
        with self.archive.connect() as db, db:
            db.execute('INSERT INTO manual_nodes VALUES (?,?,52,10,?,0,0)', (manual, 'Manuell', 'Test'))
            db.execute('INSERT INTO repeater_admin (public_key,latitude,longitude) VALUES (?,?,?)',
                       (manual, NEW_LAT, NEW_LON))
        flood_direct = '0e81' + HIDDEN[:6] + 'a1b2c3d4'
        short_advert = '1100' + HIDDEN
        partial_control = '2e00920033445566' + HIDDEN[:14]
        peer_envelope = '1e00' + VISIBLE[:2] + HIDDEN + 'abcd00'
        invalid_trace = '2600' + '0807161504030201' + '82' + HIDDEN[:6]
        with self.archive.connect() as db:
            for i, raw in enumerate((flood_direct, short_advert, partial_control, peer_envelope, invalid_trace)):
                packet = build_packet(dict(raw=raw, direction='rx', hash=f'200{i}'))
                packet = replace(packet, received_at=iso(self.now - 43 + i))
                self.archive._write(db, [packet.to_dict()])
                self.assertEqual(self.api('/api/archive', observer_hash=packet.observer_hash),
                                 {'items': [], 'next_before': None})
        self.assertEqual(self.api('/api/trace-links')['summary']['undecodable'], 0)
        row = next(node for node in self.api('/api/map-nodes')['items'] if node['public_key'] == manual)
        self.assertEqual(row['latitude'], NEW_LAT)
        self.assertIsNone(row['last_seen'])

    def test_short_peer_addresses_are_published_as_ambiguous(self):
        self.apply_policy()
        short = HIDDEN[:2]
        text_raw = '0a00' + short * 2 + 'aabb' + '77' * 16
        anon_raw = '1e00' + short + VISIBLE + 'aabb' + '77' * 16
        for raw, addresses, hash_ in (
            (text_raw, {'destination': short, 'sender': short}, 'A001'),
            (anon_raw, {'destination': short}, 'A002'),
        ):
            packet = build_packet(dict(raw=raw, direction='rx', origin_id=VISIBLE, hash=hash_))
            with self.archive.connect() as db:
                self.archive._write(db, [packet.to_dict()])
            item, = self.api('/api/archive', observer_hash=hash_)['items']
            published = item['packet']
            self.assertEqual(published['raw_hex'], raw)
            self.assertEqual(published['decoded']['payload_hex'], packet.decoded['payload_hex'])
            self.assertEqual(published['decoded']['ambiguous_peer_addresses'], addresses)
            self.assertIn('Adresshash mehrdeutig', published['decoded']['payload_summary'])
            fields = published['decoded']['payload_fields']
            self.assertEqual(sum('mehrdeutig' in f['value'] for f in fields), len(addresses))
            self.assert_private(published)

    def test_padded_observer_identity_is_filtered_without_altering_archive(self):
        self.apply_policy()
        padded = f' {HIDDEN.upper()} '
        witness = replace(flood(self.now - 90, (VISIBLE,), origin=padded), origin=HIDDEN_NAME)
        with self.archive.connect() as db:
            self.archive._write(db, [witness.to_dict()])
            self.assertEqual(db.execute('SELECT origin_id FROM packets ORDER BY id DESC LIMIT 1').fetchone()[0], padded)
        for path, query in (
            ('/api/archive', {'limit': 100}),
            ('/api/repeaters', {}),
            ('/api/repeater-history', {'identity': VISIBLE, 'compact': True}),
            ('/api/observer-comparison', {}),
            ('/api/meshlive/replay', {}),
        ):
            with self.subTest(path=path):
                self.assert_private(self.api(path, **query))


class PublicWebSocketTests(unittest.IsolatedAsyncioTestCase):
    async def open_stream(self, dashboard, *, delta=True, signal=False):
        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
        incoming.put_nowait({'type': 'websocket.connect'})
        query = b'stream=signal' if signal else b'stream=delta' if delta else b''
        scope = dict(type='websocket', query_string=query,
                     app=SimpleNamespace(state=SimpleNamespace(dashboard=dashboard)))
        task = asyncio.create_task(websocket(WebSocket(scope, incoming.get, outgoing.put)))

        async def close():
            incoming.put_nowait({'type': 'websocket.disconnect', 'code': 1000})
            await asyncio.wait_for(task, 3)

        self.addAsyncCleanup(close)
        self.assertEqual((await asyncio.wait_for(outgoing.get(), 3))['type'], 'websocket.accept')
        return outgoing

    async def frame(self, outgoing, predicate=lambda _: True):
        async with asyncio.timeout(4):
            while True:
                payload = json.loads((await outgoing.get())['text'])
                if predicate(payload):
                    return payload

    async def test_shared_flood_hop_is_published_without_ignored_labels(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        archive = Archive(Path(folder) / 'shared.sqlite3')
        archive.close()
        dashboard = Dashboard(archive)
        token = HIDDEN[:6]
        now = time.time()
        with archive.connect() as db, db, patch('onair_admin_repeaters.time.time', return_value=now - 1):
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT INTO manual_nodes VALUES (?,?,52,10,?,0,0)', (COLLISION, 'Aktiv', 'Test'))
            db.execute('INSERT INTO manual_nodes VALUES (?,?,52,10,?,0,0)', (HIDDEN, HIDDEN_NAME, 'Test'))
            save(db, HIDDEN, dict(DEFAULT_SETTINGS, ignored=True), 'test', None)
        await dashboard.refresh_policy()
        stream = await self.open_stream(dashboard)
        self.assertEqual((await self.frame(stream))['type'], 'snapshot')
        mobile = await self.open_stream(dashboard, signal=True)
        self.assertEqual((await self.frame(mobile))['type'], 'snapshot')
        witness = flood(now, (COLLISION,))
        stale = f'{HIDDEN_NAME}[{token}]'
        decoded = dict(witness.decoded, payload_type=5, group_channel='Public', group_text='Test', hop_labels=[stale])
        dashboard.accept_packet(replace(witness, decoded=decoded, path=stale, last_hop=stale))
        dashboard.accept_packet(replace(witness, origin_id=HIDDEN))
        pump = asyncio.create_task(dashboard.pump())
        try:
            frame = await self.frame(stream, lambda payload: bool(payload.get('receptions')))
            published, = frame['receptions']
            self.assertEqual(published['last_hop'], f'Aktiv[{token}]')
            self.assertIn(f'Aktiv[{token}]', frame['raw_packets'][0])
            self.assertNotIn(HIDDEN_NAME, json.dumps(frame))
            signal = await self.frame(mobile, lambda payload: bool(payload.get('channels')))
            self.assertEqual(set(signal['channels']), {'Public'})
            raw = '0a00' + token[:2] + 'eeee' + '77' * 16
            dashboard.accept_packet(build_packet(dict(raw=raw, direction='rx', origin_id=VISIBLE)))
            frame = await self.frame(stream, lambda payload: bool(payload.get('receptions')))
            published, = frame['receptions']
            self.assertEqual(published['raw_hex'], raw)
            self.assertEqual(published['decoded']['ambiguous_peer_addresses'], {'destination': token[:2]})
            self.assertIn('Adresshash mehrdeutig', frame['raw_packets'][0])
        finally:
            pump.cancel()
            with suppress(asyncio.CancelledError):
                await pump

    async def test_mobile_signals_project_visible_channels_and_wake_after_commit(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        archive = Archive(Path(folder) / 'signal.sqlite3')
        archive.close()
        dashboard = Dashboard(archive)
        progress = {'saved': 0, 'error': None}
        dashboard.archive_status = progress.copy
        now = time.time()

        def group(channel, stamp, *, hops=(VISIBLE,), origin=VISIBLE, direction='rx'):
            packet = flood(stamp, hops, origin)
            decoded = dict(packet.decoded, payload_type=5, group_channel=channel, group_text='Text')
            return replace(packet, decoded=decoded, direction=direction)

        mobile = await self.open_stream(dashboard, signal=True)
        initial = await self.frame(mobile)
        self.assertEqual(set(initial), {'type', 'seq', 'status', 'channels'})
        self.assertEqual(initial['channels'], {})
        with archive.connect() as db, db:
            db.execute('INSERT INTO repeater_admin(public_key,ignored) VALUES (?,1)', (HIDDEN,))
        for packet in (group('Public', now + .5), group('Public', now),
                       group('HiddenObserver', now, origin=f' {HIDDEN.upper()} '),
                       group('HiddenHop', now, hops=(HIDDEN,)),
                       group('LocalTx', now, direction='tx')):
            dashboard.accept_packet(packet)
        pump = asyncio.create_task(dashboard.pump())
        try:
            reset = await self.frame(mobile)
            self.assertEqual(reset['type'], 'snapshot')
            self.assertEqual(reset['channels'], {})
            self.assertNotEqual(reset['status']['public_policy_revision'], initial['status']['public_policy_revision'])
            update = await self.frame(mobile)
            self.assertEqual(update['seq'], reset['seq'] + 1)
            self.assertEqual(set(update['channels']), {'Public'})
            self.assertEqual(update['channels']['Public'],
                             [update['seq'], datetime.fromisoformat(iso(now)).timestamp(), True])
            self.assertEqual(set(update['status']), {
                'connected', 'archive_error', 'public_policy_revision', 'public_view_revision',
            })
            self.assertEqual(set(update), {'type', 'seq', 'status', 'channels', 'committed', 'resync'})
            self.assertFalse(update['committed'])

            reconnect = await self.open_stream(dashboard, signal=True)
            resumed = await self.frame(reconnect)
            self.assertEqual(resumed['channels'], update['channels'])
            progress['saved'] += 1
            for stream in (mobile, reconnect):
                committed = await self.frame(stream)
                self.assertEqual(committed['seq'], update['seq'] + 1)
                self.assertEqual(committed['channels'], {})
                self.assertTrue(committed['committed'])

            # Policy invalidation also clears the retained signal watermarks.
            with archive.connect() as db, db:
                db.execute('UPDATE repeater_admin SET ignored=0 WHERE public_key=?', (HIDDEN,))
            invalidation = await self.frame(mobile)
            self.assertEqual(invalidation['type'], 'snapshot')
            self.assertEqual(invalidation['channels'], {})
            self.assertNotEqual(invalidation['status']['public_policy_revision'],
                                reset['status']['public_policy_revision'])
            progress['saved'] += 1
            recovery = await self.frame(mobile, lambda frame: frame.get('committed'))
            self.assertGreater(recovery['seq'], invalidation['seq'])
            self.assertEqual(recovery['channels'], {})
        finally:
            pump.cancel()
            with suppress(asyncio.CancelledError):
                await pump

    async def test_policy_change_replaces_raw_snapshots_and_filters_both_update_formats(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        archive = Archive(Path(folder) / 'ws.sqlite3')
        archive.close()
        dashboard = Dashboard(archive)
        now = int(time.time())
        private = signed_advert(HIDDEN_SIGNER, now, HIDDEN_NAME, SECRET_LAT, SECRET_LON)
        protected = signed_advert(MOVED_SIGNER, now, 'Mobiler Repeater', OLD_LAT, OLD_LON)
        dashboard.store.add(private)
        dashboard.store.add(protected)
        dashboard.accept_status(dict(origin_id=HIDDEN, origin=HIDDEN_NAME, noise_floor=-118, timestamp=iso(now)))
        delta = await self.open_stream(dashboard)
        legacy = await self.open_stream(dashboard, delta=False)
        for stream in (delta, legacy):
            initial = await self.frame(stream)
            self.assertEqual(len(initial['groups']), 2)
        with archive.connect() as db, db:
            db.execute('INSERT INTO repeater_admin (public_key,ignored,note) VALUES (?,1,?)', (HIDDEN, NOTE))
            db.execute('''INSERT INTO repeater_admin (public_key,latitude,longitude,approximate)
                VALUES (?,?,?,1)''', (MOVED, NEW_LAT, NEW_LON))
        dashboard.accept_packet(private)
        dashboard.accept_packet(flood(now, (HIDDEN, VISIBLE)))
        dashboard.accept_packet(flood(now, (VISIBLE,), origin=f' {HIDDEN.upper()} '))
        dashboard.accept_packet(protected)
        pump = asyncio.create_task(dashboard.pump())
        try:
            for stream in (delta, legacy):
                reset = await self.frame(stream, lambda p: p['type'] == 'snapshot')
                self.assertEqual((reset['groups'], reset['raw_packets']), ([], []))
                update = await self.frame(stream, lambda p: bool(p['raw_packets']))
                wire = json.dumps([reset, update], ensure_ascii=False)
                for secret in (HIDDEN, HIDDEN_NAME, str(SECRET_LAT), str(OLD_LAT), protected.raw_hex, NOTE):
                    self.assertNotIn(secret, wire)
                self.assertIn(str(NEW_LAT), wire)
                packet, = update['receptions'] if stream is delta else [g['latest'] for g in update['groups']]
                self.assertIsNone(packet['raw_hex'])
                self.assertIsNone(packet['decoded']['payload_hex'])
            reconnect = await self.open_stream(dashboard)
            payload = await self.frame(reconnect)
            self.assertEqual(len(payload['groups']), 1)
            self.assertNotIn(HIDDEN_NAME, json.dumps(payload))
            self.assertNotIn(str(OLD_LAT), json.dumps(payload))
        finally:
            pump.cancel()
            with suppress(asyncio.CancelledError):
                await pump
