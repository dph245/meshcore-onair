"""Mobile packet monitor using ASGI assets and simulated WebSocket traffic."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from onair_web import app
from test_assets import request
from test_mobile_archive import reception

URL = 'https://onair.test'


def packet(i):
    return dict(reception(i, f'Mira: Nachricht {i}', hops='aabb', tag=f'{i:04X}', observer='ab' * 32),
                origin='Nord', snr=[-4, 0, 5][i % 3], rssi=-95)


def exercise(browser, worker, width, scheme):
    page = browser.new_page(viewport=dict(width=width, height=740), is_mobile=True, has_touch=True,
                            color_scheme=scheme)
    page.set_default_timeout(5000)
    errors, streams, signals = [], [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route_web_socket('**/ws?stream=delta', lambda route: streams.append(route))
    page.route_web_socket('**/ws?stream=signal', lambda route: signals.append(route))

    def serve(route):
        path = urlsplit(route.request.url).path
        assert path != '/api/archive'
        code, headers, body = worker.submit(asyncio.run, request(app, route.request.url)).result(timeout=8)
        route.fulfill(status=code, headers=headers, body=body)

    def send(seq, packets, snapshot=False, revision=0, **extra):
        status = dict(connected=True, max_receptions=50, public_view_revision=revision)
        frame = dict(seq=seq, type='delta', status=status, receptions=packets, **extra)
        if snapshot:
            frame.update(type='snapshot', groups=[dict(id=p['group_id'], latest=p, count=1,
                                                       receptions=[p]) for p in packets])
        streams[-1].send(json.dumps(frame))

    page.route(URL + '/**', serve)
    page.goto(URL + '/mobile/live')
    expect(page.locator('#live-tab')).to_have_attribute('aria-current', 'page')
    assert len(streams) == 1 and not signals
    send(1, [packet(i) for i in range(45)], snapshot=True)
    cards = page.locator('.packet-card')
    expect(cards).to_have_count(40)
    expect(cards.first).to_contain_text('Nachricht 44')
    page.screenshot(path=f'/tmp/onair-packets-{width}-{scheme}.png')
    page.locator('.packet-pause').tap()
    send(2, [packet(45)], evictions={'0': packet(0)['group_id']})
    page.wait_for_timeout(350)
    expect(cards.first).to_contain_text('Nachricht 44')
    page.locator('.packet-pause').tap()
    expect(cards.first).to_contain_text('Nachricht 45')
    expect(page.locator('.packet-count')).to_have_text('45 Gruppen')
    screen = page.locator('#screen')
    pos = screen.evaluate('el => el.scrollTop = 500')
    send(3, [packet(46)])
    expect(page.locator('.packet-jump')).to_be_visible()
    assert screen.evaluate('el => el.scrollTop') == pos
    page.locator('.packet-jump').tap()
    expect(cards.first).to_contain_text('Nachricht 46')
    send(4, [packet(46)])
    expect(cards.first).to_contain_text('×2')
    cards.first.tap()
    sheet = page.locator('dialog')
    expect(sheet.locator('.packet-record')).to_have_count(2)
    sheet.get_by_text('Paketdaten · JSON').first.tap()
    expect(sheet.locator('pre')).to_contain_text('Nachricht 46')
    assert sheet.evaluate('el => el.scrollWidth <= el.clientWidth')
    sheet.locator('.sheet-close').tap()
    page.locator('.packet-filter').tap()
    sheet.locator('input[type=search]').fill('Nachricht 42')
    sheet.locator('select').select_option('GRP_TXT')
    sheet.locator('.apply-filter').tap()
    expect(cards).to_have_count(1)
    expect(cards.first).to_contain_text('Nachricht 42')
    cards.first.tap()
    send(5, [], snapshot=True, revision=1)
    expect(sheet).not_to_be_visible()
    expect(cards).to_have_count(0)
    send(7, [packet(47)], revision=1)
    for _ in range(60):
        if len(streams) == 2:
            break
        page.wait_for_timeout(50)
    assert len(streams) == 2
    send(9, [packet(48)], snapshot=True, revision=1)
    expect(cards.first).to_contain_text('Nachricht 48')
    assert screen.evaluate('el => el.scrollWidth <= el.clientWidth')
    if width == 320:
        send(10, [packet(49)], revision=2)
        expect(cards).to_have_count(0)
        for _ in range(60):
            if len(streams) == 3:
                break
            page.wait_for_timeout(50)
        assert len(streams) == 3
        send(11, [packet(50)], snapshot=True, revision=2)
        expect(cards.first).to_contain_text('Nachricht 50')
    previous = len(streams)
    page.locator('#channels-tab').tap()
    expect(page.locator('.channel-row').first).to_be_visible()
    assert len(signals) == 1
    page.locator('#live-tab').tap()
    expect(page).to_have_url(URL + '/mobile/live')
    page.wait_for_timeout(100)
    assert len(streams) == previous + 1 and not errors, errors
    page.close()


if __name__ == '__main__':
    with ThreadPoolExecutor(1) as worker, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        for width in (320, 393, 430):
            for scheme in ('light', 'dark'):
                exercise(browser, worker, width, scheme)
                print(width, scheme, 'OK', flush=True)
        browser.close()
