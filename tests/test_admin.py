"""Administrative authentication, isolation and write lifecycle on a temporary archive."""
import asyncio
from datetime import datetime
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import stat
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

import onair_admin
from onair_admin_auth import AdminAuth, COOKIE, IDLE_AGE, MAX_AGE, read_verifier, write_verifier
from onair_admin_passkeys import SETUP_AGE, PasskeyDenied
from onair_archive import Archive
from onair_web import app
from test_public_repeater_policy import MOVED, MOVED_SIGNER, OLD_LAT, OLD_LON, VISIBLE, VISIBLE_SIGNER, iso, signed_advert
from test_trace import reception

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


def confirmed(proposal, review):
    return {**proposal, 'confirmation': review['confirmation'], 'preview_context': review['preview_context']}


class AdminPasskeyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / 'passkeys.sqlite3'
        self.auth = AdminAuth(ORIGIN, [], None, '172.20.0.1', passkey_db=self.path)
        self.enterContext(patch.object(app.state, 'admin_auth', self.auth, create=True))

    async def send(self, path, *, data=None, origin=ORIGIN, peer='172.20.0.1', client=OUTSIDE):
        return await request(path, method='GET' if data is None else 'POST', data=data,
                             origin=origin, peer=peer, scheme='http',
                             headers=[('x-onair-proto', 'https'), ('x-onair-client-ip', client)])

    async def test_public_login_and_setup_respect_proxy_origin_and_disabled_admin(self):
        path = '/api/admin/passkey/login/options'
        self.assertEqual((await self.send('/admin'))[0], 303)
        page = await self.send('/admin/login')
        self.assertEqual(page[0], 200)
        self.assertIn(b'Mit Passkey anmelden', page[2])
        self.assertNotIn(b'Admin-Passwort', page[2])
        self.assertEqual((await self.send(path, data={}, peer=WG_CLIENT))[0], 404)
        self.assertEqual((await self.send(path, data={}, origin='https://foreign.example.test'))[0], 403)
        self.assertEqual((await self.send(path, data={}, origin=None))[0], 403)
        self.assertEqual((await self.send('/api/admin/login', data={'password': 'ignored'}))[0], 401)
        self.assertEqual((await self.send('/api/admin/repeaters'))[0], 401)
        with patch.object(app.state, 'admin_auth', None):
            self.assertEqual((await self.send(path, data={}))[0], 404)
            self.assertEqual((await self.send('/admin/setup'))[0], 404)

    async def test_setup_code_is_private_temporary_and_bound_to_challenge(self):
        options = '/api/admin/passkey/setup/options'
        verify = '/api/admin/passkey/setup/verify'
        with patch('onair_admin_passkeys.time.time', return_value=100):
            setup_code = self.auth.passkeys.issue_setup_code()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertNotIn(setup_code.encode(), self.path.read_bytes())
        with patch('onair_admin_passkeys.time.time', return_value=100 + SETUP_AGE):
            self.assertEqual((await self.send(options, data={'setup_code': setup_code}))[0], 403)
        setup_code = self.auth.passkeys.issue_setup_code()
        response = await self.send(options, data={'setup_code': setup_code})
        self.assertEqual(response[0], 200)
        challenge = decode(response)
        self.assertEqual(challenge['public_key']['rp']['id'], 'admin.example.test')
        attempt = {'challenge_id': challenge['challenge_id'], 'credential': {}}
        self.assertEqual((await self.send(verify, data=attempt, client=WG_CLIENT))[0], 403)
        self.assertEqual((await self.send(verify, data=attempt))[0], 403)
        self.assertEqual((await self.send(verify, data=attempt))[0], 403)
        self.assertEqual((await self.send('/api/admin/passkey/login/verify', data=attempt))[0], 403)
        self.assertEqual((await self.send(options, data={'setup_code': 'x' * 43}))[0], 403)
        self.assertEqual((await self.send(options, data={'setup_code': 'x' * 43}))[0], 429)

    def test_store_uses_same_origin_and_requires_private_file(self):
        with self.assertRaises(ValueError):
            AdminAuth('https://other.example.test', [], None, passkey_db=self.path)
        with self.assertRaises(ValueError):
            AdminAuth('https://127.0.0.1', [], None, passkey_db=self.path)
        alias = self.folder / 'alias.sqlite'
        alias.symlink_to(self.path)
        with self.assertRaises(OSError):
            AdminAuth(ORIGIN, [], None, passkey_db=alias)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            AdminAuth(ORIGIN, [], None, passkey_db=self.path)

    def test_new_code_invalidates_preexisting_setup_challenge(self):
        passkeys = self.auth.passkeys
        code = passkeys.issue_setup_code()
        options = passkeys.options('setup', OUTSIDE, code)
        passkeys.issue_setup_code()
        with self.assertRaises(PasskeyDenied):
            passkeys.finish('setup', OUTSIDE, options['challenge_id'], {})

    def test_passkey_mode_is_explicit_and_needs_no_password_verifier(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(AdminAuth.from_env())
        with patch.dict(os.environ, {
            'ONAIR_ADMIN_ENABLED': 'true', 'ONAIR_ADMIN_AUTH': 'passkey',
            'ONAIR_ADMIN_ORIGIN': ORIGIN, 'ONAIR_ADMIN_PASSKEY_DB': str(self.path),
        }, clear=True):
            self.assertIsNotNone(AdminAuth.from_env().passkeys)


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

    async def test_backup_boundary_session_and_download(self):
        from hashlib import sha256
        import gzip
        path = '/api/admin/backup'
        self.addCleanup(self.auth.backups.close)
        self.assertEqual((await request(path))[0], 401)
        self.assertEqual((await request('/api/admin/database'))[0], 401)
        cookie, csrf = await self.login()
        self.assertEqual((await request(path, cookie=cookie, peer=OUTSIDE))[0], 404)
        self.assertEqual((await request(path, method='POST', origin=ORIGIN, cookie=cookie, data={}))[0], 403)
        self.assertEqual((await request(path, method='POST', origin='https://invalid.test',
                                        cookie=cookie, csrf=csrf, data={}))[0], 403)
        info = decode(await request('/api/admin/database', cookie=cookie))
        self.assertEqual(info['schema'], 19)
        self.assertEqual(info['packets'], 1)
        self.assertGreater(info['required'], info['size'])
        result = await request(path, method='POST', origin=ORIGIN, cookie=cookie, csrf=csrf, data={})
        self.assertEqual(result[0], 202)
        for _ in range(100):
            job = decode(await request(path, cookie=cookie))
            if job['phase'] in ('ready', 'error'):
                break
            await asyncio.sleep(.02)
        self.assertEqual(job['phase'], 'ready')
        url = path + '/' + job['id']
        other, _ = await self.login()
        self.assertEqual((await request(url))[0], 401)
        self.assertEqual((await request(url, cookie=other))[0], 404)
        self.assertEqual(decode(await request(path, cookie=other)), {'phase': 'busy'})
        for _ in range(2):
            code, headers, body = await request(url, cookie=cookie)
            self.assertEqual(code, 200)
            self.assertEqual(headers[b'cache-control'], b'no-store')
            self.assertEqual(headers[b'content-type'], b'application/gzip')
            self.assertIn(b'.sqlite3.gz', headers[b'content-disposition'])
            self.assertEqual(sha256(body).hexdigest(), job['sha256'])
            self.assertTrue(gzip.decompress(body).startswith(b'SQLite format 3'))
        await request('/api/admin/logout', method='POST', origin=ORIGIN, cookie=cookie, csrf=csrf, data={})
        self.assertIsNone(self.auth.backups.file)

    async def test_default_off_and_network_gate_do_not_change_public_routes(self):
        detail = f'/api/admin/repeaters/{MOVED}'
        routes = (
            ('/admin', 'GET'), ('/admin/login', 'GET'), ('/api/admin/login', 'POST'),
            ('/api/admin/session', 'GET'), ('/api/admin/logout', 'POST'),
            ('/api/admin/packet-diagnostics', 'GET'),
            ('/api/admin/repeaters', 'GET'), (detail, 'GET'), (detail + '/audit', 'GET'),
            (detail + '/preview', 'POST'), (detail, 'PUT'),
        )
        with patch.object(app.state, 'admin_auth', None):
            for path, method in routes:
                self.assertEqual((await request(path, method=method))[0], 404)
        for path, method in routes:
            with self.subTest(path=path, method=method):
                self.assertEqual((await request(path, method=method, peer=OUTSIDE))[0], 404)
                if path == '/admin':
                    self.assertEqual((await request(path, method=method))[0], 303)
                elif path not in ('/admin/login', '/api/admin/login'):
                    self.assertEqual((await request(path, method=method))[0], 401)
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

    async def test_packet_diagnostics_explains_public_suppression(self):
        path = '/api/admin/packet-diagnostics'
        with self.archive.connect() as db, db:
            db.execute('INSERT INTO repeater_admin (public_key,ignored) VALUES (?,1)', (MOVED,))
            ident = db.execute('SELECT id FROM packets').fetchone()[0]
        cookie, _ = await self.login()
        response = await request(path, cookie=cookie, query=dict(mode='id', q=ident))
        self.assertEqual(response[0], 200)
        self.assertIn(b'no-store', response[1][b'cache-control'])
        item, = decode(response)['items']
        self.assertEqual(item['raw_hex'], self.advert.raw_hex)
        self.assertEqual(item['publication'], dict(state='blocked', rule='advert_identity', token=MOVED))
        self.assertEqual(decode(await request('/api/archive'))['items'], [])
        self.assertEqual((await request(path, cookie=cookie, query=dict(mode='observer', q='%')))[0], 422)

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
                             (f'/api/admin/repeaters/{MOVED}/audit', 'GET'),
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
        first_draft = confirmed(proposal, review)
        self.assertEqual((await request(entry, method='PUT', data=first_draft,
                                        cookie=first_cookie, origin=ORIGIN))[0], 403)
        self.assertEqual((await request(entry, method='PUT', data={**first_draft, 'confirmation': ''}, **first))[0], 409)
        self.assertEqual((await request(entry, method='PUT', data={**first_draft, 'note': 'Abweichend'}, **first))[0], 409)
        self.assertEqual((await request(entry, method='PUT', data=first_draft, **second))[0], 409)
        self.assertEqual((await request(entry, method='PUT', data={**first_draft, 'preview_context': '0'*64},
                                        **first))[0], 409)
        with patch('onair_admin_auth.PREVIEW_AGE', 0):
            self.assertEqual((await request(entry, method='PUT', data=first_draft, **first))[0], 409)
        second_review = decode(await request(entry+'/preview', method='POST', data=proposal, **second))
        writes = await asyncio.gather(
            request(entry, method='PUT', data=first_draft, **first),
            request(entry, method='PUT', data=confirmed(proposal, second_review), **second))
        self.assertEqual(sorted(response[0] for response in writes), [200, 409])
        applied = decode(await request(entry, **first))
        self.assertEqual(applied['settings']['revision'], 1)
        self.assertEqual(applied['settings']['note'], NOTE)
        self.assertEqual(applied['original_position']['latitude'], OLD_LAT)
        self.assertEqual((await request(entry+'/preview', method='POST', data=proposal, **first))[0], 409)
        self.assertNotIn(MOVED.encode(), (await request('/api/map-nodes'))[2])
        self.assertNotIn(b'Intern, vertraulich', (await request('/api/archive'))[2])
        release = {**proposal, 'revision': 1, 'ignored': False}
        review = decode(await request(entry+'/preview', method='POST', data=release, **first))
        self.assertEqual(review['after_effective']['position']['latitude'], 54.0)
        self.assertTrue(review['after_effective']['position']['approximate'])
        finish = await request(entry, method='PUT', data=confirmed(release, review), **first)
        self.assertEqual(decode(finish)['revision'], 2)
        payload = decode(await request('/api/archive'))['items'][0]['packet']
        self.assertIsNone(payload['raw_hex'])
        self.assertEqual(payload['decoded']['advert']['latitude'], 54.0)
        self.assertNotIn(b'Intern, vertraulich', (await request('/api/map-nodes'))[2])
        with self.archive.connect() as db:
            persisted = json.loads(db.execute('SELECT packet_json FROM packets').fetchone()[0])
            self.assertEqual(persisted['raw_hex'], self.advert.raw_hex)
            self.assertEqual(persisted['decoded']['advert']['latitude'], OLD_LAT)
        newest = decode(await request(entry+'/audit', query={'limit': 1}, **first))
        entry_row, = newest['items']
        self.assertEqual(entry_row['actions'], ['release'])
        self.assertEqual(entry_row['administrator'], 'local-admin')
        self.assertEqual(entry_row['public_key'], MOVED)
        self.assertEqual(datetime.fromisoformat(entry_row['changed_at']).utcoffset().total_seconds(), 0)
        self.assertEqual(entry_row['before']['revision'], 1)
        self.assertEqual(entry_row['after']['revision'], 2)
        older = decode(await request(entry+'/audit', query={'before': newest['next_before']}, **first))
        row, = older['items']
        self.assertEqual(row['actions'], ['ignore', 'set_override', 'edit_note'])
        self.assertEqual(row['after']['note'], NOTE)
        self.assertIsNone(older['next_before'])
        self.assertEqual((await request(entry+'/audit'))[0], 401)

    def add_trace(self, tag, path, snrs, *, observer=VISIBLE, stamp=None):
        packet = reception(tag=tag, route=''.join(key[:8] for key in path), flags=2,
                           snrs=snrs, observer=observer)
        packet['received_at'] = iso(self.received + 5 if stamp is None else stamp)
        with self.archive.connect() as db:
            self.archive._write(db, [packet])
            return db.execute('SELECT MAX(id) FROM packets').fetchone()[0]

    async def test_trace_impact_matches_views_and_changed_evidence_requires_new_review(self):
        cookie, csrf = await self.login()
        auth = dict(cookie=cookie, csrf=csrf, origin=ORIGIN)
        entry = '/api/admin/repeaters/' + MOVED
        with self.archive.connect() as db:
            self.archive._write(db, [signed_advert(VISIBLE_SIGNER, self.received, 'Reference', 52, 10).to_dict()])
        self.add_trace(201, (VISIBLE, MOVED), (2, 4))
        self.add_trace(201, (VISIBLE, MOVED), (2, 4), observer='ee'*32)  # Same measurement.
        unobserved = self.add_trace(202, (VISIBLE, MOVED), (2,))
        self.add_trace(203, (VISIBLE,), ())
        proposal = dict(revision=0, ignored=False, note='', override=dict(
            latitude=54., longitude=11., valid_from=self.received + 5, approximate=True))
        moved = decode(await request(entry+'/preview', method='POST', data=proposal, **auth))
        self.assertEqual(moved['impact'], dict(measurements=2, measurements_shown=0, measurements_hidden=0,
                                               samples_mapped=0, samples_unmapped=0, samples_moved=1))
        sample_before = decode(await request('/api/trace-links', query={'compact': 'true'}))
        self.assertEqual(sample_before['summary']['visible_samples'], 1)
        self.add_trace(204, (VISIBLE, MOVED), (3, 5))
        stale = await request(entry, method='PUT', data=confirmed(proposal, moved), **auth)
        self.assertEqual(stale[0], 409)
        self.assertIn('Datenbasis', decode(stale)['detail'])
        current = decode(await request(entry+'/preview', method='POST', data=proposal, **auth))
        self.assertEqual(current['impact']['measurements'], 3)
        self.assertEqual(current['impact']['samples_moved'], 2)
        original_database = onair_admin._database
        intervened = False
        def concurrent_reception(request, work, *, write=False):
            nonlocal intervened
            if write and not intervened:
                intervened = True
                self.add_trace(204, (VISIBLE, MOVED), (3, 5), observer='ed'*32)
            return original_database(request, work, write=write)
        with patch.object(onair_admin, '_database', concurrent_reception):
            race = await request(entry, method='PUT', data=confirmed(proposal, current), **auth)
        self.assertTrue(intervened)
        self.assertEqual(race[0], 409)
        self.assertFalse(decode(await request(entry+'/audit', **auth))['items'])
        current = decode(await request(entry+'/preview', method='POST', data=proposal, **auth))
        self.assertEqual(current['impact']['measurements'], 3)
        self.assertEqual((await request(entry, method='PUT', data=confirmed(proposal, current), **auth))[0], 200)
        detail = decode(await request(f'/api/map-traces/{unobserved}'))
        self.assertEqual(detail['hops'][-1]['position']['latitude'], 54.)
        after_move = decode(await request('/api/trace-links', query={'compact': 'true'}))
        self.assertEqual(after_move['summary']['visible_samples'], 2)
        hide = {**proposal, 'ignored': True, 'revision': 1}
        hide_review = decode(await request(entry+'/preview', method='POST', data=hide, **auth))
        self.assertEqual(hide_review['impact']['measurements_hidden'], 3)
        self.assertEqual(hide_review['impact']['samples_unmapped'], 2)
        self.assertEqual((await request(entry, method='PUT', data=confirmed(hide, hide_review), **auth))[0], 200)
        after_hide = decode(await request('/api/trace-links', query={'compact': 'true'}))
        self.assertEqual(after_move['summary']['measurements'] - after_hide['summary']['measurements'], 3)
        self.assertEqual(after_move['summary']['visible_samples'] - after_hide['summary']['visible_samples'], 2)

        # A repeater known through manual metadata can get its first mappable directed sample.
        self.add_trace(205, (VISIBLE, MANUAL), (1, 4))
        manual = '/api/admin/repeaters/' + MANUAL
        show = {**proposal, 'revision': 0}
        review = decode(await request(manual+'/preview', method='POST', data=show, **auth))
        self.assertEqual(review['impact']['samples_mapped'], 1)

    async def test_audit_failure_rolls_back_and_note_only_skips_public_revision(self):
        cookie, csrf = await self.login()
        auth = dict(cookie=cookie, csrf=csrf, origin=ORIGIN)
        entry = '/api/admin/repeaters/' + MOVED
        proposal = dict(revision=0, ignored=True, note=NOTE, override=None)
        original = self.archive.repeater_policy().revision
        with self.archive.connect() as db, db:
            db.execute('''CREATE TRIGGER reject_audit BEFORE INSERT ON repeater_admin_audit
                BEGIN SELECT RAISE(ABORT,'test'); END''')
        review = decode(await request(entry+'/preview', method='POST', data=proposal, **auth))
        self.assertEqual((await request(entry, method='PUT', data=confirmed(proposal, review), **auth))[0], 503)
        self.assertEqual(self.archive.repeater_policy().revision, original)
        self.assertEqual(decode(await request(entry, **auth))['settings']['revision'], 0)
        self.assertFalse(decode(await request(entry+'/audit', **auth))['items'])
        with self.archive.connect() as db, db:
            db.execute('DROP TRIGGER reject_audit')
            db.execute('UPDATE trace_repeater_backfill SET done=0')
        pending = await request(entry+'/preview', method='POST', data=proposal, **auth)
        self.assertEqual(pending[0], 503)
        note = {**proposal, 'ignored': False}
        review = decode(await request(entry+'/preview', method='POST', data=note, **auth))
        self.assertIsNone(review['impact'])
        self.assertEqual((await request(entry, method='PUT', data=confirmed(note, review), **auth))[0], 200)
        self.assertEqual(self.archive.repeater_policy().revision, original)
        row, = decode(await request(entry+'/audit', **auth))['items']
        self.assertEqual(row['actions'], ['edit_note'])
        self.assertEqual(row['after']['note'], NOTE)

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
