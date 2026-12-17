// Leaflet and data are loaded only for the active map.
function mobileNetworkMap(screen, signal, node, action, loadLeaflet) {
  const types = ['Weitere', 'Companion', 'Repeater', 'RoomServer', 'Sensor'];
  const type = item => types[item.node_type] || types[0];
  const point = item => [item.latitude, item.longitude];
  const name = item => item.name || 'Ohne Namen';
  const date = value => new Date(value * 1000).toLocaleString('de-DE');
  const canvas = node('div', 'network-canvas');
  canvas.setAttribute('aria-label', 'Netzkarte');
  const status = node('span', 'network-status', 'Laden …');
  status.setAttribute('role', 'status');
  const sheet = node('dialog', 'packet-sheet network-sheet');
  const search = action('Nodes suchen', () => directory([...items, ...directoryOnly]), 'network-search');
  const filter = action('Filter', filters, 'network-filter');
  const fit = action('Alle', fitNodes, '');
  const location = action('Standort', locate, '');
  const refresh = action('Neu laden', load, '');
  const tools = node('div', 'network-tools', search, filter);
  const controls = node('div', 'network-controls', fit, location, refresh);
  const panel = node('section', 'network-map', canvas, tools, controls, status, sheet);
  screen.replaceChildren(panel);
  screen.scrollTop = 0;
  let map, layer, own, resize, tiles, items = [], visible = [], directoryOnly = [];
  let locating = false, overview = true;
  let historical = false, selectedType = '', loading = false, fitted = false;
  const tileError = node('span', 'network-error', 'Kartenkacheln fehlen');
  tileError.hidden = true;
  panel.append(tileError);

  function open(label, ...children) {
    const close = action('Schließen', () => sheet.close(), 'sheet-close');
    sheet.replaceChildren(node('header', '', node('h2', '', label), close), ...children);
    sheet.setAttribute('aria-label', label);
    sheet.classList.remove('expanded');
    if (!sheet.open) sheet.showModal();
    sheet.scrollTop = 0;
  }

  function details(item) {
    overview = false;
    map.setView(point(item), Math.max(13, map.getZoom()), {animate: false});
    const body = node('div', 'network-info');
    const toggle = action('', event => {
      // Pointer taps and drags are handled together below. Keep keyboard activation.
      if (event.detail === 0) expand(!sheet.classList.contains('expanded'));
    }, 'network-handle');
    function expand(value) {
      sheet.classList.toggle('expanded', value);
      toggle.setAttribute('aria-expanded', value);
      toggle.textContent = value ? 'Weniger anzeigen ↓' : 'Mehr anzeigen ↑';
    }
    let start;
    toggle.onpointerdown = event => {
      start = event.clientY;
      toggle.setPointerCapture(event.pointerId);
    };
    toggle.onpointerup = event => {
      expand(Math.abs(event.clientY - start) < 20
        ? !sheet.classList.contains('expanded') : event.clientY < start);
    };
    const position = point(item).map(n => n.toFixed(6)).join(', ');
    body.append(node('strong', '', name(item)),
      node('p', '', type(item) + ' · ' + item.public_key.slice(0, 6)),
      node('p', '', (item.approximate ? 'Ungefähre Position · ' : 'Position · ') + position));
    if (item.historical) body.append(node('p', 'network-history',
      'Historischer Standort · seit mindestens 28 Tagen kein ADVERT empfangen. Erreichbarkeit unbekannt.'));
    if (item.position_source === 'admin_override') body.append(node('p', '', 'Manuell gesetzte Position'));
    else if (item.position_time) body.append(node('p', '', 'Position vom ' + date(item.position_time)));
    if (item.first_seen != null) body.append(node('p', '', 'Zuerst empfangen · ' + date(item.first_seen)));
    body.append(node('p', '', item.last_seen == null ? 'Kein ADVERT empfangen' : 'Zuletzt empfangen · ' + date(item.last_seen)),
      node('code', '', item.public_key));
    const hops = item.advert_path?.hops;
    if (hops) body.append(node('p', '', 'ADVERT-Pfad · ' + (hops.map(hop =>
      hop.ambiguous ? hop.token + ' (mehrdeutig)' : hop.name || hop.token).join(' → ') || 'Ohne Hop')));
    open('Node-Details', toggle, body);
    expand(false);
    map.panBy([0, Math.round(sheet.offsetHeight / 3)], {animate: false});
  }

  function directory(source, grouped = false) {
    const input = node('input', '');
    input.type = 'search';
    input.placeholder = 'Name, Public Key oder Präfix';
    input.setAttribute('aria-label', input.placeholder);
    const results = node('div', 'network-results');
    const summary = node('p', '');
    function update(limit = 30) {
      const term = input.value.trim().toLowerCase();
      const matches = source.filter(item => (!selectedType || type(item) === selectedType)
        && (name(item).toLowerCase().includes(term) || item.public_key.toLowerCase().startsWith(term)));
      summary.textContent = matches.length + ' Treffer';
      results.replaceChildren();
      for (const item of matches.slice(0, limit)) {
        const row = action(name(item), () => {
          if (item.historical && !historical) { historical = true; apply(); }
          details(item);
        }, 'network-result');
        row.disabled = Boolean(item.unavailable);
        row.append(node('small', '', type(item) + ' · ' + item.public_key.slice(0, 8)
          + (item.historical ? ' · Historisch' : '') + (item.unavailable ? ' · ' + item.unavailable : '')));
        results.append(row);
      }
      if (matches.length > limit) results.append(action('Weitere Treffer', () => update(limit + 30), ''));
    }
    input.oninput = () => update();
    open(grouped ? 'Nodes im Bereich' : 'Nodes suchen', node('div', 'network-directory', input, summary, results));
    update();
    if (!grouped) input.focus();
  }

  function filters() {
    const select = node('select', '', new Option('Alle Typen', ''));
    for (const label of types) select.add(new Option(label, label));
    select.value = selectedType;
    const history = node('input', '');
    history.type = 'checkbox';
    history.checked = historical;
    const form = node('form', '', node('label', '', 'Node-Typ', select),
      node('label', 'network-check', history, 'Historische Repeater'),
      node('button', 'apply-filter', 'Anwenden'),
      action('Zurücksetzen', () => { select.value = ''; history.checked = false; form.requestSubmit(); }, ''));
    form.onsubmit = event => {
      event.preventDefault();
      selectedType = select.value;
      historical = history.checked;
      sheet.close();
      apply();
      fitNodes();
    };
    open('Kartenfilter', form);
  }

  function fitNodes() {
    if (!visible.length) return;
    const compact = canvas.clientHeight < 300;
    map.fitBounds(visible.map(point), {paddingTopLeft: [40, compact ? 30 : 78],
      paddingBottomRight: [40, compact ? 34 : 88], maxZoom: 14, animate: false});
    overview = true;
  }

  function draw() {
    layer.clearLayers();
    const cells = new Map();
    const bounds = map.getBounds().pad(0.15);
    for (const item of visible) {
      if (!bounds.contains(point(item))) continue;
      const p = map.project(point(item));
      const key = Math.floor(p.x / 44) + ':' + Math.floor(p.y / 44);
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push(item);
    }
    for (const group of cells.values()) {
      const first = group[0], multi = group.length > 1;
      const label = multi ? group.length + ' Nodes' : name(first) + ' · ' + type(first);
      const badge = node('span', multi ? 'cluster' : first.historical ? 'historical' : 'node-' + first.node_type,
        multi ? String(group.length) : first.node_type === 3 ? 'RS' : type(first)[0]);
      const icon = L.divIcon({html: badge, className: 'network-pin', iconSize: [44, 44]});
      const marker = L.marker(point(first), {icon, title: label, riseOnHover: true}).addTo(layer);
      marker.getElement().setAttribute('aria-label', label);
      marker.on('click', () => multi ? directory(group, true) : details(first));
    }
  }

  function apply() {
    visible = items.filter(item => (historical || !item.historical) && (!selectedType || type(item) === selectedType));
    filter.textContent = historical || selectedType ? 'Filter •' : 'Filter';
    status.textContent = visible.length + (visible.length === 1 ? ' Node' : ' Nodes') + (selectedType ? ' · ' + selectedType : '');
    fit.disabled = !visible.length;
    draw();
  }

  function locate() {
    if (own) {
      own.remove();
      own = null;
      location.textContent = 'Standort';
      fitNodes();
      return;
    }
    open('Eigener Standort', node('div', 'network-info',
      node('p', '', 'Die Position wird einmalig im Browser angezeigt. Durch das Laden der Kartenkacheln erkennt OpenStreetMap den angezeigten Kartenausschnitt.'),
      action('Standort einmal anzeigen', () => {
        sheet.close();
        locating = location.disabled = true;
        navigator.geolocation.getCurrentPosition(({coords}) => {
          if (signal.aborted) return;
          locating = location.disabled = false;
          location.textContent = 'Ausblenden';
          const pos = [coords.latitude, coords.longitude];
          own = L.circleMarker(pos, {radius: 9, color: '#fff', fillColor: '#175fde', fillOpacity: 1}).addTo(map);
          overview = false;
          map.setView(pos, 14, {animate: false});
        }, () => {
          if (signal.aborted) return;
          locating = location.disabled = false;
          status.textContent = 'Standort nicht verfügbar';
        }, {timeout: 10000});
      }, 'apply-filter')));
  }

  async function load() {
    if (loading) return;
    loading = true;
    refresh.disabled = true;
    search.disabled = filter.disabled = true;
    location.disabled = true;
    fit.disabled = true;
    try {
      await loadLeaflet();
      if (signal.aborted) return;
      if (!map) {
        map = L.map(canvas, {zoomControl: false, zoomAnimation: false, trackResize: false, fadeAnimation: false}).setView([51, 10], 5);
        map.attributionControl.setPrefix(false);
        tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
          maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        }).on('tileerror', () => { tileError.hidden = false; }).addTo(map);
        layer = L.layerGroup().addTo(map);
        map.on('moveend', draw);
        map.on('dragstart', () => { overview = false; });
        map.on('zoomstart', () => { overview = false; });
        resize = new ResizeObserver(() => {
          if (signal.aborted) return;
          map.invalidateSize({animate: false});
          if (overview) fitNodes();
        });
        resize.observe(canvas);
      }
      if (!tileError.hidden) {
        tileError.hidden = true;
        tiles.redraw();
      }
      const response = await fetch('/api/map-nodes', {signal, cache: 'no-store'});
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (signal.aborted) return;
      repeaterMapVisibility.addKeys(data.map_repeater_keys);
      items = data.items.filter(item => !repeaterMapVisibility.hidden(item.public_key, item.node_type));
      directoryOnly = (data.repeaters || []).filter(item => item.unavailable).map(item => ({...item, node_type: 2}));
      sheet.close();
      apply();
      if (!fitted && visible.length) { fitNodes(); fitted = true; }
    } catch {
      if (!signal.aborted) status.textContent = 'Laden fehlgeschlagen';
    } finally {
      loading = refresh.disabled = false;
      search.disabled = filter.disabled = !map;
      location.disabled = locating || !map || !navigator.geolocation;
      fit.disabled = !visible.length;
    }
  }
  signal.addEventListener('abort', () => {
    resize?.disconnect();
    map?.remove();
    sheet.close();
  });
  load();
}
