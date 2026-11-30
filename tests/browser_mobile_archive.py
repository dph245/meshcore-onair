"""Mobile touch and layout checks against the real ASGI API on a temporary archive."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from onair_channels import PUBLIC_KEY
from onair_web import app
from test_assets import request
from test_mobile_archive import make_archive, put, reception

OUTPUT = Path('/tmp/onair-mobile-2b')
URL = 'https://onair.test'
SIZES = [(360, 780), (393, 852), (430, 932)]


def exercise(browser, worker, width, height, scheme):
    page = browser.new_page(viewport=dict(width=width, height=height), is_mobile=True, has_touch=True,
                            color_scheme=scheme, timezone_id='Europe/Berlin')
    errors = []
    seen = set()
    failures = {'channels', 'initial', 'older'}
    pending = {}
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('websocket', lambda _: errors.append('unexpected WebSocket'))

    def respond(route):
        parts = urlsplit(route.request.url)
        seen.add(parts.path)
        kind = None
        if parts.path == '/api/channels':
            kind = 'channels'
        if parts.path == '/api/archive/messages' and parse_qs(parts.query).get('channel') == ['Public']:
            kind = 'older' if 'cursor' in parse_qs(parts.query) else 'initial'
        if kind in failures:
            failures.remove(kind)
            pending[kind] = route
        else:
            target = parts.path + (f'?{parts.query}' if parts.query else '')
            code, headers, body = worker.submit(asyncio.run, request(app, target)).result(timeout=8)
            route.fulfill(status=code, headers=headers, body=body)

    page.route(URL + '/**', respond)
    with page.expect_request('**/api/channels'):
        page.goto(URL + '/mobile')
    expect(page.get_by_text('Kanäle werden geladen …')).to_be_visible()
    pending.pop('channels').fulfill(status=503)
    expect(page.get_by_text('Kanäle konnten nicht geladen werden.')).to_be_visible()
    page.get_by_role('button', name='Erneut versuchen').tap()
    expect(page.locator('.channel-row')).to_have_count(2)
    page.screenshot(path=OUTPUT / f'channels-{width}-{scheme}.png')
    page.get_by_role('button', name='#Leer').tap()
    expect(page.get_by_text('Keine Nachrichten im Archiv.')).to_be_visible()
    page.get_by_role('button', name='Zurück').tap()
    expect(page.get_by_role('button', name='#Leer')).to_be_focused()
    with page.expect_request('**/api/archive/messages?channel=Public'):
        page.get_by_role('button', name='Public').tap()
    expect(page.get_by_text('Nachrichten werden geladen …')).to_be_visible()
    pending.pop('initial').fulfill(status=503)
    expect(page.get_by_text('Nachrichten konnten nicht geladen werden.')).to_be_visible()
    page.get_by_role('button', name='Erneut versuchen').tap()

    rows = page.locator('.message-row')
    screen = page.locator('#screen')
    expect(rows).to_have_count(30)
    expect(page.get_by_text('Empfangsdetails sind noch nicht verfügbar.')).to_be_visible()
    expect(page.get_by_text('<b>Unveränderter Text</b>')).to_be_visible()
    expect(page.get_by_text('Mind. 1 Pfadfolge').last).to_be_visible()
    assert not screen.locator('b, .message button').count()
    assert screen.evaluate('s => Math.abs(s.scrollHeight - s.clientHeight - s.scrollTop) <= 1')
    page.screenshot(path=OUTPUT / f'archive-{width}-{scheme}.png')

    older = page.get_by_role('button', name='Ältere Nachrichten laden')
    with page.expect_request('**/api/archive/messages?channel=Public&cursor=*'):
        older.tap()
    expect(page.get_by_text('Ältere Nachrichten werden geladen …')).to_be_visible()
    pending.pop('older').fulfill(status=503)
    expect(page.get_by_text('Ältere Nachrichten konnten nicht geladen werden.')).to_be_visible()
    anchor = rows.first.get_attribute('id')
    retry = page.get_by_role('button', name='Erneut versuchen')
    retry.scroll_into_view_if_needed()
    top = page.locator(f'#{anchor}').bounding_box()['y']
    retry.tap()
    expect(rows).to_have_count(55)
    assert abs(page.locator(f'#{anchor}').bounding_box()['y'] - top) <= 1
    expect(page.locator('.day')).to_have_count(1)
    expect(older).to_have_count(0)
    assert len(set(rows.evaluate_all('rows => rows.map(row => row.id)'))) == 55

    scroll = screen.evaluate('s => s.scrollTop')
    page.get_by_role('button', name='Zurück').tap()
    page.go_forward()
    expect(rows).to_have_count(55)
    assert abs(screen.evaluate('s => s.scrollTop') - scroll) <= 1

    page.set_viewport_size(dict(width=width, height=500))
    page.get_by_role('button', name='Helle Ansicht aktivieren' if scheme == 'dark'
                     else 'Dunkle Ansicht aktivieren').tap()
    assert page.locator('html').get_attribute('data-theme') != scheme
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert screen.evaluate('s => s.scrollWidth <= s.clientWidth')
    assert page.locator('.bottom-bar').bounding_box()['y'] < 500
    assert seen == {'/mobile', '/static/mobile/mobile.js', '/static/mobile/mobile.css',
                    '/api/channels', '/api/archive/messages'}
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with (tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright,
          ThreadPoolExecutor(max_workers=1) as worker):
        archive = make_archive(folder)
        put(archive, [reception(i, f'Kanalstation: Testnachricht {i}') for i in range(54)]
            + [reception(64, 'Mira: <b>Unveränderter Text</b>'),
               reception(65, 'Mira: <b>Unveränderter Text</b>', missing_path=True)])
        with (patch.object(app.state, 'archive', archive, create=True),
              patch('onair_channels.CHANNELS', {'Public': PUBLIC_KEY, '#Leer': PUBLIC_KEY})):
            browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                                                  args=['--no-sandbox', '--disable-dev-shm-usage'])
            for width, height in SIZES:
                for scheme in ('light', 'dark'):
                    exercise(browser, worker, width, height, scheme)
                    print(f'{width} × {height} {scheme}: OK', flush=True)
            browser.close()
