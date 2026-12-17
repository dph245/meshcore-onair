"""Network dashboard using local public WebSocket and archive fixtures only."""
import argparse
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright
from browser_meshlive import KEYS, NOW, emit, packet, route_page

COUNTS = [12, 49, 102, 198, 76, 182, 146, 210, 178, 87, 47, 31,
          63, 53, 78, 26, 19, 62, 128, 165, 247, 158, 194, 215]


def run(browser, screenshots):
    page = browser.new_page(viewport=dict(width=1366, height=920))
    page.set_default_timeout(5000)
    errors, requests, calls = [], [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    route_page(page, requests)

    def serve(route):
        query = parse_qs(urlparse(route.request.url).query)
        calls.append(query)
        if 'timeline' not in query:
            route.fulfill(json={'items': [], 'next_before': None})
            return
        start, end = (int(query[key][0]) for key in ('since', 'until'))
        if end - start == 7200:
            route.fulfill(status=503)
        else:
            route.fulfill(json=dict(start=start, end=end, counts=COUNTS if end-start == 86400 else [0]*24))

    page.route('**/api/archive?*', serve)
    page.goto('http://dashboard.test/')
    packets = []
    for i, kind in enumerate(['GRP_TXT']*18 + ['ADVERT']*10 + ['TRACE']*6 + ['ACK']*3):
        item = packet(i)
        item['decoded']['payload_name'] = kind
        packets.append(item)
    activity = {key: dict(origin=name, last_contact=NOW - i * 350) for i, (key, name) in
                enumerate(zip(KEYS, ['Harz-West', 'Braunschweig', 'Wolfsburg', 'Nordstadt']))}
    status = dict(connected=True, received=18254, dropped=0, observer_activity=activity,
                  archive=dict(saved=18252, dropped=0), noise_history=[])
    emit(page, packets, 'snapshot')
    page.evaluate('status => __sockets.at(-1).onmessage({data:JSON.stringify({type:"update", status})})', status)
    assert not calls
    page.locator('#tab-dashboard').click()
    bars = page.locator('#dash-chart button')
    expect(bars).to_have_count(24)
    expect(page.locator('#dash-active')).to_have_text('3')
    expect(page.locator('#dash-groups')).to_have_text('37')
    expect(page.locator('#dash-total')).to_have_text(f'{sum(COUNTS):,}'.replace(',', '.'))
    expect(page.locator('#dash-types')).to_contain_text('GRP_TXT')
    assert len(calls) == 1
    for width in [1366, 320, 844]:
        page.set_viewport_size(dict(width=width, height=920 if width != 844 else 390))
        for theme in ['light', 'dark']:
            if page.locator('html').get_attribute('data-theme') != theme:
                page.locator('#theme-toggle').click()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert page.locator('#panel-dashboard').evaluate('el => el.scrollWidth <= el.clientWidth')
            if screenshots:
                screenshots.mkdir(exist_ok=True, parents=True)
                page.screenshot(path=screenshots / f'dashboard-{width}-{theme}.png', full_page=True)
    bars.nth(1).click()
    expect(page.locator('#dash-range')).to_contain_text('49 Empfänge')
    page.locator('#dash-archive').click()
    expect(page.locator('#panel-archive')).to_be_visible()
    page.wait_for_function("document.getElementById('archive-status').textContent.includes('Keine')")
    assert int(calls[-1]['since'][0]) == int(calls[0]['since'][0]) + 3600
    page.go_back()
    expect(page.locator('#panel-dashboard')).to_be_visible()
    period = page.locator('#dash-period')
    page.locator('#pause').click()
    expect(period).to_be_disabled()
    emit(page, [packet(101)], 'snapshot')
    expect(page.locator('#dash-groups')).to_have_text('37')
    page.locator('#pause').click()
    expect(page.locator('#dash-groups')).to_have_text('1')
    assert len(calls) == 2
    period.select_option('6')
    expect(page.locator('#dash-total')).to_have_text('0')
    period.select_option('2')
    expect(page.locator('#dash-status')).to_contain_text('nicht verfügbar')
    expect(page.locator('#dash-total')).to_have_text('—')
    expect(bars).to_have_count(0)
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--screenshots', type=Path)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        run(browser, parser.parse_args().screenshots)
        browser.close()
    print('Dashboard totals, filters, navigation, pause, empty and error states passed')
