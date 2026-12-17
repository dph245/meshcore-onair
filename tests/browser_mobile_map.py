"""Offline mobile network map, real SQLite projection and local Leaflet."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import tempfile
import time
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from onair_web import app
from test_assets import request
from test_mobile_archive import make_archive
from test_replay import A, B, C

URL = 'https://onair.test'
TILE = '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#e1eadc"/></svg>'


def exercise(browser, worker, width, theme):
    page = browser.new_page(viewport=dict(width=width, height=740), is_mobile=True, has_touch=True,
                            color_scheme=theme, permissions=['geolocation'], geolocation=dict(latitude=52, longitude=10))
    page.set_default_timeout(5000)
    errors, sockets, requests = [], [], []
    page.on('pageerror', lambda error: errors.append(error.stack))
    page.route_web_socket('**/ws?stream=signal', lambda route: sockets.append(route))
    page.add_init_script('''window.locationCalls = 0;
      const locate = navigator.geolocation.getCurrentPosition.bind(navigator.geolocation);
      navigator.geolocation.getCurrentPosition = (...args) => { window.locationCalls++; locate(...args); };''')

    def serve(route):
        parts = urlsplit(route.request.url)
        if parts.hostname == 'tile.openstreetmap.org':
            route.fulfill(content_type='image/svg+xml', body=TILE)
            return
        assert parts.hostname == 'onair.test'
        if parts.path == '/api/map-nodes':
            requests.append(parts.path)
        code, headers, body = worker.submit(asyncio.run, request(app, route.request.url)).result(timeout=8)
        route.fulfill(status=code, headers=headers, body=body)

    page.route('**/*', serve)
    page.goto(URL + '/mobile/map')
    expect(page.locator('#map-tab')).to_have_attribute('aria-current', 'page')
    status = page.locator('.network-status')
    expect(status).to_have_text('3 Nodes')
    assert len(sockets) == 1
    sockets[0].send(json.dumps(dict(type='snapshot', seq=1, status=dict(connected=True, public_view_revision=1))))
    expect(page.locator('.network-pin .cluster')).to_have_text('2')
    assert page.evaluate('window.locationCalls') == 0
    page.screenshot(path=f'/tmp/onair-map-{width}-{theme}.png')
    page.locator('.cluster').tap()
    expect(page.locator('.network-result')).to_have_count(2)
    page.locator('.network-result').filter(has_text='Nord').tap()
    handle = page.locator('.network-handle')
    box = handle.bounding_box()
    x, y = box['x'] + 30, box['y'] + 20
    touch = page.context.new_cdp_session(page)
    for event, points in [('touchStart', [dict(x=x, y=y)]), ('touchMove', [dict(x=x, y=y-90)]), ('touchEnd', [])]:
        touch.send('Input.dispatchTouchEvent', dict(type=event, touchPoints=points))
    expect(handle).to_have_attribute('aria-expanded', 'true')
    page.screenshot(path=f'/tmp/onair-map-detail-{width}-{theme}.png')
    handle.tap()
    expect(handle).to_have_attribute('aria-expanded', 'false')
    expect(page.locator('.network-info code')).to_have_text(A)
    page.locator('.sheet-close').tap()
    page.locator('.network-search').tap()
    search = page.locator('.network-directory input')
    search.fill('Kollision')
    expect(page.locator('.network-result')).to_be_disabled()
    search.fill(C[:8])
    page.locator('.network-result').tap()
    expect(page.locator('.network-history')).to_be_attached()
    expect(status).to_have_text('4 Nodes')
    page.locator('.sheet-close').tap()
    page.locator('.network-filter').tap()
    page.locator('select').select_option('Companion')
    page.locator('.apply-filter').tap()
    expect(status).to_contain_text('1 Node')
    expect(page.locator('.network-pin')).to_have_count(1)
    page.get_by_role('button', name='Standort', exact=True).tap()
    assert page.evaluate('window.locationCalls') == 0
    page.get_by_text('Standort einmal anzeigen').tap()
    page.get_by_text('Ausblenden', exact=True).tap()
    assert page.evaluate('window.locationCalls') == 1
    page.locator('.network-pin').tap()
    expect(page.locator('.network-info')).to_be_visible()
    sockets[0].send(json.dumps(dict(type='snapshot', seq=2, status=dict(connected=True, public_view_revision=2))))
    expect(page.locator('.network-info')).to_have_count(0)
    expect(status).to_have_text('3 Nodes')
    assert len(requests) == 2
    page.set_viewport_size(dict(width=740, height=width))
    expect(page.locator('.network-search')).to_be_visible()
    assert page.locator('#screen').evaluate('el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight')
    page.wait_for_function('''() => {
        const map = document.querySelector('.network-canvas').getBoundingClientRect();
        const pins = [...document.querySelectorAll('.network-pin')];
        return pins.length && pins.every(pin => {
            const rect = pin.getBoundingClientRect();
            return rect.top >= map.top && rect.bottom <= map.bottom;
        });
    }''')
    page.screenshot(path=f'/tmp/onair-map-landscape-{width}-{theme}.png')
    page.locator('#channels-tab').tap()
    expect(page.locator('.channel-row').first).to_be_visible()
    expect(page.locator('.network-canvas')).to_have_count(0)
    page.locator('#map-tab').tap()
    expect(status).to_have_text('3 Nodes')
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(1) as worker, sync_playwright() as pw:
        archive = make_archive(folder)
        now = time.time()
        with archive.connect() as db, db:
            for key, name, kind, lat, days in [
                (A, 'Nord', 2, 52, 0), (B, 'Süd', 2, 52, 0), (C, 'Alt', 2, 52.3, 32),
                ('d' * 64, 'Handgerät', 1, 52.1, 0), ('e' * 64, 'Kollision', 2, 52, 0),
                ('e' * 6 + 'a' * 58, 'Doppel', 2, None, 0)
            ]:
                stamp = now - days * 86400
                db.execute('''INSERT INTO nodes(public_key,name,node_type,latitude,longitude,
                    advert_time,first_seen,last_seen,position_time) VALUES(?,?,?,?,?,?,?,?,?)''',
                           (key, name, kind, lat, 10 if lat else None, stamp, stamp, stamp, stamp))
        with patch.object(app.state, 'archive', archive, create=True):
            browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
            for width in (320, 393, 430):
                for theme in ('light', 'dark'):
                    exercise(browser, worker, width, theme)
                    print(width, theme, 'OK', flush=True)
            browser.close()
