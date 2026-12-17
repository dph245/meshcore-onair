"""Offline browser regression for viewport loading, History cache and chart interaction."""
from datetime import datetime
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright

from browser_meshlive import NOW, route_page


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                                    args=['--no-sandbox', '--disable-dev-shm-usage'])
        page = browser.new_page(viewport={'width': 390, 'height': 844}, has_touch=True, timezone_id='Europe/Berlin')
        errors, requests = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        route_page(page, [])
        items = [dict(id=f'{i:04x}', name=f'Repeater {i:02d}', tokens=[f'{i:04x}'],
                      count=10, last_seen=NOW) for i in range(1, 25)]
        archive_start = NOW // 60 * 60 - 86400 * 30
        archive_end = archive_start + 60
        archived = dict(id='aabb', name='Alter Repeater', tokens=['aabb'], count=3, last_seen=archive_end + 1)

        def api(route):
            url = urlparse(route.request.url)
            if url.path == '/api/repeaters':
                assert parse_qs(url.query) == {'include_archived': ['true']}
                route.fulfill(json={'items': items, 'archived': [archived]})
            elif url.path == '/api/repeater-history':
                query = parse_qs(url.query)
                identity = query['identity'][0]
                hours = query.get('hours', [None])[0]
                assert query.get('compact') == ['true']
                requests.append((identity, hours))
                if identity == archived['id']:
                    points = [[archive_start, -82, 0], [archive_end, -95, 1], [archive_end + 1, -103, 2]]
                    if hours is None:
                        assert float(query['start'][0]) == archive_start
                        assert float(query['end'][0]) == archive_end
                        points = points[:1]
                    route.fulfill(json=dict(points=points,
                        observers=[['abcdef-east', 'Gleich'], ['abcdef-west', 'Gleich'], [None, None]],
                        total=len(points), sampled=False, valid_for=None))
                    return
                if identity == '0018':
                    route.fulfill(json=dict(points=[[NOW - 20, -91, 0], [NOW, -73, 1]],
                        observers=[['ab' * 32, 'Alt'], ['AB' * 32, 'Neu']],
                        total=2, sampled=False, has_more=False, valid_for=3600))
                    return
                offset = 100 if hours == '1' else 0
                route.fulfill(json=dict(points=[[NOW - 20 - offset, -91, 0], [NOW - offset, -73, 1]],
                    observers=[['abcdef-east', 'East'], ['abcdef-west', 'West']],
                    total=2, sampled=False, has_more=False, valid_for=3600))
            else:
                route.fallback()

        page.route('**/api/**', api)
        page.goto('http://repeaters.test/')
        assert not requests
        page.locator('#tab-repeaters').tap()
        rows = page.locator('.repeater-entry')
        expect(rows).to_have_count(24)
        rows.first.locator('.repeater-period').scroll_into_view_if_needed()
        chart = rows.first.locator('.repeater-chart')
        expect(chart).to_be_visible()
        assert ('0018', '24') not in requests
        assert len(requests) < len(items)
        expect(chart.locator('path')).to_have_count(2)
        expect(chart.locator('circle')).to_have_count(2)
        point = chart.locator('circle').first
        point.focus()
        expect(rows.first.locator('.repeater-history > p').last).to_contain_text('East [abcdef]')
        chart.locator('circle').last.dispatch_event('pointerover')
        expect(rows.first.locator('.repeater-history > p').last).to_contain_text('West [abcdef]')
        point.tap()
        expect(rows.first.locator('.repeater-history > p').last).to_contain_text('-91 dBm')

        rows.last.scroll_into_view_if_needed()
        expect(rows.last.locator('.repeater-chart')).to_be_visible()
        assert ('0018', '24') in requests
        mixed = rows.last.locator('.repeater-observer-filter')
        expect(mixed.locator('option')).to_have_count(2)
        mixed.select_option(label='Neu [' + 'AB' * 32 + ']')
        expect(rows.last.locator('.repeater-chart circle')).to_have_count(2)
        expect(rows.last.locator('.repeater-chart path')).to_have_count(1)
        page.get_by_role('button', name='Repeater 01', exact=True).tap()
        expect(page.locator('.repeater-entry:visible')).to_have_count(1)
        page.evaluate("window.saved = document.querySelector('.repeater-chart')")
        page.locator('#tab-live').tap()
        page.locator('#tab-repeaters').tap()
        rows.first.locator('.repeater-period').scroll_into_view_if_needed()
        page.evaluate('loadRepeaters()')
        assert requests.count(('0001', '24')) == 1
        assert page.evaluate("saved === document.querySelector('.repeater-chart')")

        hours = rows.first.locator('.repeater-period')
        hours.select_option('1')
        page.wait_for_function("repeaterViews.get('0001').cache.has('1')")
        assert requests.count(('0001', '1')) == 1
        hours.select_option('24')
        hours.select_option('1')
        assert requests.count(('0001', '24')) == 1
        assert requests.count(('0001', '1')) == 1

        # When only the time window expires, reload while keeping identical SVG nodes.
        page.evaluate("""() => {
            window.saved = document.querySelector('.repeater-chart');
            repeaterViews.get('0001').cache.get('1').expires = 0;
        }""")
        page.evaluate('loadRepeaters()')
        page.wait_for_function("!repeaterViews.get('0001').loading")
        assert requests.count(('0001', '1')) == 2
        assert page.evaluate("saved === document.querySelector('.repeater-chart')")
        items[0]['count'] += 1
        page.evaluate('loadRepeaters()')
        page.wait_for_function("repeaterViews.get('0001').item.count === 11 && !repeaterViews.get('0001').loading")
        assert requests.count(('0001', '1')) == 3
        assert page.evaluate("saved === document.querySelector('.repeater-chart')")

        # Even a late response that ignores abort cannot replace a newer period.
        page.evaluate("""() => {
            const fetchReal = window.fetch;
            window.fetch = (url, options) => {
                if (!url.includes('/api/repeater-history?') || !url.includes('hours=168')) {
                    return fetchReal(url, options);
                }
                window.staleHistorySignal = options.signal;
                return new Promise(resolve => {
                    window.finishStaleHistory = () => resolve(new Response(JSON.stringify({
                        points: [[1, -1, 0]], observers: [[null, null]], total: 1, valid_for: null,
                    })));
                });
            };
        }""")
        hours.select_option('168')
        page.wait_for_function('typeof window.finishStaleHistory === "function"')
        hours.select_option('0')
        page.wait_for_function("repeaterViews.get('0001').cache.has('0')")
        assert page.evaluate("""async () => {
            const view = repeaterViews.get('0001');
            finishStaleHistory();
            await new Promise(resolve => setTimeout(resolve, 0));
            return staleHistorySignal.aborted && !view.cache.has('168') && view.displayed.items.length === 2;
        }""")

        assert not any(identity == archived['id'] for identity, _ in requests)
        picker = page.get_by_label('Archivierter Repeater')
        picker.select_option(archived['id'])
        row = page.locator('.repeater-entry:visible')
        expect(row).to_have_count(1)
        expect(row).to_contain_text('Archiv · seit mindestens 8 Stunden ohne Empfang')
        period = row.get_by_label('RSSI-Verlauf · Zeitraum')
        expect(period).to_have_value('0')
        period.scroll_into_view_if_needed()
        points = row.locator('.repeater-chart circle')
        observer = row.get_by_label('Observer im RSSI-Verlauf', exact=True)
        expect(points).to_have_count(3)
        observer.select_option(label='Gleich [abcdef-east]')
        expect(points).to_have_count(1)
        assert '-82 dBm' in points.first.get_attribute('aria-label')
        observer.select_option(label='Gleich [abcdef-west]')
        expect(points).to_have_count(1)
        assert '-95 dBm' in points.first.get_attribute('aria-label')
        observer.select_option(label='Unzugeordnet (ohne Observer-ID)')
        expect(points).to_have_count(1)
        assert '-103 dBm' in points.first.get_attribute('aria-label')
        assert requests.count((archived['id'], '0')) == 1
        period.select_option('custom')
        start = row.get_by_label('Von (einschließlich)')
        end = row.get_by_label('Bis (ausschließlich)')
        local_value = lambda t: datetime.fromtimestamp(t, ZoneInfo('Europe/Berlin')).strftime('%Y-%m-%dT%H:%M')
        start.fill(local_value(archive_start))
        end.fill(local_value(archive_start))
        row.get_by_role('button', name='Anwenden').tap()
        assert end.evaluate('(field) => !field.validity.valid')
        assert (archived['id'], None) not in requests
        end.fill(local_value(archive_end))
        row.get_by_role('button', name='Anwenden').tap()
        expect(row.locator('.repeater-history > p').first).to_contain_text('Keine RSSI-Messwerte für diesen Observer')
        expect(points).to_have_count(0)
        observer.select_option(label='Alle Observer')
        expect(points).to_have_count(1)
        assert '-82 dBm' in points.first.get_attribute('aria-label')
        assert row.locator('.repeater-range').evaluate('(form) => form.scrollWidth <= form.clientWidth')
        period.select_option('0')
        expect(points).to_have_count(3)
        period.select_option('custom')
        expect(points).to_have_count(1)
        assert requests.count((archived['id'], None)) == 1
        page.get_by_role('button', name='Repeater 01', exact=True).tap()
        expect(picker).to_have_value('')
        expect(row).to_contain_text('Repeater 01')
        assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
        assert not errors, errors
        browser.close()
    print('Repeater History: lazy loading, cache, expiry, refresh and mobile interaction passed')


if __name__ == '__main__':
    main()
