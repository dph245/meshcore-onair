"""Desktop Observer integration test and optional Chromium previews.

Run with .venv/bin/python tests/browser_observers.py [--screenshots DIRECTORY].
All data is routed locally. There are no broker or archive writes.
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser_meshlive import KEYS, NOW, emit, route_page

VIEWPORTS = [(1366, 768), (1920, 1080), (1366, 400)]
NAMES = [
    'Harz-West · Empfangsstation am Höhenzug',
    'Nordstadt · Dachstation am Wasserturm',
    'ObserverMitEinemSehrLangenUnunterbrochenenStationsnamenFürDenUmbruchImVergleich',
    'Wolfsburg · Mobiler Empfang',
]
ACTIVITY = {
    key: dict(origin=name, last_contact=NOW - (1200 if i == 3 else 15))
    for i, (key, name) in enumerate(zip(KEYS, NAMES))
}
NOISE = [
    dict(origin_id=key, origin=name, noise_floor=-112 + i * 4,
         received_at=datetime.fromtimestamp(NOW - i * 60, timezone.utc).isoformat())
    for i, (key, name) in enumerate(zip(KEYS, NAMES)) if i != 2
]
PROFILE = dict(frequency_hz=869525000, bandwidth_hz=62500, spreading_factor=8, coding_rate=5)
RADIOS = [
    dict(origin_id=key, profile=PROFILE, last_confirmed_at=NOW - age,
         field_times=dict.fromkeys(PROFILE, NOW - age), ambiguous=i == 1)
    for i, (key, age) in enumerate(zip(KEYS, [60, 120, 0, 90000])) if i != 2
]
NODE_NAMES = [
    'Braunschweig · Repeater am Brockenblick',
    'Wolfsburg · Hafen',
    'Gifhorn · Isepark',
    'Peine · Stadtmitte',
    'Hildesheim · Höhenweg',
    'Salzgitter · West',
]


def sample_reception(index, observer):
    missing = (index, observer) == (0, 2)
    return dict(origin_id=KEYS[observer], count=1234 - index * 29 - observer * 23,
                best_snr=None if missing else round(9.2 - (index + observer) % 18 * 1.1, 1),
                best_rssi=None if missing else -77 - (index + observer) % 35,
                last_seen=NOW - index * 197 - observer * 123)


COMPARISON = dict(
    observers=[dict(origin_id=key, origin=name, count=2500) for key, name in zip(KEYS, NAMES)]
    + [dict(origin_id=None, count=17)],
    items=[
        dict(id=f'{index + 200:064x}', name=NODE_NAMES[index % len(NODE_NAMES)] + f' {index + 1}',
             tokens=[f'{index + 200:04x}'],
             observers=[sample_reception(index, observer) for observer in observers])
        for index, observers in enumerate([(0, 2), (0,), (2,), (0, 2, 1), (0,), (1, 2)] * 4)
    ],
)


def observer_snapshot(page):
    emit(page, [], 'snapshot')
    page.evaluate('''fields => {
        const stream = __sockets.at(-1);
        stream.onmessage({data: JSON.stringify({type: 'update',
            status: {connected: true, received: 12823, dropped: 0, ...fields}})});
    }''', dict(observer_activity=ACTIVITY, noise_observers=NOISE, radio_observers=RADIOS))


def select_pair(page):
    page.locator('#observer-east').select_option(KEYS[0])
    page.locator('#observer-west').select_option(KEYS[2])


def check_comparison(page):
    rows = page.locator('#observers-results tbody tr')
    expect(rows).to_have_count(24)
    expect(page.locator('#observers-status')).to_contain_text('8 gemeinsam · 8 nur A · 8 nur B')
    expect(rows.first.locator('td').nth(1)).to_have_text('Von beiden')
    expect(rows.first.locator('td').nth(2)).to_contain_text('+9.2 dB')
    expect(rows.first.locator('td').nth(3)).to_contain_text('— dB')
    expect(rows.first.locator('td').nth(3)).to_contain_text('Bester RSSI: —')
    expect(rows.nth(1).locator('td').nth(3)).to_have_text('nicht gesehen')
    expect(page.locator('#observers-status')).to_contain_text('17 RX ohne Observer-ID')
    for value, label, count in [('east', 'Nur A', 8), ('west', 'Nur B', 8), ('both', 'Von beiden', 8)]:
        page.locator('#observer-filter').select_option(value)
        expect(rows).to_have_count(count)
        assert rows.locator('td:nth-child(2)').all_text_contents() == [label] * count
    page.locator('#observer-filter').select_option('all')
    page.locator('#observer-west').select_option(KEYS[1])
    expect(rows).to_have_count(20)
    page.locator('#observer-west').select_option(KEYS[0])
    expect(rows).to_have_count(0)
    expect(page.locator('#observers-status')).to_contain_text('zwei unterschiedliche Observer')
    select_pair(page)
    page.reload()
    observer_snapshot(page)
    page.locator('#tab-observers').click()
    expect(page.locator('#observer-east')).to_have_value(KEYS[0])
    expect(page.locator('#observer-west')).to_have_value(KEYS[2])
    expect(rows).to_have_count(24)


def run(browser, screenshots):
    page = browser.new_page(viewport=dict(width=1366, height=768), color_scheme='dark', timezone_id='Europe/Berlin')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    route_page(page, [])
    page.route('**/api/observer-comparison', lambda route: route.fulfill(json=COMPARISON))
    page.goto('http://observers.test/')
    observer_snapshot(page)
    page.locator('#tab-observers').click()
    select_pair(page)
    check_comparison(page)

    for width, height in VIEWPORTS:
        page.set_viewport_size(dict(width=width, height=height))
        for theme in ['light', 'dark']:
            if page.locator('html').get_attribute('data-theme') != theme:
                page.locator('#theme-toggle').click()
            page.locator('#tab-observer-status').click()
            cards = page.locator('.observer-status-row')
            expect(cards).to_have_count(4)
            expect(cards.nth(2)).to_contain_text('Noise Floor: —')
            expect(cards.nth(2)).to_contain_text('Funkprofil unbekannt')
            expect(cards.nth(3)).to_contain_text('Offline')
            expect(cards.nth(3)).to_contain_text('veraltet')
            expect(cards.nth(1)).to_contain_text('widersprüchlich')
            assert KEYS[2] in cards.nth(2).get_attribute('title')
            assert cards.nth(2).evaluate('card => card.scrollWidth === card.clientWidth')
            if screenshots:
                page.mouse.move(0, 0)
                page.screenshot(path=screenshots / f'observer-{width}x{height}-{theme}.png')

            page.locator('#tab-observers').click()
            assert page.locator('#observers-results').evaluate('''box => {
                const header = box.querySelector('th');
                const top = header.getBoundingClientRect().top;
                box.scrollTop = 500;
                const sticky = box.scrollTop > 0 && Math.abs(header.getBoundingClientRect().top - top) < 1;
                box.scrollTop = 0;
                return sticky && box.scrollWidth === box.clientWidth;
            }''')
            if height == 400:
                assert page.locator('main').bounding_box()['y'] < 70
                assert page.locator('#observers-results').bounding_box()['height'] > 170
            page.locator('#observer-east').focus()
            page.keyboard.press('Tab')
            expect(page.locator('#observer-west')).to_be_focused()
            if screenshots:
                page.locator('#observer-west').blur()
                page.mouse.move(0, 0)
                page.screenshot(path=screenshots / f'observer-ab-{width}x{height}-{theme}.png')
    page.locator('#tab-observer-status').click()
    visible = page.locator('.observer-status-row:visible')
    page.locator('#observer-search').fill('AABBCC')
    expect(visible).to_have_count(1)
    visible.locator('summary').click()
    expect(visible).to_contain_text(KEYS[0].upper())
    expect(visible).to_contain_text('OnAir-Empfang')
    page.locator('#observer-clear').click()
    page.locator('#observer-contact').select_option('offline')
    expect(visible).to_have_count(1)
    expect(visible).to_contain_text('Wolfsburg')
    page.locator('#observer-clear').click()
    page.locator('#observer-profile').select_option('conflict')
    expect(visible).to_have_count(1)
    expect(visible).to_contain_text('Nordstadt')
    page.locator('#observer-clear').click()
    cards.nth(1).locator('input').check()
    cards.nth(3).locator('input').check()
    expect(cards.first.locator('input')).to_be_disabled()
    page.locator('#observer-compare').click()
    expect(page.locator('#observer-east')).to_have_value(KEYS[1])
    expect(page.locator('#observer-west')).to_have_value(KEYS[3])
    expect(page.locator('#observers-results tbody tr').first).to_be_visible()
    assert not errors, errors
    page.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--screenshots', type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path='/usr/bin/chromium',
                                             args=['--no-sandbox', '--disable-dev-shm-usage'])
        run(browser, args.screenshots)
    print('Observer: six desktop configurations, status, comparison, filters and sticky table passed.')


if __name__ == '__main__':
    main()
