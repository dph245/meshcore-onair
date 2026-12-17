const tabs = [...document.querySelectorAll('[role="tab"]')];
function selectTab(selected, navigate = true) {
  const path = selected.id === 'tab-channels' ? ChannelView.path() : selected.pathname;
  if (navigate && location.pathname !== path) {
    history.pushState(null, '', path);
  }
  for (const tab of tabs) {
    const active = tab === selected;
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
    document.getElementById(tab.getAttribute('aria-controls')).hidden = !active;
  }
  updateFavoriteStar();
  networkDashboard.sync();
  updateTraceLayout();
  keepActiveTabVisible();
  if (selected.id === 'tab-live') render(true, new Set());
  if (selected.id === 'tab-noise') renderNoise((paused ? displayedStatus : status).noise_history || []);
  if (selected.id === 'tab-raw') renderRaw();
  if (selected.id === 'tab-channels') ChannelView.open();
  if (selected.id === 'tab-archive') loadArchiveStats();
  if (selected.id === 'tab-observer-status') connection();
  if (selected.id === 'tab-observers') loadObservers();
  if (selected.id === 'tab-repeaters') loadRepeaters();
  if (selected.id === 'tab-discovery') loadDiscovery();
  if (selected.id === 'tab-trace') showTraceWorkspace();
  else window.TraceLinks?.sync();
  if (selected.id === 'tab-map') showNodeMap();
  if (selected.id === 'tab-neighbors') loadNeighbors();
  window.RFNeighbors?.select(selected.id === 'tab-rf-neighbors');
  window.PrefixExplorer?.select(selected.id === 'tab-prefix-explorer');
  if (selected.id === 'tab-routes') loadRouteNodes();
  window.MeshLive?.select(selected.id === 'tab-meshlive');
}
// Move only the navigation strip, never the document or the active panel.
function keepActiveTabVisible() {
  const selected = tabs.find(tab => tab.getAttribute('aria-selected') === 'true');
  const strip = selected?.parentElement;
  if (!strip || strip.scrollWidth <= strip.clientWidth) return;
  const item = selected.getBoundingClientRect(), bounds = strip.getBoundingClientRect();
  if (item.left < bounds.left) strip.scrollLeft += item.left - bounds.left - 8;
  else if (item.right > bounds.right) strip.scrollLeft += item.right - bounds.right + 8;
}
window.addEventListener('resize', keepActiveTabVisible);
// Safe-area and neighboring controls can resize the strip without a window resize.
new ResizeObserver(keepActiveTabVisible).observe(document.querySelector('.tabs'));
const liveFilterToggle = document.getElementById('live-filter-toggle');
liveFilterToggle.addEventListener('click', () => {
  const expanded = liveFilterToggle.getAttribute('aria-expanded') !== 'true';
  liveFilterToggle.setAttribute('aria-expanded', String(expanded));
  document.getElementById('panel-live').classList.toggle('filters-expanded', expanded);
});
// Leaflet restores window scroll after focusing a map, but not nested panel
// scroll. Focus first without scrolling so a touch-generated click keeps its target.
for (const id of ['node-map', 'meshlive-map']) {
  const container = document.getElementById(id);
  container.addEventListener('mousedown', event => {
    if (!event.target.closest('a,button,input,select,summary')) container.focus({preventScroll: true});
  }, {capture: true});
}
for (const [index, tab] of tabs.entries()) {
  tab.addEventListener('click', event => {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    selectTab(tab);
  });
  tab.addEventListener('keydown', event => {
    let next;
    if (event.key === ' ') next = index;
    else if (event.key === 'ArrowRight') next = (index + 1) % tabs.length;
    else if (event.key === 'ArrowLeft') next = (index + tabs.length - 1) % tabs.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = tabs.length - 1;
    else return;
    event.preventDefault();
    selectTab(tabs[next]);
    tabs[next].focus();
  });
}

let rawPackets = [];
const rawOutput = document.getElementById('raw-output');
const rawFollow = document.getElementById('raw-follow');
function renderRaw() {
  if (paused || document.getElementById('panel-raw').hidden) return;
  const output = rawPackets.join('') || 'Noch keine RX-Pakete empfangen.';
  if (rawOutput.textContent !== output) rawOutput.textContent = output;
  if (rawFollow.checked) rawOutput.scrollTop = rawOutput.scrollHeight;
}
rawFollow.addEventListener('change', renderRaw);
const groups = new Map(), expanded = new Set();
let paused = false, status = {}, socket;
const body = document.getElementById('packets');
const text = (tag, value, className) => {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
};
const measurement = (value, unit) => value == null ? '—' : `${value} ${unit}`;
function appendPayloadDetails(container, decoded) {
  if (!decoded.payload_summary) return;
  container.append(text('div', decoded.payload_summary));
  for (const field of decoded.payload_fields || []) {
    container.append(text('pre', `${field.label}: ${field.value}`));
  }
  if (decoded.payload_status) container.append(text('div', decoded.payload_status, 'muted'));
}
// Central thresholds for the live SNR indicator; values are in dB.
const snrThresholds = { low: -2, high: 0 };
function snrMeasurement(value) {
  const display = text('span', '', 'snr-reading');
  display.append(text('span', measurement(Number.isFinite(value) ? value : null, 'dB')));
  if (!Number.isFinite(value)) return display;
  const level = value < snrThresholds.low ? 1 : value <= snrThresholds.high ? 2 : 3;
  const bars = text('span', '', `snr-bars snr-level-${level}`);
  bars.setAttribute('aria-hidden', 'true');
  display.title = `SNR: ${value} dB · ${level} von 3 Balken`;
  for (let index = 1; index <= 3; index++) {
    bars.append(text('span', '', index <= level ? 'active' : ''));
  }
  display.append(bars);
  return display;
}
function scopeLabel(decoded) {
  if (decoded.scope_label) return decoded.scope_label;
  if (![0, 3].includes(decoded.route_type)) return 'Kein Scope';
  // Transport code 1 is a packet-dependent uint16 in little-endian order.
  // Derive this from the existing field so archived receptions work as well.
  const raw = decoded.transport_code;
  if (typeof raw !== 'string' || !/^[0-9a-f]{8}$/i.test(raw)) return 'Unbekannt';
  return `Unbekannt (0x${(raw.slice(2, 4) + raw.slice(0, 2)).toUpperCase()})`;
}
const liveFilter = document.getElementById('live-repeater');
const liveObserver = document.getElementById('live-observer');
const liveSearch = document.getElementById('live-search');
const liveType = document.getElementById('live-type');
const liveRoute = document.getElementById('live-route');
const liveTypes = new Set(), liveRoutes = new Set();
const liveObservers = new Map();

function addLiveOption(select, known, value) {
  if (!value || known.has(value)) return;
  known.add(value);
  const option = new Option(value, value);
  const next = Array.from(select.options).find(item => item.value && item.value.localeCompare(value) > 0);
  select.insertBefore(option, next || null);
}
function liveObserverId(packet) {
  const id = packet.origin_id;
  // TRACE and other receptions can serialize the same public key differently.
  return id && /^[0-9a-f]{64}$/i.test(id) ? id.toLowerCase() : id;
}
function updateLiveOptions(source) {
  let changed = false;
  for (const group of source) {
    for (const packet of group.receptions) {
      addLiveOption(liveType, liveTypes, packet.decoded.payload_name);
      addLiveOption(liveRoute, liveRoutes, packet.decoded.route_name);
      const id = liveObserverId(packet);
      if (!id) continue;
      const label = observerLabel({origin_id: id, origin: packet.origin}, true);
      if (liveObservers.get(id) !== label) {
        liveObservers.set(id, label);
        changed = true;
      }
    }
  }
  if (!changed) return;
  const selected = liveObserver.value;
  const all = text('option', 'Alle Observer');
  all.value = '';
  liveObserver.replaceChildren(all);
  for (const [id, label] of [...liveObservers].sort((a, b) => a[1].localeCompare(b[1], 'de'))) {
    const option = text('option', label);
    option.value = id;
    option.title = id;
    liveObserver.append(option);
  }
  liveObserver.value = selected;
}
let displayedGroups = [], displayedStatus = {};
function matchesRepeater(packet, query) {
  const d = packet.decoded;
  // DIRECT paths describe destinations, not the transmitting repeater.
  if (packet.direction !== 'rx' || ![0, 1].includes(d.route_type)) return false;
  if (d.hops.length) {
    return [d.hops[d.hops.length - 1], packet.last_hop]
      .some(value => value.toLowerCase().includes(query));
  }
  const a = d.advert;
  return Boolean(a && !d.advert_status && a.node_type === 2 && a.signature_status === 'Gültig'
    && [a.public_key, a.name || ''].some(value => value.toLowerCase().includes(query)));
}
function liveTextMatches(packet, search) {
  const d = packet.decoded;
  return [packet.observer_hash, packet.origin, packet.origin_id, packet.last_hop,
    d.group_text, d.group_channel, d.payload_summary, d.advert?.name, d.advert?.public_key,
    scopeLabel(d), ...(d.hop_labels || []), ...d.hops]
    .some(field => typeof field === 'string' && field.toLowerCase().includes(search));
}

function filteredLiveGroups(source, query, observerId = '', search = '', type = '', route = '') {
  return source.flatMap(group => {
    if (!query && !observerId && !search && !type && !route) return [group];
    const receptions = group.receptions.filter(packet =>
      (!type || packet.decoded.payload_name === type) &&
      (!route || packet.decoded.route_name === route) &&
      (!observerId || liveObserverId(packet) === observerId) &&
      (!query || matchesRepeater(packet, query)) && (!search || liveTextMatches(packet, search)));
    if (!receptions.length) return [];
    return [{...group, receptions, latest: receptions[receptions.length - 1]}];
  }).sort((a, b) => b.latest.number - a.latest.number);
}
function receptionsBySnr(receptions) {
  return [...receptions].sort((a, b) => {
    const aSnr = Number.isFinite(a.snr) ? a.snr : -Infinity;
    const bSnr = Number.isFinite(b.snr) ? b.snr : -Infinity;
    return aSnr === bSnr ? b.number - a.number : bSnr - aSnr;
  });
}
function receptionLastHop(packet) {
  const d = packet.decoded;
  // Also correct older archived/buffered packets with a misleading last_hop.
  return d.payload_type === 9 || [2, 3].includes(d.route_type) ? 'Unbekannt' : packet.last_hop;
}
function receptionPath(packet) {
  const d = packet.decoded, direct = [2, 3].includes(d.route_type);
  const container = text('div', '', 'packet-path');
  if (d.payload_type === 9) {
    container.append(text('div', 'TRACE · Route und SNR siehe Inhalt', 'muted'));
    return container;
  }
  const hops = d.hops || [];
  container.append(text('div', direct ? `Restpfad · ${hops.length} Hops ausstehend` : `Empfangspfad · ${hops.length} Hops`, 'muted'));
  const chain = text('div', '', 'packet-path-chain');
  hops.forEach((hash, index) => {
    if (index) chain.append(text('span', '→', 'muted packet-path-arrow'));
    const hop = text('span', d.hop_labels?.[index] || hash, 'packet-path-hop');
    hop.title = `Hop ${index + 1} · Hash ${hash}`;
    if (direct && index === 0) {
      hop.className += ' packet-path-next';
      hop.append(text('small', ' · nächster Hop'));
    }
    chain.append(hop);
  });
  if (!hops.length) chain.append(text('span', direct ? 'Keine weiteren Repeater im Paketpfad' : 'Ohne Repeater-Hop', 'muted'));
  container.append(chain);
  container.title = direct
    ? 'Verbleibender Weiterleitungspfad dieses Empfangs. Bereits durchlaufene Hops und letzter Sender sind daraus nicht bestimmbar. Ein leerer Restpfad bestätigt keinen Empfang am Ziel.'
    : 'Im Paket aufgezeichnete Repeater in Empfangsreihenfolge.';
  return container;
}
// Each entry owns the summary row and, when expanded, its adjacent detail row.
const liveRows = new Map();
function appendRepeaterMapAction(container, packet) {
  const key = repeaterMapVisibility.repeaterKey(packet);
  if (!key || !/^[a-f0-9]{64}$/i.test(key)) return;
  container.append(repeaterMapLink(key, packet.decoded.advert.name, 'Repeater auf Karte'));
}

function renderLiveGroup(group, filtered) {
  const fragment = document.createDocumentFragment();
  const p = group.latest, d = p.decoded, open = expanded.has(group.id);
  const receptions = receptionsBySnr(group.receptions);
  const row = text('tr', '', open ? 'packet packet-expanded' : 'packet');
  const time = text('td', '');
  const toggle = text('button', `${open ? '▾' : '▸'} ${p.time}`, 'expand');
  toggle.setAttribute('aria-expanded', String(open));
  toggle.setAttribute('aria-label', `Paket ${p.observer_hash || p.number}: Details`);
  toggle.onclick = () => { open ? expanded.delete(group.id) : expanded.add(group.id); render(true, new Set([group.id])); };
  time.append(toggle); row.append(time);
  const type = text('td', '');
  type.append(text('span', d.payload_name, 'live-packet-type'));
  row.append(type, text('td', d.route_name, 'live-route'));
  row.append(text('td', scopeLabel(d)));
  const content = text('td', '', 'message');
  if (d.payload_name === 'GRP_TXT') {
    if (d.group_text != null) {
      content.append(text('div', d.group_channel, 'muted'));
      content.append(text('div', d.group_text));
    } else {
      content.append(text('span', d.group_text_status || 'Nicht entschlüsselbar', 'muted'));
    }
  } else if (d.payload_name === 'ADVERT') {
    const advert = d.advert;
    if (advert) {
      content.append(text('div', `${advert.name || 'Ohne Namen'} · ${advert.node_type_name}`));
      if (advert.latitude != null) {
        content.append(text('div', `${advert.latitude.toFixed(6)}, ${advert.longitude.toFixed(6)}`, 'muted'));
      }
    }
    if (d.advert_status) content.append(text('div', d.advert_status, 'muted'));
  } else if (d.payload_summary) {
    content.append(text('div', d.payload_summary));
    if (d.trace) {
      const {route, snrs} = d.trace;
      content.append(text('div', `Route: ${route.join(' → ') || 'Leer'}`, 'muted'));
      content.append(text('div', `Hops: ${snrs.length}/${route.length} mit SNR-Messung`, 'muted'));
      const hopSnrs = route.map((_, index) =>
        `Hop ${index + 1}: ${index < snrs.length ? `${snrs[index]} dB` : 'ausstehend'}`);
      content.append(text('div', `SNR: ${hopSnrs.join(' · ') || 'Noch keine'}`, 'muted'));
    }
    if (d.payload_status) content.append(text('div', d.payload_status, 'muted'));
  }
  row.append(content);
  const pathCell = text('td', '', 'live-path');
  pathCell.append(text('div', `Last Hop: ${receptionLastHop(p)}`), receptionPath(p));
  row.append(pathCell);
  const rssiCell = text('td', '');
  rssiCell.append(text('div', measurement(p.rssi, 'dBm'), 'live-reception-line'));
  const snrCell = text('td', '');
  const latestSnr = text('div', '', 'live-reception-line');
  latestSnr.append(snrMeasurement(p.snr));
  snrCell.append(latestSnr);
  const hopCount = text('td', d.hop_count);
  hopCount.title = d.payload_type === 9 ? 'Anzahl SNR-Messwerte' : [2, 3].includes(d.route_type) ? 'Noch ausstehende Repeater-Hops' : 'Aufgezeichnete Repeater-Hops';
  row.append(rssiCell, snrCell, hopCount);
  const repeats = text('td', '');
  const hashLabel = text('div', '', 'live-reception-line live-reception-summary');
  hashLabel.append(text('span', p.observer_hash?.slice(0, 6) || 'ohne Hash', 'live-hash'),
    ` · ${group.count} ${group.count === 1 ? 'Empfang' : 'Empfänge'}`);
  hashLabel.title = `${p.observer_hash || 'ohne Hash'} · Empfangsbeobachtungen über alle Observer, keine Anzahl von Weiterleitungen`;
  if (group.count === 1) {
    hashLabel.classList.add('live-reception-single');
    const observer = text('span', ` via Observer ${observerLabel(p, true)}`, 'muted live-observer');
    observer.title = observerLabel(p);
    hashLabel.append(observer);
  }
  repeats.append(hashLabel);
  if (filtered) {
    repeats.append(text('div', `${group.receptions.length} passende gespeicherte Empfänge`, 'muted live-reception-line'));
    for (const cell of [rssiCell, snrCell]) cell.append(text('div', '', 'live-reception-line'));
  }
  if (group.count > 1) {
    const hopList = text('div', '', 'muted');
    hopList.title = 'Empfänge nach SNR absteigend (maximal 50); Messwerte in den RSSI- und SNR-Spalten';
    for (const reception of receptions) {
      const hop = text('div', receptionLastHop(reception), 'live-reception-line');
      hop.append(text('span', ` via Observer ${observerLabel(reception, true)}`, 'live-observer'));
      rssiCell.append(text('div', measurement(reception.rssi, 'dBm'), 'live-reception-line'));
      const snr = text('div', '', 'live-reception-line');
      snr.append(snrMeasurement(reception.snr));
      snrCell.append(snr);
      hop.title = observerLabel(reception);
      hopList.append(hop);
    }
    repeats.append(hopList);
  }
  row.append(repeats);
  fragment.append(row);
  if (open) {
    const detail = text('tr', '', 'detail'), cell = text('td', ''); cell.colSpan = 10;
    const stations = new Set(receptions.map(liveObserverId).filter(Boolean));
    const summary = text('div', '', 'live-group-info');
    summary.append(text('strong', p.observer_hash || 'Ohne Hash'),
      text('span', `${group.count} gesamt · ${receptions.length} ${filtered ? 'passende ' : ''}gespeichert`),
      text('span', `${stations.size} ${stations.size === 1 ? 'bekannter' : 'bekannte'} Observer`),
      text('span', `Bester SNR: ${measurement(receptions[0].snr, 'dB')}`),
      text('span', `Zuerst lokal: ${group.first_seen}`, 'muted'));
    cell.append(summary);
    for (const reception of receptions) {
      const decoded = reception.decoded, section = text('section', '', 'reception');
      const block = text('div', '', 'live-evidence');
      const bytes = text('div', '', 'live-bytes');
      section.append(block, bytes);
      const receptionSummary = text('div', `#${reception.number} · ${reception.time} · ${decoded.route_name} · ${measurement(reception.rssi, 'dBm')} · `);
      receptionSummary.append(snrMeasurement(reception.snr));
      block.append(receptionSummary);
      const observer = text('div', `Observer: ${observerLabel(reception)}`, 'live-observer');
      observer.title = observerLabel(reception);
      block.append(observer);
      if (liveObserverId(reception) && !liveObserver.value) {
        const isolate = text('button', 'Nur diesen Observer', 'ui-control');
        isolate.type = 'button';
        isolate.onclick = () => {
          liveObserver.value = liveObserverId(reception);
          render(true);
          liveObserver.focus({preventScroll: true});
        };
        block.append(isolate);
      }
      appendRepeaterMapAction(block, reception);
      const path = receptionPath(reception);
      block.append(path);
      if ([2, 3].includes(decoded.route_type) && decoded.payload_type !== 9) block.append(text('div', path.title, 'muted'));
      block.append(text('div', `Scope: ${scopeLabel(decoded)}`));
      appendPayloadDetails(block, decoded);
      if (decoded.advert) {
        const a = decoded.advert;
        block.append(text('div', `Advert: ${a.name || 'Ohne Namen'} · ${a.node_type_name}`));
        if (a.latitude != null) block.append(text('div', `Position${a.approximate ? ' (ungefähr)' : ''}: ${a.latitude.toFixed(6)}, ${a.longitude.toFixed(6)}`));
        block.append(text('pre', `Public Key: ${a.public_key}\nAdvert-Zeit: ${new Date(a.timestamp * 1000).toISOString()} (Unix: ${a.timestamp})\nFlags: ${a.flags == null ? '—' : '0x' + a.flags.toString(16).padStart(2, '0')} · Feature 1: ${a.feature_1 ?? '—'} · Feature 2: ${a.feature_2 ?? '—'}\nSignatur (${a.signature_status}): ${a.signature ?? 'ausgeblendet'}`));
      }
      if (decoded.advert_status) block.append(text('div', decoded.advert_status, 'muted'));
      const pathSize = decoded.payload_type === 9 ? 'SNR-Pfad: 1 Byte je Messwert' : `Hashgröße: ${decoded.hash_size} Byte`;
      bytes.append(text('div', `Transport-Code: ${decoded.transport_code || '—'} · ${pathSize} · Länge: ${measurement(reception.length, 'B')}`));
      bytes.append(text('pre', `Raw: ${reception.raw_hex ?? 'ausgeblendet'}\nPayload: ${decoded.payload_hex ?? 'ausgeblendet'}\nHeader: 0x${decoded.header.toString(16).padStart(2, '0')} · Payload-Typ: ${decoded.payload_type} · Version: ${decoded.payload_ver} · Path-Length: 0x${decoded.path_len_raw.toString(16).padStart(2, '0')}\nHop-Hashes: ${decoded.hops.join(' → ') || '—'}\nLokal empfangen: ${reception.received_at}`));
      cell.append(section);
    }
    detail.append(cell); fragment.append(detail);
  }
  return [...fragment.childNodes];
}
let liveTableDirty = false;
function renderLiveTable(changedIds) {
  if (document.getElementById('panel-live').hidden) {
    if (changedIds === null || changedIds.size) liveTableDirty = true;
    return;
  }
  if (liveTableDirty) { changedIds = null; liveTableDirty = false; }
  const query = liveFilter.value.trim().toLowerCase();
  updateLiveOptions(changedIds === null ? displayedGroups
    : displayedGroups.filter(group => changedIds.has(group.id)));
  const observerId = liveObserver.value;
  const search = liveSearch.value.trim().toLowerCase();
  const filtered = Boolean(query || observerId || search || liveType.value || liveRoute.value);
  if (changedIds === null || changedIds.size) {
    const panel = document.getElementById('panel-live');
    const scroller = body.closest('.live-table-scroll');
    const top = panel.scrollTop, left = scroller.scrollLeft;
    const sorted = filteredLiveGroups(displayedGroups, query, observerId, search, liveType.value, liveRoute.value);
    if (changedIds === null) {
      const fragment = document.createDocumentFragment();
      liveRows.clear();
      for (const group of sorted) {
        const rows = renderLiveGroup(group, filtered);
        liveRows.set(group.id, rows);
        fragment.append(...rows);
      }
      body.replaceChildren(fragment);
    } else {
      // Remove replaced/evicted groups first, including any expanded details.
      for (const id of changedIds) {
        for (const row of liveRows.get(id) || []) row.remove();
        liveRows.delete(id);
      }
      // Unchanged rows keep their nodes and relative order. Insert only changed
      // groups before their next visible neighbor in the existing sort order.
      let next = null;
      for (let index = sorted.length - 1; index >= 0; index--) {
        const group = sorted[index];
        let rows = liveRows.get(group.id);
        if (!rows) {
          rows = renderLiveGroup(group, filtered);
          liveRows.set(group.id, rows);
          for (const row of rows) body.insertBefore(row, next);
        }
        next = rows[0];
      }
    }
    // Keep both scroll axes stable, including when rows above the viewport change.
    panel.scrollTop = top;
    scroller.scrollLeft = left;
  }
  document.getElementById('empty').hidden = liveRows.size > 0;
  document.getElementById('empty').textContent = filtered
    ? 'Keine passenden Empfänge im Live-Puffer. Filter ändern oder zurücksetzen.'
    : 'Noch keine RX-Pakete empfangen. Die Ansicht aktualisiert sich automatisch.';
  document.getElementById('live-filter-status').textContent = filtered
    ? `${liveRows.size} von ${displayedGroups.length} Paketgruppen · nur passende gespeicherte Empfänge${paused ? ' · Ansicht pausiert' : ''}` : '';
}
function render(force = false, changedIds = null) {
  if (paused && !force) return;
  if (!paused) {
    displayedGroups = [...groups.values()];
    displayedStatus = status;
    renderNoise(status.noise_history || []);
    renderRaw();
  }
  renderLiveTable(changedIds);
  const counts = document.getElementById('counts');
  let summary = `${displayedGroups.length} Paketgruppen · ${displayedStatus.received || 0} RX seit Start · ${displayedStatus.dropped || 0} bei Überlast verworfen`;
  if (displayedStatus.archive) {
    summary += ` · ${displayedStatus.archive.saved} archiviert seit Start`;
    if (displayedStatus.archive.error || displayedStatus.archive.dropped) {
      summary += ` · Archivproblem: ${displayedStatus.archive.error || ''} · ${displayedStatus.archive.dropped} verworfen`;
    }
  }
  if (counts.textContent !== summary) counts.textContent = summary;
}
for (const input of [liveFilter, liveSearch]) input.addEventListener('input', () => render(true));
for (const select of [liveObserver, liveType, liveRoute]) select.addEventListener('change', () => render(true));
document.getElementById('live-filter-reset').onclick = () => {
  liveFilter.value = '';
  liveObserver.value = liveSearch.value = liveType.value = liveRoute.value = '';
  render(true);
  liveFilter.focus();
};
function renderConnection() {
  const online = socket.readyState === WebSocket.OPEN;
  const connected = online && status.connected;
  const node = document.getElementById('connection');
  const label = online
    ? (connected ? `● MQTT verbunden · ${paused ? 'Ansicht pausiert' : 'Live'}` : '● MQTT getrennt · warte auf Verbindung')
    : '● WebSocket getrennt · verbinde erneut …';
  if (node.textContent !== label) node.textContent = label;
  const className = connected ? 'online' : 'offline';
  if (node.className !== className) node.className = className;
  return connected;
}
function connection() {
  const connected = renderConnection();
  if (!document.getElementById('panel-observer-status').hidden) {
    renderObserverStatus(status.observer_activity || {}, status.noise_observers || [],
                         status.radio_observers || [], Boolean(connected));
  }
}
function applyReceptionDelta({receptions, status, evictions}) {
  const changedIds = new Set();
  for (const [index, packet] of receptions.entries()) {
    const id = packet.group_id;
    let group = groups.get(id);
    if (!group) group = {id, count: 0, first_seen: packet.received_at, receptions: []};
    // Paused rendering retains the previous group objects and their reception lists.
    else if (!changedIds.has(id)) group = {...group, receptions: [...group.receptions]};
    group.count++;
    group.latest = packet;
    group.receptions.push(packet);
    if (group.receptions.length > status.max_receptions) group.receptions.shift();
    groups.set(id, group);
    changedIds.add(id);
    const evicted = evictions?.[index];
    if (evicted !== undefined) {
      groups.delete(evicted);
      changedIds.add(evicted);
    }
  }
  return changedIds;
}
let publicViewRevision;
function connect() {
  const stream = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws?stream=delta`);
  socket = stream;
  let sequence = null, desynced = false;
  stream.onopen = connection;
  stream.onmessage = event => {
    if (desynced || socket !== stream) return;
    const data = JSON.parse(event.data);
    const revision = data.status?.public_policy_revision ?? data.status?.public_view_revision;
    if (revision !== undefined) {
      if (publicViewRevision !== undefined && revision !== publicViewRevision) {
        desynced = true;
        window.location.reload();
        return;
      }
      publicViewRevision = revision;
    }
    let changedIds = null;
    if (data.type === 'snapshot') {
      sequence = data.seq ?? null;
      groups.clear();
      rawPackets = [];
    } else {
      if ((sequence !== null || data.seq !== undefined || data.type === 'delta') &&
          (sequence === null || data.seq !== sequence + 1)) {
        // The socket is server-only. Reconnect to acquire a fresh baseline.
        desynced = true;
        stream.close();
        return;
      }
      sequence = data.seq ?? null;
      changedIds = data.type === 'delta' ? applyReceptionDelta(data)
        : new Set([...(data.removed || []), ...(data.groups || []).map(group => group.id)]);
    }
    rawPackets = rawPackets.concat(data.raw_packets || []).slice(-500);
    for (const id of data.removed || []) groups.delete(id);
    for (const group of data.groups || []) groups.set(group.id, group);
    for (const id of expanded) if (!groups.has(id)) expanded.delete(id);
    if (data.status) {
      // Packet updates omit unchanged radio profiles. Snapshots reset the baseline.
      if (data.type === 'snapshot') {
        status = data.status;
      } else {
        const activity = data.status.observer_activity
          ? {...status.observer_activity, ...data.status.observer_activity} : status.observer_activity;
        status = {radio_observers: status.radio_observers, ...data.status, observer_activity: activity};
      }
    }
    connection(); render(false, changedIds);
    repeaterMapVisibility.receive(data);
    window.MeshLive?.receive(data);
    window.TraceLinks?.receive(data.status?.trace_revision, data.type === 'snapshot');
    window.TraceComparison?.receive(data.status?.trace_revision, data.type === 'snapshot');
  };
  stream.onclose = () => { connection(); setTimeout(connect, 2000); };
  stream.onerror = () => stream.close();
}
document.getElementById('pause').onclick = event => {
  paused = !paused;
  window.TraceLinks?.sync();
  window.TraceComparison?.sync();
  event.target.textContent = paused ? 'Live fortsetzen' : 'Ansicht pausieren';
  event.target.setAttribute('aria-pressed', String(paused));
  renderConnection();
  if (!paused) {
    render();
    if (!document.getElementById('panel-observers').hidden) loadObservers();
    if (!document.getElementById('panel-repeaters').hidden) loadRepeaters();
    if (!document.getElementById('panel-discovery').hidden) loadDiscovery();
    if (!document.getElementById('panel-trace').hidden) loadTraces();
    if (!document.getElementById('panel-map').hidden) loadMapNodes();
  }
  networkDashboard.sync();
};
connect();
// Age observer activity even without MQTT/WebSocket updates. While paused,
// retain the displayed measurements in the noise chart.
setInterval(() => {
  connection();
  renderNoise((paused ? displayedStatus : status).noise_history || []);
}, 1000);

let repeatersLoading = false;
let repeaterOverview = null;
const archivedRepeaterPicker = document.getElementById('repeaters-archived');

function openRepeaterReceptions(key) {
  resetRepeaterFilters();
  archivedRepeaterPicker.value = '';
  requestedRepeater = key.toLowerCase();
  document.getElementById('repeater-query').value = requestedRepeater;
  selectTab(document.getElementById('tab-repeaters'));
  if (repeaterOverview) renderRepeaterResults();
  else if (paused) document.getElementById('repeaters-status').textContent = 'Zum Laden der Empfänge die Ansicht fortsetzen.';
  document.getElementById('panel-repeaters').scrollTop = 0;
  document.getElementById('repeater-query').focus({preventScroll:true});
}

archivedRepeaterPicker.addEventListener('change', () => {
  resetRepeaterFilters();
  renderRepeaterResults();
});

function filterRepeaterOverview() {
  requestedRepeater = null;
  selectedRepeaters = null;
  if (archivedRepeaterPicker.value) {
    archivedRepeaterPicker.value = '';
    renderRepeaterResults();
  } else updateRepeaterSelection();
}
document.getElementById('repeater-query').addEventListener('input', filterRepeaterOverview);
document.getElementById('repeater-scope').addEventListener('change', filterRepeaterOverview);
document.getElementById('repeater-reset').addEventListener('click', () => {
  resetRepeaterFilters();
  filterRepeaterOverview();
});

function renderRepeaterResults() {
  const {items, archived = []} = repeaterOverview;
  const previous = requestedRepeater
    ? archived.find(item => item.id.toLowerCase() === requestedRepeater)?.id || ''
    : archivedRepeaterPicker.value;
  const historical = archived.find(item => item.id === previous);
  const archiveOptions = JSON.stringify(archived.map(item => [item.id, item.name]));
  if (archivedRepeaterPicker.dataset.options !== archiveOptions) {
    const placeholder = new Option(archived.length ? 'Aus dem Archiv wählen …' : 'Keine archivierten Repeater', '');
    archivedRepeaterPicker.replaceChildren(placeholder, ...archived.map(item =>
      new Option(`${item.name} · ${item.id.length === 64 ? item.id.slice(0, 12) : item.id}`, item.id)));
    archivedRepeaterPicker.dataset.options = archiveOptions;
    archivedRepeaterPicker.disabled = !archived.length;
  }
  const archiveId = historical?.id ?? '';
  if (archivedRepeaterPicker.value !== archiveId) archivedRepeaterPicker.value = archiveId;
  if (previous && !historical && items.some(item => item.id === previous)) {
    selectedRepeaters = new Set([previous]);
  }
  const entries = historical ? [...items, historical] : items;
  const ids = new Set(entries.map(item => item.id));
  const results = document.getElementById('repeaters-results');
  for (const [id, view] of repeaterViews) {
    if (ids.has(id)) continue;
    repeaterHistoryObserver?.unobserve(view.history);
    view.loading?.controller.abort();
    view.element.remove();
    view.cancelEvidence.forEach(cancel => cancel());
    repeaterViews.delete(id);
  }
  entries.forEach((item, index) => {
    const isArchived = item === historical;
    const view = repeaterView(item, isArchived);
    if (results.children[index] !== view.element) results.insertBefore(view.element, results.children[index] || null);
    const overviewState = JSON.stringify([item, isArchived]);
    if (view.overviewState === overviewState) return;
    view.overviewState = overviewState;
    const identity = text('div', '', 'repeater-identity');
    const fullKey = item.id.length === 64;
    identity.append(text('div', fullKey ? 'Public Key' : 'Hop-Kennung', 'repeater-kind'));
    identity.append(text('strong', item.name));
    identity.append(text('div', item.id, 'muted'));
    identity.title = `Empfangene Kennungen: ${item.tokens.join(', ')}`;
    const signals = (item.observers || []).map(renderRepeaterSignal);
    const details = text('div', '', 'repeater-details');
    if (isArchived) details.append(text('div', 'Archiv · seit mindestens 8 Stunden ohne Empfang', 'muted'));
    details.append(text('div', `${item.count.toLocaleString('de-DE')} Empfänge gesamt`));
    details.append(text('div', `Zuletzt: ${new Date(item.last_seen * 1000).toLocaleString('de-DE')}`, 'muted'));
    if (!isArchived) details.prepend(text('div', `${repeaterObserverCount(item)} bekannte Observer · 8 h`));
    details.append(text('div', `Empfangene Kennungen: ${item.tokens.join(', ')}`, 'muted'));
    view.overview.replaceChildren(identity, ...signals, details);
  });
  renderRepeaterChoices(items);
}

async function loadRepeaters() {
  if (repeatersLoading || paused) return;
  repeatersLoading = true;
  const message = document.getElementById('repeaters-status');
  try {
    const response = await fetch('/api/repeaters?include_archived=true');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const overview = await response.json();
    if (paused) return;
    repeaterOverview = overview;
    renderRepeaterResults();
    message.textContent = overview.items.length
      ? `${overview.items.length} Repeater / Hop-Kennungen in den letzten 8 Stunden · Stand: ${new Date().toLocaleTimeString('de-DE')}`
      : 'Keine direkten Repeater-Empfänge in den letzten 8 Stunden.';
  } catch (error) {
    message.textContent = `Repeater konnten nicht geladen werden: ${error.message}. Erneuter Versuch in 5 Sekunden; vorhandene Werte bleiben stehen.`;
  } finally {
    repeatersLoading = false;
  }
}
setInterval(() => {
  if (!document.getElementById('panel-repeaters').hidden) loadRepeaters();
}, 5000);

const archiveForm = document.getElementById('archive-search');
const archiveResults = document.getElementById('archive-results');
const archiveStatus = document.getElementById('archive-status');
const archiveMore = document.getElementById('archive-more');
const archivePanel = document.getElementById('panel-archive');
const archiveStatsNumber = new Intl.NumberFormat('de-DE', {useGrouping: 'always', maximumFractionDigits: 2});
const archiveStatsFields = {
  total_packets: document.getElementById('archive-stats-total'),
  packets_last_24h: document.getElementById('archive-stats-recent'),
  database_bytes: document.getElementById('archive-stats-size'),
};
let archiveStatsLoading = false, archiveStatsTimer;

function renderArchiveStats(stats) {
  for (const [key, field] of Object.entries(archiveStatsFields)) {
    const value = stats?.[key];
    let label = '—';
    let title = 'Derzeit nicht verfügbar';
    if (Number.isSafeInteger(value) && value >= 0) {
      title = '';
      if (key === 'database_bytes') {
        const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
        let amount = value, unit = 0;
        while (amount >= 1024 && unit < units.length - 1) {
          amount /= 1024;
          unit++;
        }
        label = `${archiveStatsNumber.format(amount)} ${units[unit]}`;
        title = `${archiveStatsNumber.format(value)} Byte`;
      } else {
        label = archiveStatsNumber.format(value);
      }
    }
    if (field.title !== title) field.title = title;
    if (field.textContent !== label) field.textContent = label;
  }
}

async function loadArchiveStats() {
  if (archivePanel.hidden || document.hidden || archiveStatsLoading) return;
  clearTimeout(archiveStatsTimer);
  archiveStatsLoading = true;
  try {
    const response = await fetch('/api/archive/stats', {signal: AbortSignal.timeout(10000)});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    renderArchiveStats(await response.json());
  } catch {
    renderArchiveStats(null);
  } finally {
    archiveStatsLoading = false;
    archiveStatsTimer = setTimeout(loadArchiveStats, 30000);
  }
}

document.addEventListener('visibilitychange', loadArchiveStats);

const archiveDetail = document.getElementById('archive-detail');
const archiveChannels = document.getElementById('archive-channels');
const archiveTimes = archiveForm.querySelectorAll('[data-hours]');
const {since, until} = archiveForm.elements;
let archiveHours = 0;

archiveForm.elements.channel.addEventListener('focus', async () => {
  if (archiveChannels.children.length) return;
  try {
    const response = await fetch('/api/channels');
    if (response.ok) archiveChannels.replaceChildren(...(await response.json()).channels.map(name => new Option(name, name)));
  } catch { /* Free entry remains available offline. */ }
});

function setArchiveHours(hours) {
  archiveHours = hours;
  for (const button of archiveTimes) button.setAttribute('aria-pressed', Number(button.dataset.hours) === hours);
  until.setCustomValidity('');
}
for (const button of archiveTimes) button.onclick = () => {
  since.value = until.value = '';
  setArchiveHours(Number(button.dataset.hours) === archiveHours ? 0 : Number(button.dataset.hours));
};
since.oninput = until.oninput = archiveForm.onreset = () => setArchiveHours(0);
setArchiveHours(0);

const archiveTimeline = document.getElementById('archive-timeline');
const archiveShare = document.getElementById('archive-share');
const archiveDialog = document.getElementById('archive-dialog');
const archiveBody = document.getElementById('archive-dialog-body');
const observerOptions = document.getElementById('archive-observers');
let archiveOverlay, receptionMap;

archiveForm.elements.origin_id.onfocus = async () => {
  if (observerOptions.children.length) return;
  try {
    const response = await fetch('/api/archive/observers');
    if (!response.ok) return;
    const observers = await response.json();
    observerOptions.replaceChildren(...observers.map(item =>
      new Option(observerLabel(item, true), item.origin_id)));
  } catch { /* Exact ID entry remains available. */ }
};

archiveDialog.querySelector('button').onclick = () => archiveDialog.close();
archiveDialog.onclose = () => {
  archiveOverlay.abort();
  receptionMap?.remove();
  receptionMap = null;
  archiveBody.replaceChildren();
};

function archiveOverlayStart(title) {
  archiveOverlay = new AbortController();
  document.getElementById('archive-dialog-title').textContent = title;
  archiveBody.textContent = 'Daten werden geladen …';
  archiveDialog.showModal();
  return archiveOverlay.signal;
}

archiveShare.onclick = () => {
  archiveOverlayStart('Suche teilen');
  const link = document.createElement('input');
  link.className = 'ui-control';
  link.readOnly = true;
  link.setAttribute('aria-label', 'Suchlink');
  link.value = location.origin + '/archive#search?' + archiveQuery;
  const copy = text('button', 'Link kopieren', 'ui-control ui-control-primary');
  copy.onclick = async () => {
    link.select();
    try {
      await navigator.clipboard.writeText(link.value);
      copy.textContent = 'Kopiert';
    } catch { copy.textContent = 'Bitte manuell kopieren'; }
  };
  archiveBody.replaceChildren(text('p', 'Der Link enthält die zuletzt ausgeführte Suche einschließlich Suchtext und Filter. Beim Öffnen wird das Archiv erneut abgefragt.'), link, copy);
  link.select();
};

function restoreArchiveLink() {
  const values = new URLSearchParams(location.hash.slice('#search?'.length));
  const query = new URLSearchParams();
  archiveForm.reset();
  for (const key of ['q', 'kind', 'channel', 'origin_id', 'since', 'until']) {
    const value = key === 'origin_id' ? observerDisplayId(values.get(key)) : values.get(key);
    if (!value) continue;
    const field = archiveForm.elements[key];
    if (key === 'since' || key === 'until') {
      const date = new Date(Number(value) * 1000);
      if (!Number.isFinite(date.getTime()) || Number(value) < 0 || Number(value) > 253402300799) {
        archiveStatus.textContent = 'Ungültige Zeit im Suchlink.';
        return;
      }
      field.value = new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    } else field.value = value;
    query.set(key, value);
  }
  searchArchive(false, query);
}

archiveTimeline.onclick = async () => {
  const signal = archiveOverlayStart('Zeitverteilung');
  const params = new URLSearchParams(archiveQuery);
  params.set('timeline', 'true');
  params.set('before', Number(archiveResults.firstElementChild.dataset.id) + 1);
  try {
    const response = await fetch('/api/archive?' + params, {signal});
    if (!response.ok) throw Error();
    const {counts, start, end} = await response.json();
    if (signal.aborted) return;
    const total = counts.reduce((sum, n) => sum + n, 0);
    if (!total) { archiveBody.textContent = 'Keine Treffer mehr verfügbar.'; return; }
    const format = seconds => new Date(seconds * 1000).toLocaleString('de-DE',
      end - start < 120 ? {dateStyle: 'short', timeStyle: 'medium'} : undefined);
    const chart = text('div', '', 'archive-chart');
    const caption = text('p', '');
    const max = Math.max(...counts);
    counts.forEach((value, i) => {
      const from = start + i * (end - start) / counts.length;
      const to = start + (i + 1) * (end - start) / counts.length;
      const bar = text('button', '');
      const fill = text('span', '');
      fill.style.height = (100 * value / max) + '%';
      fill.hidden = !value;
      bar.append(fill);
      bar.title = format(from) + ' – ' + format(to) + ' · ' + value.toLocaleString('de-DE') + ' Empfänge';
      bar.setAttribute('aria-label', bar.title);
      bar.onfocus = bar.onmouseenter = bar.onclick = () => {
        chart.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed', 'false');
        bar.setAttribute('aria-pressed', 'true');
        caption.textContent = bar.title;
      };
      chart.append(bar);
      if (i === counts.indexOf(max)) bar.onclick();
    });
    archiveBody.replaceChildren(text('p', total.toLocaleString('de-DE') + ' Empfänge · gesamte Suche · Ortszeit'),
      chart, text('div', format(start) + ' – ' + format(end), 'muted'), caption);
  } catch {
    if (!signal.aborted) archiveBody.textContent = 'Zeitverteilung nicht verfügbar. Bitte den Zeitraum eingrenzen.';
  }
};

async function showReceptionMap(id) {
  const signal = archiveOverlayStart('Empfangskarte');
  try {
    const response = await fetch('/api/archive/receptions/' + id + '/map', {signal, cache: 'no-store'});
    if (!response.ok) throw Error();
    const {points, paths: [path]} = await response.json();
    if (signal.aborted) return;
    const refs = [...(path.hops || []), path.observer];
    const labels = refs.map((ref, i) => {
      const point = points[ref];
      const role = i === refs.length - 1 ? 'Observer' : 'Hop ' + (i + 1);
      const issue = ['ambiguous', 'collision'].includes(ref) ? 'mehrdeutig' : 'Position fehlt';
      return role + ' · ' + (point ? point.name + (point.approximate ? ' (ungefähr)' : '') : issue);
    });
    archiveBody.replaceChildren(text('p', 'Standorte zum Empfangszeitpunkt laut Archiv. Gestrichelte Abschnitte sind aus dem Flood-Pfad rekonstruiert.'),
      text('p', labels.join(' → ')));
    if (!points.length) return;
    const canvas = text('div', '', 'archive-map');
    archiveBody.prepend(canvas);
    const map = receptionMap = L.map(canvas, {zoomAnimation: false, fadeAnimation: false});
    map.attributionControl.setPrefix(false);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(map);
    const positions = points.map(p => [p.lat, p.lon]);
    map.fitBounds(positions, {padding: [40, 40], maxZoom: 13});
    refs.forEach((ref, i) => {
      if (!Number.isInteger(ref)) return;
      const observer = i === refs.length - 1;
      const color = observer ? '#704292' : '#087665';
      if (Number.isInteger(refs[i - 1])) {
        L.polyline([positions[refs[i - 1]], positions[ref]], {color, dashArray: observer ? null : '6 5'}).addTo(map);
      }
      L.circleMarker(positions[ref], {color, fillOpacity: 1, radius: 7})
        .bindTooltip(text('span', labels[i])).addTo(map);
    });
  } catch {
    if (!signal.aborted) archiveBody.textContent = 'Für diesen Empfang ist keine Karte verfügbar.';
  }
}

function showArchiveReception(entry, item, content) {
  archiveResults.querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed', 'false');
  entry.setAttribute('aria-pressed', 'true');
  const p = item.packet, d = p.decoded;
  const heading = text('h3', d.payload_name + (d.group_channel ? ' · ' + d.group_channel : ''));
  const facts = document.createElement('dl');
  for (const [label, value] of [
    ['Empfang', new Date(p.received_at).toLocaleString()], ['Observer', observerLabel({...p, origin_id: observerDisplayId(p.origin_id)})],
    ['RSSI', measurement(p.rssi, 'dBm')], ['SNR', snrMeasurement(p.snr)],
    ['Scope', scopeLabel(d)], ['Letzter Hop', receptionLastHop(p)], ['Hash', p.observer_hash],
  ]) {
    const field = document.createElement('dd');
    field.append(value ?? '—');
    facts.append(text('dt', label), field);
  }
  archiveDetail.replaceChildren(heading, text('div', content, 'archive-content'), facts, receptionPath(p));
  for (const [role, token] of Object.entries(d.ambiguous_peer_addresses || {})) {
    archiveDetail.append(text('p', (role === 'sender' ? 'Sender' : 'Ziel') + ' ' + token + ' · mehrdeutig', 'archive-warning'));
  }
  if (p.direction === 'rx' && d.payload_type !== 9 && [0, 1].includes(d.route_type)) {
    const mapButton = text('button', 'Empfangskarte', 'ui-control');
    mapButton.onclick = () => showReceptionMap(item.id);
    archiveDetail.append(mapButton);
  }
  appendRepeaterMapAction(archiveDetail, p);
  appendPayloadDetails(archiveDetail, d);
  const raw = document.createElement('details');
  raw.append(text('summary', 'Rohdaten · JSON'), text('pre', JSON.stringify(p, null, 2)));
  archiveDetail.append(raw);
  archiveDetail.hidden = false;
  archiveDetail.scrollTop = 0;
}

function appendArchiveReception(item) {
  const p = item.packet, d = p.decoded;
  const content = d.payload_name === 'GRP_TXT'
    ? (d.group_text ?? d.group_text_status ?? 'Nicht entschlüsselbar')
    : (d.advert?.name || d.advert_status || d.payload_summary || '');
  const entry = text('button', '', 'archive-entry');
  entry.dataset.id = item.id;
  entry.type = 'button';
  entry.setAttribute('aria-controls', 'archive-detail');
  entry.setAttribute('aria-pressed', 'false');
  const top = text('span', new Date(p.received_at).toLocaleString());
  top.append(text('strong', d.payload_name), text('span', d.group_channel || ''));
  const bottom = text('span', '');
  const count = d.hops?.length;
  const route = d.payload_type === 9 || count == null ? '' :
    count + (count === 1 ? ' Hop' : ' Hops') + ([2, 3].includes(d.route_type) ? ' ausstehend' : '');
  bottom.append(text('span', observerLabel({...p, origin_id: observerDisplayId(p.origin_id)}, true)), text('span', route), snrMeasurement(p.snr));
  entry.append(top, text('span', content || '—'), bottom);
  entry.onclick = () => {
    showArchiveReception(entry, item, content);
    if (archiveDetail.getBoundingClientRect().top >= archiveResults.parentElement.getBoundingClientRect().bottom) {
      archiveDetail.scrollIntoView({block: 'start'});
      archiveDetail.focus({preventScroll: true});
    }
  };
  archiveResults.append(entry);
  if (archiveResults.children.length === 1) showArchiveReception(entry, item, content);
}

let archiveQuery = new URLSearchParams(), archiveBefore = null, archiveLoading = false;
async function searchArchive(more = false, restored = null) {
  if (archiveLoading) return;
  archiveLoading = true;
  archiveMore.disabled = true;
  archiveForm.querySelector('[type=submit]').disabled = true;
  if (!more) {
    if (!restored && location.hash.startsWith('#search?')) history.replaceState(null, '', '/archive');
    const observer = archiveForm.elements.origin_id;
    observer.value = observerDisplayId(observer.value.trim());
    archiveQuery = new URLSearchParams();
    for (const [key, value] of new FormData(archiveForm)) {
      if (value) archiveQuery.set(key, key === 'since' || key === 'until' ? String(new Date(value).getTime() / 1000) : key === 'kind' ? value.toUpperCase() : value);
    }
    if (archiveHours) {
      const now = Date.now() / 1000;
      archiveQuery.set('since', now - archiveHours * 3600);
      archiveQuery.set('until', now);
    }
    if (restored) archiveQuery = restored;
    archiveTimeline.hidden = archiveShare.hidden = true;
    archiveDetail.hidden = true;
    archiveDetail.replaceChildren();
    archiveResults.parentElement.scrollTop = 0;
    archiveBefore = null;
    archiveMore.hidden = true;
    archiveResults.replaceChildren();
  }
  const query = new URLSearchParams(archiveQuery);
  if (archiveBefore != null) query.set('before', archiveBefore);
  archiveStatus.textContent = 'Archiv wird durchsucht …';
  try {
    const response = await fetch(`/api/archive?${query}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const result = await response.json();
    for (const item of result.items) appendArchiveReception(item);
    archiveShare.hidden = false;
    archiveTimeline.hidden = !archiveResults.children.length;
    archiveBefore = result.next_before;
    archiveMore.hidden = archiveBefore == null;
    archiveStatus.textContent = !archiveResults.children.length ? 'Keine Empfänge gefunden. Filter oder Zeitraum ändern.' :
      `${archiveResults.children.length} Empfänge geladen${archiveBefore == null ? ' · Ende der Treffer' : ''}`;
  } catch (error) {
    archiveStatus.textContent = `Archiv konnte nicht geladen werden: ${error.message}. Bitte erneut versuchen.`;
  } finally {
    archiveLoading = false;
    archiveMore.disabled = false;
    archiveForm.querySelector('[type=submit]').disabled = false;
  }
}
archiveForm.onsubmit = event => {
  event.preventDefault();
  if (since.value && until.value && since.value > until.value) {
    until.setCustomValidity('Das Ende muss nach dem Beginn liegen.');
    until.reportValidity();
    return;
  }
  searchArchive();
};
archiveMore.onclick = () => searchArchive(true);

const nodesForm = document.getElementById('nodes-search');
const nodesResults = document.getElementById('nodes-results');
const nodesStatus = document.getElementById('nodes-status');
const nodesMore = document.getElementById('nodes-more');
let nodesQuery = '', nodesAfter = null, nodesLoading = false;
async function searchNodes(more = false) {
  if (nodesLoading) return;
  nodesLoading = true;
  nodesMore.disabled = true;
  nodesForm.querySelector('button').disabled = true;
  if (!more) {
    nodesQuery = new FormData(nodesForm).get('q').trim();
    nodesAfter = null;
    nodesMore.hidden = true;
    nodesResults.replaceChildren();
  }
  const query = new URLSearchParams({q: nodesQuery});
  if (nodesAfter != null) query.set('after', nodesAfter);
  nodesStatus.textContent = 'Nodes werden gesucht …';
  try {
    const response = await fetch(`/api/nodes?${query}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const result = await response.json();
    for (const node of result.items) {
      const entry = text('div', '', 'reception');
      entry.append(text('strong', node.name || 'Ohne Namen'));
      entry.append(text('div', `Public Key: ${node.public_key}`));
      entry.append(text('div', `Erster ADVERT-Empfang: ${new Date(node.first_seen * 1000).toLocaleString()} · Letzter ADVERT-Empfang: ${new Date(node.last_seen * 1000).toLocaleString()}`));
      nodesResults.append(entry);
    }
    nodesAfter = result.next_after;
    nodesMore.hidden = nodesAfter == null;
    nodesStatus.textContent = nodesResults.children.length
      ? `${nodesResults.children.length} Nodes geladen${nodesAfter == null ? ' · Ende der Treffer' : ''}`
      : 'Keine passenden Nodes gespeichert.';
  } catch (error) {
    nodesStatus.textContent = `Nodes konnten nicht geladen werden: ${error.message}. Bitte erneut versuchen.`;
  } finally {
    nodesLoading = false;
    nodesMore.disabled = false;
    nodesForm.querySelector('button').disabled = false;
  }
}
nodesForm.onsubmit = event => { event.preventDefault(); searchNodes(); };
nodesMore.onclick = () => searchNodes(true);

function showLocationTab() {
  const path = location.pathname.startsWith('/channels/') ? '/channels' : location.pathname;
  const tab = tabs.find(item => item.pathname === path) || tabs[0];
  const focusTab = tabs.includes(document.activeElement);
  if (archiveDialog.open) archiveDialog.close();
  if (tab.getAttribute('aria-selected') !== 'true') selectTab(tab, false);
  else if (tab.id === 'tab-channels') ChannelView.open();
  if (tab.id === 'tab-map') restoreMapSelection();
  if (tab.id === 'tab-archive' && location.hash.startsWith('#search?')) restoreArchiveLink();
  if (focusTab) tab.focus({preventScroll: true});
}
function updateFavoriteStar() {
  const path = location.pathname === '/' ? '/live' : location.pathname;
  document.getElementById('personal-open').textContent = personal.favorites().has(path) ? '★' : '☆';
}

function setupPersonalization() {
  const byId = id => document.getElementById(id);
  const dialog = byId('personal');
  const feedback = byId('personal-status');
  const paths = new Map(tabs.map(tab => [tab.pathname, tab.textContent]));
  byId('personal-start').append(personal.start(paths, '/', feedback));
  const open = byId('personal-open');
  const toggle = byId('personal-toggle');
  const list = byId('personal-list');
  const filters = byId('personal-filters');
  const currentPath = () => location.pathname === '/' ? '/live' : location.pathname;
  function label(path) {
    if (paths.has(path)) return paths.get(path);
    if (/^\/channels\/[^/?#\\]+$/.test(path)) {
      try { return 'Kanal · ' + decodeURIComponent(path.slice(10)); } catch { return ''; }
    }
    return '';
  }
  function refresh() {
    const favorites = personal.favorites();
    const path = currentPath();
    updateFavoriteStar();
    toggle.hidden = favorites.has(path);
    toggle.textContent = '☆ Hinzufügen · ' + label(path);
    list.replaceChildren();
    for (const target of favorites) {
      if (!label(target)) continue;
      const link = document.createElement('a');
      link.href = target;
      link.textContent = label(target);
      link.onclick = event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        dialog.close();
        history.pushState(null, '', target);
        showLocationTab();
        updateFavoriteStar();
      };
      const remove = document.createElement('button');
      remove.className = 'ui-control';
      remove.textContent = 'Entfernen';
      remove.setAttribute('aria-label', label(target) + ' entfernen');
      remove.onclick = () => {
        personal.toggle(target, feedback);
        refresh();
        (toggle.hidden ? list.querySelector('a') : toggle).focus();
      };
      const row = document.createElement('div');
      row.append(link, remove);
      list.append(row);
    }
  }
  function filterPanel(path) {
    const close = () => dialog.close();
    if (path === '/live') {
      return personal.presets('live', [liveSearch, liveFilter, liveObserver, liveType, liveRoute],
        () => { close(); render(true); }, {
          2: id => { liveObservers.set(id, id); liveObserver.add(new Option(id, id)); },
          3: type => addLiveOption(liveType, liveTypes, type),
          4: route => addLiveOption(liveRoute, liveRoutes, route),
        });
    }
    if (path === '/archive') {
      const hours = document.createElement('select');
      for (const value of ['0', ...Array.from(archiveTimes, button => button.dataset.hours)]) {
        hours.add(new Option(value, value));
      }
      hours.value = String(archiveHours);
      const fields = ['q', 'kind', 'channel', 'origin_id', 'since', 'until'].map(key => archiveForm.elements[key]);
      return personal.presets('archive', [...fields, hours], () => {
        setArchiveHours(Number(hours.value));
        close();
        archiveForm.requestSubmit();
      });
    }
    const ids = {
      '/repeaters': ['repeater-query', 'repeater-scope'],
      '/observer-status': ['observer-search', 'observer-contact', 'observer-profile'],
      '/channels': ['ch-filter'],
    }[path];
    if (!ids) return null;
    const controls = ids.map(byId);
    return personal.presets(path.slice(1), controls, () => {
      close();
      controls[0].dispatchEvent(new Event('input'));
    });
  }
  toggle.onclick = () => {
    personal.toggle(currentPath(), feedback);
    refresh();
    list.lastElementChild?.querySelector('a').focus();
  };
  open.onclick = () => {
    feedback.textContent = '';
    refresh();
    const path = currentPath();
    const panel = filterPanel(path.startsWith('/channels/') ? '/channels' : path);
    filters.replaceChildren();
    if (panel) {
      panel.open = true;
      panel.addEventListener('click', () => { feedback.textContent = ''; });
      filters.append(panel);
    }
    dialog.showModal();
  };
  byId('personal-close').onclick = () => dialog.close();
  window.addEventListener('popstate', () => { dialog.close(); updateFavoriteStar(); });
  byId('ch-list').addEventListener('click', updateFavoriteStar);
  updateFavoriteStar();
}
setupPersonalization();
window.addEventListener('popstate', showLocationTab);
showLocationTab();
