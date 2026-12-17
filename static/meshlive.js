window.MeshLive = (() => {
  let model, map, canvas, context, frame, resizeObserver, controller;
  let opened = false, ready = false, paused = false, highWater = 0, needsRefresh = true;
  let dropped = 0, resyncs = 0, error = '', packetTime = null;
  let mode = 'live', replay = null, pauseOnLoad = false;
  const markers = new Map();
  const effects = new MeshLiveEffects();
  let storage;
  try { storage = localStorage; } catch { /* Storage may be blocked. */ }
  const harp = new MeshHarp(storage, window.AudioContext || window.webkitAudioContext);
  let pulsing = new Set();
  const element = id => document.getElementById(`meshlive-${id}`);
  const visible = () => opened && !document.hidden;
  const running = () => visible() && ready && (mode === 'replay' ? !replay.paused : mode === 'live' && !paused);
  const animationTime = () => replay ? replay.time(performance.now()) : performance.now();

  function status() {
    if (!model) return;
    element('status').dataset.error = String(Boolean(error));
    const replayMode = mode !== 'live';
    element('replay-badge').hidden = !replayMode;
    element('replay-controls').hidden = !replayMode;
    element('replay-start').disabled = replayMode || !ready;
    element('refresh').disabled = replayMode;
    element('pause').hidden = replayMode;
    element('replay-pause').disabled = !replay;
    element('replay-pause').textContent = replay?.paused ? 'Replay fortsetzen' : 'Replay pausieren';
    element('replay-pause').setAttribute('aria-pressed', String(Boolean(replay?.paused)));
    const activity = mode === 'loading' ? 'Replay wird geladen …' : replay ?
      replay.paused ? 'Replay pausiert' : 'REPLAY · 10×' : !ready ? 'Knoten werden geladen …' : paused ? 'Animation pausiert' : 'Live';
    element('status').textContent = error || `${markers.size} Nodes · ${activity} · ${model.unmapped} Strecken nicht zuordenbar · ${model.limited} Spuren am Limit ausgelassen` +
      (replay ? ` · ${replay.late} verspätete Empfänge ohne Animation` : ` · ${dropped} RX vom Server verworfen · ${resyncs} Stream-Abgleiche ohne Nachspielen`);
    replayProgress();
  }

  function stopDrawing() {
    harp.stop();
    for (const key of pulsing) markers.get(key)?.getElement()?.querySelector('.meshlive-node-dot')?.style.removeProperty('transform');
    pulsing.clear();
    if (frame != null) cancelAnimationFrame(frame);
    frame = null;
    if (context) context.clearRect(0, 0, canvas.width, canvas.height);
  }

  function clear() {
    stopDrawing();
    effects.reset();
    if (model) model.active = [];
  }

  function resetMarkers() {
    for (const marker of markers.values()) marker.remove();
    markers.clear();
  }

  function replayProgress() {
    if (!replay) {
      element('replay-progress').value = 0;
      element('replay-position').textContent = mode === 'loading' ? 'Archiv wird gelesen …' : '';
      return;
    }
    const now = performance.now(), elapsed = Math.min(replay.duration, replay.time(now));
    element('replay-progress').value = elapsed / replay.duration;
    const range = `${new Date(replay.data.window_start * 1000).toLocaleTimeString('de-DE')}–${new Date(replay.data.window_end * 1000).toLocaleTimeString('de-DE')}`;
    const label = `${range} · ${new Date(replay.sourceTime(now)).toLocaleTimeString('de-DE')} · ${Math.floor(elapsed / 1000)} / 60 s · ${replay.index}/${replay.data.events.length} Empfänge${elapsed === replay.duration ? ' · Spuren klingen aus' : ''}`;
    // Do not rebuild or announce identical progress text on every frame.
    if (element('replay-position').textContent !== label) element('replay-position').textContent = label;
  }

  function pauseReplay() {
    pauseOnLoad = true;
    if (replay) replay.pause(performance.now());
    stopDrawing(); status(); schedule(true);
  }

  function endReplay(message = '') {
    controller?.abort(); controller = null;
    clear(); replay = null; mode = 'live'; pauseOnLoad = false;
    model = new MeshLiveModel();
    for (const kind of ['observed', 'reconstructed']) model[kind] = element(kind).checked;
    resetMarkers(); ready = false; needsRefresh = true; error = ''; packetTime = null;
    element('replay-message').textContent = message;
    status();
    if (visible()) refresh();
  }

  async function startReplay() {
    if (!visible() || !ready || mode !== 'live') return;
    controller?.abort();
    const request = controller = new AbortController();
    clear(); mode = 'loading'; ready = false; error = ''; pauseOnLoad = false;
    element('replay-message').textContent = ''; status();
    try {
      const response = await fetch('/api/meshlive/replay', {signal: request.signal, cache: 'no-store'});
      const data = await response.json();
      if (controller !== request || mode !== 'loading') return;
      if (!response.ok) throw Error(data.detail || `HTTP ${response.status}`);
      const next = new MeshLiveReplay(data, performance.now());
      if (!data.events.length) { endReplay('Keine archivierten Empfänge in den letzten zehn Minuten.'); return; }
      repeaterMapVisibility.addKeys(data.bootstrap.map_repeater_keys);
      replay = next; model = replay.model;
      model.visibility.addKeys(repeaterMapVisibility.keys);
      model.hideCollidingAnimations();
      mode = 'replay'; ready = true;
      packetTime = null;
      for (const kind of ['observed', 'reconstructed']) model[kind] = element(kind).checked;
      replay.paused = true;
      resetMarkers();
      if (visible()) renderNodes();
      if (!pauseOnLoad && visible()) replay.resume(performance.now());
      const latest = data.archive_latest_received == null ? 'unbekannt' : new Date(data.archive_latest_received * 1000).toLocaleString('de-DE');
      element('replay-message').textContent = `Archivstand: ${latest}. Die letzten Sekunden können noch ungespeichert sein. Nur damals belegbare Positionen.${data.seed_scan_limited ? ' Positionssuche begrenzt; fehlende Positionen bleiben unsichtbar.' : ''}`;
      status(); schedule(true);
      if (running() && harp.context) harp.unlock();
    } catch (cause) {
      if (controller !== request || cause.name === 'AbortError') return;
      endReplay(`Replay konnte nicht gestartet werden: ${cause.message}`);
    } finally {
      if (controller === request) controller = null;
    }
  }

  function resize() {
    if (!visible() || !canvas) return;
    map.invalidateSize({pan: false});
    const size = map.getSize(), dpr = Math.min(MESH_LIVE.MAX_DPR, window.devicePixelRatio || 1);
    canvas.width = Math.ceil(size.x * dpr);
    canvas.height = Math.ceil(size.y * dpr);
    canvas.style.width = `${size.x}px`;
    canvas.style.height = `${size.y}px`;
    context.setTransform(dpr, 0, 0, dpr, 0, 0);
    schedule(true);
  }

  function schedule(redraw = false) {
    if (frame == null && visible() && ready &&
        ((running() && (replay || model.active.length)) || (redraw && replay))) frame = requestAnimationFrame(draw);
  }

  function draw(now) {
    frame = null;
    context.clearRect(0, 0, canvas.width, canvas.height);
    if (!visible() || !ready || (mode === 'live' && !running())) return;
    if (replay) {
      const changed = replay.advance(now);
      model.changedKeys(changed);
      if (changed.size) renderNodes(changed);
      replayProgress();
      if (replay.finished(now)) { endReplay('Replay beendet. Zurück zu Live, ohne Nachspielen.'); return; }
      now = replay.time(now);
      if (changed.size || packetTime == null || now - packetTime >= 1000) {
        // Historical inactivity is evaluated against the replay cursor, never today's clock.
        for (const [key, marker] of markers) if (!model.position(key, replay.sourceTime(performance.now()))) {
          marker.remove(); markers.delete(key);
        }
        status(); packetTime = now;
      }
    } else model.expire(now);
    const size = map.getSize();
    const displayed = [];
    for (const event of model.active) {
      const phase = meshLivePhase(now - event.started);
      if (!phase) continue;
      const a = map.latLngToContainerPoint(event.from), b = map.latLngToContainerPoint(event.to);
      if (Math.max(a.x, b.x) < 0 || Math.min(a.x, b.x) > size.x ||
          Math.max(a.y, b.y) < 0 || Math.min(a.y, b.y) > size.y) continue;
      displayed.push(event);
      const x = a.x + (b.x - a.x) * phase.progress, y = a.y + (b.y - a.y) * phase.progress;
      const inferred = model.style(event) === 'reconstructed';
      context.strokeStyle = MESH_LIVE.COLOR;
      context.fillStyle = MESH_LIVE.COLOR;
      context.globalAlpha = phase.alpha * (inferred ? 0.42 : 0.68);
      context.lineWidth = inferred ? 1.4 : 1.8;
      context.lineCap = 'round';
      context.setLineDash(inferred ? [5, 5] : []);
      context.beginPath(); context.moveTo(a.x, a.y); context.lineTo(x, y); context.stroke();
      if (phase.moving) {
        context.globalAlpha = inferred ? 0.65 : 0.85;
        context.shadowColor = MESH_LIVE.COLOR; context.shadowBlur = 5;
        context.beginPath(); context.arc(x, y, 2.5, 0, Math.PI * 2); context.fill();
        context.shadowBlur = 0;
      }
    }
    context.globalAlpha = 1;
    const pulses = effects.step(displayed, now, MESH_LIVE.TRAVEL_MS, key => model.node(key),
      key => { if (running()) harp.play(key); });
    for (const key of new Set([...pulsing, ...pulses.keys()])) {
      const dot = markers.get(key)?.getElement()?.querySelector('.meshlive-node-dot');
      if (dot) dot.style.transform = `scale(${pulses.get(key) || 1})`;
    }
    pulsing = new Set(pulses.keys());
    schedule();
  }

  function renderNodes(keys = model.nodeKeys()) {
    const now = replay ? replay.sourceTime(performance.now()) : Date.now();
    for (const key of keys) {
      const node = model.node(key, now), position = model.position(key, now);
      if (!position) {
        markers.get(key)?.remove(); markers.delete(key); continue;
      }
      const label = `${node.name || 'Ohne Namen'} [${key.slice(0, 6)}]`;
      const content = document.createElement('div'); content.className = 'map-marker-content';
      const dot = document.createElement('span');
      dot.className = `meshlive-node-dot ${mapTypes[node.node_type]?.[1] || 'other'}`;
      content.append(dot);
      const icon = L.divIcon({html: content, className: 'map-marker', iconSize: [24, 24], iconAnchor: [12, 12]});
      let marker = markers.get(key);
      if (!marker) {
        marker = L.marker(position, {icon, title: label, keyboard: true}).addTo(map);
        markers.set(key, marker);
      } else marker.setLatLng(position).setIcon(icon);
      const info = document.createElement('div'); info.className = 'map-node-info';
      info.textContent = `${label} · ${key} · Position vom ${new Date(node.position_time * 1000).toLocaleString('de-DE')}`;
      if (node.manual_source) {
        info.textContent = `${label} · ${key} · Name: ${node.name_source === 'manual' ? 'manuell' : 'ADVERT'} · ` +
          (node.position_source === 'manual' ? 'Position: externe Referenz, kein Aktivitätsnachweis' :
            `Position: ADVERT vom ${new Date(node.position_time * 1000).toLocaleString('de-DE')}`) +
          ` · Quelle: ${node.manual_source} · Manuell aktualisiert: ${new Date(node.manual_updated_at * 1000).toLocaleString('de-DE')} · ` +
          (node.last_seen == null ? 'Last ADVERT: None (manual)' :
            `Last ADVERT: ${new Date(node.last_seen * 1000).toLocaleString('de-DE')}`);
      }
      if (node.position_source === 'admin_override') {
        info.textContent = `${label} · ${key} · Manuelle Standortüberschreibung${node.approximate ? ' (ungefähr)' : ''}`;
      }
      marker.unbindTooltip().bindTooltip(document.createTextNode(label));
      marker.unbindPopup().bindPopup(info);
    }
  }

  async function refresh() {
    if (!visible() || !map || mode !== 'live') return;
    controller?.abort();
    const request = controller = new AbortController();
    ready = false; error = ''; clear(); status();
    try {
      const response = await fetch('/api/map-nodes?mesh_live=true', {signal: request.signal, cache: 'no-store'});
      if (!response.ok) throw Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (controller !== request || !visible() || mode !== 'live') return;
      repeaterMapVisibility.addKeys(data.map_repeater_keys);
      model.bootstrap(data);
      model.visibility.addKeys(repeaterMapVisibility.keys);
      model.hideCollidingAnimations();
      resetMarkers();
      renderNodes();
      ready = true; needsRefresh = false;
      if (running() && harp.context) harp.unlock();
    } catch (cause) {
      if (controller !== request || cause.name === 'AbortError') return;
      error = `Knoten konnten nicht geladen werden: ${cause.message}. Bitte „Knoten aktualisieren“ wählen.`;
    } finally {
      if (controller === request) { controller = null; status(); }
    }
  }

  function savedView() {
    try {
      const view = JSON.parse(localStorage.getItem('onair-meshlive-view'));
      if (Array.isArray(view?.center) && view.center.length === 2 &&
          view.center.every(Number.isFinite) && Math.abs(view.center[0]) <= 90 &&
          Number.isInteger(view.zoom) && view.zoom >= 0 && view.zoom <= 19) return view;
    } catch { /* Browser storage is optional. */ }
    return savedMapView();
  }

  function saveView() {
    if (!visible()) return;
    const center = map.getCenter();
    try {
      localStorage.setItem('onair-meshlive-view', JSON.stringify({
        center: [center.lat, center.lng], zoom: map.getZoom()
      }));
    } catch { /* Keep the map usable when storage is unavailable. */ }
  }

  function resizeNodeDots() {
    const size = Math.max(6, Math.min(14, 8 + (map.getZoom() - 10) * 0.75));
    map.getContainer().style.setProperty('--meshlive-node-size', `${size}px`);
  }

  function initialize() {
    if (!window.L) throw Error('Kartenbibliothek konnte nicht geladen werden. Bitte Seite neu laden.');
    model = new MeshLiveModel();
    const view = savedView();
    map = L.map('meshlive-map', {zoomAnimation: false, fadeAnimation: false}).setView(view.center, view.zoom);
    resizeNodeDots();
    map.on('zoomend', resizeNodeDots);
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    }).addTo(map);
    let tileErrors = false;
    tiles.on('loading', () => { tileErrors = false; });
    tiles.on('tileerror', () => { tileErrors = true; element('tiles-status').hidden = false; });
    tiles.on('load', () => { element('tiles-status').hidden = !tileErrors; });
    canvas = document.createElement('canvas'); canvas.className = 'meshlive-canvas';
    canvas.setAttribute('aria-hidden', 'true');
    context = canvas.getContext('2d');
    if (!context) throw Error('Canvas wird von diesem Browser nicht unterstützt.');
    map.getContainer().append(canvas);
    map.on('move zoom resize', () => schedule(true));
    map.on('moveend', saveView);
    element('tones').checked = harp.enabled;
    element('tones').disabled = !harp.Context;
    element('tones').title = harp.Context ? 'Harfenklänge für dargestellte Repeater; Aktivierung durch Klick' : 'Web Audio ist in diesem Browser nicht verfügbar';
    element('tones').addEventListener('change', () => {
      harp.setEnabled(element('tones').checked);
      if (running()) harp.unlock();
    });
    document.getElementById('panel-meshlive').addEventListener('click', () => {
      if (running()) harp.unlock();
    });
    resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(map.getContainer());
    window.visualViewport?.addEventListener('resize', resize);
    element('more').addEventListener('click', () => {
      const expanded = element('more').getAttribute('aria-expanded') !== 'true';
      element('more').setAttribute('aria-expanded', String(expanded));
      element('more').setAttribute('aria-label', `Weitere MeshLive-Einstellungen ${expanded ? 'ausblenden' : 'anzeigen'}`);
      element('more').closest('aside').classList.toggle('meshlive-expanded', expanded);
    });
    for (const kind of ['observed', 'reconstructed']) {
      element(kind).addEventListener('change', () => {
        model[kind] = element(kind).checked;
        if (replay) model.expireAnimations(animationTime());
        else model.expire(performance.now());
        context.clearRect(0, 0, canvas.width, canvas.height);
        schedule(true);
      });
    }
    element('pause').addEventListener('click', () => {
      paused = !paused; clear();
      element('pause').textContent = paused ? 'Animation fortsetzen' : 'Animation pausieren';
      element('pause').setAttribute('aria-pressed', String(paused)); status();
    });
    element('fit').addEventListener('click', () => {
      if (markers.size) map.fitBounds(L.latLngBounds([...markers.values()].map(marker => marker.getLatLng())), {padding: [30, 30], maxZoom: 14});
    });
    element('refresh').addEventListener('click', refresh);
    element('replay-start').addEventListener('click', startReplay);
    element('replay-end').addEventListener('click', () => endReplay());
    element('replay-pause').addEventListener('click', () => {
      if (!replay) return;
      if (replay.paused) { replay.resume(performance.now()); status(); schedule(); }
      else pauseReplay();
    });
    document.addEventListener('visibilitychange', () => {
      if (mode !== 'live') {
        if (!visible()) pauseReplay();
        else { resize(); if (replay) renderNodes(); }
        return;
      }
      if (!visible()) { clear(); controller?.abort(); needsRefresh = true; }
      else { resize(); refresh(); }
    });
  }

  function select(active) {
    opened = active;
    if (active && window.matchMedia('(max-width: 700px), (max-width: 950px) and (max-height: 500px)').matches) {
      document.getElementById('tab-meshlive').scrollIntoView({block: 'nearest', inline: 'nearest'});
    }
    if (mode !== 'live') {
      if (!active) pauseReplay();
      else { resize(); if (replay) renderNodes(); status(); }
      return;
    }
    if (!active) { clear(); controller?.abort(); needsRefresh = true; return; }
    try {
      if (!map) initialize();
      resize();
      if (needsRefresh) refresh();
      if (harp.enabled) harp.unlock();
    } catch (cause) {
      element('status').textContent = cause.message;
      element('status').dataset.error = 'true';
    }
  }

  function receive(data) {
    // This lightweight watermark runs even before initialization. Hidden tabs never replay.
    const packets = (data.receptions ?? (data.groups || []).flatMap(group => group.receptions || []))
      .filter(packet => Number.isSafeInteger(packet.number));
    const snapshot = data.type === 'snapshot';
    const fresh = packets.filter(packet => packet.number > highWater).sort((a, b) => a.number - b.number);
    if (snapshot) highWater = 0;
    for (const packet of packets) highWater = Math.max(highWater, packet.number);
    dropped = data.status?.dropped ?? dropped;
    // Keep the live watermark even across reconnects, but never learn, deduplicate,
    // refresh or draw live packets in the isolated replay model.
    if (mode !== 'live') { needsRefresh = true; return; }
    if (!model || !visible()) { needsRefresh = true; return; }
    try {
      if (snapshot) {
        resyncs++; clear(); model.expire(performance.now());
        // In-memory ADVERTs also cover the archive writer's commit delay.
        for (const packet of packets) model.learn(packet);
        refresh(); return;
      }
      const changed = new Set(), now = performance.now(), wallTime = Date.now();
      // Learn all identities first, so same-batch collisions cannot animate a false match.
      for (const packet of fresh) {
        const key = model.learn(packet);
        if (key) changed.add(key);
      }
      for (const packet of fresh) model.ingest(packet, now, wallTime, running());
      model.changedKeys(changed);
      if (changed.size) renderNodes(changed);
      // Expire inactive nodes without a polling query or a permanent timer.
      if (packetTime == null || now - packetTime > 60000) { renderNodes(); packetTime = now; }
      status(); schedule();
    } catch (cause) {
      // An optional visualization must never interrupt the existing text view.
      clear(); error = `MeshLive: ${cause.message}`; status();
    }
  }
  repeaterMapVisibility.listeners.add(() => {
    if (!model) return;
    model.visibility.addKeys(repeaterMapVisibility.keys);
    model.hideCollidingAnimations();
    if (map) {
      renderNodes();
      context.clearRect(0, 0, canvas.width, canvas.height);
      status();
      schedule(true);
    }
  });
  return {select, receive};
})();
