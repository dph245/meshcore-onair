"""Real HTTPS/Chromium workflow using only loopback and a disposable archive."""
import asyncio
from contextlib import ExitStack, asynccontextmanager, closing, suppress
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path
from secrets import token_urlsafe
import socket
import sys
import tempfile
from threading import Thread
import time
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from playwright.sync_api import expect, sync_playwright
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from onair_admin_auth import AdminAuth, COOKIE, read_verifier, write_verifier
from onair_archive import Archive
from onair_web import Dashboard, app
from browser_meshlive import TILE
from test_public_repeater_policy import MOVED, MOVED_SIGNER, OLD_LAT, OLD_LON, VISIBLE, VISIBLE_SIGNER, signed_advert


def certificate(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'OnAir Browser Test')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1'))]), critical=False)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = folder / 'cert.pem', folder / 'key.pem'
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    return cert_path, key_path


def datetime_field(stamp):
    moment = datetime.fromtimestamp(stamp, timezone.utc)
    return moment.strftime('%Y-%m-%dT%H:%M:%S' if moment.second else '%Y-%m-%dT%H:%M')


def workflow(origin, password, received):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium',
                                     args=['--no-sandbox', '--disable-dev-shm-usage'])
        context = browser.new_context(ignore_https_errors=True, viewport={'width': 1260, 'height': 850})
        context.route('**/*tile.openstreetmap.org/**', lambda route: route.fulfill(body=TILE, content_type='image/png'))
        public = context.new_page()
        public.goto(origin)
        public.locator('#tab-map').click()
        public.wait_for_function('publicViewRevision != null && mapMarkers.size === 2')
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(origin + '/admin')
        expect(page).to_have_url(origin + '/admin/login')
        expect(page.locator('#admin-search')).to_have_count(0)
        page.get_by_label('Admin-Passwort').fill('falscher Testwert')
        page.get_by_role('button', name='Anmelden', exact=True).click()
        expect(page.locator('#admin-login-status')).to_have_text('Anmeldung fehlgeschlagen.')
        page.get_by_label('Admin-Passwort').fill(password)
        page.get_by_role('button', name='Anmelden', exact=True).click()
        expect(page).to_have_url(origin + '/admin')
        [cookie] = [value for value in context.cookies() if value['name'] == COOKIE]
        assert cookie['httpOnly'] and cookie['secure'] and cookie['sameSite'] == 'Strict'
        assert page.evaluate('document.cookie') == ''
        page.get_by_label('Name oder vollständiger Public Key').fill(MOVED.upper())
        page.get_by_role('button', name='Suchen', exact=True).click()
        expect(page.locator('#admin-results')).to_contain_text(MOVED)
        page.get_by_role('button', name='Standortwechsel', exact=True).click()
        expect(page.locator('#admin-original')).to_contain_text(str(OLD_LAT))
        expect(page.locator('#admin-effective')).to_contain_text('ADVERT')
        page.get_by_label('Standort überschreiben').check()
        page.get_by_label('Breitengrad').fill('53.25')
        page.get_by_label('Längengrad').fill('11.5')
        page.get_by_label('Gültig ab', exact=False).fill(datetime_field(received))
        page.get_by_label('Ungefähre Position').check()
        note = 'Mehrzeilige Notiz\n<img src=x> bleibt Text'
        page.get_by_label('Interne Notiz').fill(note)
        page.get_by_role('button', name='Änderungen prüfen').click()
        dialog = page.get_by_role('dialog')
        expect(dialog).to_be_visible()
        expect(dialog).to_contain_text('Aktuell wirksamer Standort')
        expect(dialog).to_contain_text('53.25, 11.5 (ungefähr)')
        expect(dialog).to_contain_text('1 betroffene Messung')
        expect(dialog).to_contain_text('1 mit geänderter Geometrie')
        expect(dialog).to_contain_text('<img src=x>')
        expect(dialog.locator('img')).to_have_count(0)
        def moved_node():
            return next((item for item in context.request.get(origin + '/api/map-nodes').json()['items']
                         if item['public_key'] == MOVED), None)
        legacy = moved_node()
        assert legacy['latitude'] == OLD_LAT
        page.get_by_role('button', name='Zurück zur Bearbeitung').click()
        expect(dialog).to_be_hidden()
        expect(page.get_by_label('Interne Notiz')).to_have_value(note)
        page.get_by_role('button', name='Änderungen prüfen').click()
        with public.expect_navigation(wait_until='load'):
            page.get_by_role('button', name='Änderungen speichern').click()
        expect(page.locator('#admin-edit-status')).to_have_text('Änderungen gespeichert.')
        expect(page.locator('#admin-original')).to_contain_text(str(OLD_LAT))
        expect(page.locator('#admin-effective')).to_contain_text('Standortüberschreibung')
        assert moved_node()['latitude'] == 53.25
        expect(public.locator('#tab-map')).to_have_attribute('aria-selected', 'true')
        public.wait_for_function(f"mapMarkers.get('{MOVED}')?.position[0] === 53.25")
        page.locator('#admin-audit summary').click()
        expect(page.locator('#admin-audit-items')).to_contain_text('local-admin')
        expect(page.locator('#admin-audit-items')).to_contain_text('Standort festgelegt')
        expect(page.locator('#admin-audit-items')).to_contain_text('<img src=x>')
        expect(page.locator('#admin-audit-items img')).to_have_count(0)
        future = int(time.time()) + 8
        page.get_by_label('Gültig ab', exact=False).fill(datetime_field(future))
        page.get_by_role('button', name='Änderungen prüfen').click()
        with public.expect_navigation(wait_until='load'):
            page.get_by_role('button', name='Änderungen speichern').click()
        expect(page.locator('#admin-edit-status')).to_have_text('Änderungen gespeichert.')
        public.wait_for_function(f"mapMarkers.get('{MOVED}')?.position[0] === {OLD_LAT}")
        public.wait_for_function(f"mapMarkers.get('{MOVED}')?.position[0] === 53.25", timeout=15_000)
        expect(public.locator('#tab-map')).to_have_attribute('aria-selected', 'true')
        page.set_viewport_size({'width': 390, 'height': 800})
        assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
        page.get_by_label('Öffentlich ausblenden (Ignore)').check()
        page.get_by_role('button', name='Änderungen prüfen').click()
        expect(dialog).to_contain_text('Ausgeblendet (Ignore)')
        page.get_by_role('button', name='Änderungen speichern').click()
        expect(page.locator('#admin-effective')).to_contain_text('Ausgeblendet (Ignore)')
        assert moved_node() is None
        page.get_by_role('button', name='Abmelden').click()
        expect(page).to_have_url(origin + '/admin/login')
        assert not any(value['name'] == COOKIE for value in context.cookies())
        assert context.request.get(origin + '/api/admin/repeaters').status == 401
        assert context.request.get(origin + '/api/map-nodes').status == 200
        assert not errors, errors
        browser.close()


def main():
    with ExitStack() as resources:
        folder = Path(resources.enter_context(tempfile.TemporaryDirectory(prefix='onair-admin-browser-')))
        listener = resources.enter_context(closing(socket.socket()))
        listener.bind(('127.0.0.1', 0))
        origin = f'https://127.0.0.1:{listener.getsockname()[1]}'
        archive = Archive(folder / 'archive.sqlite', interval=.01)
        archive.close()
        received = int(time.time()) - 600
        with archive.connect() as db:
            archive._write(db, [signed_advert(MOVED_SIGNER, received, 'Standortwechsel', OLD_LAT, OLD_LON).to_dict(),
                                signed_advert(VISIBLE_SIGNER, received, 'Partner', 52, 10).to_dict()])
        # The other endpoint of the directed sample supplies a mappable link.
        from test_trace import reception
        packet = reception(tag=62, route=MOVED[:8] + VISIBLE[:8], flags=2, snrs=(1, 3), observer=VISIBLE)
        packet['received_at'] = datetime.fromtimestamp(received + 5, timezone.utc).isoformat()
        with archive.connect() as db:
            archive._write(db, [packet])
        password = token_urlsafe(26)
        verifier_path = folder / 'verifier'
        write_verifier(verifier_path, password)
        auth = AdminAuth(origin, ['127.0.0.1/32'], read_verifier(verifier_path))
        resources.enter_context(patch.object(app.state, 'archive', archive, create=True))
        resources.enter_context(patch.object(app.state, 'admin_auth', auth, create=True))
        dashboard = Dashboard(archive)
        resources.enter_context(patch.object(app.state, 'dashboard', dashboard, create=True))

        @asynccontextmanager
        async def local_lifespan(_):
            task = asyncio.create_task(dashboard.pump())
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

        resources.enter_context(patch.object(app.router, 'lifespan_context', local_lifespan))
        cert, key = certificate(folder)
        server = uvicorn.Server(uvicorn.Config(app, lifespan='on', loop='asyncio', access_log=False,
                                               proxy_headers=False, log_level='error',
                                               ssl_certfile=str(cert), ssl_keyfile=str(key)))
        worker = Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        worker.start()
        def stop_server():
            server.should_exit = True
            worker.join(5)
            assert not worker.is_alive()
        resources.callback(stop_server)
        deadline = time.monotonic() + 5
        while worker.is_alive() and not server.started and time.monotonic() < deadline:
            time.sleep(.02)
        assert server.started, 'HTTPS loopback server failed to start'
        workflow(origin, password, received)
    print('Admin Chromium: HTTPS-Cookie, Suche, Standortvergleich, Vorschau, Speichern, Ignore, Mobilansicht und Logout bestanden')


if __name__ == '__main__':
    main()
