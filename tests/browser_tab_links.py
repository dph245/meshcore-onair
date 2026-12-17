"""Desktop entry points and same-document history with offline API fixtures."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from browser_meshlive import ROOT as REPO
from browser_responsive import fixtures


class DesktopHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/raw':
            self.path = '/static/index.html'
        if not self.path.startswith('/static/'):
            self.send_error(404)
            return
        self.path = self.path.removeprefix('/static')
        super().do_GET()

    def log_message(self, *args):
        pass


def main():
    handler = partial(DesktopHandler, directory=REPO / 'static')
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f'http://127.0.0.1:{server.server_port}'
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        page = browser.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        fixtures(page)
        page.goto(origin)
        selected = page.locator('[role=tab][aria-selected=true]')
        expect(selected).to_have_id('tab-live')
        links = page.locator('[role=tab]').evaluate_all('tabs => tabs.map(tab => tab.pathname)')
        assert len(set(links)) == 19
        for path in links:
            page.goto(origin + path)
            expect(selected).to_have_id('tab-' + path[1:])
            expect(page.locator('#panel-' + path[1:])).to_be_visible()
            assert not errors, (path, errors)
        page.goto(origin)
        page.evaluate('window.samePage = true')
        page.click('#tab-raw')
        expect(page).to_have_url(origin + '/raw')
        page.click('#tab-channels')
        page.click('#tab-channels')
        page.go_back()
        expect(selected).to_have_id('tab-raw')
        page.go_back()
        expect(selected).to_have_id('tab-live')
        page.go_forward()
        page.go_forward()
        expect(selected).to_have_id('tab-channels')
        assert page.evaluate('window.samePage')
        page.reload()
        expect(selected).to_have_id('tab-channels')
        page.locator('#tab-channels').press('ArrowLeft')
        expect(page).to_have_url(origin + '/repeaters')
        page.locator('#tab-repeaters').press('Home')
        expect(page).to_have_url(origin + '/live')
        with page.context.expect_page(timeout=5000) as popup:
            page.locator('#tab-raw').click(modifiers=['Control'])
        expect(popup.value).to_have_url(origin + '/raw')
        expect(popup.value.locator('#tab-raw')).to_have_attribute('aria-selected', 'true')
        expect(selected).to_have_id('tab-live')
        server.shutdown()
        assert not errors, errors
        browser.close()
        print('19 direct links, history, reload, keyboard and new tab passed')


if __name__ == '__main__':
    main()
