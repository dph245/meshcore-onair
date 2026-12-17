"""Touch Chromium with local ASGI assets and simulated public data."""
import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from onair_web import app
from test_assets import request


def exercise(browser, worker, width, theme):
    page = browser.new_page(viewport=dict(width=width, height=480 if width == 360 else 660), has_touch=True, is_mobile=True,
                            color_scheme=theme, service_workers='block')
    page.set_default_timeout(5000)
    sockets, calls, errors = [], [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route_web_socket('**/ws?stream=delta', lambda ws: sockets.append(ws))
    page.route_web_socket('**/ws?stream=signal', lambda ws: None)
    a, b = 'ab' * 32, 'ab' * 31 + 'cd'
    now = int(time.time())

    def serve(route):
        path = urlsplit(route.request.url).path
        if path.startswith('/api/'):
            calls.append(path)
            if len(calls) == 1:
                route.fulfill(status=503)
            else:
                route.fulfill(json=dict(items=[dict(id='ab', name='Nord', tokens=['ab'], count=5,
                    last_seen=now, rssi=-91, observers=[dict(origin='Ost', origin_id=a, rssi=-91, last_seen=now)])]))
            return
        status, headers, body = worker.submit(asyncio.run, request(app, route.request.url)).result(timeout=8)
        route.fulfill(status=status, headers=headers, body=body)

    def fits():
        assert page.evaluate("""() => ['html','#screen','.net-panel','.net-card'].every(
          s => [...document.querySelectorAll(s)].every(e => e.scrollWidth <= e.clientWidth+1))""")

    page.route('**/*', serve)
    url = 'https://onair.test/mobile/'
    page.goto(url + 'repeaters')
    page.get_by_text('Erneut versuchen').tap()
    page.locator('summary').tap()
    expect(page.locator('details')).to_contain_text(a)
    expect(page.locator('details')).to_contain_text('ohne eindeutigen')
    fits()
    page.locator('#back').tap()
    page.locator('.menu-network', has_text='Observer').tap()
    expect(page.locator('.net-panel')).to_be_visible()
    page.reload()
    expect(page.locator('.net-panel')).to_be_visible()
    stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now))
    status = dict(connected=True, noise_observers=[dict(origin_id=a.upper(), noise_floor=-115,
                  status_at=stamp, received_at=stamp)], observer_activity={a: dict(origin='West', last_contact=now),
        b: dict(origin='West', last_contact=now-960), 'expired': dict(last_contact=now-87000)},
        radio_observers=[dict(origin_id=a, profile=dict(frequency_hz=868123456, spreading_factor=8,
        coding_rate=5, bandwidth_hz=62500), field_times=dict(spreading_factor=now-90000))])
    sockets[-1].send(json.dumps(dict(type='snapshot', seq=1, status=status)))
    expect(page.locator('details')).to_have_count(2)
    page.locator('summary').first.tap()
    expect(page.locator('details').first).to_contain_text('868,123456 MHz')
    expect(page.locator('details').first).to_contain_text('veraltet')
    expect(page.locator('details').first).to_contain_text('-115 dBm')
    expect(page.locator('details').first).to_contain_text('Quellzeit')
    expect(page.locator('details').first).to_contain_text('OnAir-Empfang')
    expect(page.locator('details').last).to_contain_text('Funkprofil unbekannt')
    sockets[-1].send(json.dumps(dict(type='delta', seq=2, status=dict(connected=False))))
    expect(page.locator('details[open]')).to_contain_text('zuletzt gemeldet')
    expect(page.locator('details[open]')).to_contain_text('SF 8')
    fits()
    page.locator('input').fill(b)
    expect(page.locator('details')).to_have_count(1)
    expect(page.locator('summary')).to_contain_text('Offline')
    page.locator('input').fill('')
    sockets[-1].send(json.dumps(dict(type='snapshot', seq=4, status=dict(status, radio_observers=[]))))
    expect(page.locator('details').first).to_contain_text('Funkprofil unbekannt')
    page.goto(url + 'network')
    expect(page.locator('.net-panel')).to_be_visible()
    sockets[-1].send(json.dumps(dict(type='snapshot', seq=5, status=dict(status, received=123))))
    expect(page.locator('dd')).to_have_text(['1', '2', '123', '—', '—', '—'])
    fits()
    page.locator('#more-tab').tap()
    expect(page).to_have_url(url + 'more')
    assert calls == ['/api/repeaters'] * 2 and not errors, (calls, errors)
    # Hold a fetch until the view cancels it. Simulate background and foreground.
    page.evaluate("""() => {
      window.starts = window.aborts = 0;
      window.fetch = (_, {signal}) => new Promise((resolve, reject) => {
        starts++;
        signal.addEventListener('abort', () => { aborts++; reject(signal.reason); });
      });
      window.hidePage = hidden => {
        Object.defineProperty(document, 'hidden', {configurable: true, value: hidden});
        document.dispatchEvent(new Event('visibilitychange'));
      };
    }""")
    page.locator('.menu-network', has_text='Repeater').tap()
    page.wait_for_function('starts === 1')
    page.evaluate('hidePage(true)')
    assert page.evaluate('[starts, aborts]') == [1, 1]
    page.evaluate('hidePage(false)')
    page.locator('#back').tap()
    expect(page).to_have_url(url + 'more')
    page.evaluate('hidePage(true); hidePage(false)')
    assert page.evaluate('[starts, aborts]') == [2, 2]
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with ThreadPoolExecutor(1) as worker, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        for width, theme in [(w, t) for w in (320, 360, 393, 430) for t in ('light', 'dark')]:
            exercise(browser, worker, width, theme)
            print(width, theme, 'OK')
        browser.close()
