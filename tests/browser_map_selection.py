"""Offline real-Leaflet checks for selective links; no server, MQTT or production DB."""
from copy import deepcopy
from math import sin, cos
from playwright.sync_api import sync_playwright, expect
from browser_meshlive import route_page, NODES, packet, emit

KEYS = [prefix.ljust(64, '0') for prefix in ['dd4c41a1', 'dd4c42d1', 'dd4c43b1', 'eeeeffff']]
NAMES = ['Funkfeuer Bridge 02', 'Funkfeuer Ampleben', 'Früherer Kandidat <test>', 'Fernstation']
NODES = [dict(deepcopy(node), public_key=KEYS[i], name=NAMES[i]) for i, node in enumerate(NODES)]
NODES[3].update(latitude=-33.9, longitude=151.2)
DIRECTORY = [dict(public_key=n['public_key'], name=n['name']) for n in NODES]
DIRECTORY += [dict(public_key='dd4c44c1'.ljust(64, '0'), name='Ohne Position', unavailable='Keine bekannte Kartenposition')]
LINKS = dict(nodes=[[n['public_key'], n['name']] for n in NODES],
             links=[[0, 1, 10, 7, 3, 100, 4], [1, 2, 8, 8, 0, 101, 3],
                    [0, 3, 2, 0, 2, 102, 16000]], total=3)

MANUAL_REFRESH = '''
    const originalSetInterval = window.setInterval;
    window.setInterval = (callback, delay, ...args) => [5000, 30000].includes(delay)
        ? 0 : originalSetInterval(callback, delay, ...args);
'''


def dense_neighbors(browser, viewports=((1280, 900), (390, 844), (844, 390))):
    # Synthetic identities/topology: counts from the field report, no production data.
    nodes = [dict(deepcopy(NODES[0]), public_key=f'{i:06x}'.ljust(64, '0'), name=f'Node {i}',
                  node_type=2 if i < 250 else 1 + i % 4,
                  latitude=51.5 + cos(i * 2.4) * (0.2 + i % 31 / 31) * 3,
                  longitude=10 + sin(i * 2.4) * (0.2 + i % 31 / 31) * 5)
             for i in range(1600)]
    nodes[0].update(latitude=52, longitude=10.5, name='ÖselPieter', public_key='8ebc1d'.ljust(64, '0'))
    nodes[1].update(latitude=51.8, longitude=10.62, name='Brocken3', public_key='b317ac'.ljust(64, '0'))
    # Preserve the existing exact-position offset layout, even with hidden peers.
    for i in [2, 3, 1599]:
        nodes[i].update(latitude=52.01, longitude=10.01)
    links = [[0, i, 3, 2, 1, 100, 4] for i in range(2, 39)]
    links += [[1, i, 3, 2, 1, 100, 4] for i in range(2, 211)]
    for width, height in viewports:
        page = browser.new_page(viewport=dict(width=width, height=height), has_touch=width < 1000)
        # Refresh explicitly so timers cannot race identity/request assertions.
        page.add_init_script(MANUAL_REFRESH)
        errors, requests, calls = [], [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        route_page(page, requests)
        page.route('**/api/map-nodes', lambda route: route.fulfill(json=dict(
            items=nodes, inactive=0, without_position=0,
            map_repeater_keys=[item['public_key'] for item in nodes if item['node_type'] == 2])))
        def respond(route):
            calls.append(route.request.url)
            route.fulfill(json=dict(nodes=[[n['public_key'], n['name']] for n in nodes],
                                    links=links, total=len(links)))
        page.route('**/api/repeater-neighbors/map', respond)
        page.goto('http://dense.test/')
        page.locator('#tab-map').click()
        expect(page.locator('#node-map .map-marker')).to_have_count(1600)
        assert not calls
        # The complete overview also uses points, including every node type.
        for zoom in [7, 10, 11, 12, 14, 7]:
            page.evaluate('(zoom) => nodeMap.setView([52.04,10.04], zoom, {animate:false})', zoom)
            dots = page.locator('#node-map .map-neighbor-dot').evaluate_all(
                "(els) => els.filter(e => getComputedStyle(e).display !== 'none').length")
            assert dots == (1600 if zoom < 12 else 0), (zoom, dots)
            labels = page.locator('#node-map .map-repeater-label').evaluate_all(
                "(els) => els.filter(e => getComputedStyle(e).display !== 'none').length")
            assert labels == (0 if zoom < 12 else sum(n['node_type'] == 2 for n in nodes)), (zoom, labels)
            if zoom < 12:
                size = page.locator('#node-map .map-neighbor-dot').first.evaluate(
                    '(e) => e.getBoundingClientRect().width')
                assert size == max(6, min(14, 8 + (zoom - 10) * .75)), (zoom, size)
        page.evaluate('window.originalMarkers = new Map([...mapMarkers].map(([k,v]) => [k,v.marker]))')
        for selected, count in [(0, 37), (1, 209), (0, 37), (1, 209)]:
            key = nodes[selected]['public_key']
            page.evaluate('(key) => selectMapRepeater(key)', key)
            expect(page.locator('#node-map .map-marker')).to_have_count(count + 1)
            assert page.evaluate('neighborLayer.getLayers().filter(l => l.options.bubblingMouseEvents === false).length') == count
            for zoom in [7, 10, 11, 12, 13, 14, 11, 14, 7]:
                page.evaluate('(zoom) => nodeMap.setView([52.04,10.04], zoom, {animate:false})', zoom)
                page.wait_for_timeout(60)
                dots = page.locator('#node-map .map-neighbor-dot').evaluate_all(
                    "(els) => els.filter(e => getComputedStyle(e).display !== 'none').length")
                assert dots == (count if zoom < 12 else 0), (zoom, dots)
                symbols = page.locator('#node-map .map-node-symbol').evaluate_all(
                    "(els) => els.filter(e => getComputedStyle(e).display !== 'none').length")
                assert symbols == (1 if zoom < 12 else count + 1)
                assert page.locator('#node-map .map-repeater-selected .map-node-symbol').evaluate(
                    "(e) => getComputedStyle(e).display") != 'none'
                # Detached hidden icons never participate in browser label layout.
                visible_labels = page.locator('#node-map .map-repeater-label').evaluate_all(
                    "(els) => els.filter(e => getComputedStyle(e).display !== 'none').length")
                assert visible_labels == (count + 1 if zoom >= 14 else 1), (zoom, visible_labels)
                assert page.locator('#node-map .map-repeater-selected .map-repeater-label').evaluate(
                    "(e) => getComputedStyle(e).display") != 'none'
            page.evaluate('loadMapNodes()')
            expect(page.locator('#node-map .map-marker')).to_have_count(count + 1)
            assert page.evaluate('[...mapMarkers].every(([k,v]) => originalMarkers.get(k) === v.marker)')
            assert page.evaluate('!nodeMap.hasLayer(mapMarkers.get([...mapMarkers.keys()][1599]).line)')
        assert len(calls) == 1, 'Selection/zoom/refresh reuse the local neighbor index'
        # Real pointer/touch input on a point, including the invisible part of its hit area.
        target = nodes[50]['public_key']
        page.evaluate('''(key) => {
            const marker = mapMarkers.get(key).marker;
            nodeMap.setView(marker.getLatLng(), 11, {animate:false});
            marker.getElement().id = 'point-touch-target';
        }''', target)
        hit = page.locator('#point-touch-target')
        dot = hit.locator('.map-neighbor-dot')
        assert dot.bounding_box()['width'] == 8.75
        assert hit.bounding_box()['width'] == 36
        hit.hover()
        expect(page.locator('#node-map .leaflet-tooltip')).to_contain_text('Node 50')
        # 10px from the center is outside the visible 4px-radius dot.
        if width < 1000:
            hit.tap(position=dict(x=28, y=18))
        else:
            hit.click(position=dict(x=28, y=18))
        expect(page.locator('#node-map .leaflet-popup-content')).to_contain_text(target)
        assert page.evaluate('selectedMapRepeater') == target
        assert page.locator('#point-touch-target .map-node-symbol').evaluate(
            "(e) => getComputedStyle(e).display") != 'none'
        page.evaluate('nodeMap.closePopup()')
        for mode in ['none', 'all']:
            page.locator('#map-link-mode').select_option(mode)
            expect(page.locator('#node-map .map-marker')).to_have_count(1600)
            for zoom in [7, 11, 12, 14, 11]:
                page.evaluate('(zoom) => nodeMap.setZoom(zoom, {animate:false})', zoom)
                dots = page.locator('#node-map .map-neighbor-dot').evaluate_all(
                    "(els) => els.filter(e => getComputedStyle(e).display !== 'none').length")
                assert dots == (1599 if zoom < 12 else 0), (mode, zoom, dots)
        page.locator('#map-link-mode').select_option('selected')
        page.locator('#map-neighbors-reset').click()
        expect(page.locator('#node-map .map-marker')).to_have_count(1600)
        page.evaluate('(key) => selectMapRepeater(key)', nodes[1]['public_key'])
        page.evaluate('(key) => nodeMap.setView(mapMarkers.get(key).marker.getLatLng(), 7, {animate:false})', nodes[1]['public_key'])
        page.mouse.move(0, 0)
        page.locator('#node-map').screenshot(path=f'/tmp/onair-dense-{width}x{height}.png')
        assert not errors, errors
        page.close()
        print(f'Dense map {width}x{height}: passed', flush=True)
    print(f'Dense selection: 1600 nodes, 37/209 neighbors, zoom 7–14, marker reuse, refresh and {len(viewports)} viewports passed', flush=True)


def refresh_regression(page):
    page.wait_for_function('!nodeMap._animatingZoom')
    payload = deepcopy(NODES)
    page.route('**/api/map-nodes', lambda route: route.fulfill(json=dict(
        items=payload, repeaters=DIRECTORY, inactive=0, without_position=1,
        map_repeater_keys=[item['public_key'] for item in DIRECTORY])))
    page.evaluate('''() => {
      window.layoutCalls = 0; window.linkBuilds = 0;
      window.linkAdds = 0; window.linkRemoves = 0; window.markerMoves = 0;
      const layout = layoutMapNodes, clear = neighborLayer.clearLayers.bind(neighborLayer);
      layoutMapNodes = () => { layoutCalls++; return layout(); };
      neighborLayer.clearLayers = () => { linkBuilds++; return clear(); };
      const add = neighborLayer.addLayer.bind(neighborLayer), remove = neighborLayer.removeLayer.bind(neighborLayer);
      neighborLayer.addLayer = layer => { linkAdds++; return add(layer); };
      neighborLayer.removeLayer = layer => { linkRemoves++; return remove(layer); };
      for (const view of mapMarkers.values()) {
        const set = view.marker.setLatLng.bind(view.marker);
        view.marker.setLatLng = position => { markerMoves++; return set(position); };
      }
      window.savedIcons = [...mapMarkers.values()].map(view => view.marker.getElement());
      window.savedConnections = neighborLayer.getLayers().map(layer => [layer, layer.getElement()]);
      window.connectionsRetained = () => savedConnections.every(([layer, element]) =>
        neighborLayer.hasLayer(layer) && layer.getElement() === element);
    }''')
    page.evaluate('loadMapNodes()')
    page.evaluate('loadMapNeighbors()')  # Equal 200 response also preserves layers.
    assert page.evaluate('layoutCalls === 0 && linkBuilds === 0')
    assert page.evaluate('savedIcons.every((icon, i) => icon === [...mapMarkers.values()][i].marker.getElement())')
    # Real zoom events retain Leaflet layers, SVG paths, tooltips and detail content.
    page.evaluate('''() => {
      window.connectionContent = [...mapConnectionViews.values()].map(view =>
        [view, view.line.getTooltip(), view.info, view.forward?.getLatLngs()[0]]);
      nodeMap.setZoom(nodeMap.getZoom() + 1, {animate:false});
    }''')
    page.wait_for_function('!nodeMap._animatingZoom')
    assert page.evaluate('connectionsRetained() && linkAdds === 0 && linkRemoves === 0 && markerMoves === 0')
    assert page.evaluate('''connectionContent.every(([view, tooltip, info, arrow]) =>
      view.line.getTooltip() === tooltip && view.info === info &&
      (!arrow || !view.forward.getLatLngs()[0].equals(arrow)))'''), 'Only pixel-dependent arrow geometry changes'
    page.evaluate('nodeMap.panBy([30,20], {animate:false})')
    assert page.evaluate('connectionsRetained() && linkAdds === 0 && linkRemoves === 0 && markerMoves === 0')
    payload[0]['last_seen'] += 1
    page.evaluate('loadMapNodes()')
    assert page.evaluate('layoutCalls === 0 && linkBuilds === 0'), 'Metadata does not rebuild geometry'
    assert page.evaluate('savedIcons.every((icon, i) => icon === [...mapMarkers.values()][i].marker.getElement())')
    payload[0]['name'] = 'Renamed repeater'
    page.evaluate('loadMapNodes()')
    assert page.evaluate('layoutCalls === 0 && linkBuilds === 0 && connectionsRetained()'), 'Renamed icon keeps selection and connection layers'
    assert 'Renamed repeater' in page.locator('#map-selected-repeater').inner_text()
    # Coincident positions must still separate and return to their real position.
    payload[1].update(latitude=payload[0]['latitude'], longitude=payload[0]['longitude'])
    page.evaluate('loadMapNodes()')
    assert page.evaluate('layoutCalls === 1 && linkBuilds === 0 && connectionsRetained()')
    assert page.evaluate('''() => {
      const views = [...mapMarkers.values()];
      return !views[0].marker.getLatLng().equals(views[1].marker.getLatLng()) && views[0].line && views[1].line;
    }''')
    version = page.evaluate('mapLayoutVersion')
    moves = page.evaluate('markerMoves')
    page.evaluate('nodeMap.setZoom(nodeMap.getZoom() + 1, {animate:false})')
    assert page.evaluate('mapLayoutVersion') == version + 1, 'Registered zoom handler refreshes layout'
    assert page.evaluate('markerMoves') == moves + 2, 'Only the two coincident markers move on zoom'
    assert page.evaluate('linkBuilds === 0 && linkAdds === 0 && linkRemoves === 0 && connectionsRetained()'), 'Zoom retains lines and arrows with coincident endpoints'
    payload[:] = deepcopy(NODES)
    page.evaluate('loadMapNodes()')
    assert page.evaluate('layoutCalls === 2 && linkBuilds === 0 && connectionsRetained()')
    assert page.evaluate('[...mapMarkers.values()].every(view => !view.line)'), 'Obsolete offset lines removed'
    removed = payload.pop()
    page.evaluate('loadMapNodes()')
    assert page.evaluate('mapMarkers.size === 3 && layoutCalls === 3 && linkBuilds === 0 && linkRemoves === 2 && linkAdds === 0'), page.evaluate('({nodes:mapMarkers.size, layoutCalls, linkBuilds, linkRemoves, linkAdds})')
    assert page.evaluate('''savedConnections.slice(0,3).every(([layer, element]) =>
      neighborLayer.hasLayer(layer) && layer.getElement() === element)'''), 'Unrelated link and arrows survive node removal'
    payload.append(removed)
    page.evaluate('loadMapNodes()')
    assert page.evaluate('mapMarkers.size === 4 && layoutCalls === 4 && linkBuilds === 0 && linkRemoves === 2 && linkAdds === 2')
    print('Map refresh: unchanged data, metadata, labels, offsets, zoom, removal and addition passed', flush=True)


def selection_links(browser):
    page = browser.new_page(viewport=dict(width=1366, height=800))
    page.add_init_script(MANUAL_REFRESH)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    route_page(page, [])
    page.route('**/api/map-nodes', lambda r: r.fulfill(json=dict(
        items=NODES, repeaters=DIRECTORY, inactive=0, without_position=1)))
    page.route('**/api/repeater-neighbors/map', lambda r: r.fulfill(json=LINKS))
    def item(index):
        return dict(id=KEYS[index], name=NAMES[index], tokens=[KEYS[index][:6]],
                    last_seen=100, count=2, observers=[])
    active = item(0)
    active['observers'] = [dict(origin_id=KEYS[2], origin='Observer', last_seen=100)]
    page.route('**/api/repeaters?*', lambda r: r.fulfill(json=dict(items=[active], archived=[item(1)])))
    page.route('**/api/repeater-history?*', lambda r: r.fulfill(json=dict(
        points=[], observers=[], total=0, sampled=False, valid_for=None)))
    url = 'http://selection.test/map#repeater='
    page.goto(url + 'dd4c')
    expect(page.locator('#map-repeater-search-status')).to_contain_text('Ungültiger Kartenlink')
    expect(page.locator('#map-selection-detail')).to_be_hidden()
    for i in [0, 1, 2]:
        page.goto(url + KEYS[i].upper())
        expect(page.locator('#map-selection-key')).to_have_text(KEYS[i])
        expect(page.locator('#node-map .map-repeater-selected')).to_have_count(1)
        if not i:
            page.locator('#map-copy').click()
            expect(page.locator('#map-share-url')).to_have_value(url + KEYS[i])
            page.reload()
            expect(page.locator('#map-selection-key')).to_have_text(KEYS[i])
            page.evaluate('''Object.defineProperty(navigator, "clipboard",
                {value: {writeText: async value => { window.copiedURL = value; }}})''')
            page.locator('#map-copy').click()
            expect(page.locator('#map-copy')).to_have_text('Kopiert')
            assert page.evaluate('window.copiedURL') == url + KEYS[i]
            page.wait_for_function('!nodeMap._animatingZoom && !nodeMap._panAnim?._inProgress')
            page.screenshot(path='/tmp/onair-map-selection.png')
        page.locator('#map-receptions').click()
        visible = page.locator('.repeater-entry:visible')
        if i == 2:
            expect(page.locator('#repeaters-selection-empty')).to_contain_text('Keine direkten Empfänge')
            expect(visible).to_have_count(0)
        else:
            expect(visible).to_have_count(1)
            expect(visible.locator('.repeater-identity')).to_contain_text(KEYS[i])
            expect(page.locator('#repeaters-archived')).to_have_value(KEYS[i] if i else '')
            visible.get_by_text('Auf Karte anzeigen').click()
            expect(page.locator('#map-selection-key')).to_have_text(KEYS[i])
    page.locator('#tab-live').click()
    advert = packet(1, [])
    advert['decoded'].update(payload_name='ADVERT', payload_type=4, advert=dict(
        public_key=KEYS[0], name=NAMES[0], node_type=2, signature_status='Gültig', timestamp=100))
    emit(page, [advert], 'snapshot')
    page.locator('#packets .expand').click()
    page.locator('#packets').get_by_text('Repeater auf Karte').click()
    expect(page.locator('#map-selection-key')).to_have_text(KEYS[0])
    page.locator('#tab-archive').click()
    page.evaluate('p => showArchiveReception(document.createElement("button"), {packet:p}, "Test")', advert)
    page.locator('#archive-detail').get_by_text('Repeater auf Karte').click()
    expect(page.locator('#panel-map')).to_be_visible()
    page.locator('#tab-live').click()
    advert['decoded']['advert']['signature_status'] = 'Ungültig'
    emit(page, [advert], 'snapshot')
    expect(page.locator('#packets .reception')).to_have_count(1)
    expect(page.locator('#packets').get_by_text('Repeater auf Karte')).to_have_count(0)
    assert not errors, errors
    page.close()
    print('Map links, exact active and archived matches and missing receptions passed', flush=True)


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                                     args=['--no-sandbox', '--disable-dev-shm-usage'])
        selection_links(browser)
        for width, height in [(1280, 900), (390, 844), (320, 568), (844, 390)]:
            page = browser.new_page(viewport=dict(width=width, height=height), has_touch=width < 1000)
            # In particular, do not overwrite the synthetic search directory
            # while Playwright scrolls to/clicks the pagination button.
            page.add_init_script(MANUAL_REFRESH)
            errors, requests = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            route_page(page, requests)
            page.add_init_script("localStorage.setItem('onair-map-neighbors', 'true')")
            page.route('**/api/map-nodes', lambda route: route.fulfill(json=dict(
                items=NODES, repeaters=DIRECTORY, inactive=0, without_position=1,
                map_repeater_keys=[item['public_key'] for item in DIRECTORY])))
            link_calls = []
            def links(route):
                link_calls.append(route.request.url)
                route.fulfill(json=LINKS, headers={'ETag':'"map-v1"'})
            page.route('**/api/repeater-neighbors/map', links)
            page.goto('http://selection.test/')
            page.locator('#tab-map').click()
            expect(page.locator('#node-map .map-marker')).to_have_count(4)
            expect(page.locator('#map-link-mode')).to_have_value('selected')
            assert page.evaluate('neighborLayer.getLayers().length') == 0
            assert not link_calls, 'No initial complete link request'
            assert page.locator('#map-repeater-search').bounding_box()['y'] < page.locator('#node-map').bounding_box()['y']
            # Search must expose every prefix candidate, including unlocated identities.
            search = page.locator('#map-repeater-search')
            search.fill('DD4C4')
            expect(page.locator('#map-repeater-results button')).to_have_count(4)
            expect(page.locator('#map-repeater-results button').last).to_be_disabled()
            assert page.locator('#map-repeater-results test').count() == 0
            search.press('Enter')
            assert page.evaluate('selectedMapRepeater') is None
            page.locator('#map-repeater-results button').first.click()
            expect(page.locator('#map-selected-repeater')).to_contain_text(NAMES[0])
            expect(page.locator('#node-map .map-repeater-selected')).to_have_count(1)
            expect(page.locator('#node-map .leaflet-popup-content')).to_contain_text(KEYS[0])
            expect(page.locator('#node-map .map-marker')).to_have_count(3)
            page.wait_for_function('neighborLayer.getLayers().length === 5')
            assert len(link_calls) == 1
            if width == 1280:
                refresh_regression(page)

            assert page.evaluate('neighborLayer.getLayers().filter(l => l.options.bubblingMouseEvents === false).length') == 2
            # The 16,000 km link is retained, even though its second marker is offscreen.
            assert page.evaluate('neighborLayer.getLayers().some(l => l.getLatLngs().some(p => p.lat < 0))')
            page.evaluate('nodeMap.closePopup(); nodeMap.panBy([30,20], {animate:false}); nodeMap.setZoom(11, {animate:false})')
            assert page.evaluate('selectedMapRepeater') == KEYS[0]
            assert len(link_calls) == (2 if width == 1280 else 1)
            # Actual marker interaction replaces the selection; unrelated markers leave the layer.
            page.evaluate('(key) => nodeMap.setView(mapMarkers.get(key).marker.getLatLng(), 12, {animate:false})', KEYS[1])
            page.evaluate('(key) => mapMarkers.get(key).marker.getElement().click()', KEYS[1])
            expect(page.locator('#map-selected-repeater')).to_contain_text(NAMES[1])
            assert page.evaluate('neighborLayer.getLayers().length') == 5
            assert page.evaluate('neighborLayer.getLayers().every(l => l.getLatLngs().every(p => p.lat > 0))')
            page.locator('#map-link-mode').select_option('none')
            assert page.evaluate('neighborLayer.getLayers().length') == 0
            assert page.evaluate('selectedMapRepeater') == KEYS[1]
            page.locator('#map-link-mode').select_option('all')
            assert page.evaluate('neighborLayer.getLayers().length') == 7
            page.locator('#map-link-mode').select_option('selected')
            assert page.evaluate('neighborLayer.getLayers().length') == 5
            page.locator('#map-neighbors-reset').click()
            assert page.evaluate('neighborLayer.getLayers().length') == 0
            expect(page.locator('#node-map .map-repeater-selected')).to_have_count(0)
            expect(page.locator('#node-map .map-marker')).to_have_count(4)
            search.fill('ampleben')
            expect(page.locator('#map-repeater-results button')).to_have_count(1)
            page.locator('#map-repeater-results button').click()
            page.wait_for_function('!nodeMap._animatingZoom && !(nodeMap._panAnim && nodeMap._panAnim._inProgress)')
            search.fill(KEYS[3])
            expect(page.locator('#map-repeater-results button')).to_have_count(1)
            page.locator('#map-repeater-results button').click()
            assert page.evaluate('selectedMapRepeater') == KEYS[3]
            page.wait_for_function('nodeMap.getCenter().lat < 0 && !nodeMap._animatingZoom')
            assert page.evaluate('nodeMap.getCenter().lat') < 0
            assert len(link_calls) == (2 if width == 1280 else 1), 'Switches, search and zoom reuse links'
            page.locator('[data-mode=nodes]').click()
            expect(page.locator('#map-link-mode')).to_have_value('none')
            assert page.evaluate('neighborLayer.getLayers().length') == 0
            page.locator('[data-mode=paths]').click()
            expect(page.locator('#map-link-mode')).to_have_value('selected')
            assert page.evaluate('neighborLayer.getLayers().length') == 2
            page.evaluate('nodeMap.stop()')
            center = page.evaluate('({lat:nodeMap.getCenter().lat, lng:nodeMap.getCenter().lng, zoom:nodeMap.getZoom()})')
            page.locator('#tab-trace').click()
            expect(page.locator('#trace-map')).to_be_visible()
            assert page.evaluate('neighborLayer.getLayers().length') == 2
            page.locator('#tab-map').click()
            restored = page.evaluate('({lat:nodeMap.getCenter().lat, lng:nodeMap.getCenter().lng, zoom:nodeMap.getZoom()})')
            assert restored == center, (center, restored)
            expect(page.locator('#node-map .map-repeater-selected')).to_have_count(1)
            # Explicit refresh must preserve selection and highlighting.
            page.evaluate('loadMapNodes()')
            page.wait_for_function('!mapLoading')
            assert page.evaluate('selectedMapRepeater') == KEYS[3]
            if width == 1280:
                page.evaluate('''() => { mapRepeaterDirectory = Array.from({length: 35}, (_, i) => ({
                    name: `Bulk candidate ${i}`, public_key: String(i).padStart(64, '0'), unavailable: 'Keine bekannte Kartenposition'
                })); }''')
                search.fill('bulk')
                expect(page.locator('#map-repeater-results button')).to_have_count(30)
                page.locator('#map-repeater-more').click()
                expect(page.locator('#map-repeater-results button')).to_have_count(35)
                search.fill('not-found')
                expect(page.locator('#map-repeater-results button')).to_have_count(0)
                expect(page.locator('#map-repeater-search-status')).to_contain_text('0 bekannte')
                search.fill('')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert page.locator('#node-map').bounding_box()['height'] >= 100
            page.screenshot(path=f'/tmp/onair-map-selection-{width}x{height}.png', full_page=True)
            assert not errors, errors
            page.close()
            print(f'Selective map {width}x{height}: passed', flush=True)
        dense_neighbors(browser)
        browser.close()
    print('Selective map links: four desktop/mobile sizes, modes, collisions, search, far links, context and request counts passed')


if __name__ == '__main__':
    main()
