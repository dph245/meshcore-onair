"""Offline regression for combined Live filters and reception details."""
import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from browser_meshlive import KEYS, emit, packet, route_page


def run(browser, screenshots):
    page = browser.new_page(viewport=dict(width=1440, height=900), color_scheme='dark')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    route_page(page, [])
    page.goto('http://live.test/')
    group = 'AB349CC01A12'
    east = packet(1, ['aa', 'bc'], hash_value=group)
    west = dict(packet(2, ['aa', 'dd'], observer=3, hash_value=group), snr=0, rssi=-98)
    for reception in (east, west):
        reception['decoded']['group_text'] = 'Guten Morgen aus dem Harz!'
    direct = packet(3, [])
    direct['decoded'].update(route_type=2, route_name='DIRECT', payload_name='ACK',
                             payload_type=3, payload_summary='Bestätigung', group_text=None, group_channel=None)
    emit(page, [east, west, direct], 'snapshot')
    rows = page.locator('#packets .packet')
    query = page.locator('#live-search')
    reset = page.locator('#live-filter-reset')
    page.locator('#live-type').select_option('ACK')
    expect(rows).to_have_count(1)
    page.locator('#live-route').select_option('FLOOD')
    expect(rows).to_have_count(0)
    reset.click()
    query.fill('HARZ')
    expect(rows).to_have_count(1)
    page.locator('#live-observer').select_option(KEYS[2])
    page.locator('#live-repeater').fill('dd')
    expect(rows).to_have_count(0)
    reset.click()
    query.fill('ab349c')
    rows.locator('.expand').click()
    summary = page.locator('.live-group-info')
    expect(summary).to_contain_text('2 bekannte Observer')
    expect(summary).to_contain_text('Bester SNR: 8 dB')
    if screenshots:
        screenshots.mkdir(exist_ok=True, parents=True)
        for theme in ['dark', 'light']:
            if page.locator('html').get_attribute('data-theme') != theme:
                page.locator('#theme-toggle').click()
            page.screenshot(path=screenshots / f'live-{theme}.png')
    page.locator('#pause').click()
    page.locator('.reception button').last.click()
    expect(page.locator('#live-observer')).to_have_value(KEYS[3])
    expect(summary).to_contain_text('Bester SNR: 0 dB')
    expect(page.locator('#packets .reception')).to_have_count(1)
    reset.click()
    expect(rows).to_have_count(2)
    expect(page.locator('#packets .reception')).to_have_count(2)
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots', type=Path)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        run(browser, parser.parse_args().screenshots)
        browser.close()
    print('Live filters, matching receptions, observer selection and pause passed')
