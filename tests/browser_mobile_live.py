"""Sequenced Mobile live updates against the real archive API in touch Chromium."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime
import json
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error, expect, sync_playwright

from browser_mobile_archive import OUTPUT, URL
from onair_channels import PUBLIC_KEY
from onair_web import app
from test_assets import request
from test_mobile_archive import HIDDEN, ignored, make_archive, put, reception


def exercise(browser, worker, archive):
    page = browser.new_page(viewport={'width': 393, 'height': 852}, is_mobile=True, has_touch=True)
    sockets, calls, errors = [], [], []
    hold = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route_web_socket('**/ws?stream=signal', lambda route: sockets.append(route))

    def respond(route):
        parts = urlsplit(route.request.url)
        live = parse_qs(parts.query).get('live') == ['true']
        if parts.path.startswith('/api/'):
            calls.append((parts.path, live))
        target = parts.path + (f'?{parts.query}' if parts.query else '')
        code, headers, body = worker.submit(asyncio.run, request(app, target)).result(timeout=8)
        if hold and live and parts.path == '/api/archive/messages':
            hold.append((route, code, headers, body))
        else:
            route.fulfill(status=code, headers=headers, body=body)

    def wait_for_calls(count):
        for _ in range(120):
            if len(calls) >= count:
                return
            page.wait_for_timeout(50)
        raise AssertionError(f'{len(calls)} < {count} requests')

    def connect_number(count):
        for _ in range(100):
            if len(sockets) == count:
                return
            page.wait_for_timeout(50)
        raise AssertionError(f'{len(sockets)} sockets, expected {count}')

    previous_saved = 0
    marker_versions = {}

    def frame(seq, *, saved=0, rows=(), revision=0, snapshot=False, connected=True):
        nonlocal previous_saved
        payload = {
            'seq': seq, 'type': 'snapshot' if snapshot else 'delta',
            'status': {'connected': connected, 'archive_error': False,
                       'public_view_revision': revision, 'public_policy_revision': str(revision)},
            'channels': {
                row['decoded']['group_channel']: [marker_versions.setdefault(row['number'], seq),
                                                  datetime.fromisoformat(row['received_at']).timestamp(), False]
                for row in rows
            },
        }
        if not snapshot:
            payload['committed'] = saved != previous_saved
        previous_saved = saved
        sockets[-1].send(json.dumps(payload))

    page.route(URL + '/**', respond)
    page.goto(URL + '/mobile')
    connect_number(1)
    badge = page.locator('#connection')
    expect(badge).to_have_text('Verbinden …')
    frame(0, snapshot=True, connected=False)
    expect(badge).to_have_text('MQTT getrennt')
    channel = page.locator('.channel-row').filter(has_text='Public')
    expect(channel.locator('time')).to_have_attribute('datetime', reception(39)['received_at'].replace('+00:00', '.000Z'))
    frame(1)
    expect(badge).to_have_text('Live')
    channel.tap()

    screen = page.locator('#screen')
    rows = page.locator('.message-row')
    expect(rows).to_have_count(30)
    assert screen.evaluate('s => s.scrollHeight - s.clientHeight - s.scrollTop <= 1')
    expect(rows.last).to_contain_text('Fenster')
    rows.last.evaluate('row => window.firstLiveRow = row')

    late = reception(50, 'Mira: Fenster', hops='bc')
    before = len(calls)
    frame(2, rows=[late])
    wait_for_calls(before + 1)
    expect(rows.last).to_contain_text('1 Empfang')
    put(archive, [late])
    frame(3, saved=1)
    expect(rows.last).to_contain_text('2 Empfänge')
    assert rows.last.evaluate('row => row === window.firstLiveRow')
    expect(rows).to_have_count(30)
    before = len(calls)
    frame(3, saved=1, rows=[late])
    frame(4, saved=1, rows=[late])
    page.wait_for_timeout(1500)
    assert len(calls) == before

    newest = reception(51, 'Mira: Neu am Ende')
    put(archive, [newest])
    frame(5, saved=2, rows=[newest])
    expect(rows.last).to_contain_text('Neu am Ende')
    assert screen.evaluate('s => s.scrollHeight - s.clientHeight - s.scrollTop <= 1')
    expect(page.locator('#new-messages')).to_be_hidden()
    screen.evaluate('s => s.scrollTop = 350')
    old_scroll = screen.evaluate('s => s.scrollTop')
    two = [reception(52, 'Mira: Neue A'), reception(53, 'Mira: Neue B')]
    before = len(calls)
    put(archive, two)
    frame(6, saved=4, rows=two[:1])
    frame(7, saved=4, rows=two[1:])
    expect(rows.last).to_contain_text('Neue B')
    expect(page.locator('#new-messages')).to_be_visible()
    assert len(calls) == before + 1
    assert abs(screen.evaluate('s => s.scrollTop') - old_scroll) <= 1
    page.screenshot(path=OUTPUT / 'live-new-messages.png')
    page.locator('#new-messages').tap()
    assert screen.evaluate('s => s.scrollHeight - s.clientHeight - s.scrollTop <= 1')

    rows.filter(has_text='Fenster').locator('button').tap()
    receipts = page.locator('.reception')
    expect(receipts).to_have_count(2)
    receipts.first.evaluate('row => window.firstReceipt = row')
    page.set_viewport_size({'width': 393, 'height': 520})
    screen.evaluate('s => s.scrollTop = Math.min(220, s.scrollHeight - s.clientHeight)')
    detail_scroll = screen.evaluate('s => s.scrollTop')
    assert detail_scroll > 0
    later = reception(60, 'Mira: Fenster', observer=HIDDEN, hops='de')
    before = len(calls)
    frame(8, saved=4, rows=[later])
    wait_for_calls(before + 1)
    assert not any(path.endswith('/receptions') for path, _ in calls[before:])
    put(archive, [later])
    frame(9, saved=5)
    expect(receipts).to_have_count(3)
    assert receipts.first.evaluate('row => row === window.firstReceipt')
    assert abs(screen.evaluate('s => s.scrollTop') - detail_scroll) <= 1
    assert calls[-1][0].endswith('/receptions') and calls[-1][1]

    # A new HTTP response carrying the old policy must not repaint the open detail view.
    hold.append(True)
    hidden = reception(61, 'Mira: Fenster', observer=HIDDEN, hops='ef')
    put(archive, [hidden])
    before = len(calls)
    frame(10, saved=6, rows=[hidden])
    wait_for_calls(before + 1)
    assert len(hold) == 2
    ignored(archive)
    frame(11, saved=6, revision=1, snapshot=True)
    expect(receipts).to_have_count(2)
    _, (route, code, headers, body) = hold
    hold.clear()
    with suppress(Error):
        route.fulfill(status=code, headers=headers, body=body)
    expect(receipts).to_have_count(2)

    # Drop a sequence. Reconnect with a restarted sequence and recover a missed commit.
    frame(13, saved=6, revision=1)
    connect_number(2)
    expect(badge).to_have_text('Verbinden …')
    missed = reception(62, 'Mira: Fenster', hops='bcedbcbcee')
    put(archive, [missed])
    frame(0, saved=7, revision=1, snapshot=True)
    expect(receipts).to_have_count(3)
    expect(badge).to_have_text('Live')
    sockets[-1].close()
    expect(badge).to_have_text('Getrennt')
    connect_number(3)
    frame(0, saved=7, revision=1, snapshot=True)
    expect(badge).to_have_text('Live')

    # The server's old channel markers have expired. Several writer batches
    # can still arrive during snapshot catch-up, including unrelated rows.
    sockets[-1].close()
    expect(badge).to_have_text('Getrennt')
    connect_number(4)
    before = len(calls)
    frame(0, saved=7, revision=1, snapshot=True)
    wait_for_calls(before + 1)
    frame(1, saved=8, revision=1)
    wait_for_calls(before + 2)
    delayed = reception(63, 'Mira: Fenster', hops='bcedbcbcee')
    put(archive, [delayed])
    frame(2, saved=9, revision=1)
    wait_for_calls(before + 3)
    expect(receipts).to_have_count(4)

    page.evaluate("""() => {
        Object.defineProperty(document, 'hidden', { configurable: true, value: true });
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    expect(badge).to_have_text('Pausiert')
    before = len(calls)
    missed = reception(64, 'Mira: Im Hintergrund')
    put(archive, [missed])
    page.wait_for_timeout(1500)
    assert len(calls) == before
    page.evaluate("""() => {
        delete document.hidden;
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    connect_number(5)
    frame(0, saved=10, revision=1, snapshot=True)
    expect(badge).to_have_text('Live')
    page.get_by_role('button', name='Zurück').tap()
    expect(rows.last).to_contain_text('Im Hintergrund')
    expect(rows.filter(has_text='Fenster')).to_contain_text('4 Empfänge')
    page.get_by_role('button', name='Kanäle').tap()
    expect(channel.locator('time')).to_have_attribute(
        'datetime', missed['received_at'].replace('+00:00', '.000Z'))
    channel.tap()
    newest = reception(65, 'Mira: Zur Kanalliste')
    put(archive, [newest])
    frame(1, saved=11, rows=[newest], revision=1)
    expect(rows.last).to_contain_text('Zur Kanalliste')
    page.evaluate('''() => {
        const now = performance.now.bind(performance);
        performance.now = () => now() + 36000;
    }''')
    page.get_by_role('button', name='Kanäle').tap()
    expect(channel.locator('time')).to_have_attribute(
        'datetime', newest['received_at'].replace('+00:00', '.000Z'))

    channel.tap()
    page.locator('.message').filter(has_text='Fenster').tap()
    entry = page.get_by_role('button', name='Topologie und Empfangszeiten')
    entry.tap()
    events = page.locator('.topology-timeline button')
    expect(events).to_have_count(4)
    events.last.tap()
    expect(events.last).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('.topology-sequence:visible')).to_contain_text(
        'Nord → Süd → Nord → Nord → EE (unbekannt)')
    expect(page.locator('.topology-edge.highlighted')).to_have_count(6)
    with archive.connect() as db, db:
        db.execute('INSERT INTO repeater_admin(public_key,ignored) VALUES(?,1)', ('ee' * 32,))
    frame(2, saved=11, revision=2)
    expect(events).to_have_count(2)
    expect(page.locator('.topology-station').filter(has_text='EE')).to_have_count(0)
    expect(page.get_by_role('button', name='Alle Pfade')).to_have_attribute('aria-pressed', 'true')
    page.get_by_role('button', name='Zurück').tap()
    expect(entry).to_be_focused()
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with (tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright,
          ThreadPoolExecutor(max_workers=1) as worker):
        archive = make_archive(folder)
        with archive.connect() as db, db:
            db.executemany('''INSERT INTO nodes(public_key,name,advert_time,first_seen,last_seen,node_type)
                VALUES(?,?,0,0,0,2)''', [('bc' * 32, 'Nord'), ('ed' * 32, 'Süd')])
        put(archive, [reception(i, f'Mira: Nachrichtenarchiv {i}') for i in range(39)]
            + [reception(39, 'Mira: Fenster')])
        with (patch.object(app.state, 'archive', archive, create=True),
              patch('onair_channels.CHANNELS', {'Public': PUBLIC_KEY, '#Leer': PUBLIC_KEY})):
            browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                                                  args=['--no-sandbox', '--disable-dev-shm-usage'])
            exercise(browser, worker, archive)
            print('Mobile live: OK', flush=True)
            browser.close()
