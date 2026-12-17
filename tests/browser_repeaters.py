"""Desktop Repeater regression and optional Chromium previews with local fixtures."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

from browser_meshlive import KEYS, NOW, emit, route_page

VIEWPORTS = [(1366, 768), (1920, 1080), (1366, 400)]
LONG_NAME = 'HöhenzugNordMitEinemSehrLangenUnunterbrochenenRepeaternamen'
FIRST_ID = 'aa' * 32
NAMES = ['Harz-West · Empfangsstation', 'Nordstadt · Wasserturm', None]
OBSERVERS = [
    dict(origin_id=key, origin=name, rssi=rssi, min_rssi=minimum, max_rssi=maximum,
         last_seen=NOW - i * 36)
    for i, (key, name, rssi, minimum, maximum) in enumerate(zip(
        [*KEYS[:2], None], NAMES, [-79, -94, None], [-112, -116, None], [-65, -72, None]))
]
ITEMS = [
    dict(id=FIRST_ID, name='Braunschweig · Brockenblick', tokens=['aa', 'aaaa', 'aaaaaa'],
         observers=OBSERVERS, count=12823, last_seen=NOW),
    dict(id='bbbbbb', name=LONG_NAME, tokens=['bbbbbb'],
         observers=OBSERVERS[1:2], count=1254, last_seen=NOW - 30),
    dict(id='cc', name='[cc]', tokens=['cc'], observers=OBSERVERS[2:],
         count=11, last_seen=NOW - 78),
    dict(id='ccdd', name='[ccdd]', tokens=['ccdd'], observers=[],
         count=21, last_seen=NOW - 81),
    dict(id='ccee', name='[ccee]', tokens=['ccee'], observers=[],
         count=17, last_seen=NOW - 82),
]
POINTS = sorted([NOW - 86400 + (index + 1) * 8500 + observer * 1200, base + offset, observer]
                for observer, base in [(0, -84), (1, -101)]
                for index, offset in enumerate([-3, 5, 2, -8, 6, 1, -4, 9, 0]))


def install_repeater_api(page):
    state = dict(items=ITEMS, list_error=False, history_error=False, requests=[])
    def route(request):
        url = urlparse(request.request.url)
        if url.path == '/api/repeaters':
            state['requests'].append(('overview',))
            if state['list_error']:
                request.fulfill(status=503)
            else:
                request.fulfill(json=dict(items=state['items']))
        elif url.path == f'/api/repeaters/{FIRST_ID}/rf-neighbors':
            state['requests'].append(('rf',))
            request.fulfill(json=dict(items=[dict(observer_key=KEYS[0], name='Harz-West', message_id=3,
                snr=0, heard_at=None, reported_at=NOW-3600, received_at=NOW, retain=True, truncated=True)]))
        elif url.path == f'/api/repeaters/{FIRST_ID}/trace':
            state['requests'].append(('trace',))
            request.fulfill(json=dict(end=NOW, complete=True, items=[dict(
                endpoints=[dict(public_key='01'*32, name='Süd'), dict(public_key=FIRST_ID)],
                prefix_bytes=[4, 4], snr=dict(forward=dict(last=-3, last_at=NOW, median=-2, count=2),
                                             reverse=None))]))
        elif url.path == '/api/repeater-history':
            query = parse_qs(url.query)
            identity, hours = query['identity'][0], query['hours'][0]
            assert query['compact'] == ['true']
            state['requests'].append((identity, hours))
            if state['history_error']:
                request.fulfill(status=503)
                return
            points = POINTS if identity == FIRST_ID else POINTS[2:3] if identity == 'bbbbbb' else []
            sampled = bool(points and hours == '0')
            request.fulfill(json=dict(points=points, observers=list(zip(KEYS, NAMES)),
                                       total=3274 if sampled else len(points), sampled=sampled,
                                       valid_for=None if hours == '0' else 3600))
        else:
            request.fallback()
    page.route('**/api/**', route)
    return state


def check_selection(page):
    visible = page.locator('.repeater-entry:visible')
    filters = page.locator('#repeaters-selection button')
    filters.first.focus()
    page.keyboard.press('Tab')
    expect(filters.nth(1)).to_be_focused()
    assert filters.nth(1).evaluate("el => getComputedStyle(el).outlineStyle === 'solid'")
    page.keyboard.press('Space')
    expect(visible).to_have_count(1)
    expect(filters.first).to_have_attribute('aria-pressed', 'false')
    filters.nth(2).click()
    expect(visible).to_have_count(2)
    filters.nth(1).click()
    expect(visible).to_have_count(1)
    filters.nth(2).click()
    expect(visible).to_have_count(0)
    expect(page.locator('#repeaters-selection-empty')).to_be_visible()
    filters.first.click()
    expect(visible).to_have_count(len(ITEMS))
    expect(filters.first).to_have_attribute('aria-pressed', 'true')


def check_refresh(page, state):
    filters = page.locator('#repeaters-selection button')
    rows = page.locator('.repeater-entry')
    status = page.locator('#repeaters-status')
    filters.nth(1).click()
    state['items'] = ITEMS[1:]
    page.evaluate('loadRepeaters()')
    expect(status).to_contain_text('4 Repeater')
    expect(page.locator('#repeaters-selection-empty')).to_be_visible()
    filters.first.click()
    state['list_error'] = True
    page.evaluate('loadRepeaters()')
    expect(status).to_contain_text('HTTP 503')
    expect(rows).to_have_count(4)
    state['list_error'] = False
    state['items'] = []
    page.evaluate('loadRepeaters()')
    expect(status).to_contain_text('Keine direkten Repeater-Empfänge')
    expect(rows).to_have_count(0)
    expect(page.locator('#repeaters-selection')).to_be_hidden()
    state['items'] = ITEMS
    pause = page.locator('#pause')
    pause.click()
    count = len(state['requests'])
    page.evaluate('loadRepeaters()')
    assert len(state['requests']) == count
    pause.click()
    expect(rows).to_have_count(len(ITEMS))


def run(browser, width, height, theme, screenshots):
    page = browser.new_page(viewport=dict(width=width, height=height),
                            color_scheme=theme, timezone_id='Europe/Berlin')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    route_page(page, [])
    state = install_repeater_api(page)
    page.clock.set_fixed_time(datetime.fromtimestamp(NOW, timezone.utc))
    page.goto('http://repeaters.test/')
    emit(page, [], 'snapshot')
    if page.locator('html').get_attribute('data-theme') != theme:
        page.locator('#theme-toggle').click()
    assert state['requests'] == []
    page.locator('#tab-repeaters').click()
    panel = page.locator('#panel-repeaters')
    rows = panel.locator('.repeater-entry')
    expect(rows).to_have_count(len(ITEMS))
    chart = rows.first.locator('.repeater-chart')
    expect(chart.locator('circle')).to_have_count(len(POINTS))
    expect(rows.first.locator('.repeater-observer').last).to_contain_text('Unzugeordnet')
    expect(rows.first.locator('.repeater-reading').last).to_have_text('RSSI —')
    expect(rows.first.locator('.signal-marker')).to_have_count(4)
    expect(rows.first.locator('.repeater-identity')).to_have_attribute('title', 'Empfangene Kennungen: aa, aaaa, aaaaaa')
    expect(rows.first.locator('.repeater-identity .muted')).to_have_text(FIRST_ID)
    expect(rows.nth(1).locator('.repeater-identity strong')).to_have_text(LONG_NAME)
    expect(rows.nth(2).locator('.repeater-identity strong')).to_have_text('[cc]')
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
    assert panel.evaluate("el => el.scrollWidth === el.clientWidth")
    assert page.locator('body').evaluate("el => getComputedStyle(el).display") == ('grid' if height <= 650 else 'flex')
    assert page.locator('.repeater-selection-controls').evaluate(
        'el => el.getBoundingClientRect().bottom <= document.getElementById("repeaters-results").getBoundingClientRect().top')
    height_visible = chart.evaluate("""el => {
        const panel = el.closest('#panel-repeaters').getBoundingClientRect();
        const chart = el.getBoundingClientRect();
        return Math.min(panel.bottom, chart.bottom) - chart.top;
    }""")
    assert height_visible > 100, height_visible
    if screenshots:
        page.mouse.move(0, 0)
        page.screenshot(path=screenshots / f'repeater-{width}x{height}-{theme}.png', animations='disabled')

    assert ('rf',) not in state['requests'] and ('trace',) not in state['requests']
    expect(rows.nth(1).locator('.repeater-evidence')).to_have_count(0)
    rf, trace = rows.first.locator('.repeater-evidence').all()
    rf.locator('summary').click()
    expect(rf).to_contain_text('Zuletzt gehört: unbekannt · SNR 0 dB')
    expect(rf).to_contain_text('Retained')
    expect(rf).to_contain_text('Bericht unvollständig')
    assert ('trace',) not in state['requests']
    trace.locator('summary').click()
    expect(trace).to_contain_text('Zum Gegenüber: Keine Messung')
    expect(trace).to_contain_text('Zum ausgewählten Repeater: SNR zuletzt -3 dB')
    page.evaluate('renderRepeaterResults()')
    assert state['requests'].count(('trace',)) == state['requests'].count(('rf',)) == 1
    if screenshots and height == 1080:
        rows.first.screenshot(path=screenshots / f'evidence-{theme}.png')
    trace.locator('summary').click()
    rf.locator('summary').click()
    query = page.locator('#repeater-query')
    scope = page.locator('#repeater-scope')
    visible = panel.locator('.repeater-entry:visible')
    query.fill('NORDSTADT')
    expect(visible).to_have_count(2)
    scope.select_option('multi')
    expect(visible).to_have_count(1)
    expect(visible).to_contain_text('2 bekannte Observer')
    expect(visible.get_by_text('Auf Karte anzeigen')).to_be_visible()
    scope.select_option('hop')
    expect(visible).to_have_count(1)
    expect(visible).to_contain_text(LONG_NAME)
    query.fill('AAaa')
    expect(visible).to_have_count(0)
    expect(page.locator('#repeaters-selection-empty')).to_contain_text('Keine Treffer')
    scope.select_option('key')
    expect(visible).to_have_count(1)
    page.evaluate('renderRepeaterResults()')
    expect(visible).to_have_count(1)
    page.locator('#repeater-reset').click()
    expect(visible).to_have_count(len(ITEMS))
    check_selection(page)
    period = rows.first.locator('.repeater-period')
    assert period.locator('option').evaluate_all('(options) => options.map(opt => opt.value)') == [
        '1', '3', '24', '168', '0', 'custom',
    ]
    for value in ['1', '3', '168', '0', '24']:
        period.select_option(value)
        page.wait_for_function('hours => repeaterViews.values().next().value.cache.has(hours)', arg=value)
        if value == '0':
            expect(rows.first.locator('.repeater-history > p').first).to_contain_text('3274 Messwerten')
            observer = rows.first.get_by_label('Observer im RSSI-Verlauf', exact=True)
            observer.select_option(index=1)
            expect(chart.locator('path')).to_have_count(1)
            expect(rows.first.locator('.repeater-history > p').first).to_contain_text('zeitlich verdichtet')
            expect(rows.first.locator('.repeater-history > p').first).not_to_contain_text('3274')
            observer.select_option(label='Alle Observer')
            expect(chart.locator('path')).to_have_count(2)
    point = chart.locator('.noise-point').first
    point.focus()
    tooltip = rows.first.locator('.repeater-tooltip')
    expect(tooltip).to_contain_text('Harz-West')
    point = chart.locator('.noise-point').last
    point.dispatch_event('pointerover')
    expect(tooltip).to_contain_text('Nordstadt')
    empty_period = rows.nth(2).locator('.repeater-period')
    empty_period.select_option('1')
    expect(rows.nth(2).locator('.repeater-history > p').first).to_contain_text('Keine RSSI-Messwerte')
    state['history_error'] = True
    empty_period.select_option('3')
    expect(rows.nth(2).locator('.repeater-history > p').first).to_contain_text('HTTP 503')
    state['history_error'] = False
    empty_period.select_option('168')
    expect(rows.nth(2).locator('.repeater-history > p').first).to_contain_text('Keine RSSI-Messwerte')
    if (width, height, theme) == (1366, 768, 'light'):
        check_refresh(page, state)
        rows.nth(2).get_by_text('Präfix untersuchen').click()
        expect(page.locator('#prefix-search')).to_have_value('cc')
    assert not errors, errors
    page.close()
    print(f'Repeater {width} × {height}, {theme}: passed', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots', type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                                    args=['--no-sandbox', '--disable-dev-shm-usage'])
        for width, height in VIEWPORTS:
            for theme in ['light', 'dark']:
                run(browser, width, height, theme, args.screenshots)
        browser.close()


if __name__ == '__main__':
    main()
