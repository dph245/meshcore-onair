"""Mobile touch and layout checks against the real ASGI API on a temporary archive."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from onair_channels import PUBLIC_KEY
import onair_mobile_archive as mobile
from onair_web import app
from test_assets import request
from test_mobile_archive import make_archive, put, reception

OUTPUT = Path('/tmp/onair-mobile-3')
URL = 'https://onair.test'
SIZES = [(360, 780), (393, 852), (430, 932)]


def exercise(browser, worker, width, height, scheme):
    page = browser.new_page(viewport=dict(width=width, height=height), is_mobile=True, has_touch=True,
                            color_scheme=scheme, timezone_id='Europe/Berlin')
    errors = []
    seen = set()
    failures = {'channels', 'initial', 'older', 'detail', 'more'}
    detail_requests = 0
    pending = {}
    page.on('pageerror', lambda error: errors.append(str(error)))
    # Live updates have their own suite. Keep these paging and layout fixtures static.
    page.route_web_socket('**/ws?stream=signal', lambda _: None)

    def respond(route):
        nonlocal detail_requests
        parts = urlsplit(route.request.url)
        seen.add(parts.path)
        kind = None
        if parts.path == '/api/channels':
            kind = 'channels'
        if parts.path == '/api/archive/messages' and parse_qs(parts.query).get('channel') == ['Public']:
            kind = 'older' if 'cursor' in parse_qs(parts.query) else 'initial'
        if parts.path.endswith('/receptions'):
            kind = 'detail' if detail_requests < 2 else 'more'
            detail_requests += 1
        if kind in failures:
            failures.remove(kind)
            pending[kind] = route
        else:
            target = parts.path + (f'?{parts.query}' if parts.query else '')
            code, headers, body = worker.submit(asyncio.run, request(app, target)).result(timeout=8)
            route.fulfill(status=code, headers=headers, body=body)

    page.route(URL + '/**', respond)
    page.route('https://tile.openstreetmap.org/**', lambda route: route.fulfill(status=204))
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
    expect(page.get_by_text('<b>Unveränderter Text</b>')).to_be_visible()
    expect(page.get_by_text('Mind. 3 Pfadfolgen').last).to_be_visible()
    assert not screen.locator('b').count()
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

    message = page.get_by_role('button', name='Mira', exact=False)
    message.scroll_into_view_if_needed()
    scroll = screen.evaluate('s => s.scrollTop')
    assert message.bounding_box()['height'] >= 44
    with page.expect_request('**/receptions?*'):
        message.tap()
    expect(page.get_by_text('Empfangsdetails werden geladen …')).to_be_visible()
    pending.pop('detail').fulfill(status=503)
    expect(page.get_by_text('Empfangsdetails konnten nicht geladen werden.')).to_be_visible()
    page.get_by_role('button', name='Erneut versuchen').tap()
    receipts = page.locator('.reception')
    expect(receipts).to_have_count(4)
    expect(page.get_by_role('heading', name='Empfangsdetails')).to_be_visible()
    expect(page.get_by_text('<b>Unveränderter Text</b>')).to_be_visible()
    expect(page.get_by_text('Direktempfang', exact=True)).to_be_visible()
    expect(page.get_by_text('Weitergeleitet', exact=True)).to_have_count(2)
    expect(page.locator('.reception-heading strong')).to_have_text(['Nord', 'Nord', 'Süd', 'Observer unbekannt'])
    expect(receipts.nth(1).locator('.hop-list li')).to_have_text(['BC mehrdeutig', 'FF unbekannt', 'BC mehrdeutig'])
    expect(receipts.nth(1).locator('.reception-offset')).to_have_text('+1,125 s')
    expect(receipts.first.get_by_text('RSSI fehlt', exact=True)).to_be_visible()
    expect(page.get_by_text('RSSI -96 dBm', exact=True)).to_be_visible()
    expect(page.get_by_text('SNR 0 dB', exact=True)).to_be_visible()
    assert receipts.nth(1).locator('time').get_attribute('datetime').endswith('00:54:25.125Z')
    assert not screen.locator('b').count()
    page.screenshot(path=OUTPUT / f'detail-{width}-{scheme}.png')
    more = page.get_by_role('button', name='Weitere Empfänge laden')
    assert more.bounding_box()['height'] >= 44
    with page.expect_request('**/receptions?*'):
        more.tap()
    pending.pop('more').fulfill(status=503)
    expect(page.get_by_text('Weitere Empfänge konnten nicht geladen werden.')).to_be_visible()
    page.get_by_role('button', name='Erneut versuchen').tap()
    expect(receipts).to_have_count(8)
    expect(more).to_have_count(0)
    expect(page.get_by_text('Pfad unbekannt', exact=True)).to_have_count(5)
    expect(page.get_by_text('BC12 Nord-Repeater', exact=True)).to_be_visible()
    expect(page.locator('.summary li')).to_have_text(['8Empfänge', '≥ 2Observer', '≥ 3Pfadfolgen'])
    screen.evaluate('s => s.scrollTop = s.scrollHeight')
    detail_scroll = screen.evaluate('s => s.scrollTop')
    assert detail_scroll > 0
    page.get_by_role('button', name='Zurück').tap()
    expect(rows).to_have_count(55)
    expect(message).to_be_focused()
    assert abs(screen.evaluate('s => s.scrollTop') - scroll) <= 1
    page.go_forward()
    expect(receipts).to_have_count(8)
    assert abs(screen.evaluate('s => s.scrollTop') - detail_scroll) <= 1

    mapped_time = receipts.nth(2).locator('time').get_attribute('datetime')
    map_entry = page.get_by_role('button', name='Ausbreitungskarte')
    map_entry.tap()
    paths = page.locator('.propagation-path')
    expect(paths).to_have_count(5)
    expect(paths.nth(2).locator('time')).to_have_attribute('datetime', mapped_time)
    expect(page.get_by_text('Karte unvollständig · Empfangssuche begrenzt')).to_be_visible()
    expect(page.locator('.propagation-map .leaflet-overlay-pane svg path')).to_have_count(1)
    page.locator('.leaflet-control-zoom-in').tap()
    paths.nth(2).tap()
    expect(paths.nth(2)).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('.propagation-edge.highlighted')).to_have_count(1)
    page.get_by_role('button', name='Alle Pfade').tap()
    expect(paths.nth(2)).to_have_attribute('aria-pressed', 'false')
    page.get_by_role('button', name='Zurück').tap()
    expect(map_entry).to_be_focused()
    expect(receipts).to_have_count(8)

    topology = page.get_by_role('button', name='Topologie und Empfangszeiten')
    topology.tap()
    events = page.locator('.topology-timeline button')
    expect(events).to_have_count(5)
    expect(events.nth(2).locator('time')).to_have_attribute('datetime', mapped_time)
    expect(page.get_by_text('Unvollständig · Empfangssuche begrenzt')).to_be_visible()
    expect(events.first.locator('time')).to_have_text('+0 s')
    expect(events.nth(1).locator('time')).to_have_text('+1,125 s')
    expect(page.locator('.topology-station.unresolved').filter(has_text='mehrdeutig')).to_have_count(2)
    events.nth(1).tap()
    expect(page.locator('.topology-edge.highlighted')).to_have_count(4)
    expect(page.locator('.topology-sequence:visible')).to_have_text(
        'Mira → BC (mehrdeutig) → FF (unbekannt) → BC (mehrdeutig) → Nord')
    events.nth(3).tap()
    expect(page.locator('.topology-edge.highlighted')).to_have_count(0)
    assert screen.evaluate('s => s.scrollWidth <= s.clientWidth')
    page.get_by_role('button', name='Zurück').tap()
    expect(topology).to_be_focused()

    page.set_viewport_size(dict(width=width, height=500))
    page.locator('#more-tab').tap()
    expect(page).to_have_url(URL + '/mobile/more')
    page.get_by_role('button', name='Einstellungen').tap()
    expect(page).to_have_url(URL + '/mobile/settings')
    page.get_by_role('button', name='Hell' if scheme == 'dark' else 'Dunkel', exact=True).tap()
    page.screenshot(path=OUTPUT / f'settings-{width}-{scheme}.png')
    assert page.locator('html').get_attribute('data-theme') != scheme
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert screen.evaluate('s => s.scrollWidth <= s.clientWidth')
    assert page.locator('.bottom-bar').bounding_box()['y'] < 500
    page.go_back()
    expect(page.locator('.menu-link')).to_be_visible()
    page.go_back()
    expect(page.locator('#bar-title')).to_have_text('Empfangsdetails')
    page.get_by_role('button', name='Kanäle').tap()
    expect(page.locator('.channel-row')).to_have_count(2)
    assert seen == {'/mobile', '/static/mobile/mobile.js', '/static/mobile/live.js', '/static/mobile/archive.js',
                    '/static/meshlive-model.js', '/static/mobile/mesh.js',
                    '/static/mobile/map.js', '/static/map-visibility.js', '/static/mobile/mobile.css',
                    '/static/vendor/leaflet/leaflet.js', '/static/vendor/leaflet/leaflet.css',
                    '/api/channels', '/api/archive/messages', '/api/archive/messages/55/receptions',
                    '/api/archive/messages/55/propagation'}
    page.goto(URL + '/mobile/settings')
    expect(page.locator('[aria-pressed=true]')).to_have_text('Hell' if scheme == 'dark' else 'Dunkel')
    page.get_by_role('button', name='Wie auf dem Gerät').tap()
    expect(page.locator('html')).to_have_attribute('data-theme', scheme)
    page.locator('#back').tap()
    expect(page).to_have_url(URL + '/mobile/more')
    page.locator('#channels-tab').tap()
    expect(page).to_have_url(URL + '/mobile/channels')
    page.reload()
    expect(page.locator('.channel-row')).to_have_count(2)
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with (tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright,
          ThreadPoolExecutor(max_workers=1) as worker):
        archive = make_archive(folder)
        with archive.connect() as db, db:
            db.executemany('''INSERT INTO nodes(public_key,name,advert_time,first_seen,last_seen,node_type)
                VALUES(?,?,0,0,0,2)''', [
                ('bc12' + '00' * 30, 'Nord-Repeater'), ('bc34' + '00' * 30, 'Süd-Repeater'),
            ])
            db.executemany('INSERT INTO repeater_admin(public_key,latitude,longitude) VALUES(?,?,?)', [
                ('bc12' + '00' * 30, 52, 13), ('2b' * 32, 53, 14),
            ])
        text = 'Mira: <b>Unveränderter Text</b>'
        observer = '1a' * 32
        direct = dict(reception(64, text, observer=observer), origin='Nord')
        forwarded = dict(reception(65.125, text, hops='bcffbc', observer=observer),
                         origin='Nord', rssi=-96, snr=0)
        resolved = dict(reception(66, text, hops='bc12', size=2, observer='2b' * 32), origin='Süd')
        put(archive, [reception(i, f'Kanalstation: Testnachricht {i}') for i in range(54)]
            + [direct, forwarded, resolved] + [reception(i, text, missing_path=True) for i in range(67, 72)])
        with (patch.object(app.state, 'archive', archive, create=True),
              patch.object(mobile, 'DETAIL_LIMIT', 4),
              patch.object(mobile, 'MAP_LIMIT', 5),
              patch('onair_channels.CHANNELS', {'Public': PUBLIC_KEY, '#Leer': PUBLIC_KEY})):
            browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                                                  args=['--no-sandbox', '--disable-dev-shm-usage'])
            for width, height in SIZES:
                for scheme in ('light', 'dark'):
                    exercise(browser, worker, width, height, scheme)
                    print(f'{width} × {height} {scheme}: OK', flush=True)
            browser.close()
