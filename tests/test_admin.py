"""Administrative authentication, isolation and write lifecycle on a temporary archive."""
import asyncio
from http.cookies import SimpleCookie
import json
from pathlib import Path
from secrets import token_urlsafe
import stat
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

from onair_admin_auth import AdminAuth, COOKIE, IDLE_AGE, MAX_AGE, read_verifier, write_verifier
from onair_archive import Archive
from onair_web import app
from test_public_repeater_policy import MOVED, MOVED_SIGNER, OLD_LAT, OLD_LON, signed_advert

ORIGIN = 'https://admin.example.test'
WG_CLIENT = '10.81.0.2'
OUTSIDE = '192.0.2.20'
NOTE = 'Intern, vertraulich\n<em>nur Text</em>'
MANUAL = 'a7' * 32


async def request(path, *, method='GET', data=None, raw=None, cookie='', origin=None, csrf=None,
                  peer=WG_CLIENT, scheme='https', host='admin.example.test', headers=(), query=None,
                  root_path=''):
    params = urlsplit(path)
    body = json.dumps(data).encode() if data is not None else raw or b''
    fields = [('host', host), *headers]
    if data is not None:
        fields.append(('content-type', 'application/json'))
    if origin is not None:
        fields.append(('origin', origin))
    if csrf is not None:
        fields.append(('x-csrf-token', csrf))
    if cookie:
        fields.append(('cookie', f'{COOKIE}={cookie}'))
    messages = []
    async def receive():
        return {'type': 'http.request', 'body': body}
    async def send(message):
        messages.append(message)
    await app(dict(type='http', method=method, scheme=scheme, path=params.path,
                   raw_path=params.path.encode(), query_string=urlencode(query or {}).encode(),
                   headers=[(k.lower().encode(), v.encode()) for k, v in fields],
                   client=(peer, 4321), server=(host, 443), root_path=root_path, http_version='1.1'), receive, send)
    start = messages[0]
    body = b''.join(message.get('body', b'') for message in messages[1:])
    return start['status'], dict(start['headers']), body


def decode(response):
    return json.loads(response[2])


class AdminTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        folder = cls.enterClassContext(tempfile.TemporaryDirectory(prefix='onair-admin-'))
        cls.verifier_path = Path(folder) / 'verifier'
        cls.password = token_urlsafe(26)
        write_verifier(cls.verifier_path, cls.password)
        cls.verifier = read_verifier(cls.verifier_path)

    async def asyncSetUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.archive = await asyncio.to_thread(Archive, Path(folder) / 'test.sqlite', .01)
        await asyncio.to_thread(self.archive.close)
        self.auth = AdminAuth(ORIGIN, ['10.81.0.0/24'], self.verifier)
        self.enterContext(patch.object(app.state, 'archive', self.archive, create=True))
        self.enterContext(patch.object(app.state, 'admin_auth', self.auth, create=True))
        self.received = int(time.time()) - 60
        self.advert = signed_advert(MOVED_SIGNER, self.received, 'Möbiler Repeater', OLD_LAT, OLD_LON)
        with self.archive.connect() as db:
            self.archive._write(db, [self.advert.to_dict()])
            with db:
                db.execute('INSERT INTO manual_nodes VALUES (?,?,52,10.1,?,0,0)', (MANUAL, 'Manueller Repeater', 'Test'))

    async def login(self, **options):
        response = await request('/api/admin/login', method='POST', data={'password': self.password},
                                 origin=ORIGIN, **options)
        self.assertEqual(response[0], 204, response)
        flags = response[1][b'set-cookie'].decode()
        for flag in ('Secure', 'HttpOnly', 'SameSite=strict', 'Path=/'):
            self.assertIn(flag, flags)
        self.assertNotIn('Domain=', flags)
        cookie = SimpleCookie(flags)[COOKIE].value
        state = await request('/api/admin/session', cookie=cookie,
                              **{k: v for k, v in options.items() if k != 'cookie'})
        self.assertEqual(state[0], 200, state)
        return cookie, decode(state)['csrf_token']

    async def test_default_off_and_network_gate_do_not_change_public_routes(self):
        with patch.object(app.state, 'admin_auth', None):
            for path, method in (('/admin', 'GET'), ('/admin/login', 'GET'),
                                 ('/api/admin/login', 'POST'), ('/api/admin/repeaters', 'GET'),
                                 (f'/api/admin/repeaters/{MOVED}', 'PUT')):
                self.assertEqual((await request(path, method=method))[0], 404)
        for options in (
            {'peer': OUTSIDE, 'headers': [('x-forwarded-for', WG_CLIENT), ('x-onair-client-ip', WG_CLIENT)]},
            {'scheme': 'http', 'headers': [('x-forwarded-proto', 'https'), ('x-onair-proto', 'https')]},
            {'host': 'public.example.test'},
            {'headers': [('Host', 'admin.example.test')]},
        ):
            with self.subTest(options=options):
                self.assertEqual((await request('/admin/login', **options))[0], 404)
                self.assertEqual((await request('/api/admin/session', **options))[0], 404)
        public = await request('/api/nodes', peer=OUTSIDE, scheme='http', host='public.example.test')
        self.assertEqual(public[0], 200)
        self.assertEqual(decode(public)['items'][0]['public_key'], MOVED)
        self.assertEqual((await request('/static/admin/index.html'))[0], 404)
        self.assertNotIn('/api/admin/', (await request('/openapi.json'))[2].decode())
        self.assertEqual((await request('/monitor/api/admin/repeaters', root_path='/monitor', peer=OUTSIDE))[0], 404)
        self.assertEqual((await request('/monitor/api/admin/repeaters', root_path='/monitor'))[0], 401)

    async def test_only_explicit_proxy_may_supply_one_client_address_and_https(self):
        proxy = AdminAuth(ORIGIN, ['10.81.0.0/24'], self.verifier, '172.20.0.1')
        headers = [('x-onair-client-ip', WG_CLIENT), ('x-onair-proto', 'https')]
        with patch.object(app.state, 'admin_auth', proxy):
            valid = dict(peer='172.20.0.1', scheme='http', headers=headers)
            self.assertEqual((await request('/admin/login', **valid))[0], 200)
            cookie, _ = await self.login(**valid)
            for peer, fields in ((WG_CLIENT, headers), (OUTSIDE, headers),
                                 ('172.20.0.1', headers + [('x-onair-client-ip', OUTSIDE)]),
                                 ('172.20.0.1', [('x-onair-client-ip', f'{WG_CLIENT}, {OUTSIDE}'), headers[1]]),
                                 ('172.20.0.1', [('x-onair-client-ip', OUTSIDE), headers[1]]),
                                 ('172.20.0.1', [('x-forwarded-for', WG_CLIENT), ('x-forwarded-proto', 'https')])):
                self.assertEqual((await request('/api/admin/session', cookie=cookie, peer=peer,
                                                scheme='http', headers=fields))[0], 404)

    async def test_auth_cookies_csrf_rate_limits_expiry_logout_and_rotation(self):
        landing = await request('/admin')
        self.assertEqual((landing[0], landing[1][b'location']), (303, b'/admin/login'))
        for path, method in (('/api/admin/session', 'GET'), ('/api/admin/logout', 'POST'),
                             ('/api/admin/repeaters', 'GET'), (f'/api/admin/repeaters/{MOVED}', 'GET'),
                             (f'/api/admin/repeaters/{MOVED}/preview', 'POST'),
                             (f'/api/admin/repeaters/{MOVED}', 'PUT')):
            with self.subTest(path=path, method=method):
                self.assertEqual((await request(path, method=method))[0], 401)
        login_page = await request('/admin/login')
        self.assertEqual(login_page[1][b'cache-control'], b'no-store')
        self.assertIn(b"frame-ancestors 'none'", login_page[1][b'content-security-policy'])
        self.assertNotIn(b'admin-note', login_page[2])
        for origin in (None, 'null', 'https://public.example.test', ORIGIN + '.attacker.test'):
            attempt = await request('/api/admin/login', method='POST', data={'password': self.password}, origin=origin)
            self.assertEqual(attempt[0], 403)
            self.assertNotIn(self.password.encode(), attempt[2])
        self.assertEqual((await request('/api/admin/login', method='POST', origin=ORIGIN,
                                         raw=self.password.encode()))[0], 403)
        cookie, csrf = await self.login()
        new_cookie, new_csrf = await self.login(cookie=cookie)
        self.assertNotEqual(cookie, new_cookie)
        self.assertNotEqual(csrf, new_csrf)
        self.assertEqual((await request('/api/admin/session', cookie=cookie))[0], 401)
        self.assertEqual((await request('/api/admin/session', cookie=new_cookie, peer='10.81.0.3'))[0], 401)
        for origin, token in ((None, new_csrf), ('https://public.example.test', new_csrf),
                              (ORIGIN, None), (ORIGIN, csrf)):
            self.assertEqual((await request('/api/admin/logout', method='POST', data={}, cookie=new_cookie,
                                            origin=origin, csrf=token))[0], 403)
        logged_out = await request('/api/admin/logout', method='POST', data={}, cookie=new_cookie,
                                   origin=ORIGIN, csrf=new_csrf)
        self.assertEqual(logged_out[0], 204)
        self.assertIn(b'Max-Age=0', logged_out[1][b'set-cookie'])
        self.assertEqual((await request('/api/admin/session', cookie=new_cookie))[0], 401)
        cookie, _ = await self.login()
        next(iter(self.auth.sessions.values())).last_seen -= IDLE_AGE
        self.assertEqual((await request('/api/admin/session', cookie=cookie))[0], 401)
        cookie, _ = await self.login()
        next(iter(self.auth.sessions.values())).created -= MAX_AGE
        self.assertEqual((await request('/api/admin/session', cookie=cookie))[0], 401)
        for attempt in range(6):
            response = await request('/api/admin/login', method='POST', data={'password': 'falscher Testwert'},
                                     origin=ORIGIN, peer='10.81.0.8')
            self.assertEqual(response[0], 401 if attempt < 5 else 429)
            self.assertNotIn(b'falscher Testwert', response[2])
        self.assertIn(b'retry-after', response[1])

    async def test_workflow_requires_fresh_confirmation_and_detects_concurrent_writes(self):
        first_cookie, first_csrf = await self.login()
        second_cookie, second_csrf = await self.login()
        first = dict(cookie=first_cookie, csrf=first_csrf, origin=ORIGIN)
        second = dict(cookie=second_cookie, csrf=second_csrf, origin=ORIGIN)
        entry = '/api/admin/repeaters/' + MOVED
        results = decode(await request('/api/admin/repeaters', query={'q': 'MÖBILER'}, **first))
        self.assertEqual([item['public_key'] for item in results['items']], [MOVED])
        self.assertEqual(decode(await request('/api/admin/repeaters', query={'q': MOVED.upper()}, **first)), results)
        page = decode(await request('/api/admin/repeaters', query={'limit': 1}, **first))
        self.assertIsNotNone(page['next_after'])
        rest = decode(await request('/api/admin/repeaters', query={'after': page['next_after'], 'limit': 1}, **first))
        self.assertEqual(len(rest['items']), 1)
        self.assertIsNone(rest['next_after'])
        manual = decode(await request('/api/admin/repeaters/' + MANUAL, **first))
        self.assertIsNone(manual['last_advert_received'])
        self.assertIsNone(manual['original_position'])
        self.assertEqual(manual['reference_position']['source'], 'manual')
        self.assertEqual((await request('/api/admin/repeaters/' + '4c'*32, **first))[0], 404)
        self.assertEqual((await request('/api/admin/repeaters/' + MOVED[:6], **first))[0], 422)
        original = decode(await request(entry, **first))
        self.assertEqual(original['last_advert_received'], self.received)
        self.assertEqual(original['original_position']['latitude'], OLD_LAT)
        proposal = dict(revision=0, ignored=True, note=NOTE, override=dict(
            latitude=54.0, longitude=10.0, valid_from=self.received, approximate=True))
        preview = await request(entry+'/preview', method='POST', data=proposal, **first)
        self.assertEqual(preview[0], 200, preview)
        review = decode(preview)
        self.assertEqual(review['changed'], ['ignored', 'override', 'note'])
        self.assertEqual(review['before_effective']['position']['latitude'], OLD_LAT)
        self.assertEqual(review['after_effective']['status'], 'ignored')
        self.assertEqual(decode(await request(entry, **first)), original)
        token = review['confirmation']
        self.assertEqual((await request(entry, method='PUT', data={**proposal, 'confirmation': token},
                                        cookie=first_cookie, origin=ORIGIN))[0], 403)
        self.assertEqual((await request(entry, method='PUT', data={**proposal, 'confirmation': ''}, **first))[0], 409)
        self.assertEqual((await request(entry, method='PUT', data={**proposal, 'note': 'Abweichend',
                                                                   'confirmation': token}, **first))[0], 409)
        self.assertEqual((await request(entry, method='PUT', data={**proposal, 'confirmation': token}, **second))[0], 409)
        with patch('onair_admin_auth.PREVIEW_AGE', 0):
            self.assertEqual((await request(entry, method='PUT', data={**proposal, 'confirmation': token}, **first))[0], 409)
        second_token = decode(await request(entry+'/preview', method='POST', data=proposal, **second))['confirmation']
        writes = await asyncio.gather(
            request(entry, method='PUT', data={**proposal, 'confirmation': token}, **first),
            request(entry, method='PUT', data={**proposal, 'confirmation': second_token}, **second))
        self.assertEqual(sorted(response[0] for response in writes), [200, 409])
        applied = decode(await request(entry, **first))
        self.assertEqual(applied['settings']['revision'], 1)
        self.assertEqual(applied['settings']['note'], NOTE)
        self.assertEqual(applied['original_position']['latitude'], OLD_LAT)
        self.assertEqual((await request(entry+'/preview', method='POST', data=proposal, **first))[0], 409)
        self.assertNotIn(MOVED.encode(), (await request('/api/map-nodes'))[2])
        self.assertNotIn(NOTE.encode(), (await request('/api/archive'))[2])
        release = {**proposal, 'revision': 1, 'ignored': False}
        review = decode(await request(entry+'/preview', method='POST', data=release, **first))
        self.assertEqual(review['after_effective']['position']['latitude'], 54.0)
        self.assertTrue(review['after_effective']['position']['approximate'])
        finish = await request(entry, method='PUT', data={**release, 'confirmation': review['confirmation']}, **first)
        self.assertEqual(decode(finish)['revision'], 2)
        payload = decode(await request('/api/archive'))['items'][0]['packet']
        self.assertIsNone(payload['raw_hex'])
        self.assertEqual(payload['decoded']['advert']['latitude'], 54.0)
        self.assertNotIn(NOTE.encode(), (await request('/api/map-nodes'))[2])
        with self.archive.connect() as db:
            persisted = json.loads(db.execute('SELECT packet_json FROM packets').fetchone()[0])
            self.assertEqual(persisted['raw_hex'], self.advert.raw_hex)
            self.assertEqual(persisted['decoded']['advert']['latitude'], OLD_LAT)

    async def test_malformed_values_and_large_bodies_fail_without_changes(self):
        cookie, csrf = await self.login()
        auth = dict(cookie=cookie, csrf=csrf, origin=ORIGIN)
        entry = '/api/admin/repeaters/' + MOVED
        good = dict(revision=0, ignored=False, note='', override=None)
        for part in (dict(ignored=1), dict(revision=True), dict(note='a'*4097),
                     dict(note='\0'), dict(note='\ud800'), dict(extra='unknown'),
                     dict(override=dict(latitude=91, longitude=15, valid_from=None, approximate=True)),
                     dict(override=dict(latitude=0, longitude=0, valid_from=None, approximate=True)),
                     dict(override=dict(latitude=float('nan'), longitude=11, valid_from=None, approximate=True))):
            with self.subTest(fields=list(part)):
                self.assertEqual((await request(entry+'/preview', method='POST', data={**good, **part}, **auth))[0], 422)
        invalid = await request(entry+'/preview', method='POST', raw=b'{'*100,
                                headers=[('content-type','application/json')], **auth)
        self.assertEqual(invalid[0], 400)
        large = await request(entry+'/preview', method='POST', raw=b' '*32769,
                              headers=[('content-type','application/json')], **auth)
        self.assertEqual(large[0], 413)
        self.assertEqual(decode(await request(entry, **auth))['settings']['revision'], 0)

    async def test_verifier_private_permissions_and_off_without_explicit_flag(self):
        self.assertEqual(stat.S_IMODE(self.verifier_path.stat().st_mode), 0o600)
        self.assertNotIn(self.password, self.verifier_path.read_text())
        self.assertRaises(FileExistsError, write_verifier, self.verifier_path, self.password)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'insecure'
            path.write_bytes(self.verifier_path.read_bytes())
            path.chmod(0o644)
            self.assertRaises(ValueError, read_verifier, path)
        with patch.dict('os.environ', {}, clear=True):
            self.assertIsNone(AdminAuth.from_env())
        with self.assertRaises(ValueError):
            AdminAuth(ORIGIN, ['0.0.0.0/0'], self.verifier)
        with self.assertRaises(ValueError):
            AdminAuth(ORIGIN.replace('https', 'http'), ['10.81.0.0/24'], self.verifier)
