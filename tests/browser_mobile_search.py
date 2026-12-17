"""Mobile reception search against the ASGI app and a temporary SQLite file."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from onair_web import app
from test_assets import request
from test_mobile_archive import BASE, make_archive, put, reception

URL = 'https://onair.test'


def exercise(browser, worker, width, theme):
    page = browser.new_page(viewport=dict(width=width, height=740), is_mobile=True, has_touch=True,
                            timezone_id='Europe/Berlin', color_scheme=theme)
    page.set_default_timeout(5000)
    page.clock.set_fixed_time(BASE + 120)
    sockets, errors, calls = [], [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route_web_socket('**/ws?stream=signal', lambda route: sockets.append(route))

    def serve(route):
        parts = urlsplit(route.request.url)
        assert parts.hostname == 'onair.test'
        if parts.path == '/api/archive':
            calls.append(parse_qs(parts.query))
            if len(calls) == 2:
                route.fulfill(status=503)
                return
        status, headers, body = worker.submit(asyncio.run, request(app, route.request.url)).result(timeout=8)
        route.fulfill(status=status, headers=headers, body=body)

    page.route('**/*', serve)
    page.goto(URL + '/mobile/archive')
    expect(page.locator('#bar-title')).to_have_text('Archiv')
    assert not calls and len(sockets) == 1
    sockets[0].send(json.dumps(dict(type='snapshot', seq=1, status=dict(connected=True, public_view_revision=1))))
    page.locator('#back').tap()
    expect(page).to_have_url(URL + '/mobile/more')
    page.locator('.menu-archive').tap()
    expect(page).to_have_url(URL + '/mobile/archive')
    search = page.locator('.reception-search input')
    search.fill('Mira')
    page.get_by_text('Filter', exact=True).tap()
    sheet = page.locator('dialog')
    sheet.locator('select').first.select_option('24')
    sheet.locator('select').last.select_option('GRP_TXT')
    sheet.locator('input[list]').fill('Public')
    sheet.locator('.apply-filter').tap()
    cards = page.locator('.packet-card')
    expect(cards).to_have_count(30)
    expect(cards.first).to_contain_text('Test 34')
    assert float(calls[0]['until'][0]) - float(calls[0]['since'][0]) == 86400
    assert calls[0]['channel'] == ['Public'] and calls[0]['kind'] == ['GRP_TXT']
    page.screenshot(path=f'/tmp/onair-search-{width}-{theme}.png')
    screen = page.locator('#screen')
    assert screen.evaluate('el => el.scrollWidth <= el.clientWidth')
    cards.nth(11).tap()
    pos = screen.evaluate('el => el.scrollTop')
    assert pos > 0
    expect(sheet.locator('.packet-record')).to_have_count(1)
    sheet.get_by_text('Paketdaten · JSON').tap()
    expect(sheet.locator('pre')).to_contain_text('Test 23')
    assert sheet.evaluate('el => el.scrollWidth <= el.clientWidth')
    sheet.locator('.sheet-close').tap()
    assert screen.evaluate('el => el.scrollTop') == pos
    page.get_by_text('Weitere Empfänge', exact=True).tap()
    expect(cards).to_have_count(30)
    expect(page.locator('.archive-footer .archive-feedback')).to_be_visible()
    page.get_by_text('Nachladen erneut versuchen').tap()
    expect(cards).to_have_count(35)
    assert calls[1] == calls[2] and calls[1] == dict(calls[0], before=['6'])
    expect(cards.last).to_contain_text('Test 0')
    page.get_by_text('Filter', exact=True).tap()
    sheet.locator('select').first.select_option('custom')
    dates = sheet.locator('input[type=datetime-local]')
    dates.first.fill('2026-12-01T10:00')
    dates.last.fill('2026-11-01T10:00')
    sheet.locator('.apply-filter').tap()
    assert not dates.last.evaluate('el => el.validity.valid')
    assert len(calls) == 3
    assert sheet.evaluate('el => el.scrollWidth <= el.clientWidth')
    dates.last.fill('2026-12-02T10:00')
    sheet.locator('.apply-filter').tap()
    expect(page.locator('.archive-feedback[role=status]')).to_contain_text('Keine Treffer')
    assert calls[-1]['since'] == ['1796115600']
    page.get_by_text('Filter', exact=True).tap()
    sheet.get_by_text('Filter löschen').tap()
    expect(cards).to_have_count(30)
    assert calls[-1] == dict(q=['Mira'], limit=['30'])
    cards.first.tap()
    sockets[0].send(json.dumps(dict(type='snapshot', seq=2, status=dict(connected=True, public_view_revision=2))))
    expect(sheet).not_to_be_visible()
    expect(cards).to_have_count(0)
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(1) as worker, sync_playwright() as pw:
        archive = make_archive(folder)
        put(archive, [dict(reception(i, f'Mira: Test {i}', hops='aabb', observer='1a' * 32),
                           origin='Nord', rssi=-95, snr=i % 9 - 4) for i in range(35)])
        with patch.object(app.state, 'archive', archive, create=True):
            browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
            for width in (320, 393, 430):
                for theme in ('light', 'dark'):
                    exercise(browser, worker, width, theme)
                    print(width, theme, 'OK', flush=True)
            browser.close()
