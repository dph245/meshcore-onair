"""Real HTTPS/Chromium workflow using only loopback and a disposable archive."""
import asyncio
from contextlib import ExitStack, asynccontextmanager, closing, suppress
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
import logging
import gzip
import hashlib
import sqlite3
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
from test_trace import reception


def certificate(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'OnAir Browser Test')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1')),
                                                         x509.DNSName('localhost')]), critical=False)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = folder / 'cert.pem', folder / 'key.pem'
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    return cert_path, key_path


def datetime_field(stamp):
    moment = datetime.fromtimestamp(stamp, timezone.utc)
    return moment.strftime('%Y-%m-%dT%H:%M:%S' if moment.second else '%Y-%m-%dT%H:%M')


def record_trace(archive, tag, received):
    packet = reception(tag=tag, route=MOVED[:8] + VISIBLE[:8], flags=2, snrs=(1, 3), observer=VISIBLE)
    packet['received_at'] = datetime.fromtimestamp(received, timezone.utc).isoformat()
    with archive.connect() as db:
        archive._write(db, [packet])
        return db.execute('SELECT MAX(id) FROM packets').fetchone()[0]


def workflow(origin, password, received, confidential_query, archive, first_trace):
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
        context.request.get(origin + '/admin/login?password=' + confidential_query)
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
        page.locator('#admin-backup summary').click()
        expect(page.locator('#backup-info')).to_contain_text('Schema')
        page.locator('#backup-start').click()
        expect(page.locator('#backup-download')).to_be_visible(timeout=10000)
        with page.expect_download() as download:
            page.locator('#backup-download').click()
        data = download.value.path().read_bytes()
        assert download.value.suggested_filename.endswith('.sqlite3.gz')
        expect(page.locator('#backup-digest')).to_have_text(hashlib.sha256(data).hexdigest())
        snapshot = archive.path.parent / 'browser-download.sqlite3'
        snapshot.write_bytes(gzip.decompress(data))
        with closing(sqlite3.connect(snapshot)) as copy:
            assert copy.execute('PRAGMA integrity_check').fetchone() == ('ok',)
            assert copy.execute('SELECT COUNT(*) FROM packets').fetchone()[0] > 0
        page.locator('#admin-backup summary').click()
        page.get_by_label('Name, 6-stelliges Präfix oder vollständiger Public Key').fill(MOVED.upper())
        page.get_by_role('button', name='Suchen', exact=True).click()
        expect(page.locator('#admin-results')).to_contain_text(MOVED)
        page.get_by_role('button', name='Standortwechsel', exact=True).click()
        expect(page.locator('#admin-original')).to_contain_text(str(OLD_LAT))
        expect(page.locator('#admin-effective')).to_contain_text('ADVERT')

        dialog = page.get_by_role('dialog')
        ignore = page.get_by_label('Öffentlich ausblenden (Ignore)')
        ignore.check()
        page.get_by_role('button', name='Änderungen prüfen').click()
        expect(dialog).to_contain_text('1 betroffene Messung')
        expect(dialog).to_contain_text('1 ausgeblendet')
        with public.expect_navigation(wait_until='load'):
            page.get_by_role('button', name='Änderungen speichern').click()
        expect(page.locator('#admin-edit-status')).to_have_text('Änderungen gespeichert.')
        public.wait_for_function(f"mapMarkers.size === 1 && !mapMarkers.has('{MOVED}')")
        public.locator('#tab-trace').click()
        expect(public.locator('#trace-links-status')).to_contain_text('Keine Linkstrecken')
        diagnostics = page.locator('#admin-packet-diagnostics')
        diagnostics.locator('summary').click()
        diagnostics.get_by_label('Suchen nach').select_option('id')
        diagnostics.get_by_label('Suchwert').fill(str(first_trace))
        diagnostics.get_by_role('button', name='Empfänge suchen').click()
        expect(diagnostics.locator('#admin-packet-results')).to_contain_text('Geschützter TRACE-Hop')
        diagnostics.get_by_text('Archivierte Rohbytes', exact=True).click()
        expect(diagnostics.locator('tbody details code')).to_be_visible()
        diagnostics.locator(':scope > summary').click()
        page.locator('#admin-audit summary').click()
        expect(page.locator('#admin-audit-items')).to_contain_text('Ausgeblendet')
        expect(page.locator('#admin-audit-items')).to_contain_text('local-admin')
        ignore.uncheck()
        page.get_by_role('button', name='Änderungen prüfen').click()
        expect(dialog).to_contain_text('1 neu sichtbar')
        with public.expect_navigation(wait_until='load'):
            page.get_by_role('button', name='Änderungen speichern').click()
        expect(page.locator('#admin-edit-status')).to_have_text('Änderungen gespeichert.')
        expect(page.locator('#admin-audit-items')).to_contain_text('Freigegeben')
        expect(public.locator('#trace-links-status')).to_contain_text('1 Linkstrecke')
        public.locator('#tab-map').click()
        public.wait_for_function('mapMarkers.size === 2')

        page.get_by_label('Standort überschreiben').check()
        page.get_by_label('Breitengrad').fill('53.25')
        page.get_by_label('Längengrad').fill('11.5')
        page.get_by_label('Gültig ab', exact=False).fill(datetime_field(received))
        page.get_by_label('Ungefähre Position').check()
        note = 'Mehrzeilige Notiz\n<img src=x> bleibt Text'
        page.get_by_label('Interne Notiz').fill(note)
        page.get_by_role('button', name='Änderungen prüfen').click()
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
        public.wait_for_function(f"(typeof mapMarkers !== 'undefined' && mapMarkers.get('{MOVED}')?.position[0] === 53.25)")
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
        public.wait_for_function(f"(typeof mapMarkers !== 'undefined' && mapMarkers.get('{MOVED}')?.position[0] === {OLD_LAT})")
        public.wait_for_function(f"(typeof mapMarkers !== 'undefined' && mapMarkers.get('{MOVED}')?.position[0] === 53.25)", timeout=15_000)
        expect(public.locator('#tab-map')).to_have_attribute('aria-selected', 'true')
        public.locator('#tab-trace').click()
        expect(public.locator('#trace-links-status')).to_contain_text('1 Linkstrecke')
        historical = context.request.get(origin + '/api/trace-links?compact=true').json()['links'][0]
        pairs = {end['public_key']: point for end, point in zip(historical['endpoints'], historical['positions'])}
        assert pairs[MOVED]['latitude'] == OLD_LAT
        recent_trace = record_trace(archive, 63, time.time())
        public.wait_for_function("""(latitude) => {
          if (typeof traceMap === 'undefined' || !traceMap) return false;
          const entries = Object.values(traceMap._layers);
          return entries.some(layer => layer.getLatLngs?.().some?.(point => point.lat === latitude));
        }""", arg=53.25, timeout=15_000)
        for identity, latitude in ((first_trace, OLD_LAT), (recent_trace, 53.25)):
            measurement = context.request.get(origin + f'/api/trace-measurements/{identity}').json()
            sender = next(hop for hop in measurement['hops'] if hop['public_key'] == MOVED)
            assert sender['position']['latitude'] == latitude
        assert context.request.get(origin + '/api/trace-links?compact=true').json()['summary']['measurements'] == 2
        assert cookie['value'] not in context.request.get(origin + '/api/map-nodes').text()

        collision = MOVED[:6] + 'ff' * 29
        with archive.connect() as db, db:
            db.execute('''INSERT INTO nodes(public_key,name,node_type,advert_time,first_seen,last_seen)
                VALUES (?,?,2,?,?,?)''', (collision, 'Kollisionspartner', received, received, received))
        public.locator('#tab-map').click()
        public.reload()
        public.locator('#tab-map').click()
        public.wait_for_function(f"typeof mapMarkers !== 'undefined' && mapMarkers.size === 1 && !mapMarkers.has('{MOVED}')")
        page.locator('#admin-query').fill(MOVED[:6].upper())
        page.get_by_role('button', name='Suchen', exact=True).click()
        expect(page.locator('#admin-results')).to_contain_text(collision)
        page.locator('#admin-results').get_by_role('button', name='Standortwechsel', exact=True).click()
        expect(page.locator('#admin-effective')).to_contain_text('Präfixkollision')
        partners = page.locator('#admin-collision-partners')
        expect(partners).to_contain_text(collision)
        partners.get_by_role('button', name='Kollisionspartner', exact=True).click()
        expect(page.locator('#admin-key')).to_have_text(collision)
        ignore.check()
        page.get_by_role('button', name='Änderungen prüfen').click()
        with public.expect_navigation(wait_until='load'):
            page.get_by_role('button', name='Änderungen speichern').click()
        expect(page.locator('#admin-edit-status')).to_have_text('Änderungen gespeichert.')
        public.wait_for_function(f"typeof mapMarkers !== 'undefined' && mapMarkers.has('{MOVED}')")
        partners.get_by_role('button', name='Standortwechsel', exact=True).click()
        expect(page.locator('#admin-effective')).to_contain_text('Standortüberschreibung')
        expect(partners).to_contain_text('Ignoriert')

        page.set_viewport_size({'width': 390, 'height': 800})
        assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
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
        first_trace = record_trace(archive, 62, received + 5)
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
        server = uvicorn.Server(uvicorn.Config(app, lifespan='on', loop='asyncio', access_log=True,
                                               proxy_headers=False, log_level='error',
                                               ssl_certfile=str(cert), ssl_keyfile=str(key)))
        entries = []
        class CaptureAccess(logging.Handler):
            def emit(self, record):
                entries.append(record.getMessage())
        logger = logging.getLogger('uvicorn.access')
        resources.enter_context(patch.object(logger, 'handlers', [CaptureAccess()]))
        resources.enter_context(patch.object(logger, 'level', logging.INFO))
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
        secret = token_urlsafe(24)
        workflow(origin, password, received, secret, archive, first_trace)
        assert any('/api/map-nodes' in entry for entry in entries)
        assert not any('/admin/' in entry or password in entry or secret in entry for entry in entries)
    print('Admin Chromium: HTTPS, Backup-Download mit SHA-256 und Integrität, Ignore und Freigabe, Audit, TRACE-Historie, geplanter Standort, Logout und Zugriffslogs bestanden')


if __name__ == '__main__':
    main()
