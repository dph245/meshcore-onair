let nodeMap, mapLoading = false;
let neighborLayer, neighborLinks = [], neighborSignature;
let mapNeighborsPromise;
const neighborLinksByNode = new Map();
let mapLinkMode = 'selected';
let mapRepeaterDirectory = [];
let lastMapNodes = null, lastMapNodesTime = '';
let historicalMapKeys = new Set();
let mapSearchLimit = 30;
let neighborPage = 0;
let neighborSortKey = 'count', neighborSortDirection = -1;
const neighborColumns = [
  ['source', 'Repeater A', link => neighborLabel(link.source)],
  ['target', 'Nachbar B', link => neighborLabel(link.target)],
  ['forward_count', 'A → B', link => link.forward_count],
  ['reverse_count', 'B → A', link => link.reverse_count],
  ['direction', 'Beobachtung', link => neighborDirection(link)],
  ['count', 'Empfänge gesamt', link => link.count],
  ['last_seen', 'Zuletzt beobachtet', link => link.last_seen],
  ['distance_km', 'Entfernung (Luftlinie)', link => link.distance_km],
];
let neighborsLoading = false;
let neighborTotal = 0, mapNeighborEtag;
let neighborTableRequest = 0, neighborTableController, neighborTableCache;
let neighborSearchTimer;
let selectedMapRepeater = null;
const mapMarkers = new Map();
const mapConnectionViews = new Map();
let mapLayoutVersion = 0, mapDrawState, mapNeighborStatus = '';
const mapTypes = {1: ['Companion', 'companion'], 2: ['Repeater', 'repeater'],
  3: ['RoomServer', 'room']};
const mapSymbolPaths = {
  companion: '<path d="M8 10V2m8 8V7"/><rect x="6" y="10" width="13" height="19" rx="3"/><path d="M10 15h5m-5 4h5m-5 4h5"/>',
  repeater: '<circle cx="16" cy="9" r="2"/><path d="M16 11L9 29m7-18 7 18M12 23h8m-10 6h12M11 5a6 6 0 0 0 0 8m10-8a6 6 0 0 1 0 8M7 2a10 10 0 0 0 0 14M25 2a10 10 0 0 1 0 14"/>',
  room: '<circle cx="16" cy="9" r="3"/><circle cx="6" cy="12" r="2.5"/><circle cx="26" cy="12" r="2.5"/><path d="M11 28v-8a5 5 0 0 1 10 0v8ZM3 26v-6a3 3 0 0 1 6 0v6Zm20 0v-6a3 3 0 0 1 6 0v6Z"/>',
  other: '<path d="m16 4 12 12-12 12L4 16Z"/><circle cx="16" cy="16" r="2"/>'
};

function mapNodeSymbol(style) {
  const badge = document.createElement('span');
  badge.className = `map-node-symbol ${style}`;
  badge.setAttribute('aria-hidden', 'true');
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 32 32');
  svg.setAttribute('focusable', 'false');
  // Only fixed, local SVG paths are used here, never node data.
  svg.innerHTML = mapSymbolPaths[style] || mapSymbolPaths.other;
  badge.append(svg);
  return badge;
}

function sameMapPosition(a, b) {
  return (a.lat ?? a[0]) === (b.lat ?? b[0]) && (a.lng ?? a[1]) === (b.lng ?? b[1]);
}

// Recompute pixel spacing at every zoom; stored coordinates remain untouched.
function layoutMapNodes() {
  if (!nodeMap) return;
  mapLayoutVersion++;
  const symbolSize = mapNodeSize();
  const positions = new Map();
  for (const [key, view] of mapMarkers) {
    const positionKey = JSON.stringify(view.position);
    if (!positions.has(positionKey)) positions.set(positionKey, []);
    positions.get(positionKey).push({key, view});
  }
  for (const group of positions.values()) {
    group.sort((a, b) => a.key.localeCompare(b.key));
    const origin = group[0].view.position;
    const center = nodeMap.project(origin);
    group.forEach(({view}, index) => {
      const offset = group.length > 1 ? L.point(symbolSize + 4, (index - (group.length - 1) / 2) * (symbolSize + 10)) : L.point(0, 0);
      const displayed = group.length > 1 ? nodeMap.unproject(center.add(offset)) : origin;
      if (!sameMapPosition(view.marker.getLatLng(), displayed)) view.marker.setLatLng(displayed);
      if (group.length > 1) {
        if (!view.line) {
          view.line = L.polyline([origin, displayed], {
            className: 'map-position-link', weight: 1.5, opacity: 0.8, interactive: false
          });
        } else {
          const points = view.line.getLatLngs();
          if (!sameMapPosition(points[0], origin) || !sameMapPosition(points[1], displayed)) {
            view.line.setLatLngs([origin, displayed]);
          }
        }
      } else if (view.line) {
        view.line.remove();
        view.line = null;
      }
    });
  }
  drawMapNeighbors();
}

function neighborLabel(node) {
  return `${node.name === node.id ? node.id : `${node.name} [${node.id.slice(0, 6)}]`}${node.ambiguous ? ' (mehrdeutig)' : node.resolved ? '' : ' (unaufgelöst)'}`;
}

function neighborDirection(link) {
  if (link.forward_count && link.reverse_count) return 'Beide Richtungen beobachtet';
  return `Nur ${link.forward_count ? 'A → B' : 'B → A'} beobachtet`;
}

function neighborDistance(link) {
  return Number.isFinite(link.distance_km)
    ? `${link.distance_km.toLocaleString('de-DE', {minimumFractionDigits: 1, maximumFractionDigits: 1})} km`
    : '—';
}

function neighborArrowPoints(from, to, fraction, map) {
  const a = map.project(from), b = map.project(to);
  const dx = b.x - a.x, dy = b.y - a.y, length = Math.hypot(dx, dy);
  if (length < 24) return null;
  const ux = dx / length, uy = dy / length;
  const x = a.x + dx * fraction, y = a.y + dy * fraction;
  return [[x - ux * 9 - uy * 5, y - uy * 9 + ux * 5], [x, y],
    [x - ux * 9 + uy * 5, y - uy * 9 - ux * 5]].map(point => map.unproject(point));
}

function drawNeighborArrow(from, to, fraction, color, layer = neighborLayer, map = nodeMap) {
  const points = neighborArrowPoints(from, to, fraction, map);
  if (points) L.polyline(points, {color, weight: 3, opacity: 1, interactive: false}).addTo(layer);
}

function updateMapArrow(view, direction, from, to, enabled, color, geometryChanged, styleChanged) {
  if (!enabled) {
    if (view[direction]) neighborLayer.removeLayer(view[direction]);
    view[direction] = null;
    return;
  }
  if (geometryChanged || !view[direction]) {
    const points = neighborArrowPoints(from, to, 0.65, nodeMap);
    if (!points) {
      if (view[direction]) neighborLayer.removeLayer(view[direction]);
      view[direction] = null;
      return;
    }
    if (view[direction]) view[direction].setLatLngs(points);
    else view[direction] = L.polyline(points, {color, weight: 3, opacity: 1, interactive: false}).addTo(neighborLayer);
  }
  if (styleChanged) view[direction].setStyle({color});
}

function mapSelectionLink(key) {
  return '/map#repeater=' + key;
}

function repeaterMapLink(key, name, label) {
  const link = text('a', label, 'repeater-map-link');
  link.href = mapSelectionLink(key.toLowerCase());
  link.addEventListener('click', event => {
    if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openMapRepeater(key, name);
  });
  return link;
}

let invalidMapLink = false;

function restoreMapSelection() {
  const match = /^#repeater=([a-f0-9]{64})$/i.exec(location.hash);
  invalidMapLink = false;
  if (!match) {
    if (location.hash.startsWith('#repeater=')) {
      selectMapRepeater(null);
      invalidMapLink = true;
      document.getElementById('map-repeater-search').value = '';
      renderMapRepeaterSearch();
    }
    return;
  }
  pendingMapRepeater = {id: match[1].toLowerCase()};
  applyPendingMapRepeater(Boolean(lastMapNodes && !mapLoading));
}

function updateMapSelectionDetail(key) {
  const panel = document.getElementById('map-selection-detail');
  const previous = document.getElementById('map-selection-key').textContent;
  panel.hidden = !key;
  if (previous !== (key || '')) {
    document.getElementById('map-selection-key').textContent = key || '';
    document.getElementById('map-copy').textContent = 'Kartenlink kopieren';
    document.getElementById('map-share-url').hidden = true;
  }
  if (key) document.getElementById('map-selection-name').textContent = mapMarkers.get(key).label || 'Repeater';
}

document.getElementById('map-copy').addEventListener('click', async () => {
  const key = selectedMapRepeater;
  if (!key) return;
  const url = location.origin + mapSelectionLink(key);
  const button = document.getElementById('map-copy');
  try {
    await navigator.clipboard.writeText(url);
    if (selectedMapRepeater === key) button.textContent = 'Kopiert';
  } catch {
    if (selectedMapRepeater !== key) return;
    const input = document.getElementById('map-share-url');
    input.value = url;
    input.hidden = false;
    input.select();
    button.textContent = 'Bitte manuell kopieren';
  }
});

document.getElementById('map-receptions').addEventListener('click', () => {
  if (selectedMapRepeater) openRepeaterReceptions(selectedMapRepeater);
});

function selectMapRepeater(identity) {
  pendingMapRepeater = null;
  if (window.location?.pathname === '/map' && location.hash.startsWith('#repeater=')) {
    history.replaceState(null, '', identity ? mapSelectionLink(identity) : '/map');
  }
  if (invalidMapLink) {
    invalidMapLink = false;
    renderMapRepeaterSearch();
  }
  selectedMapRepeater = identity;
  drawMapNeighbors();
  if (mapLinksWanted() && neighborSignature === undefined) loadMapNeighbors();
}

let pendingMapRepeater = null;

function mapHistoricalHidden(identity) {
  return !repeaterMapVisibility.hidden(identity) && !document.getElementById('map-show-historical').checked &&
    historicalMapKeys.has(identity);
}

function focusMapRepeater(identity) {
  const view = mapMarkers.get(identity);
  if (!view || view.nodeType !== 2) return false;
  document.querySelector('#map-modes [data-mode="paths"]').click();
  setMapLinkMode('selected');
  selectMapRepeater(identity);
  nodeMap.setView(view.marker.getLatLng(), Math.max(12, nodeMap.getZoom()));
  view.marker.openPopup();
  document.getElementById('map-repeater-search').value = '';
  renderMapRepeaterSearch();
  document.getElementById('map-neighbors-reset').focus({preventScroll:true});
  return true;
}

function applyPendingMapRepeater(loaded = false) {
  if (!pendingMapRepeater) return;
  if (document.getElementById('panel-map').hidden) { pendingMapRepeater = null; return; }
  const target = pendingMapRepeater;
  if (focusMapRepeater(target.id)) return;
  if (loaded) {
    selectMapRepeater(null);
    document.getElementById('map-repeater-search').value = target.id;
    renderMapRepeaterSearch();
    document.getElementById('map-repeater-search-status').textContent = repeaterMapVisibility.hidden(target.id)
      ? 'Hash-Präfix-Kollision: Standort ausgeblendet.'
      : mapHistoricalHidden(target.id)
        ? 'Historischer Repeater ausgeblendet. „Historische Repeater anzeigen“ aktivieren.'
        : `${target.name || target.id.slice(0, 6)}: derzeit nicht auf der Karte verfügbar (keine aktuelle Kartenposition).`;
  }
}

function openMapRepeater(identity, name = '') {
  if (!/^[a-f0-9]{64}$/i.test(identity)) return;
  pendingMapRepeater = {id: identity.toLowerCase(), name};
  selectTab(document.getElementById('tab-map'));
  applyPendingMapRepeater(!!lastMapNodes && !mapLoading);
}

function mapLinksWanted() {
  return mapLinkMode === 'all' || (mapLinkMode === 'selected' && selectedMapRepeater !== null);
}

function setMapLinkMode(mode) {
  mapLinkMode = ['none', 'selected', 'all'].includes(mode) ? mode : 'selected';
  document.getElementById('map-link-mode').value = mapLinkMode;
  drawMapNeighbors();
  if (mapLinksWanted() && neighborSignature === undefined) loadMapNeighbors();
}

function renderMapRepeaterSearch() {
  const query = document.getElementById('map-repeater-search').value.trim().toLocaleLowerCase('de-DE');
  const list = document.getElementById('map-repeater-results');
  const status = document.getElementById('map-repeater-search-status');
  list.replaceChildren();
  document.getElementById('map-repeater-more').hidden = true;
  if (!query) {
    status.textContent = invalidMapLink ? 'Ungültiger Kartenlink. Bitte einen vollständigen Public Key verwenden.' : '';
    return;
  }
  const matches = mapRepeaterDirectory.filter(item =>
    (item.name || '').toLocaleLowerCase('de-DE').includes(query) || item.public_key.toLowerCase().startsWith(query));
  status.textContent = `${matches.length} bekannte Repeater gefunden${matches.length > 1 ? ' · Bitte einen Kandidaten auswählen.' : ''}`;
  for (const item of matches.slice(0, mapSearchLimit)) {
    const button = text('button', '', 'map-repeater-result');
    button.type = 'button';
    button.append(text('strong', item.name || 'Ohne Namen'), text('span', item.public_key));
    if (item.historical) button.append(text('span', 'Historischer Standort · seit mindestens 4 Wochen kein ADVERT empfangen'));
    // Unlocated candidates remain visible so collisions never disappear from search.
    const available = mapMarkers.has(item.public_key);
    button.disabled = !available;
    if (!available) button.append(text('span', mapHistoricalHidden(item.public_key)
      ? 'Ausgeblendet · „Historische Repeater anzeigen“ aktivieren' : item.unavailable || 'Derzeit nicht auf der Karte verfügbar'));
    button.addEventListener('click', () => {
      focusMapRepeater(item.public_key);
    });
    list.append(button);
  }
  document.getElementById('map-repeater-more').hidden = matches.length <= mapSearchLimit;
}

function drawMapNeighbors() {
  if (!nodeMap) return;
  if (selectedMapRepeater && !mapMarkers.has(selectedMapRepeater)) selectedMapRepeater = null;
  const state = [neighborSignature, selectedMapRepeater, mapLinkMode, mapLayoutVersion];
  if (mapDrawState?.every((value, index) => value === state[index])) {
    document.getElementById('map-neighbors-status').textContent = mapNeighborStatus;
    return;
  }
  updateMapSelectionDetail(selectedMapRepeater);
  const showLinks = mapLinksWanted();
  const focused = showLinks && mapLinkMode === 'selected' && selectedMapRepeater !== null;
  const visibleNodes = new Set(focused ? [selectedMapRepeater] : []);
  document.getElementById('map-neighbors-reset').disabled = !selectedMapRepeater;
  document.getElementById('map-dx-analysis').disabled = !selectedMapRepeater;
  document.getElementById('map-selected-repeater').textContent = selectedMapRepeater
    ? `Ausgewählt: ${mapMarkers.get(selectedMapRepeater).label || selectedMapRepeater}` : 'Kein Repeater ausgewählt';
  if (!neighborLayer) neighborLayer = L.layerGroup().addTo(nodeMap);
  const wanted = new Set();
  let mapped = 0;
  const links = !showLinks ? [] : focused ? (neighborLinksByNode.get(selectedMapRepeater) || []) : neighborLinks;
  for (const link of links) {
    const a = mapMarkers.get(link.source.id), b = mapMarkers.get(link.target.id);
    if (!link.source.resolved || !link.target.resolved || link.source.ambiguous || link.target.ambiguous || !a || !b) continue;
    mapped++;
    visibleNodes.add(link.source.id);
    visibleNodes.add(link.target.id);
    const key = JSON.stringify([link.source.id, link.target.id]);
    wanted.add(key);
    const start = a.marker.getLatLng(), end = b.marker.getLatLng();
    const endpoints = JSON.stringify([start.lat ?? start[0], start.lng ?? start[1], end.lat ?? end[0], end.lng ?? end[1]]);
    const color = link.forward_count && link.reverse_count ? '#3388ff' : '#d97706';
    let view = mapConnectionViews.get(key);
    if (!view) {
      const line = L.polyline([start, end], {
        color, weight: Math.min(8, 1 + Math.log2(1 + link.count)), opacity: 0.65,
        bubblingMouseEvents: false
      }).bindTooltip(text('span', '')).addTo(neighborLayer);
      view = {line};
      mapConnectionViews.set(key, view);
      line.on('click', event => {
        line.closeTooltip();
        // Each click keeps its own content snapshot across subsequent updates.
        L.popup().setLatLng(event.latlng).setContent(view.info).openOn(nodeMap);
      });
    } else if (view.endpoints !== endpoints) view.line.setLatLngs([start, end]);
    const signature = JSON.stringify(link);
    if (view.signature !== signature) {
      const label = `A: ${neighborLabel(link.source)} · B: ${neighborLabel(link.target)} · A → B: ${link.forward_count} · B → A: ${link.reverse_count} · Luftlinie: ${neighborDistance(link)}`;
      const info = text('div', label);
      info.append(text('div', `${neighborDirection(link)} · ${link.count} Empfänge insgesamt`));
      info.append(text('div', `Zuletzt beobachtet: ${new Date(link.last_seen * 1000).toLocaleString('de-DE')}`));
      const analyze = text('button', 'DX-Analyse');
      analyze.type = 'button';
      analyze.addEventListener('click', () => window.openDistanceAnalysis?.(link));
      info.append(analyze);
      view.info = info;
      view.line.setTooltipContent(text('span', label));
      view.line.setStyle({color, weight: Math.min(8, 1 + Math.log2(1 + link.count))});
      view.signature = signature;
    }
    const geometryChanged = view.endpoints !== endpoints || view.zoom !== nodeMap.getZoom();
    updateMapArrow(view, 'forward', start, end, link.forward_count, color, geometryChanged, view.color !== color);
    updateMapArrow(view, 'reverse', end, start, link.reverse_count, color, geometryChanged, view.color !== color);
    view.endpoints = endpoints;
    view.zoom = nodeMap.getZoom();
    view.color = color;
  }
  for (const [key, view] of mapConnectionViews) {
    if (wanted.has(key)) continue;
    for (const layer of [view.line, view.forward, view.reverse]) {
      if (layer) neighborLayer.removeLayer(layer);
    }
    mapConnectionViews.delete(key);
  }
  nodeMap.getContainer().classList.toggle('map-neighbor-focus', focused);
  for (const [key, view] of mapMarkers) {
    const visible = !focused || visibleNodes.has(key);
    // Removing the layer also removes its label, tooltip and popup.
    for (const layer of [view.marker, view.line]) {
      if (!layer) continue;
      if (visible && !nodeMap.hasLayer(layer)) layer.addTo(nodeMap);
      else if (!visible && nodeMap.hasLayer(layer)) layer.remove();
    }
    const element = view.marker.getElement?.();
    element?.classList.toggle('map-repeater-selected', key === selectedMapRepeater);
    element?.classList.toggle('map-repeater-related', focused && visibleNodes.has(key));
    view.marker.setZIndexOffset?.(key === selectedMapRepeater ? 1000 : 0);
  }
  mapNeighborStatus = !showLinks
    ? 'Normale Links ausgeblendet' + (mapLinkMode === 'selected' ? ' · Repeater auswählen, um seine direkten Nachbarn zu sehen.' : '.')
    : `${focused ? 'Direkte Nachbarn' : 'Alle Links (Expertenmodus)'} · ${mapped} Verbindungen dargestellt · ${neighborTotal} beobachtete Verbindungen insgesamt`;
  document.getElementById('map-neighbors-status').textContent = mapNeighborStatus;
  mapDrawState = state;
}

function renderMapNeighbors(result) {
  const signature = JSON.stringify(result);
  if (signature === neighborSignature) return;
  neighborSignature = signature;
  neighborTotal = result.total ?? result.items?.length ?? 0;
  if (result.nodes) {
    const nodes = result.nodes.map(([id, name]) => ({id, name, resolved: true, ambiguous: false}));
    neighborLinks = result.links.map(([a, b, count, forward_count, reverse_count, last_seen, distance_km]) =>
      ({source: nodes[a], target: nodes[b], count, forward_count, reverse_count, last_seen, distance_km}));
  } else neighborLinks = result.items;
  neighborLinksByNode.clear();
  for (const link of neighborLinks) {
    for (const id of new Set([link.source.id, link.target.id])) {
      if (!neighborLinksByNode.has(id)) neighborLinksByNode.set(id, []);
      neighborLinksByNode.get(id).push(link);
    }
  }
}

async function loadMapNeighbors(force = false) {
  if (neighborsLoading) return mapNeighborsPromise;
  if (paused || (!mapLinksWanted() && !force)) return;
  neighborsLoading = true;
  mapNeighborsPromise = (async () => {
  try {
    const response = await fetch('/api/repeater-neighbors/map', {
      headers: mapNeighborEtag ? {'If-None-Match': mapNeighborEtag} : {}, cache: 'no-cache'
    });
    if (response.status === 304) {
      document.getElementById('map-neighbors-status').textContent = mapNeighborStatus;
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const result = await response.json();
    if (paused) return;
    mapNeighborEtag = response.headers.get('ETag');
    renderMapNeighbors(result);
    drawMapNeighbors();
  } catch (error) {
    document.getElementById('map-neighbors-status').textContent = `Verbindungen konnten nicht geladen werden: ${error.message}. Erneuter Versuch in 30 Sekunden; bisherige Daten bleiben stehen.`;
  } finally {
    neighborsLoading = false;
  }
  })();
  return mapNeighborsPromise;
}

function loadNeighbors() {
  if (!document.getElementById('panel-map').hidden) loadMapNeighbors();
  if (!document.getElementById('panel-neighbors').hidden) loadNeighborTable();
}

async function loadNeighborTable() {
  if (paused) return;
  const request = ++neighborTableRequest;
  neighborTableController?.abort();
  const controller = neighborTableController = new AbortController();
  const params = new URLSearchParams({
    q: document.getElementById('map-neighbors-search').value.trim(),
    one_way: document.getElementById('neighbors-one-way').checked,
    sort: neighborSortKey, descending: neighborSortDirection === -1, page: neighborPage, limit: 100
  });
  const url = `/api/repeater-neighbors/table?${params}`;
  const cached = neighborTableCache?.url === url ? neighborTableCache : null;
  const message = document.getElementById('neighbors-status');
  try {
    const response = await fetch(url, {signal: controller.signal, cache: 'no-cache',
      headers: cached?.etag ? {'If-None-Match': cached.etag} : {}});
    if (response.status !== 304 && !response.ok) throw new Error(`HTTP ${response.status}`);
    const result = response.status === 304 ? cached.result : await response.json();
    if (request !== neighborTableRequest || paused) return;
    neighborTableCache = {url, result, etag: response.headers.get('ETag') || cached?.etag};
    if (response.status !== 304) renderNeighborTable(result);
    message.textContent = `${result.total_all} beobachtete Verbindungen · ${result.one_way_total} nur in einer Richtung beobachtet · Stand: ${new Date().toLocaleTimeString('de-DE')}`;
  } catch (error) {
    if (request !== neighborTableRequest || error.name === 'AbortError') return;
    message.textContent = `Verbindungen konnten nicht geladen werden: ${error.message}. Erneuter Versuch in 30 Sekunden; bisherige Daten bleiben stehen.`;
  }
}

function renderNeighborTable(result) {
  neighborPage = result.page;
  const pages = Math.max(1, Math.ceil(result.total / 100));
  document.getElementById('map-neighbors-page').textContent = `Seite ${neighborPage + 1} / ${pages} · ${result.total} Verbindungen`;
  document.getElementById('map-neighbors-prev').disabled = neighborPage === 0;
  document.getElementById('map-neighbors-next').disabled = neighborPage === pages - 1;
  const table = text('table', '');
  const head = text('tr', '');
  for (const [key, label] of neighborColumns) {
    const active = key === neighborSortKey;
    const cell = text('th', '');
    cell.scope = 'col';
    cell.setAttribute('aria-sort', active ? (neighborSortDirection === 1 ? 'ascending' : 'descending') : 'none');
    const button = text('button', `${label} ${active ? (neighborSortDirection === 1 ? '↑' : '↓') : '↕'}`);
    button.type = 'button';
    button.id = `neighbors-sort-${key}`;
    button.addEventListener('click', () => {
      neighborSortDirection = active ? -neighborSortDirection : (['source', 'target', 'direction'].includes(key) ? 1 : -1);
      neighborSortKey = key;
      neighborPage = 0;
      loadNeighborTable();
    });
    cell.append(button);
    head.append(cell);
  }
  const analysisHead = text('th', 'Zeitverlauf');
  analysisHead.scope = 'col';
  head.append(analysisHead);
  table.append(head);
  for (const link of result.items) {
    const row = text('tr', '');
    for (const value of [neighborLabel(link.source), neighborLabel(link.target), link.forward_count,
      link.reverse_count, neighborDirection(link), link.count,
      new Date(link.last_seen * 1000).toLocaleString('de-DE'), neighborDistance(link)]) row.append(text('td', value));
    const analysisCell = text('td', '');
    if (link.source.resolved && link.target.resolved && !link.source.ambiguous && !link.target.ambiguous) {
      const button = text('button', 'Analysieren');
      button.type = 'button';
      button.addEventListener('click', () => window.openDistanceAnalysis?.(link));
      analysisCell.append(button);
    }
    row.append(analysisCell);
    table.append(row);
  }
  const focusedSort = document.activeElement?.id;
  document.getElementById('map-neighbors-list').replaceChildren(table);
  if (focusedSort?.startsWith('neighbors-sort-')) document.getElementById(focusedSort)?.focus();
}

function fitMapNodes() {
  if (!nodeMap || !mapMarkers.size) return;
  selectMapRepeater(null);
  nodeMap.fitBounds(L.latLngBounds([...mapMarkers.values()].map(view => view.marker.getLatLng())),
    {padding: [45, 45], maxZoom: 14});
}

function savedMapView() {
  try {
    const view = JSON.parse(localStorage.getItem('onair-map-view'));
    if (Array.isArray(view?.center) && view.center.length === 2 &&
        view.center.every(Number.isFinite) && Math.abs(view.center[0]) <= 90 &&
        Number.isInteger(view.zoom) && view.zoom >= 0 && view.zoom <= 19) return view;
  } catch { /* Use the default view when storage is unavailable or invalid. */ }
  return {center: [52.163, 10.54], zoom: 10};
}

function saveMapView() {
  const center = nodeMap.getCenter();
  try {
    localStorage.setItem('onair-map-view', JSON.stringify({
      center: [center.lat, center.lng], zoom: nodeMap.getZoom()
    }));
  } catch { /* The map also works when browser storage is unavailable. */ }
}

function mapNodeSize() {
  // Keep symbols readable in regional views and full-size from zoom 12.
  return Math.max(18, Math.min(36, 18 + (nodeMap.getZoom() - 6) * 3));
}

function updateMapLabels() {
  const zoom = nodeMap.getZoom();
  const container = nodeMap.getContainer();
  container.style.setProperty('--map-node-size', `${mapNodeSize()}px`);
  const dotSize = Math.max(6, Math.min(14, 8 + (zoom - 10) * 0.75));
  container.style.setProperty('--meshlive-node-size', `${dotSize}px`);
  container.classList.toggle('map-labels-hidden', zoom < 12);
  container.classList.toggle('map-neighbor-labels-hidden', zoom < 14);
  container.classList.toggle('map-node-points', zoom < 12);
}

function showNodeMap() {
  if (!window.L) {
    document.getElementById('map-status').textContent = 'Kartenbibliothek konnte nicht geladen werden. Bitte Seite neu laden.';
    return;
  }
  if (!nodeMap) {
    const view = savedMapView();
    nodeMap = L.map('node-map').setView(view.center, view.zoom);
    nodeMap.on('click', () => selectMapRepeater(null));
    // Flex layout also changes when headers or status messages wrap.
    const resizeObserver = new ResizeObserver(() => {
      if (!document.getElementById('panel-map').hidden) {
        nodeMap.invalidateSize({pan: false});
      }
    });
    resizeObserver.observe(nodeMap.getContainer());
    nodeMap.on('zoomend', layoutMapNodes);
    nodeMap.on('zoomend', updateMapLabels);
    updateMapLabels();
    nodeMap.on('moveend', saveMapView);
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    }).addTo(nodeMap);
    let tileErrors = false;
    tiles.on('loading', () => { tileErrors = false; });
    tiles.on('tileerror', () => {
      tileErrors = true;
      document.getElementById('map-tiles-status').hidden = false;
    });
    tiles.on('load', () => { document.getElementById('map-tiles-status').hidden = !tileErrors; });
  }
  nodeMap.invalidateSize();
  loadMapNodes();
  loadNeighbors();
}

function mapAdvertPath(item) {
  const reception = item.advert_path;
  if (!reception) return text('div', 'ADVERT-Pfad: kein Empfang gespeichert', 'map-advert-missing');
  const details = text('details', '', 'map-advert-path');
  const hops = reception.hops;
  const summary = hops === null ? 'Pfad nicht verfügbar' : hops.length ? `${hops.length} Hops` : 'direkt';
  details.append(text('summary', `Letzter ADVERT · ${summary}`));
  details.append(text('div', new Date(reception.received * 1000).toLocaleString('de-DE')));
  if (hops === null) {
    details.append(text('div', 'Dieser Routentyp enthält keinen beobachteten Empfangspfad.'));
  } else {
    const path = text('ol', '', 'map-advert-hops');
    path.append(text('li', item.name || `Sender [${item.public_key.slice(0, 6)}]`));
    for (const hop of hops) {
      const label = hop.name ? `${hop.name} [${hop.token}]` : `[${hop.token}]`;
      path.append(text('li', label + (hop.ambiguous ? ' (mehrdeutig)' : hop.resolved ? '' : ' (unaufgelöst)')));
    }
    path.append(text('li', `Empfänger: ${reception.origin || reception.origin_id || 'unbekannter Observer'}`));
    details.append(path);
  }
  return details;
}

function mapNodeInfo(item) {
  const info = text('div', '', 'map-node-info');
  const type = mapTypes[item.node_type]?.[0] || (item.node_type === 4 ? 'Sensor' : 'Unbekannt');
  info.append(text('strong', `${item.name || 'Ohne Namen'} [${item.public_key.slice(0, 6)}]`));
  if (item.historical) info.append(text('div', 'Historischer Standort · seit mindestens 4 Wochen kein ADVERT empfangen. Aktuelle Erreichbarkeit unbekannt.'));
  for (const value of [type, `Public Key: ${item.public_key}`,
    `Position${item.approximate ? ' (ungefähr)' : ''}: ${item.latitude.toFixed(6)}, ${item.longitude.toFixed(6)}`,
    item.position_source === 'admin_override' ? 'Manuelle Standortüberschreibung' :
      `Position vom: ${new Date(item.position_time * 1000).toLocaleString('de-DE')}`,
    item.first_seen == null ? 'Kein ADVERT empfangen' :
      `Zuerst empfangen: ${new Date(item.first_seen * 1000).toLocaleString('de-DE')}`,
    item.last_seen == null ? null : `Zuletzt empfangen: ${new Date(item.last_seen * 1000).toLocaleString('de-DE')}`]) {
    if (value == null) continue;
    info.append(text('div', value));
  }
  if (item.node_type === 2) info.append(mapAdvertPath(item));
  return info;
}

async function loadMapNodes() {
  if (!nodeMap || mapLoading || paused) return;
  mapLoading = true;
  const message = document.getElementById('map-status');
  try {
    const response = await fetch('/api/map-nodes');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const result = await response.json();
    if (paused) return;
    repeaterMapVisibility.addKeys(result.map_repeater_keys);
    lastMapNodes = result;
    historicalMapKeys = new Set(result.items.filter(item => item.historical).map(item => item.public_key));
    lastMapNodesTime = new Date().toLocaleTimeString('de-DE');
    renderMapNodes(result);
    applyPendingMapRepeater(true);
  } catch (error) {
    message.textContent = `Nodes konnten nicht geladen werden: ${error.message}. Erneuter Versuch in 5 Sekunden; vorhandene Marker bleiben stehen.`;
  } finally {
    mapLoading = false;
  }
}

function renderMapNodes(result, forceSearch = false) {
    const keys = new Set();
    const showHistorical = document.getElementById('map-show-historical').checked;
    let geometryChanged = false, appearanceChanged = false;
    for (const item of result.items) {
      if (repeaterMapVisibility.hidden(item.public_key, item.node_type) ||
          (item.historical && !showHistorical)) continue;
      keys.add(item.public_key);
      let view = mapMarkers.get(item.public_key);
      const signature = JSON.stringify(item);
      if (view?.signature === signature) continue;
      const appearance = JSON.stringify([item.name, item.node_type, !!item.historical]);
      const newAppearance = view?.appearance !== appearance;
      geometryChanged ||= !view || view.position[0] !== item.latitude || view.position[1] !== item.longitude;
      appearanceChanged ||= newAppearance;
      const [type, style] = mapTypes[item.node_type] || ['Weiterer Node', 'other'];
      const label = `${item.name || 'Ohne Namen'} [${item.public_key.slice(0, 6)}]${item.historical ? ' · Historischer Standort' : ''}`;
      const tooltipOptions = {direction: 'top', offset: [0, -18],
        className: item.node_type === 2 ? 'map-repeater-tooltip' : ''};
      let markerIcon;
      if (newAppearance) {
        const icon = text('div', '', 'map-marker-content');
        icon.append(mapNodeSymbol(style));
        // Reuse MeshLive's dot styling; keep the existing 36px interactive marker.
        icon.append(text('span', '', `meshlive-node-dot map-neighbor-dot ${style}`));
        if (item.node_type === 2) {
          const nodeLabel = text('span', '', 'map-repeater-label');
          nodeLabel.append(text('span', item.name || 'Ohne Namen'),
            text('span', `[${item.public_key.slice(0, 6)}]`));
          icon.append(nodeLabel);
        }
        markerIcon = L.divIcon({html: icon, className: `map-marker${item.historical ? ' map-historical' : ''}`, iconSize: [36, 36], iconAnchor: [18, 18], popupAnchor: [0, -18]});
      }
      if (!view) {
        const marker = L.marker([item.latitude, item.longitude], {icon: markerIcon,
          alt: `${type}: ${label}`, riseOnHover: true,
          bubblingMouseEvents: false});
        marker.bindTooltip(text('span', label), tooltipOptions);
        marker.bindPopup(mapNodeInfo(item));
        view = {marker};
        mapMarkers.set(item.public_key, view);
        marker.on('click', () => {
          if (view.nodeType === 2) selectMapRepeater(item.public_key);
        });
      } else {
        if (newAppearance) view.marker.setIcon(markerIcon);
        // Position changes (and coincident-node offsets) are applied by layoutMapNodes.
        if (view.nodeType !== item.node_type) {
          view.marker.unbindTooltip().bindTooltip(text('span', label), tooltipOptions);
        }
        const expanded = view.marker.getPopup()?.getContent()?.querySelector?.('.map-advert-path')?.open;
        const info = mapNodeInfo(item);
        const path = info.querySelector('.map-advert-path');
        if (path) path.open = !!expanded;
        view.marker.setTooltipContent(text('span', label)).setPopupContent(info);
      }
      view.position = [item.latitude, item.longitude];
      view.label = label;
      view.nodeType = item.node_type;
      view.signature = signature;
      view.appearance = appearance;
    }
    for (const [key, view] of mapMarkers) {
      if (!keys.has(key)) { view.marker.remove(); view.line?.remove(); mapMarkers.delete(key); geometryChanged = true; }
    }
    mapRepeaterDirectory = (result.repeaters || result.items.filter(item => item.node_type === 2)).map(item =>
      repeaterMapVisibility.hidden(item.public_key) ? {...item, unavailable: 'Hash-Präfix-Kollision: Standort ausgeblendet'} : item);
    if (geometryChanged) layoutMapNodes();
    else if (appearanceChanged) { mapLayoutVersion++; drawMapNeighbors(); }
    // Do not replace a focused result button during the regular node refresh.
    if (forceSearch || !document.getElementById('map-repeater-results').contains(document.activeElement)) renderMapRepeaterSearch();
    const historical = result.items.filter(item => item.historical).length;
    document.getElementById('map-status').textContent = `${mapMarkers.size} Nodes auf der Karte · ${historical} historische Repeater ${showHistorical ? 'eingeblendet' : 'ausgeblendet'} · ${result.without_position} ohne bekannte Position · ${result.inactive} insgesamt seit mindestens 4 Wochen nicht gehört · Stand: ${lastMapNodesTime}`;
}

for (const legend of document.querySelectorAll('.map-legend[data-node-style]')) {
  legend.prepend(mapNodeSymbol(legend.dataset.nodeStyle));
}
document.getElementById('map-fit').addEventListener('click', fitMapNodes);
document.getElementById('map-show-historical').checked = false;
document.getElementById('map-show-historical').addEventListener('change', () => {
  if (lastMapNodes) renderMapNodes(lastMapNodes, true);
});
document.getElementById('map-neighbors-reset').addEventListener('click', () => selectMapRepeater(null));
document.getElementById('map-dx-analysis').addEventListener('click', async () => {
  const identity = selectedMapRepeater;
  if (!identity) return;
  if (neighborSignature === undefined) await loadMapNeighbors(true);
  if (selectedMapRepeater !== identity || document.getElementById('panel-map').hidden) return;
  if (neighborSignature === undefined) {
    document.getElementById('map-neighbors-status').textContent = 'DX-Auswahl nicht verfügbar. Bitte Nachbarverbindungen laden; gegebenenfalls Pause beenden.';
    return;
  }
  const view = mapMarkers.get(identity);
  window.openRepeaterDistanceAnalysis?.({id: identity, name: view?.label || identity},
    neighborLinksByNode.get(identity) || []);
});
// Never restore the all-links expert mode from storage on a fresh page.
document.getElementById('map-link-mode').value = 'selected';
document.getElementById('map-link-mode').addEventListener('change', event => setMapLinkMode(event.target.value));
document.getElementById('map-repeater-search').addEventListener('input', () => {
  pendingMapRepeater = null;
  invalidMapLink = false;
  mapSearchLimit = 30;
  renderMapRepeaterSearch();
});
document.getElementById('map-repeater-more').addEventListener('click', () => {
  mapSearchLimit += 30;
  renderMapRepeaterSearch();
});
document.getElementById('map-neighbors-search').maxLength = 200;
document.getElementById('map-neighbors-search').addEventListener('input', () => {
  neighborPage = 0;
  ++neighborTableRequest;
  neighborTableController?.abort();
  clearTimeout(neighborSearchTimer);
  neighborSearchTimer = setTimeout(loadNeighborTable, 250);
});
document.getElementById('neighbors-one-way').addEventListener('change', () => { neighborPage = 0; loadNeighborTable(); });
document.getElementById('map-neighbors-prev').addEventListener('click', () => { neighborPage--; loadNeighborTable(); });
document.getElementById('map-neighbors-next').addEventListener('click', () => { neighborPage++; loadNeighborTable(); });
setInterval(() => {
  if (!document.getElementById('panel-map').hidden) loadMapNodes();
}, 5000);
setInterval(() => {
  if (!document.getElementById('panel-map').hidden || !document.getElementById('panel-neighbors').hidden) loadNeighbors();
}, 30000);

let mapMode = 'paths';
document.querySelectorAll('#map-modes button').forEach(button => button.addEventListener('click', () => {
  mapMode = button.dataset.mode;
  document.querySelectorAll('#map-modes button').forEach(b => b.setAttribute('aria-pressed', String(b === button)));
  if (mapMode === 'nodes') setMapLinkMode('none');
  else if (mapLinkMode === 'none') setMapLinkMode('selected');
  drawMapNeighbors();
}));
function updateMapMode() {
  mapMode = mapLinkMode === 'none' ? 'nodes' : 'paths';
  document.querySelectorAll('#map-modes button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.mode === mapMode)));
}
document.getElementById('map-link-mode').addEventListener('change', updateMapMode);
updateMapMode();

repeaterMapVisibility.listeners.add(() => {
  if (lastMapNodes) renderMapNodes(lastMapNodes, true);
  // Connection popups are independent Leaflet snapshots and can outlive a line.
  nodeMap?.closePopup();
});
