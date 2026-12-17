"""Archive HTTP regression tests using the real ASGI app and worker pool.

Run where asyncio worker completion notifications are supported:
    timeout 30 .venv/bin/python -m unittest discover -s tests -p test_archive_http.py -v

No server sockets, application lifespan or MQTT connections are started.
"""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from onair_archive import Archive
import onair_mqtt as mqtt
from onair_web import app


async def request(path, headers=(), **params):
    messages = []

    async def receive():
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message):
        messages.append(message)

    await app({'type': 'http', 'asgi': {'version': '3.0'},
               'method': 'GET', 'path': path, 'raw_path': path.encode(),
               'query_string': urlencode(params).encode(), 'headers': list(headers),
               'scheme': 'http', 'server': ('test', 80), 'client': ('test', 1),
               'http_version': '1.1', 'root_path': ''}, receive, send)
    response = next(m for m in messages if m['type'] == 'http.response.start')
    body = b''.join(m.get('body', b'') for m in messages if m['type'] == 'http.response.body')
    return response['status'], dict(response['headers']), body


async def get(path, **params):
    status, _, body = await request(path, **params)
    return status, json.loads(body)


class ArchiveHttpTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='onair-http-audit-')
        self.addCleanup(folder.cleanup)
        self.archive = Archive(Path(folder.name) / 'archive.sqlite3')
        self.archive.accept(mqtt.build_packet({'raw': '1500', 'hash': 'ABCD'}))
        self.archive.close()
        with self.archive.connect() as db, db:
            db.executemany('''INSERT INTO nodes
                (public_key,name,advert_time,first_seen,last_seen) VALUES(?,?,0,0,0)''',
                           [('ab' * 32, 'Normal node'), ('cd' * 32, 'Second node')])
        self.state_patch = patch.object(app.state, 'archive', self.archive, create=True)
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)

    def test_archive_stats(self):
        status, body = asyncio.run(get('/api/archive/stats'))
        self.assertEqual(status, 200)
        self.assertEqual(body, dict(total_packets=1, packets_last_24h=1,
                                    database_bytes=self.archive.path.stat().st_size))

    def test_filtered_timeline_counts_unpaged_public_receptions(self):
        from test_mobile_archive import BASE, HIDDEN, ignored, put, reception
        key = '1a' * 32
        ids = put(self.archive, [reception(t, observer=key) for t in (0, 0, 12, 24, 25)]
                  + [reception(12, observer=HIDDEN), reception(12, observer='1a' * 31 + 'ff')])
        status, timeline = asyncio.run(get('/api/archive', timeline=True, since=BASE,
                                          until=BASE + 24, before=ids[4]))
        self.assertEqual(status, 200)
        self.assertEqual(timeline['counts'], [2] + [0]*11 + [1] + [0]*10 + [1])
        self.assertEqual(sum(self.archive.search(timeline=True)['counts']), 8)
        ignored(self.archive)
        params = dict(since=BASE, until=BASE + 24, origin_id=key, kind='GRP_TXT',
                      channel='Public', q='Mira', limit=1)
        status, result = asyncio.run(get('/api/archive', **params))
        self.assertEqual((status, result['items'][0]['id']), (200, ids[3]))
        status, result = asyncio.run(get('/api/archive', **params, timeline=True))
        self.assertEqual(status, 200)
        self.assertEqual(result['counts'], [2] + [0]*11 + [1] + [0]*10 + [1])
        status, result = asyncio.run(get('/api/archive', timeline=True, before=ids[4], origin_id=key))
        self.assertEqual(sum(result['counts']), 4)
        self.assertEqual(result['end'], BASE + 24)
        self.assertEqual(asyncio.run(get('/api/archive', timeline=True, origin_id=HIDDEN))[1]['counts'], [])
        self.assertEqual(asyncio.run(get('/api/archive', timeline=True, since=10, until=1))[0], 422)
        observers = asyncio.run(get('/api/archive/observers'))[1]
        self.assertIn(key.upper(), [item['origin_id'] for item in observers])
        self.assertNotIn(HIDDEN, [item['origin_id'] for item in observers])
        self.assertEqual(asyncio.run(get(f'/api/archive/receptions/{ids[5]}/map'))[0], 404)

    def test_observer_key_variants_share_filter_and_timeline(self):
        from test_mobile_archive import put, reception
        key = 'ab' * 32
        variants = [key, key.upper(), 'Ab' * 32]
        put(self.archive, [dict(reception(i, observer=value), origin=f'Name {i}')
                           for i, value in enumerate(variants + ['Legacy', 'legacy', 'ab' * 31 + 'ac'])])
        options = self.archive.archive_observers()
        self.assertEqual([o for o in options if o['origin_id'].upper() == key.upper()],
                         [dict(origin_id=key.upper(), origin='Name 2')])
        for value in variants:
            page = self.archive.search(origin_id=value, limit=2)
            tail = self.archive.search(origin_id=value, before=page['next_before'])
            self.assertEqual([row['packet']['origin_id'] for row in page['items'] + tail['items']], variants[::-1])
            self.assertEqual(sum(self.archive.search(origin_id=value, timeline=True)['counts']), 3)
        self.assertEqual(len(self.archive.search(origin_id='Legacy')['items']), 1)

    def test_injection_payloads_remain_literal(self):
        async def check():
            for payload in ("' OR 1=1 --", "x' UNION SELECT 1,2 --",
                            "'; DROP TABLE packets; --", "'/**/OR/**/1=1--",
                            '" OR "1"="1', '%', '_', "' OR 1=1 --*"):
                for path, fields in (('/api/archive', ('q', 'kind', 'channel', 'observer_hash', 'origin_id')),
                                     ('/api/nodes', ('q',))):
                    for field in fields:
                        with self.subTest(path=path, field=field, payload=payload):
                            status, body = await get(path, **{field: payload})
                            self.assertEqual(status, 200)
                            self.assertEqual(body['items'], [])
        asyncio.run(check())
        self.assertEqual(len(self.archive.search()['items']), 1)
        with self.archive.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM nodes').fetchone()[0], 2)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_invalid_parameters_are_rejected(self):
        async def check():
            for path, fields in (('/api/archive', ('since', 'until', 'before', 'limit')),
                                 ('/api/nodes', ('after', 'limit'))):
                for field in fields:
                    with self.subTest(path=path, field=field):
                        self.assertEqual((await get(path, **{field: "' OR 1=1 --"}))[0], 422)
            for path in ('/api/archive', '/api/nodes'):
                for params in ({'q': 'x' * 201}, {'limit': 0}, {'limit': 101}):
                    with self.subTest(path=path, params=params):
                        self.assertEqual((await get(path, **params))[0], 422)
            self.assertEqual((await get('/api/archive', before=0))[0], 422)
            self.assertEqual((await get('/api/nodes', after='g' * 64))[0], 422)
        asyncio.run(check())

    def test_node_prefix_normalization_and_pagination(self):
        async def check():
            status, body = await get('/api/nodes', q=' AB* ')
            self.assertEqual(status, 200)
            self.assertEqual([n['public_key'] for n in body['items']], ['ab' * 32])
            status, first = await get('/api/nodes', limit=1)
            self.assertEqual(status, 200)
            status, second = await get('/api/nodes', limit=1, after=first['next_after'].upper())
            self.assertEqual(status, 200)
            self.assertEqual([n['public_key'] for n in second['items']], ['cd' * 32])
            self.assertIsNone(second['next_after'])
        asyncio.run(check())

    def test_stored_sql_text_is_searchable_as_data(self):
        literal = "' OR 1=1 --"
        with self.archive.connect() as db, db:
            db.execute('UPDATE nodes SET name=? WHERE public_key=?', (literal, 'cd' * 32))
            db.execute('UPDATE packets SET search_text=?', (literal.casefold(),))

        async def check():
            for path in ('/api/archive', '/api/nodes'):
                status, body = await get(path, q=literal)
                self.assertEqual(status, 200)
                self.assertEqual(len(body['items']), 1)
        asyncio.run(check())
