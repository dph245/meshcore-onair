"""Loopback-only Chromium PWA checks, without MQTT or production data."""
import json
from pathlib import Path
import socket
import tempfile
from threading import Thread
import time
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
import uvicorn

from onair_web import app, Dashboard, STATIC
from test_mobile_archive import make_archive


def exercise(context, url):
    page = context.new_page()
    session = context.new_cdp_session(page)
    session.send('Page.enable')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(url + '/mobile')
    expect(page.locator('.channel-row').first).to_be_visible()
    scope = page.evaluate('''async () => {
      const reg = await navigator.serviceWorker.ready;
      return reg.scope;
    }''')
    assert scope == url + '/mobile', scope
    manifest = session.send('Page.getAppManifest')
    assert not manifest['errors'], manifest['errors']
    data = json.loads(manifest['data'])
    assert data['start_url'] == '/mobile' and data['display'] == 'standalone'
    for icon in data['icons']:
        response = context.request.get(url + icon['src'])
        assert response.ok
        payload = response.body()
        assert payload.startswith(b'\x89PNG')
        assert [int.from_bytes(payload[i:i+4], 'big') for i in (16, 20)] == list(map(int, icon['sizes'].split('x')))
    for shortcut in data['shortcuts']:
        assert context.request.get(url + shortcut['url']).ok
    issues = session.send('Page.getInstallabilityErrors')['installabilityErrors']
    print('Chromium installability:', issues, flush=True)
    assert not issues
    scripts = page.evaluate('''performance.getEntriesByType("resource")
        .filter(r => r.initiatorType === "script").map(r => r.name)''')
    paths = {urlsplit(script).path for script in scripts}
    assert paths == {'/static/mobile/mobile.js', '/static/mobile/live.js', '/static/preferences.js', '/static/map-visibility.js'}, paths
    print('Channel startup JS bytes:', sum((STATIC / path.removeprefix('/static/')).stat().st_size
                                           for path in paths), flush=True)
    page.locator('#more-tab').tap()
    expect(page.locator('.install-box')).to_be_visible()
    page.screenshot(path='/tmp/onair-mobile-install.png')
    page.goto(url + '/mobile/settings')
    page.wait_for_function('navigator.serviceWorker.controller !== null')
    assert not page.evaluate('caches.keys()')
    assert not page.evaluate("navigator.serviceWorker.getRegistration('/live').then(Boolean)")
    context.set_offline(True)
    page.locator('#more-tab').tap()
    page.locator('.menu-archive').tap()
    expect(page.get_by_text('Ansicht nicht verfügbar.')).to_be_visible()
    context.set_offline(False)
    page.get_by_text('Erneut versuchen').tap()
    expect(page.locator('.reception-search')).to_be_visible()
    context.set_offline(True)
    page.reload()
    expect(page.get_by_text('Keine Verbindung', exact=True)).to_be_visible()
    page.screenshot(path='/tmp/onair-mobile-offline.png')
    context.set_offline(False)
    page.get_by_text('Erneut versuchen').tap()
    expect(page.locator('.reception-search')).to_be_visible()
    assert not errors, errors


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, socket.socket() as sock, sync_playwright() as pw:
        archive = make_archive(folder)
        sock.bind(('127.0.0.1', 0))
        url = f'http://127.0.0.1:{sock.getsockname()[1]}'
        config = uvicorn.Config(app, lifespan='off', log_level='error')
        server = uvicorn.Server(config)
        with (patch.object(app.state, 'archive', archive, create=True),
              patch.object(app.state, 'dashboard', Dashboard(), create=True)):
            thread = Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(.05)
                assert server.started
                with pw.chromium.launch_persistent_context(
                        str(Path(folder) / 'profile'), executable_path='/usr/bin/chromium', args=['--no-sandbox'],
                        viewport=dict(width=393, height=852), has_touch=True, is_mobile=True) as context:
                    exercise(context, url)
            finally:
                server.should_exit = True
                thread.join(timeout=5)
        print('Mobile PWA: OK')
