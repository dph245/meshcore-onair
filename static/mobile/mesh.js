// Display only new packet deltas. Snapshots supply identities, never animations.
function mobileMesh(screen, signal, node, action, loadLeaflet) {
  const base = node('div', 'network-canvas');
  base.setAttribute('aria-label', 'Mesh Live auf OpenStreetMap');
  const trails = node('canvas', 'mesh-trails');
  const ctx = trails.getContext('2d');
  const status = node('span', 'mesh-count', 'Verbinden …');
  const error = node('span', 'network-error');
  error.hidden = true;
  const sheet = node('dialog', 'packet-sheet');
  const recent = action('Pakete', () => showPackets(), '');
  const pause = action('Pause', () => {
    paused = !paused;
    stop();
    pause.textContent = paused ? 'Weiter' : 'Pause';
    update();
  }, 'mesh-pause');
  const options = action('Anzeige', settings, '');
  const fit = action('Alle', fitNodes, '');
  const retry = action('Erneut laden', bootstrap, '');
  retry.hidden = true;
  const controls = node('div', 'network-controls', fit, pause, options);
  const header = node('div', 'network-tools', status, retry, recent);
  const root = node('section', 'network-map mobile-mesh', base, trails, header, controls, error, sheet);
  screen.replaceChildren(root);
  screen.scrollTop = 0;

  let model = new MeshLiveModel(), map, nodes, resize, request, timer, frame;
  let ready = false, paused = false, fitted = false, high = 0, lastRender = 0;
  let eco = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const packets = [];
  const markers = new Map();
  const evidence = new WeakMap();
  let segments = [], selectedNode;
  const running = () => ready && !paused && !sheet.open && !document.hidden && !signal.aborted;
  const label = key => model.node(key)?.name || key.slice(0, 6);
  const unit = (value, suffix) => Number.isFinite(value) ? value + ' ' + suffix : '—';

  function update() {
    fit.disabled = !markers.size;
    recent.disabled = !packets.length;
    const text = !ready ? 'Laden …' : paused ? 'Pausiert' :
      markers.size + (markers.size === 1 ? ' Node · ' : ' Nodes · ') + model.active.length + ' aktiv';
    if (status.textContent !== text) status.textContent = text;
  }

  function open(title, body) {
    stop();
    selectedNode = null;
    sheet.setAttribute('aria-label', title);
    sheet.replaceChildren(node('header', '', node('h2', '', title),
      action('Schließen', () => sheet.close(), 'sheet-close')), body);
    if (!sheet.open) sheet.showModal();
    sheet.scrollTop = 0;
  }

  function settings() {
    const body = node('div', 'network-info');
    function option(text, checked, change) {
      const field = node('input', '');
      field.type = 'checkbox';
      field.checked = checked;
      field.onchange = () => change(field.checked);
      body.append(node('label', 'network-check', field, text));
    }
    option('Durchgezogen · zum Observer', model.observed, value => model.observed = value);
    option('Gestrichelt · aus Flood-Pfad rekonstruiert', model.reconstructed, value => model.reconstructed = value);
    option('Sparmodus · weniger Bilder pro Sekunde', eco, value => { eco = value; resizeCanvas(); });
    body.append(node('p', '', 'Die Animation zeigt die Richtung, keine gemessene Laufzeit. Unklare oder fehlende Positionen werden ausgelassen.'),
      node('p', '', 'Nicht zuordenbar: ' + model.unmapped + ' · Animationslimit erreicht: ' + model.limited));
    open('Anzeige', body);
  }

  function showPackets(selected) {
    const body = node('div', 'network-info');
    for (const packet of selected?.decoded ? [selected] : packets) {
      const d = packet.decoded;
      const row = node('details', 'packet-record',
        node('summary', '', [packet.time, d.payload_name, packet.origin || packet.origin_id || '—'].join(' · ')),
        node('p', '', d.group_text ?? d.advert?.name ?? d.payload_summary ?? ''),
        node('p', '', 'Observer-ID · ' + (packet.origin_id || '—')),
        node('p', '', unit(packet.rssi, 'dBm') + ' · ' + unit(packet.snr, 'dB')),
        node('p', '', 'Paketpfad · ' + (packet.path || '—')));
      const raw = node('details', '', node('summary', '', 'Paketdaten · JSON'));
      raw.ontoggle = () => {
        if (raw.open && !raw.querySelector('pre')) raw.append(node('pre', '', JSON.stringify(packet, null, 2)));
      };
      row.open = selected === packet;
      row.append(raw);
      body.append(row);
    }
    open(selected?.decoded ? 'Empfang' : 'Letzte Empfänge', body);
  }

  function renderNodes(keys = model.nodeKeys()) {
    const now = Date.now();
    for (const key of keys) {
      const pos = model.position(key, now);
      const old = markers.get(key);
      if (!pos) {
        if (selectedNode === key) sheet.close();
        if (old) { nodes.removeLayer(old); markers.delete(key); }
        continue;
      }
      if (old) {
        if (!old.getLatLng().equals(pos)) old.setLatLng(pos);
        old.setStyle({fillColor: model.node(key).node_type === 2 ? '#087665' : '#6547a4'});
        continue;
      }
      const marker = L.circleMarker(pos, {radius: 6, weight: 2, color: '#fff',
        fillColor: model.node(key).node_type === 2 ? '#087665' : '#6547a4', fillOpacity: 1});
      marker.on('click', () => {
        const item = model.node(key);
        const position = model.position(key, Date.now());
        if (!position) return;
        open('Node', node('div', 'network-info', node('strong', '', label(key)),
          node('p', '', (item.approximate ? 'Ungefähr · ' : '') + position.join(', ')),
          node('code', '', key)));
        selectedNode = key;
      });
      markers.set(key, marker.addTo(nodes));
    }
    if (!fitted && markers.size) fitNodes();
  }

  function fitNodes() {
    if (!markers.size) return;
    map.fitBounds([...markers.values()].map(m => m.getLatLng()), {
      padding: [30, base.clientHeight < 280 ? 38 : 82], maxZoom: 14, animate: false});
    fitted = true;
  }

  function resizeCanvas() {
    const scale = eco ? 1 : Math.min(devicePixelRatio, MESH_LIVE.MAX_DPR);
    trails.width = base.clientWidth * scale;
    trails.height = base.clientHeight * scale;
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
  }

  function stop() {
    clearTimeout(timer);
    cancelAnimationFrame(frame);
    timer = frame = null;
    model.active.length = 0;
    segments = [];
    ctx.clearRect(0, 0, trails.width, trails.height);
    update();
  }

  function schedule() {
    if (running() && model.active.length && !timer && !frame) frame = requestAnimationFrame(draw);
  }

  function draw(now) {
    frame = null;
    if (!running()) return;
    model.expireAnimations(now);
    segments = [];
    ctx.clearRect(0, 0, trails.width, trails.height);
    for (const event of model.active) {
      const phase = meshLivePhase(now - event.started);
      if (!phase) continue;
      const from = map.latLngToContainerPoint(event.from), to = map.latLngToContainerPoint(event.to);
      const inferred = model.style(event) === 'reconstructed';
      const x = from.x + (to.x - from.x) * phase.progress;
      const y = from.y + (to.y - from.y) * phase.progress;
      segments.push({from, to: L.point(x, y), packet: evidence.get(event)});
      ctx.globalAlpha = phase.alpha;
      ctx.strokeStyle = ctx.fillStyle = inferred ? '#bd6211' : '#00869b';
      ctx.lineWidth = inferred ? 2 : 3;
      ctx.setLineDash(inferred ? [6, 5] : []);
      ctx.beginPath(); ctx.moveTo(from.x, from.y); ctx.lineTo(x, y); ctx.stroke();
      ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.fill();
    }
    update();
    if (!model.active.length) return;
    timer = setTimeout(() => { timer = null; schedule(); }, eco ? 85 : 25);
  }

  function suspend() {
    ready = false;
    request?.abort();
    stop();
  }

  async function bootstrap() {
    suspend();
    retry.hidden = error.hidden = true;
    const controller = request = new AbortController();
    try {
      const [response] = await Promise.all([
        fetch('/api/map-nodes?mesh_live=true', {signal: controller.signal, cache: 'no-store'}), loadLeaflet()
      ]);
      if (!response.ok) throw Error();
      const data = await response.json();
      if (controller.signal.aborted) return;
      if (!map) {
        map = L.map(base, {zoomControl: false, preferCanvas: true, trackResize: false,
          fadeAnimation: false, zoomAnimation: false}).setView([51, 10], 5);
        map.attributionControl.setPrefix(false);
        map.on('click', event => {
          let closest = 16, selected;
          for (const segment of segments) {
            const distance = L.LineUtil.pointToSegmentDistance(event.containerPoint, segment.from, segment.to);
            if (distance < closest) { closest = distance; selected = segment.packet; }
          }
          if (selected) showPackets(selected);
        });
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
          maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        }).on('tileerror', () => { error.hidden = false; error.textContent = 'Kartenkacheln fehlen'; }).addTo(map);
        nodes = L.layerGroup().addTo(map);
        resize = new ResizeObserver(() => {
          if (signal.aborted) return;
          map.invalidateSize({animate: false});
          resizeCanvas();
        });
        resize.observe(base);
        resizeCanvas();
      }
      repeaterMapVisibility.addKeys(data.map_repeater_keys);
      model.bootstrap(data);
      model.visibility.addKeys(repeaterMapVisibility.keys);
      nodes.clearLayers();
      markers.clear();
      renderNodes();
      ready = true;
      update();
    } catch {
      if (controller.signal.aborted) return;
      status.textContent = 'Ladefehler';
      retry.hidden = false;
    }
  }

  function receive(data) {
    if (data.type === 'snapshot') {
      sheet.close();
      packets.length = high = 0;
      const previous = model;
      model = new MeshLiveModel();
      model.observed = previous.observed;
      model.reconstructed = previous.reconstructed;
      for (const group of data.groups) for (const packet of group.receptions) {
        high = Math.max(high, packet.number);
        model.learn(packet);
      }
      nodes?.clearLayers();
      markers.clear();
      bootstrap();
      return;
    }
    const fresh = data.receptions.filter(p => p.number > high).sort((a, b) => a.number - b.number);
    if (!fresh.length) return;
    high = fresh.at(-1).number;
    const changed = new Set();
    const version = model.visibility.version;
    for (const packet of fresh) {
      const key = model.learn(packet);
      if (key) changed.add(key);
    }
    if (!ready) return;
    const now = performance.now(), wall = Date.now();
    model.expireAnimations(now);
    model.changedKeys(changed);
    if (model.visibility.version !== version) stop();
    if (now - lastRender > 60000) { renderNodes(); lastRender = now; }
    else if (changed.size) renderNodes(changed);
    for (const packet of fresh) {
      const before = model.active.length;
      model.ingest(packet, now, wall, running());
      for (let i = before; i < model.active.length; i++) evidence.set(model.active[i], packet);
      if (!paused) packets.unshift(packet);
    }
    packets.length = Math.min(30, packets.length);
    update();
    schedule();
  }

  signal.addEventListener('abort', () => {
    suspend();
    resize?.disconnect();
    map?.remove();
    sheet.close();
  });
  update();
  return {receive, suspend};
}
