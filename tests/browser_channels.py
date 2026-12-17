"""Desktop Channels and layout checks against the real ASGI API on a temporary archive."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from onair_channels import PUBLIC_KEY
import onair_mobile_archive as mobile
from onair_web import app
from test_assets import request
from test_mobile_archive import make_archive, put, reception

OUTPUT = Path('/tmp/onair-channels')
URL = 'https://onair.test'


def exercise(browser, worker, width, height, scheme, archive):
    page = browser.new_page(viewport=dict(width=width, height=height), color_scheme=scheme)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route_web_socket('**/ws*', lambda _: None)

    def respond(route):
        parts = urlsplit(route.request.url)
        target = parts.path + (f'?{parts.query}' if parts.query else '')
        code, headers, body = worker.submit(asyncio.run, request(app, target)).result(timeout=8)
        route.fulfill(status=code, headers=headers, body=body)

    page.route(URL + '/**', respond)
    page.route('https://tile.openstreetmap.org/**', lambda route: route.fulfill(status=204))
    page.goto(URL + '/channels/Public')
    expect(page.locator("html")).to_have_attribute("data-theme", scheme)
    expect(page.locator('#tab-channels')).to_have_attribute('aria-selected', 'true')
    page.set_default_timeout(4000)
    expect(page.locator('.topology-viewport svg')).to_be_visible()
    expect(page.locator('.propagation-pin').first).to_be_visible()
    expect(page.locator('#ch-analysis .snr-bars').first).to_be_visible()
    assert not errors, errors
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    scroller = page.locator('#ch-scroll')
    assert scroller.evaluate('s=>s.scrollHeight-s.clientHeight-s.scrollTop < 2')
    unknown = page.locator('.topology-station.repeater').filter(has_text='EE')
    expect(unknown).to_have_count(1, timeout=1000)
    expect(unknown.locator('.topology-issue')).to_have_text('unbekannt ×12')
    expect(page.locator('.topology-edge[data-receptions="12"]')).to_have_count(3, timeout=1000)
    ambiguous = page.locator('.topology-station.repeater').filter(has_text='mehrdeutig ×12')
    expect(ambiguous).to_have_count(1, timeout=1000)
    expect(ambiguous.locator('text').first).to_have_text('BC')
    # The same prefix at the third hop must remain a separate node.
    expect(page.locator('.topology-issue').filter(has_text='mehrdeutig')).to_have_count(2)
    tooltip = page.locator('#ch-candidates')
    ambiguous.locator('circle').hover()
    expect(tooltip).to_be_visible()
    expect(tooltip).to_contain_text('Nord-Repeater')
    expect(tooltip).to_contain_text('Süd-Repeater')
    expect(tooltip).to_contain_text('BC1200')
    page.screenshot(path=OUTPUT / f'tooltip-{width}-{scheme}.png')
    unknown.hover()
    expect(tooltip).to_be_hidden()
    ambiguous.locator('circle').click()
    paths = page.locator('.topology .propagation-path')
    expect(paths.nth(1)).to_have_attribute('aria-pressed', 'true')
    for index in range(16, 27):
        ambiguous.press('Enter')
        expect(paths.nth(index)).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('.topology-sequence:visible')).to_contain_text('BC (mehrdeutig)')
    unknown.locator('circle').click()
    expect(page.locator('.topology .propagation-path').nth(4)).to_have_attribute('aria-pressed', 'true')
    for _ in range(11):
        unknown.press('Enter')
    expect(page.locator('.topology .propagation-path').nth(15)).to_have_attribute('aria-pressed', 'true')
    page.locator('.topology .propagation-all').click()
    page.locator('#ch-detail').evaluate('e => e.scrollTop = 0')
    page.screenshot(path=OUTPUT / f'{width}-{scheme}.png')
    for index in (0, 1):
        page.locator('#ch-analysis .ch-head button').nth(index).click()
        expect(page.locator('#panel-channels dialog')).to_be_visible()
        if index:
            label = page.locator('dialog .topology-station.repeater text').filter(has_text='Nord-Repeater')
            expect(label).to_have_text('Nord-Repeater')
            assert label.evaluate('e => e.getBoundingClientRect().height < 16')
            page.screenshot(path=OUTPUT / f'path-{width}-{scheme}.png')
            expect(page.locator('dialog .propagation-path').first).to_have_attribute('aria-pressed', 'true')
            ambiguous.locator('.topology-issue').hover()
            expect(tooltip).to_be_visible()
            expect(tooltip).to_contain_text('BC3400')
            label.click()
            graph = page.locator('dialog .propagation-path[aria-pressed=true]')
            mapped = page.locator('.propagation:not(.topology) .propagation-path[aria-pressed=true]')
            expect(graph).to_contain_text('Süd')
            expect(mapped).to_contain_text('Süd')
            label.locator('..').press('Enter')
            expect(graph).to_contain_text('West')
            expect(mapped).to_contain_text('West')
            label.click()
            expect(graph).to_contain_text('Süd')
            page.locator('dialog .propagation-all').click()
        page.locator('dialog .propagation-path').first.click()
        expect(page.locator('dialog .propagation-path').first).to_have_attribute('aria-pressed', 'true')
        page.locator('dialog .ch-head button').click()
        expect(page.locator('#panel-channels dialog')).to_be_hidden()
    expect(page.locator('.topology-station.repeater text').filter(has_text='Nord-Repea…')).to_have_count(1)
    single = page.locator('.topology-station.repeater').filter(has_text='Süd-Repeater')
    single.locator('circle').click()
    expect(page.locator('.topology .propagation-path[aria-pressed=true]')).to_contain_text('West')
    single.press('Space')
    expect(page.locator('.topology .propagation-all')).to_have_attribute('aria-pressed', 'true')
    page.locator('.ch-packet summary').first.click()
    expect(page.locator('.ch-packet').first).to_contain_text('Scope:')
    page.click('#channels-more')
    expect(page.locator('#message-1')).to_be_attached()
    assert scroller.evaluate('s=>s.scrollTop > 0')
    if width == 1024 and scheme == 'dark':
        position = scroller.evaluate('s=>s.scrollTop')
        put(archive, [reception(90, 'Test: Eingetroffen')])
        page.evaluate('ChannelView.open()')
        expect(page.locator('.message-text').last).to_have_text('Eingetroffen')
        assert scroller.evaluate('s=>s.scrollTop') == position
        page.click('#ch-end')
        put(archive, [reception(91, 'Test: Automatisch')])
        page.evaluate('ChannelView.open()')
        expect(page.locator('.message-text').last).to_have_text('Automatisch')
        assert scroller.evaluate('s=>s.scrollHeight-s.clientHeight-s.scrollTop < 2')
    page.fill('#ch-filter', 'leer')
    expect(page.locator('#ch-list a:visible')).to_have_count(1)
    page.click('#ch-list a:visible')
    expect(page.locator('#channels-status')).to_have_text('Keine Nachrichten')
    special = URL + '/channels/%23Leer%20S%C3%BCd'
    expect(page).to_have_url(special)
    page.go_back()
    expect(page.locator('#ch-title')).to_have_text('# Public')
    expect(page.locator('#ch-list a[aria-current=true]')).to_be_visible()
    page.go_forward()
    expect(page.locator('#ch-title')).to_have_text('#Leer Süd')
    page.reload()
    expect(page.locator('#ch-title')).to_have_text('#Leer Süd')
    page.click('#tab-live')
    page.click('#tab-channels')
    expect(page).to_have_url(special)
    page.click('#ch-list a[href="/channels/Public"]')
    expect(page).to_have_url(URL + '/channels/Public')
    expect(page.locator('#message-55')).to_be_attached()
    page.locator('#ch-analysis .ch-head button').last.click()
    expect(page.locator('#panel-channels dialog')).to_be_visible()
    page.go_back()
    expect(page.locator('#panel-channels dialog')).to_be_hidden()
    expect(page.locator('#ch-title')).to_have_text('#Leer Süd')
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
        shared = dict(reception(66.5, text, hops='bc12bc34', size=2, observer=observer), origin='West')
        repeated = [dict(reception(67 + i / 10, text, hops='ee', observer='2b' * 32),
                         origin='Süd') for i in range(12)]
        ambiguous = [dict(reception(69 + i / 10, text, hops='bc', observer='2b' * 32),
                          origin='Süd') for i in range(11)]
        put(archive, [reception(i, f'Kanalstation: Testnachricht {i}') for i in range(54)]
            + [direct, forwarded, resolved, shared] + repeated + ambiguous
            + [reception(71, text, missing_path=True)])
        with (patch.object(app.state, 'archive', archive, create=True),
              patch.object(mobile, 'DETAIL_LIMIT', 4),
              patch.object(mobile, 'MAP_LIMIT', 27),
              patch('onair_channels.CHANNELS', {'Public': PUBLIC_KEY, '#Leer Süd': PUBLIC_KEY})):
            browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                                                  args=['--no-sandbox', '--disable-dev-shm-usage'])
            for width, height in [(1920, 1080), (1440, 900), (1024, 768)]:
                for scheme in ('light', 'dark'):
                    exercise(browser, worker, width, height, scheme, archive)
                    print(f'{width} × {height} {scheme}: OK', flush=True)
            browser.close()
