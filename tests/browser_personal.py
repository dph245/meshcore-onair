"""Personalization in an isolated Chromium profile with offline fixtures."""
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_meshlive import ROOT, emit, packet
from browser_responsive import fixtures

URL = 'https://personal.test'


def exercise(browser):
    page = browser.new_page(viewport=dict(width=1280, height=800), has_touch=True, service_workers='block')
    page.set_default_timeout(5000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    fixtures(page)
    page.route(URL + '/mobile', lambda r: r.fulfill(path=ROOT / 'static/mobile/index.html'))
    page.route(URL + '/mobile/*', lambda r: r.fulfill(path=ROOT / 'static/mobile/index.html'))
    page.route('**/api/channels', lambda r: r.fulfill(json={'channels': ['Public', '#Süd / 1']}))
    page.route('**/api/archive', lambda r: r.fulfill(json={'items': []}))
    loc = page.locator
    menu = loc('#personal-open')
    name = page.get_by_label('Filtername', exact=True)

    def save(label):
        name.fill(label)
        page.get_by_text('Filter speichern', exact=True).click()
        expect(page.get_by_text('Filter gespeichert.', exact=True)).to_be_visible()

    page.goto(URL)
    emit(page, [packet(1)], 'snapshot')
    loc('#live-search').fill('Test')
    loc('#live-observer').select_option(index=1)
    observer = loc('#live-observer').input_value()
    menu.click()
    loc('#personal-toggle').click()
    loc('#personal-close').click()
    loc('#tab-live').press('ArrowRight')
    expect(menu).to_have_text('☆')
    loc('#tab-raw').press('ArrowLeft')
    expect(menu).to_have_text('★')
    menu.click()
    loc('#personal-start select').select_option('/dashboard')
    save('Live West')
    loc('#personal').screenshot(path='/tmp/onair16-desktop.png')
    page.goto(URL)
    expect(page).to_have_url(URL + '/dashboard')
    menu.click()
    loc('#personal-list a').click()
    expect(page).to_have_url(URL + '/live')
    menu.click()
    page.get_by_text('Live West', exact=True).click()
    expect(loc('#live-search')).to_have_value('Test')
    expect(loc('#live-observer')).to_have_value(observer)
    menu.click()
    page.get_by_label('Live West löschen').click()
    loc('#personal-list button').click()
    expect(loc('#personal-list a')).to_have_count(0)
    loc('#personal-close').click()
    loc('#tab-archive').click()
    loc('#archive-search [name=q]').fill('Berg')
    loc('[data-hours="6"]').first.click()
    menu.click()
    save('Letzte Stunden')
    page.reload()
    menu.click()
    with page.expect_request('**/api/archive?*') as pending:
        page.get_by_text('Letzte Stunden', exact=True).click()
    params = parse_qs(urlsplit(pending.value.url).query)
    assert params['q'] == ['Berg'] and float(params['until'][0]) - float(params['since'][0]) == 21600

    for tab, query, scope, value in [
        ('repeaters', 'repeater-query', 'repeater-scope', 'key'),
        ('observer-status', 'observer-search', 'observer-profile', 'aged'),
    ]:
        loc('#tab-' + tab).click()
        loc('#' + query).fill('West')
        loc('#' + scope).select_option(value)
        menu.click()
        save('Auswahl')
        page.reload()
        menu.click()
        loc('.presets').get_by_text('Auswahl', exact=True).click()
        expect(loc('#' + query)).to_have_value('West')
        expect(loc('#' + scope)).to_have_value(value)
    loc('#tab-channels').click()
    loc('.ch-channel').last.click()
    menu.click()
    loc('#personal-toggle').click()
    expect(loc('#personal-list a')).to_contain_text('Süd / 1')
    loc('#personal-close').click()
    loc('#tab-raw').click()
    menu.click()
    loc('#personal-list a').click()
    expect(loc('#ch-title')).to_contain_text('Süd / 1')
    page.set_viewport_size(dict(width=320, height=568))
    page.goto(URL + '/live')
    menu.tap()
    expect(page.get_by_text('Live West', exact=True)).to_have_count(0)
    assert loc('#personal').evaluate('d => d.scrollWidth <= d.clientWidth')
    page.goto(URL + '/mobile')
    expect(loc('.channel-row')).to_have_count(2)
    loc('.channel-star').last.tap()
    page.reload()
    expect(loc('.channel-row').first).to_contain_text('Süd')
    loc('#more-tab').tap()
    loc('.menu-link').tap()
    loc('.preferences select').select_option('/mobile/archive')
    page.goto(URL + '/mobile')
    expect(page).to_have_url(URL + '/mobile/archive')
    loc('.reception-search input').fill('Süd')
    page.get_by_text('Filter', exact=True).tap()
    loc('dialog select').first.select_option('24')
    loc('dialog summary').tap()
    save('Mobil')
    page.screenshot(path='/tmp/onair16-mobile.png')
    assert loc('dialog').evaluate('d => d.scrollWidth <= d.clientWidth')
    page.reload()
    page.get_by_text('Filter', exact=True).tap()
    loc('dialog summary').tap()
    with page.expect_request('**/api/archive?*') as pending:
        page.get_by_text('Mobil', exact=True).tap()
    params = parse_qs(urlsplit(pending.value.url).query)
    assert params['q'] == ['Süd'] and float(params['until'][0]) - float(params['since'][0]) == 86400
    page.goto(URL + '/mobile/live')
    loc('.packet-filter').tap()
    loc('dialog input[type=search]').fill('Kanal')
    loc('dialog summary').tap()
    save('Live mobil')
    page.reload()
    loc('.packet-filter').tap()
    loc('dialog summary').tap()
    page.get_by_text('Live mobil', exact=True).tap()
    loc('.packet-filter').tap()
    expect(loc('dialog input[type=search]')).to_have_value('Kanal')
    page.goto(URL + '/mobile/channels')
    loc('.channel-star').first.tap()
    expect(loc('.channel-row').first).to_contain_text('Public')
    page.goto(URL)
    expect(page).to_have_url(URL + '/dashboard')
    page.evaluate('''() => {
      localStorage.setItem('onair-desktop-v1-start', JSON.stringify('https://invalid.test'));
      localStorage.setItem('onair-desktop-v1-favorites', '{');
      localStorage.setItem('onair-desktop-v1-filters-live', '[null,3]');
    }''')
    page.goto(URL)
    expect(loc('#panel-live')).to_be_visible()
    menu.tap()
    expect(loc('#personal-list a')).to_have_count(0)
    page.add_init_script("Object.defineProperty(window, 'localStorage', {get(){throw Error('disabled')}})")
    page.goto(URL)
    menu.tap()
    loc('#personal-toggle').tap()
    expect(loc('#personal-status')).to_contain_text('nur bis zum Neuladen')
    expect(loc('#personal-list a')).to_have_count(1)
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        exercise(browser)
        print('Desktop and mobile personalization OK')
        browser.close()
