"""Offline desktop archive checks with a temporary SQLite archive and ASGI."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from onair_web import app
from test_assets import request
from test_mobile_archive import BASE, make_archive, put, reception


def exercise(browser, worker, width, height, theme):
    page = browser.new_page(viewport=dict(width=width, height=height), color_scheme=theme)
    page.set_default_timeout(5000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route_web_socket('**/ws*', lambda _: None)

    def serve(route):
        parts = urlsplit(route.request.url)
        if parts.hostname == 'tile.openstreetmap.org':
            route.fulfill(status=204)
            return
        assert parts.hostname == 'onair.test'
        code, headers, body = worker.submit(asyncio.run, request(app, route.request.url)).result(timeout=8)
        route.fulfill(status=code, headers=headers, body=body)

    page.route('**/*', serve)
    page.clock.set_fixed_time(1800000000)
    page.goto('https://onair.test/archive')
    search = page.locator('#archive-search')
    submit = search.locator('[type=submit]')
    search.locator('[name=kind]').fill('grp_txt')
    search.locator('[name=channel]').fill('Public')
    expect(page.locator('#archive-channels option[value=Public]')).to_have_count(1)
    search.locator('[name=origin_id]').fill('1a' * 32)
    expect(page.locator('#archive-observers option')).to_have_count(1)
    expect(page.locator('#archive-observers option')).to_have_attribute('value', '1A' * 32)
    submit.click()
    rows = page.locator('.archive-entry')
    expect(rows).to_have_count(50)
    detail = page.locator('#archive-detail')
    expect(detail).to_contain_text('Test 51')
    expect(detail.locator('.packet-path-hop')).to_have_count(2)
    expect(detail.locator('.snr-bars')).to_be_visible()
    page.screenshot(path=f'/tmp/onair-archive-{width}-{theme}.png')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth && document.documentElement.scrollHeight <= innerHeight')
    modal = page.locator('#archive-dialog')
    close = modal.locator('header button')
    page.locator('#archive-timeline').click()
    expect(modal).to_contain_text('52 Empfänge')
    expect(modal.locator('.archive-chart button')).to_have_count(24)
    page.screenshot(path=f'/tmp/onair-timeline-{width}-{theme}.png')
    close.click()
    detail.get_by_text('Empfangskarte', exact=True).click()
    expect(modal.locator('.archive-map .leaflet-interactive')).to_have_count(5)
    close.click()
    page.locator('#archive-share').click()
    link = modal.locator('input').input_value()
    assert 'origin_id=' + '1A' * 32 in link
    close.click()
    page.goto(link)
    page.reload()
    expect(rows).to_have_count(50)
    expect(search.locator('[name=origin_id]')).to_have_value('1A' * 32)
    rows.nth(12).click()
    scroll = page.locator('.archive-list')
    position = scroll.evaluate('el => el.scrollTop')
    assert position > 0
    detail.locator('summary').click()
    expect(detail.locator('details pre')).to_contain_text('Test 39')
    assert scroll.evaluate('el => el.scrollTop') == position
    page.locator('#archive-more').click()
    expect(rows).to_have_count(52)
    expect(rows.nth(12)).to_have_attribute('aria-pressed', 'true')
    search.locator('[data-hours="6"]').click()
    with page.expect_request('**/api/archive?*') as req:
        submit.click()
    query = parse_qs(urlsplit(req.value.url).query)
    assert float(query['until'][0]) - float(query['since'][0]) == 21600
    expect(page.locator("#archive-status")).to_contain_text("Keine Empfänge gefunden")
    search.locator('[type=reset]').click()
    search.locator('[name=q]').fill('Test 51')
    submit.click()
    expect(rows).to_have_count(1)
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(1) as worker, sync_playwright() as pw:
        archive = make_archive(folder)
        for i, key in enumerate(['aa' * 32, 'bb' * 32, '1a' * 32]):
            advert = reception(-10)
            advert['decoded'].update(payload_name='ADVERT', payload_type=4, advert=dict(
                signature_status='Gültig', public_key=key, name=f'Node {i}', node_type=2,
                latitude=52+i, longitude=10, timestamp=BASE-10))
            put(archive, [advert])
        put(archive, [dict(reception(i, f'Mira: Test {i}', hops='aabb', observer=('1a' if i % 2 else '1A') * 32),
                           origin='Nord', snr=3, rssi=-98) for i in range(52)])
        with patch.object(app.state, 'archive', archive, create=True):
            browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
            for width, height in [(1024, 768), (1440, 900), (1920, 1080)]:
                for theme in ('light', 'dark'):
                    exercise(browser, worker, width, height, theme)
                    print(width, theme, 'OK', flush=True)
            browser.close()
