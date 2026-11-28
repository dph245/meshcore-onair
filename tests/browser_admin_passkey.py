"""Exercise the production WebAuthn API in Chromium with a virtual FIDO2 authenticator."""
from base64 import b64encode
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import socket
import tempfile
from threading import Thread
import time
from unittest.mock import patch

from browser_admin import AdminAuth, Archive, COOKIE, Dashboard, app, certificate, expect, sync_playwright, uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import serialization


def authenticator(context, page):
    cdp = context.new_cdp_session(page)
    cdp.send('WebAuthn.enable')
    return cdp.send('WebAuthn.addVirtualAuthenticator', {'options': {
        'protocol': 'ctap2', 'transport': 'internal', 'hasResidentKey': True,
        'hasUserVerification': True, 'isUserVerified': True, 'automaticPresenceSimulation': True,
    }})


def enroll(page, origin, code):
    page.goto(origin + '/admin/setup')
    page.get_by_label('Einmalcode').fill(code)
    page.get_by_role('button', name='Passkey einrichten').click()
    expect(page.locator('#passkey-status')).to_have_text('Passkey eingerichtet.')


def sign_in(page, origin):
    page.goto(origin + '/admin/login')
    expect(page.get_by_label('Einmalcode')).to_be_hidden()
    with page.expect_response(lambda response: response.url.endswith('/passkey/login/verify')) as response:
        page.get_by_role('button', name='Mit Passkey anmelden').click()
    assert response.value.status == 204
    expect(page).to_have_url(origin + '/admin')
    return response.value.request.post_data_json


def workflow(browser, origin, auth, db_path):
    first = browser.new_context(ignore_https_errors=True)
    page = first.new_page()
    authenticator(first, page)
    page.goto(origin + '/admin')
    expect(page).to_have_url(origin + '/admin/login')
    assert first.request.get(origin + '/api/admin/repeaters').status == 401

    code = auth.passkeys.issue_setup_code()
    enroll(page, origin, code)
    headers = {'Origin': origin}
    reuse = first.request.post(origin + '/api/admin/passkey/setup/options',
                               data={'setup_code': code}, headers=headers)
    assert reuse.status == 403

    # Reopen the credential store and discard all process-local auth state.
    app.state.admin_auth = reopened = AdminAuth(origin, [], None, passkey_db=db_path)
    assertion = sign_in(page, origin)
    [cookie] = [item for item in first.cookies() if item['name'] == COOKIE]
    assert cookie['httpOnly'] and cookie['secure'] and cookie['sameSite'] == 'Strict'
    assert first.request.get(origin + '/api/admin/repeaters').status == 200
    replay = first.request.post(origin + '/api/admin/passkey/login/verify', data=assertion, headers=headers)
    assert replay.status == 403
    page.get_by_role('button', name='Abmelden').click()
    expect(page).to_have_url(origin + '/admin/login')
    assert first.request.get(origin + '/api/admin/repeaters').status == 401
    sign_in(page, origin)

    # Recovery only revokes existing credentials and sessions after successful registration.
    second = browser.new_context(ignore_https_errors=True)
    replacement_page = second.new_page()
    authenticator(second, replacement_page)
    code = reopened.passkeys.issue_setup_code(replace_keys=True)
    assert first.request.get(origin + '/api/admin/repeaters').status == 200
    enroll(replacement_page, origin, code)
    assert first.request.get(origin + '/api/admin/repeaters').status == 401
    page.goto(origin + '/admin/login')
    with page.expect_response(lambda response: response.url.endswith('/passkey/login/verify')) as response:
        page.get_by_role('button', name='Mit Passkey anmelden').click()
    assert response.value.status == 403
    sign_in(replacement_page, origin)


def main():
    with tempfile.TemporaryDirectory(prefix='onair-passkey-browser-') as tmp, closing(socket.socket()) as listener:
        folder = Path(tmp)
        listener.bind(('127.0.0.1', 0))
        origin = f'https://localhost:{listener.getsockname()[1]}'
        archive = Archive(folder / 'archive.sqlite', interval=.01)
        archive.close()
        db_path = folder / 'passkeys.sqlite3'
        auth = AdminAuth(origin, [], None, passkey_db=db_path)
        cert, key = certificate(folder)
        public_key = x509.load_pem_x509_certificate(cert.read_bytes()).public_key()
        spki = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        spki_pin = b64encode(sha256(spki).digest()).decode()
        with patch.object(app.state, 'archive', archive, create=True), \
                patch.object(app.state, 'dashboard', Dashboard(archive), create=True), \
                patch.object(app.state, 'admin_auth', auth, create=True):
            server = uvicorn.Server(uvicorn.Config(app, lifespan='off', access_log=False, log_level='error',
                                                   proxy_headers=False, ssl_certfile=str(cert), ssl_keyfile=str(key)))
            worker = Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
            worker.start()
            try:
                deadline = time.monotonic() + 5
                while worker.is_alive() and not server.started and time.monotonic() < deadline:
                    time.sleep(.02)
                assert server.started
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(executable_path='/usr/bin/chromium',
                                                 args=['--no-sandbox', '--disable-dev-shm-usage',
                                                       '--ignore-certificate-errors-spki-list=' + spki_pin])
                    workflow(browser, origin, auth, db_path)
                    browser.close()
            finally:
                server.should_exit = True
                worker.join(5)
                assert not worker.is_alive()
    print('Admin Chromium: Passkey-Einrichtung, Anmeldung, Replay-Schutz, Logout und Wiederherstellung bestanden.')


if __name__ == '__main__':
    main()
