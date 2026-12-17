"""Mobile Mesh Live with SQLite, real Leaflet, offline tiles and controlled deltas."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_meshlive import NODES, TILE, packet
from onair_web import app
from test_assets import request
from test_mobile_archive import make_archive

URL = 'https://onair.test'
PROBE = """
window.lines = [];
window.frames = [];
const clear = CanvasRenderingContext2D.prototype.clearRect;
CanvasRenderingContext2D.prototype.clearRect = function(...args) {
  if (this.canvas.classList.contains('mesh-trails')) window.frames.push(performance.now());
  return clear.apply(this, args);
};
const move = CanvasRenderingContext2D.prototype.moveTo;
const line = CanvasRenderingContext2D.prototype.lineTo;
CanvasRenderingContext2D.prototype.moveTo = function(x, y) {
  if (this.canvas.classList.contains('mesh-trails')) this.start = [x, y];
  return move.call(this, x, y);
};
CanvasRenderingContext2D.prototype.lineTo = function(x, y) {
  if (this.canvas.classList.contains('mesh-trails') && !this.getLineDash().length)
    window.mid = [(this.start[0] + x)/2, (this.start[1] + y)/2];
  return line.call(this, x, y);
};
const stroke = CanvasRenderingContext2D.prototype.stroke;
CanvasRenderingContext2D.prototype.stroke = function(...args) {
  if (this.canvas.classList.contains('mesh-trails')) window.lines.push(this.getLineDash().length);
  return stroke.apply(this, args);
};
"""


def exercise(browser, worker, width, theme):
    page = browser.new_page(viewport=dict(width=width, height=740), has_touch=True, is_mobile=True,
                            color_scheme=theme, device_scale_factor=2)
    page.set_default_timeout(5000)
    sockets, errors = [], []
    page.add_init_script(PROBE)
    page.on('pageerror', lambda error: errors.append(error.stack))
    page.route_web_socket('**/ws?stream=delta', lambda route: sockets.append(route))
    page.route_web_socket('**/ws?stream=signal', lambda _: None)

    def serve(route):
        parts = urlsplit(route.request.url)
        if parts.hostname == 'tile.openstreetmap.org':
            route.fulfill(content_type='image/png', body=TILE)
            return
        assert parts.hostname == 'onair.test'
        code, headers, body = worker.submit(asyncio.run, request(app, route.request.url)).result(timeout=8)
        route.fulfill(status=code, headers=headers, body=body)

    def send(seq, snapshot=False, revision=1):
        p = packet(seq)
        status = dict(public_view_revision=revision, connected=True, max_receptions=50)
        frame = dict(type='delta', seq=seq, status=status, receptions=[p])
        if snapshot:
            frame = dict(type='snapshot', seq=seq, status=status, groups=[
                dict(id=p['group_id'], count=1, latest=p, receptions=[p])])
        sockets[-1].send(json.dumps(frame))

    page.route('**/*', serve)
    page.goto(URL + '/mobile/meshlive')
    expect(page.locator('#mesh-tab')).to_have_attribute('aria-current', 'page')
    send(1, True)
    count = page.locator('.mesh-count')
    expect(count).to_have_text('4 Nodes · 0 aktiv')
    assert not page.evaluate('lines.length')
    page.evaluate('frames.length=0')
    send(2)
    page.wait_for_function('lines.includes(0) && lines.includes(2)')
    expect(count).to_have_text('4 Nodes · 2 aktiv')
    page.wait_for_timeout(740)
    page.screenshot(path=f'/tmp/onair-mesh-{width}-{theme}.png')
    normal = page.evaluate('frames.filter(t => t - frames[0] < 700).length')
    box = page.locator('.mesh-trails').bounding_box()
    x, y = page.evaluate('mid')
    page.touchscreen.tap(box['x'] + x, box['y'] + y)
    sheet = page.locator('dialog')
    expect(sheet).to_have_attribute('aria-label', 'Empfang')
    expect(sheet.locator('.packet-record')).to_have_attribute('open', '')
    sheet.locator('.sheet-close').tap()
    page.get_by_text('Pakete', exact=True).tap()
    expect(sheet.locator('.packet-record')).to_have_count(1)
    sheet.locator('.sheet-close').tap()
    page.locator('.mesh-pause').tap()
    page.evaluate('lines.length=0')
    send(3)
    page.wait_for_timeout(180)
    assert not page.evaluate('lines.length')
    page.locator('.mesh-pause').tap()
    page.get_by_text('Anzeige', exact=True).tap()
    sheet.locator('input').nth(1).uncheck()
    sheet.locator('input').nth(2).check()
    sheet.locator('.sheet-close').tap()
    assert page.locator('.mesh-trails').evaluate('el => el.width === el.clientWidth')
    page.evaluate('frames.length=0')
    send(4)
    page.wait_for_function('lines.length > 0')
    page.wait_for_timeout(740)
    eco = page.evaluate('frames.filter(t => t - frames[0] < 700).length')
    print(f'{width} {theme}: 700 ms, normal {normal}, eco {eco}', flush=True)
    assert 0 < eco <= 9
    assert not page.evaluate('lines.includes(2)')
    page.evaluate("""Object.defineProperty(document,'hidden',{configurable:true,value:true});
      document.dispatchEvent(new Event('visibilitychange')); lines.length=0""")
    page.wait_for_timeout(200)
    assert not page.evaluate('lines.length')
    page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
    for _ in range(60):
        if len(sockets) == 2:
            break
        page.wait_for_timeout(50)
    assert len(sockets) == 2
    send(5, True)
    expect(count).to_have_text('4 Nodes · 0 aktiv')
    assert not page.evaluate('lines.length')
    send(6)
    page.wait_for_function('lines.length > 0')
    send(7, True, 2)
    expect(count).to_have_text('4 Nodes · 0 aktiv')
    expect(page.get_by_text('Pakete', exact=True)).to_be_disabled()
    page.locator('#live-tab').tap()
    expect(page.locator('.packet-pause')).to_be_visible()
    assert len(sockets) == 3
    send(8, True, 2)
    expect(page.locator('.packet-card')).to_have_count(1)
    page.locator('#mesh-tab').tap()
    expect(count).to_be_visible()
    assert len(sockets) == 4
    send(9, True, 2)
    expect(count).to_have_text('4 Nodes · 0 aktiv')
    page.locator('#channels-tab').tap()
    expect(page.locator('.channel-row').first).to_be_visible()
    expect(page.locator('.mesh-trails')).to_have_count(0)
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(1) as worker, sync_playwright() as pw:
        archive = make_archive(folder)
        with archive.connect() as db, db:
            db.executemany('''INSERT INTO nodes(public_key,name,node_type,latitude,longitude,
                advert_time,first_seen,last_seen,position_time) VALUES(:public_key,:name,:node_type,
                :latitude,:longitude,:advert_time,:first_seen,:last_seen,:position_time)''', NODES)
        with patch.object(app.state, 'archive', archive, create=True):
            browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
            for width in (320, 393, 430):
                for theme in ('light', 'dark'):
                    exercise(browser, worker, width, theme)
                    print(width, theme, 'OK', flush=True)
            browser.close()
