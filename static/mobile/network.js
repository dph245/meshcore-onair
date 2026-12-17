// Loaded only from More. The shell owns socket sequencing and policy changes.
function mobileNetwork(section, screen, signal, node, action) {
  const repeaters = section === 'repeaters';
  const overview = section === 'network';
  const time = stamp => stamp == null ? '—' : new Date(typeof stamp === 'number' ? stamp * 1000 : stamp)
    .toLocaleString('de-DE', {dateStyle: 'short', timeStyle: 'medium'});
  const number = value => value == null ? '—' : value.toLocaleString('de-DE', {maximumFractionDigits: 6});
  const line = text => node('p', '', text);
  const search = node('input', '');
  search.type = 'search';
  search.placeholder = repeaters ? 'Name, Schlüssel oder Präfix' : 'Name oder Observer-ID';
  search.setAttribute('aria-label', search.placeholder);
  const note = line('Warte auf Daten …');
  note.setAttribute('role', 'status');
  const list = node('div', 'net-list');
  const panel = node('section', 'net-panel');
  if (!overview) panel.append(search);
  panel.append(note, list);
  screen.replaceChildren(panel);
  screen.scrollTop = 0;

  function card(name, badge, summary) {
    const heading = node('summary', '', node('strong', '', name), node('span', '', badge), line(summary));
    return node('details', 'net-card', heading);
  }

  // Keep expanded rows and keyboard focus across status updates.
  const rows = new Map();
  function show(items, context, build) {
    const query = search.value.trim().toLowerCase();
    const visible = new Set();
    let position = 0;
    for (const item of items) {
      if (![item.name, item.id, ...(item.tokens || [])].some(v => v?.toLowerCase().includes(query))) continue;
      visible.add(item.id);
      const signature = JSON.stringify(item);
      const old = rows.get(item.id);
      const next = list.children[position++];
      if (old?.signature === signature) {
        if (next !== old.element) list.insertBefore(old.element, next || null);
        continue;
      }
      const element = build(item);
      if (old) {
        const focused = old.element.firstChild === document.activeElement;
        element.open = old.element.open;
        old.element.replaceWith(element);
        if (focused) element.firstChild.focus({preventScroll: true});
      } else list.insertBefore(element, next || null);
      rows.set(item.id, {signature, element});
    }
    for (const [id, row] of rows) {
      if (!visible.has(id)) {
        row.element.remove();
        rows.delete(id);
      }
    }
    const label = (visible.size ? number(visible.size) : 'Keine Treffer') + ' · ' + context;
    if (note.textContent !== label) note.textContent = label;
  }

  if (repeaters) {
    let request, items;
    function draw() {
      if (!items) return;
      show(items, 'Zuletzt gehört innerhalb von 8 h', item => {
        const full = item.id.length === 64;
        const row = card(item.name || item.id, full ? 'Schlüssel' : 'Präfix ' + item.id,
          time(item.last_seen) + ' · RSSI ' + number(item.rssi) + ' dBm');
        row.append(node('code', '', item.id), line(full ? 'Beobachtete Präfixe · ' + item.tokens.join(', ')
          : 'Präfix ohne eindeutigen vollständigen Schlüssel'),
          line('Empfänge insgesamt · ' + number(item.count)),
          line('RSSI gesamt · ' + number(item.min_rssi) + ' bis ' + number(item.max_rssi) + ' dBm'));
        for (const sample of item.observers) {
          row.append(node('strong', '', sample.origin || 'Observer'), node('code', '', sample.origin_id || 'Ohne ID'),
            line(time(sample.last_seen) + ' · ' + number(sample.rssi) + ' dBm'));
        }
        return row;
      });
    }
    async function load() {
      if (request || signal.aborted || document.hidden) return;
      search.disabled = true;
      const controller = request = new AbortController();
      note.textContent = 'Repeater werden geladen …';
      const timeout = setTimeout(() => controller.abort(), 15000);
      try {
        const response = await fetch('/api/repeaters', {signal: controller.signal, cache: 'no-store'});
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (request !== controller) return;
        items = data.items;
        search.disabled = false;
        draw();
      } catch {
        if (request === controller) note.replaceChildren('Abruf fehlgeschlagen. ', action('Erneut versuchen', load));
      } finally {
        clearTimeout(timeout);
        if (request === controller) request = null;
      }
    }
    function stop() {
      request?.abort();
      request = null;
    }
    signal.addEventListener('abort', stop);
    document.addEventListener('visibilitychange', () => document.hidden ? stop() : load(), {signal});
    search.oninput = draw;
    load();
    return;
  }

  let state, timer;
  const fields = ['frequency_hz', 'bandwidth_hz', 'spreading_factor', 'coding_rate'];
  function observer({id, name, last, active, radio, noise, aged, connected}) {
    const p = radio?.profile || {};
    const profile = fields.some(key => p[key] != null)
      ? [p.frequency_hz == null ? 'Frequenz —' : number(p.frequency_hz / 1e6) + ' MHz',
         p.bandwidth_hz == null ? 'BW —' : number(p.bandwidth_hz / 1000) + ' kHz',
         'SF ' + number(p.spreading_factor), 'CR ' + (p.coding_rate == null ? '—' : '4/' + p.coding_rate)].join(' · ')
      : 'Funkprofil unbekannt';
    const row = card(name || id, active ? 'Aktiv' : 'Offline', [profile, radio?.ambiguous && 'widersprüchlich',
      aged && 'veraltet', !connected && 'zuletzt gemeldet'].filter(Boolean).join(' · '));
    row.append(node('code', '', id), line('Letzter Kontakt · ' + time(last)));
    if (radio) row.append(line('Letzte Profilangabe · ' + time(radio.last_confirmed_at)));
    if (noise) row.append(line('Noise Floor · ' + number(noise.noise_floor) + ' dBm'),
      line('Quellzeit · ' + time(noise.status_at)), line('OnAir-Empfang · ' + time(noise.received_at)));
    return row;
  }

  function draw() {
    if (!state || document.hidden) return;
    const now = Date.now() / 1000;
    const contacts = Object.entries(state.observer_activity).filter(([id, c]) => id && now - c.last_contact <= 86400)
      .map(([id, c]) => ({id, name: c.origin, last: c.last_contact, active: now - c.last_contact < 900}));
    if (overview) {
      const archive = state.archive || {};
      note.textContent = state.connected ? 'MQTT verbunden' : 'MQTT getrennt · letzter Stand';
      const stats = node('dl', 'net-card');
      for (const [label, value] of [
        ['Aktiv unter 15 min', contacts.filter(c => c.active).length], ['Observer in 24 h', contacts.length],
        ['Empfangen', state.received], ['Archiviert', archive.saved],
        ['Überlastverluste', state.dropped], ['Archivverluste', archive.dropped],
      ]) stats.append(node('dt', '', label), node('dd', '', number(value)));
      list.replaceChildren(stats, line('Paket- und Verlustzähler seit Dienststart. Fehlende Kontakte belegen keinen Funkausfall.'));
      if (archive.error) list.prepend(line('Archivfehler · ' + archive.error));
      return;
    }
    const profiles = new Map((state.radio_observers || []).map(r => [r.origin_id, r]));
    const readings = new Map();
    for (const reading of state.noise_observers || []) {
      if (!(Date.parse(reading.status_at || reading.received_at) > (now - 86400) * 1000)) continue;
      const id = reading.origin_id?.trim();
      readings.set(/^[a-f0-9]{64}$/i.test(id) ? id.toLowerCase() : id, reading);
    }
    for (const item of contacts) {
      item.radio = profiles.get(item.id);
      item.noise = readings.get(item.id);
      item.connected = state.connected;
      item.aged = fields.some(key => now - (item.radio?.field_times?.[key] ?? Infinity) >= 86400);
    }
    show(contacts, 'Kontakt in 24 h · aktiv unter 15 min', observer);
  }
  search.oninput = draw;
  function suspend() {
    clearInterval(timer);
    timer = null;
    if (state) {
      state.connected = false;
      draw();
    }
  }
  signal.addEventListener('abort', () => clearInterval(timer));
  return {suspend, receive(frame) {
    const previous = frame.type === 'snapshot' ? {} : state;
    state = {...previous, ...frame.status,
      observer_activity: {...previous.observer_activity, ...frame.status?.observer_activity}};
    if (!timer) {
      draw();
      timer = setInterval(draw, 2000);
    }
  }};
}
