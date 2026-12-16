// Desktop counterpart to the mobile archive. Both use server-provided path references.
const ChannelView = (() => {
  const panel = document.querySelector('#panel-channels');
  const get = selector => panel.querySelector(selector);
  const scroll = get('#ch-scroll'), results = get('#channels-results');
  const more = get('#channels-more'), end = get('#ch-end');
  const info = get('#channels-status'), dialog = get('dialog');
  const channels = new Map();
  let current, detail, loading = false;
  const tones = ['mint', 'blue', 'violet', 'sand'];
  const timeFormat = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit' });
  const receptionFormat = new Intl.DateTimeFormat('de-DE', { dateStyle: 'short', timeStyle: 'medium' });
  const numberFormat = new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 });
  function node(tag, className, ...children) {
    const element = document.createElement(tag);
    element.className = className;
    element.append(...children);
    return element;
  }

  function action(label, callback, className = 'archive-action') {
    const element = node('button', className, label);
    element.type = 'button';
    element.addEventListener('click', callback);
    return element;
  }
  function status(text) {
    const line = node('p', 'archive-status', text);
    line.setAttribute('role', 'status');
    return line;
  }

  async function request(path, view) {
    const response = await fetch(path, { signal: view.controller.signal, cache: 'no-store' });
    if (!response.ok) throw Object.assign(new Error('OnAir-Archiv'), { status: response.status });
    return response.json();
  }

  function counter(count, complete, singular, plural) {
    if (!complete && count === 0) return `${plural} unvollständig`;
    return `${complete ? '' : 'Mind. '}${count} ${count === 1 ? singular : plural}`;
  }

  function messageContent(message) {
    // MeshCore group text can carry a display name before the first ": ".
    const separator = message.text.indexOf(': ');
    const prefix = separator > 0 ? message.text.slice(0, separator) : '';
    const sender = prefix && !/[\r\n]/.test(prefix) ? prefix : '';
    return { sender, text: sender ? message.text.slice(separator + 2) : message.text,
      tone: tones[(sender.codePointAt(0) || 0) % tones.length] };
  }

  function messageRow(message, date) {
    const { sender, text, tone } = messageContent(message);
    const avatar = node('span', `avatar ${tone}`, sender ? [...sender][0] : '#');
    avatar.setAttribute('aria-hidden', 'true');
    const time = node('time', '', receptionFormat.format(date));
    time.dateTime = date.toISOString();
    time.title = 'OnAir-Empfangszeit';
    const meta = messageMeta(message);
    const bubble = action('', () => selectMessage(message), 'message');
    bubble.setAttribute('aria-pressed', false);
    bubble.replaceChildren(
      node('span', 'message-heading', node('strong', `sender ${tone}`, sender), time),
      node('span', 'message-text', text), meta);
    const row = node('article', 'message-row', avatar, bubble);
    row.id = `message-${message.id}`;
    return row;
  }

  function messageMeta(message) {
    return node('span', 'message-meta',
      node('span', '', counter(message.receptions, message.receptions_complete, 'Empfang', 'Empfänge')),
      node('span', 'meta-divider'),
      node('span', '', counter(message.paths, message.paths_complete, 'Pfadfolge', 'Pfadfolgen')));
  }

  // The message projection omits packet-level scope and hash. Fetch only
  // the requested public archive row and reject gaps caused by filtering.
  function packetDetails(view, id) {
    const box = node('details', 'ch-packet', node('summary', '', 'Scope, Hash und Last Hop'));
    box.ontoggle = async () => {
      if (!box.open) return;
      box.ontoggle = null;
      const line = status('Paket wird geladen …');
      box.append(line);
      try {
        const params = new URLSearchParams({before: id + 1, limit: 1, kind: 'GRP_TXT', channel: current.name});
        const {items} = await request('/api/archive?' + params, view);
        if (items[0]?.id !== id) {
          line.textContent = 'Dieser Empfang ist nicht mehr verfügbar.';
          return;
        }
        const packet = items[0].packet;
        line.textContent = 'Scope: ' + scopeLabel(packet.decoded) + ' · Hash: ' + (packet.observer_hash || '—')
          + ' · Last Hop: ' + receptionLastHop(packet) + ' · Pfad: ' + (packet.path || '—');
      } catch {
        box.replaceWith(packetDetails(view, id), status('Paket konnte nicht geladen werden.'));
      }
    };
    return box;
  }

  function receptionRow(view, receipt, first, names) {
    const date = new Date(receipt.received_at * 1000);
    const time = node('time', '', receptionFormat.format(date));
    time.dateTime = date.toISOString();
    const delta = node('span', 'reception-offset', `+${numberFormat.format(receipt.received_at - first)} s`);
    delta.title = 'Seit dem ersten sichtbaren Empfang';
    const observer = node('strong', '', receipt.origin || receipt.origin_id || 'Observer unbekannt');
    const heading = node('div', 'reception-heading', observer);
    if (receipt.origin && receipt.origin_id && receipt.origin !== receipt.origin_id) {
      const id = receipt.origin_id;
      heading.append(node('span', 'observer-id', id.slice(0, 32), node('wbr', ''), id.slice(32)));
    }
    const signals = node('div', 'measurements', ...[
      ['RSSI', receipt.rssi_dbm, 'dBm'], ['SNR', receipt.snr_db, 'dB'],
    ].map(([label, value, unit]) => node('span', '', `${label} `,
      node('strong', '', value === null ? 'fehlt' : `${numberFormat.format(value)} ${unit}`))));
    signals.lastChild.replaceChildren('SNR ', snrMeasurement(receipt.snr_db));
    const route = {
      direct: 'Direktempfang', forwarded: 'Weitergeleitet', destination: 'Zielpfad', unknown: 'Pfad unbekannt',
    }[receipt.route];
    const hops = node('ol', 'hop-list');
    hops.setAttribute('aria-label', 'Hop-Folge');
    for (const prefix of receipt.hops || []) {
      const hop = receipt.ambiguous_hops?.includes(prefix) ? {state: 'ambiguous'} : names[prefix];
      const meaning = hop.state === 'ambiguous' ? 'mehrdeutig' : hop.state === 'unknown' ? 'unbekannt' : hop.name;
      hops.append(node('li', `hop ${hop.state}`, node('code', '', prefix.toUpperCase()),
        meaning ? ` ${meaning}` : ''));
    }
    return node('li', 'reception', heading, node('div', 'reception-time', time, delta), signals,
      node('div', 'route', node('span', 'route-label', route), ...(hops.childElementCount ? [hops] : [])),
      packetDetails(view, receipt.id));
  }

  function propagationGaps(path) {
    const references = [...(path.hops ?? []), path.observer];
    const missing = references.filter(ref => typeof ref === 'string');
    const counts = [
      [missing.filter(ref => ref === 'unknown').length, 'unbekannt'],
      [missing.filter(ref => ref === 'ambiguous' || ref === 'collision').length, 'mehrdeutig'],
      [missing.filter(ref => ref !== 'unknown' && ref !== 'ambiguous' && ref !== 'collision').length, 'ohne Standort'],
    ];
    return [path.hops === null ? 'Pfad fehlt' : path.hops.length === 0 ? 'Senderstandort fehlt' : '',
      ...counts.filter(([count]) => count).map(([count, label]) => `${count} ${label}`)].filter(Boolean).join(' · ');
  }

  function drawPropagation(screen, view, result) {
    const { points, paths, limited } = result;
    const mapElement = node('div', 'propagation-map');
    mapElement.setAttribute('aria-label', 'Karte der beobachteten Empfangspfade');
    const legend = node('div', 'propagation-legend',
      node('span', 'propagation-key repeater', 'Repeater'),
      node('span', 'propagation-key observer', 'Observer'));
    const warning = limited || paths.some(path => propagationGaps(path));
    const intro = node('div', 'propagation-intro', legend,
      node('p', '', warning ? 'Karte unvollständig' + (limited ? ' · Empfangssuche begrenzt' : '') : 'Beobachtete Empfangspfade'));
    const list = node('ul', 'propagation-paths');
    list.setAttribute('aria-label', 'Empfangspfade');
    const all = action('Alle Pfade', () => view.select(null), 'propagation-all');
    intro.append(all);
    const controls = node('section', 'propagation-controls', intro, list);
    const section = node('section', 'propagation', mapElement, controls);
    screen.replaceChildren(section);
    screen.scrollTop = 0;

    const edges = new Map();
    const markers = [];
    const pointSets = new Map();
    let map;
    if (points.length) {
      map = view.map = L.map(mapElement, { zoomAnimation: false, fadeAnimation: false });
      map.scrollWheelZoom.disable();
      map.attributionControl.setPrefix(false);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      }).addTo(map);
      const coordinates = points.map(point => [point.lat, point.lon]);
      const positionKeys = coordinates.map(point => point.join(','));
      for (const path of paths) {
        const chain = [...(path.hops ?? []), path.observer];
        pointSets.set(path.id, new Set(chain.filter(ref => Number.isInteger(ref))));
        for (let index = 1; index < chain.length; index++) {
          const [a, b] = [chain[index - 1], chain[index]];
          if (!Number.isInteger(a) || !Number.isInteger(b) || positionKeys[a] === positionKeys[b]) continue;
          const key = [positionKeys[a], positionKeys[b]].sort().join('|');
          if (!edges.has(key)) edges.set(key, {
            layer: L.polyline([coordinates[a], coordinates[b]], { className: 'propagation-edge', interactive: false }),
            paths: new Set(),
          });
          edges.get(key).paths.add(path.id);
        }
      }
      for (const { layer } of edges.values()) layer.addTo(map);
      for (const [index, point] of points.entries()) {
        const label = `${point.name} · ${point.kind === 'observer' ? 'Observer' : 'Repeater'}${point.approximate ? ' · ungefähr' : ''}`;
        const icon = L.divIcon({ className: `propagation-pin ${point.kind}${point.approximate ? ' approximate' : ''}`,
          iconSize: [30, 30] });
        const marker = L.marker(coordinates[index], { icon, alt: label, title: label,
          zIndexOffset: point.kind === 'observer' ? 1000 : 0 }).addTo(map);
        marker.bindPopup(node('span', '', label));
        markers.push(marker);
      }
      map.fitBounds(coordinates, { padding: [50, 50], maxZoom: 13, animate: false });
    } else mapElement.append(status('Für diese Empfangspfade sind keine Standorte belegt.'));

    const buttons = new Map();
    view.highlightMap = id => {
      all.setAttribute('aria-pressed', id === null);
      for (const [pathId, button] of buttons) button.setAttribute('aria-pressed', id === pathId);
      for (const { layer, paths } of edges.values()) {
        const active = paths.has(id);
        layer.getElement().classList.toggle('dimmed', id !== null && !active);
        layer.getElement().classList.toggle('highlighted', active);
        if (active) layer.bringToFront();
      }
      markers.forEach((marker, index) => marker.setOpacity(id === null || pointSets.get(id).has(index) ? 1 : 0.25));
      map?.closePopup();
    };

    for (const path of paths) {
      const observer = path.observer_name ?? points[path.observer]?.name;
      const timestamp = new Date(path.received_at * 1000);
      const time = node('time', '', receptionFormat.format(timestamp));
      time.dateTime = timestamp.toISOString();
      const button = action('', () => view.select(view.selected === path.id ? null : path.id), 'propagation-path');
      const hops = path.hops === null ? 'Pfad unbekannt' : path.hops.length === 0 ? 'Direktempfang'
        : `${path.hops.length} ${path.hops.length === 1 ? 'Hop' : 'Hops'}`;
      const readings = path.signal?.flatMap((value, index) => value == null ? []
        : [`${index ? 'SNR' : 'RSSI'} ${numberFormat.format(value)} ${index ? 'dB' : 'dBm'}`]);
      button.append(node('span', 'propagation-path-heading', node('strong', '', observer), time),
        node('span', '', [hops, propagationGaps(path)].filter(Boolean).join(' · ')));
      if (readings?.length) button.append(node('span', 'propagation-reading',
        `Letzter Hop → Observer · ${readings.join(' · ')}`));
      buttons.set(path.id, button);
      list.append(node('li', '', button));
    }
    view.highlightMap(view.selected);
  }

  function svgNode(tag, attributes, ...children) {
    const element = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
    element.append(...children);
    return element;
  }

  function topologyEdge(a, b) {
    if (a === b) {
      return `M ${a.x + 7} ${a.y - 4} c 28 -36 -42 -36 -14 0`;
    }
    if (a.x === b.x) {
      const side = b.y > a.y ? 1 : -1;
      return `M ${a.x + side * 9} ${a.y} C ${a.x + side * 34} ${a.y},
        ${b.x + side * 34} ${b.y}, ${b.x + side * 10} ${b.y}`;
    }
    const direction = Math.sign(b.x - a.x);
    const start = a.x + direction * 9, end = b.x - direction * 10;
    const mid = (start + end) / 2;
    const bend = direction < 0 ? 35 : 0;
    return `M ${start} ${a.y} C ${mid} ${a.y - bend}, ${mid} ${b.y - bend}, ${end} ${b.y}`;
  }

  function candidateTooltip(section) {
    const tip = node('div', 'ch-candidates');
    tip.id = 'ch-candidates';
    tip.setAttribute('role', 'tooltip');
    tip.hidden = true;
    section.append(tip);
    let timer, owner;
    function hide() {
      owner?.removeAttribute('aria-describedby');
      owner = null;
      tip.hidden = true;
    }
    function leave() {
      clearTimeout(timer);
      timer = setTimeout(hide, 150);
    }
    tip.onmouseenter = () => clearTimeout(timer);
    tip.onmouseleave = leave;

    return (element, prefix, candidates) => {
      function show() {
        clearTimeout(timer);
        hide();
        owner = element;
        tip.replaceChildren(node('strong', '', prefix + ' · Mögliche Repeater'));
        for (const candidate of candidates) {
          tip.append(node('div', '', node('code', '', candidate.prefix), candidate.name || 'Ohne Namen'));
        }
        if (!candidates.length) tip.append(node('p', '', 'Keine öffentlich sichtbaren Treffer'));
        tip.append(node('p', '', 'Aktueller Bestand · Zuordnung mehrdeutig'));
        tip.hidden = false;
        element.setAttribute('aria-describedby', tip.id);
        const box = element.getBoundingClientRect();
        tip.style.pointerEvents = tip.scrollHeight > tip.clientHeight ? 'auto' : 'none';
        const left = box.left + (box.width - tip.offsetWidth) / 2;
        const side = box.right + tip.offsetWidth + 16 <= innerWidth ? box.right + 6
          : box.left >= tip.offsetWidth + 16 ? box.left - tip.offsetWidth - 6 : null;
        if (side !== null) {
          tip.style.left = side + 'px';
          tip.style.top = Math.max(8, Math.min(box.top, innerHeight - tip.offsetHeight - 8)) + 'px';
          return;
        }
        const above = box.top - tip.offsetHeight - 6;
        tip.style.left = Math.max(8, Math.min(left, innerWidth - tip.offsetWidth - 8)) + 'px';
        tip.style.top = (above >= 8 ? above : Math.min(box.bottom + 6, innerHeight - tip.offsetHeight - 8)) + 'px';
      }
      element.onmouseenter = element.onfocus = show;
      element.onmouseleave = leave;
      element.onblur = element.onclick = hide;
      element.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !tip.hidden) {
          event.preventDefault();
          hide();
        }
      });
    };
  }

  function drawTopology(screen, view, result) {
    const { paths, limited } = result;
    const sender = { kind: 'sender', name: messageContent(result).sender || 'Absender unbekannt', depth: 0 };
    const nodes = [sender, ...result.nodes];
    const edges = new Map();
    // Group visually by hop position, resolution state and exact prefix, never by identity.
    const unresolvedHops = new Map();
    const routes = paths.map(path => {
      const observer = result.nodes[path.observer] ?? {
        kind: 'observer', name: path.observer_name, unresolved: true,
      };
      if (observer.unresolved) nodes.push(observer);
      observer.depth = Math.max(observer.depth ?? 1, (path.hops?.length ?? 0) + 1);
      if (path.hops === null) return { path, observer, chain: [observer], links: [] };
      const hops = path.hops.map((ref, index) => {
        let hop = result.nodes[ref];
        if (!hop) {
          const [state, prefix] = ref.split(':');
          const key = index + ':' + ref;
          if (unresolvedHops.has(key)) return unresolvedHops.get(key);
          hop = { kind: 'repeater', name: prefix, unresolved: true,
            issue: state === 'unknown' ? 'unbekannt' : 'mehrdeutig' };
          unresolvedHops.set(key, hop);
          nodes.push(hop);
        }
        hop.depth = Math.min(hop.depth ?? Infinity, index + 1);
        return hop;
      });
      const chain = [sender, ...hops, observer];
      return { path, observer, chain, links: [] };
    });
    const columns = [];
    nodes.forEach((station, index) => {
      station.index = index;
      (columns[station.depth] ??= []).push(station);
    });
    for (const route of routes) {
      for (let index = 1; index < route.chain.length; index++) {
        const [a, b] = [route.chain[index - 1], route.chain[index]];
        const key = a.index + '/' + b.index;
        if (!edges.has(key)) edges.set(key, { a, b, count: 0 });
        const edge = edges.get(key);
        if (!route.links.includes(edge)) {
          edge.count++;
          route.links.push(edge);
        }
      }
    }

    const width = Math.max(get('#ch-detail').clientWidth, columns.length * 92);
    const rows = Math.max(...columns.filter(Boolean).map(column => column.length));
    const height = Math.max(124, 47 + rows * 50);
    const diagram = svgNode('svg', { width, height, viewBox: '0 0 ' + width + ' ' + height, role: 'group',
      'aria-label': 'Logische Topologie der beobachteten Empfangspfade' });
    const definitions = svgNode('defs', {}, ...['route', 'active'].map(kind =>
      svgNode('marker', { id: 'topology-arrow-' + kind, viewBox: '0 0 8 8', refX: 7, refY: 4,
        markerUnits: 'userSpaceOnUse', markerWidth: 8, markerHeight: 8, orient: 'auto' },
      svgNode('path', { d: 'M 0 0 L 8 4 L 0 8 Z', class: 'topology-arrow-' + kind }))));
    diagram.append(definitions);
    columns.forEach((column, depth) => column.forEach((station, row) => {
      station.x = (depth + .5) * width / columns.length;
      station.y = 40 + row * 50 + (Math.min(4, rows) - Math.min(4, column.length)) * 18;
    }));
    for (const edge of edges.values()) {
      edge.element = svgNode('path', { class: 'topology-edge', d: topologyEdge(edge.a, edge.b),
        'stroke-width': edge.count > 1 ? 3 : 1.5, 'data-receptions': edge.count },
      svgNode('title', {}, `${edge.a.name} → ${edge.b.name} · ${edge.count} ${edge.count === 1 ? 'Empfang' : 'Empfänge'}`));
      diagram.append(edge.element);
    }
    const stations = svgNode('g', {});
    for (const station of nodes) {
      const { kind, name, issue, unresolved, x, y } = station;
      const label = [...name];
      station.short = label.length > 11 ? label.slice(0, 10).join('') + '…' : name;
      const symbol = kind === 'sender' ? svgNode('path', { d: 'M 0 -9 L 9 0 L 0 9 L -9 0 Z' })
        : kind === 'observer' ? svgNode('rect', { x: -7, y: -7, width: 14, height: 14, rx: 2 })
          : svgNode('circle', { r: 7 });
      station.element = svgNode('g', { class: `topology-station ${kind}${unresolved ? ' unresolved' : ''}`,
        transform: `translate(${x},${y})` }, svgNode('title', {}, issue ? `${name} · ${issue}` : name),
      symbol, svgNode('text', { y: 22 }, station.short));
      station.label = station.element.querySelector('text');
      if (issue) station.element.append(svgNode('text', { y: 35, class: 'topology-issue' }, issue));
      stations.append(station.element);
    }
    diagram.append(stations);

    const viewport = node('div', 'topology-viewport', diagram);
    viewport.tabIndex = 0;
    viewport.setAttribute('role', 'region');
    viewport.setAttribute('aria-label', 'Topologiediagramm, horizontal und vertikal scrollbar');
    const all = action('Alle Pfade', () => view.select(null), 'propagation-all');
    const legend = node('div', 'propagation-legend',
      node('span', 'propagation-key sender', 'Absender'),
      node('span', 'propagation-key repeater', 'Repeater'),
      node('span', 'propagation-key observer', 'Observer'),
      node('span', 'propagation-key unresolved', 'Ungeklärt'));
    const intro = node('div', 'propagation-intro topology-intro', legend,
      node('p', '', 'Pfeile zeigen die Hop-Reihenfolge.'
        + (width > screen.clientWidth || rows > 4 ? ' Für weitere Stationen scrollen.' : '')), all);
    const first = new Date(paths[0].received_at * 1000);
    const start = node('time', '', receptionFormat.format(first));
    start.dateTime = first.toISOString();
    const timeline = node('ol', 'propagation-paths topology-timeline');
    timeline.tabIndex = 0;
    timeline.setAttribute('aria-label', 'Empfänge in chronologischer Reihenfolge');
    const heading = node('div', 'topology-time-heading',
      node('h2', '', 'Empfangszeitverlauf'),
      node('span', '', counter(paths.length, !limited, 'Empfang', 'Empfänge')),
      node('p', '', 'Erster sichtbarer OnAir-Empfang ', start));
    if (limited) heading.append(status('Unvollständig · Empfangssuche begrenzt'));
    const section = node('section', 'propagation topology', node('div', 'topology-graph', intro, viewport),
      node('section', 'propagation-controls', heading, timeline));

    let selected = null;
    function highlight(route, active) {
      route.button.setAttribute('aria-pressed', active);
      route.sequence.hidden = !active;
      for (const station of route.chain) station.element.classList.toggle('highlighted', active);
      for (const edge of route.links) {
        edge.element.classList.toggle('highlighted', active);
        if (active) diagram.insertBefore(edge.element, stations);
      }
    }
    view.highlightGraph = id => {
      const route = routes.find(candidate => candidate.path.id === id) || null;
      if (selected) highlight(selected, false);
      selected = route;
      diagram.classList.toggle('path-selected', route !== null);
      all.setAttribute('aria-pressed', route === null);
      if (route) highlight(route, true);
    };

    for (const route of routes) {
      const { path, observer, chain } = route;
      const label = path.observer_name ?? observer.name;
      const hops = path.hops === null ? 'Pfad unbekannt' : !path.hops.length ? 'Direktempfang'
        : `${path.hops.length} ${path.hops.length === 1 ? 'Hop' : 'Hops'}`;
      const offset = node('time', 'reception-offset',
        `+${numberFormat.format(path.received_at - paths[0].received_at)} s`);
      offset.dateTime = new Date(path.received_at * 1000).toISOString();
      const button = route.button = action('', () => view.select(route === selected ? null : path.id), 'propagation-path');
      button.setAttribute('aria-pressed', 'false');
      button.append(node('span', 'propagation-path-heading', node('strong', '', label), offset),
        node('span', '', hops + (observer.unresolved ? ' · Observer ungeklärt' : '')));
      const sequence = route.sequence = node('p', 'topology-sequence', path.hops === null ? 'Nur der Empfang ist belegt.'
        : chain.map(station => station.issue ? `${station.name} (${station.issue})`
          : station === observer ? label : station.name).join(' → '));
      sequence.hidden = true;
      timeline.append(node('li', '', button, sequence));
    }
    // Match station objects, not names or ambiguous prefixes. A loop can
    // visit one station several times within a single reception.
    const via = new Map();
    for (const route of routes) {
      for (const station of new Set(route.chain)) {
        if (station.kind !== 'repeater') continue;
        if (!via.has(station)) via.set(station, []);
        via.get(station).push(route);
      }
    }
    const attachTooltip = candidateTooltip(section);
    for (const [station, matches] of via) {
      const element = station.element;
      const title = element.querySelector('title');
      if (station.unresolved && matches.length > 1) {
        element.querySelector('.topology-issue').textContent = station.issue + ' ×' + matches.length;
        title.textContent += ' · Gleiches Präfix an derselben Hop-Position, Identität ungeklärt';
      }
      title.textContent += matches.length === 1 ? ' · Pfad auswählen oder abwählen'
        : ' · ' + matches.length + ' Empfänge · Erneut klicken für den nächsten Pfad';
      element.setAttribute('role', 'button');
      element.setAttribute('tabindex', '0');
      element.setAttribute('aria-label', title.textContent);
      if (station.issue === 'mehrdeutig') {
        title.remove();
        attachTooltip(element, station.name, result.candidates?.[station.name] || []);
      }
      function chooseRoute() {
        const next = matches[(matches.indexOf(selected) + 1) % matches.length];
        next.button.click();
        if (selected !== next) return;
        // Scroll only the reception list so the diagram stays in place.
        const row = next.button.parentElement.getBoundingClientRect();
        const list = timeline.getBoundingClientRect();
        if (row.top < list.top || row.height > list.height) timeline.scrollTop += row.top - list.top;
        else if (row.bottom > list.bottom) timeline.scrollTop += row.bottom - list.bottom;
      }
      element.addEventListener('click', chooseRoute);
      element.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        if (!event.repeat) chooseRoute();
      });
    }
    // Give the dialog its own column widths instead of scaling up the SVG text.
    function layoutGraph() {
      const expanded = dialog.contains(viewport);
      for (const station of nodes) {
        station.label.textContent = expanded ? station.name : station.short;
      }
      const sizes = Array(columns.length).fill(92);
      if (expanded) {
        for (const station of nodes) {
          sizes[station.depth] = Math.max(sizes[station.depth], Math.ceil(station.label.getComputedTextLength()) + 24);
        }
      }
      const minimum = sizes.reduce((sum, size) => sum + size, 0);
      const available = expanded ? viewport.clientWidth : screen.clientWidth;
      const total = Math.max(minimum, available);
      diagram.setAttribute('width', total);
      diagram.setAttribute('viewBox', '0 0 ' + total + ' ' + height);
      let left = 0;
      sizes.forEach((size, depth) => {
        const span = size + (total - minimum) / sizes.length;
        for (const station of columns[depth] || []) {
          station.x = left + span / 2;
          station.element.setAttribute('transform', `translate(${station.x},${station.y})`);
        }
        left += span;
      });
      for (const edge of edges.values()) edge.element.setAttribute('d', topologyEdge(edge.a, edge.b));
    }
    view.graphResize = new ResizeObserver(layoutGraph);
    view.graphResize.observe(viewport);
    view.highlightGraph(view.selected);
    screen.replaceChildren(section);
    layoutGraph();
    screen.scrollTop = 0;
  }

  function closeDetail() {
    get("#ch-update").hidden = true;
    detail?.controller.abort();
    detail?.resize?.disconnect();
    detail?.graphResize?.disconnect();
    detail?.map?.remove();
    detail = null;
    get('#ch-analysis').replaceChildren();
    get('#ch-reference').textContent = 'Nachricht auswählen';
    get('#ch-stamp').textContent = '';
  }

  function graphic(view, title, topology) {
    const body = node('div', 'ch-visual');
    const card = node('section', 'ch-card');
    const expand = action('Vergrößern', () => {
      if (dialog.open) return dialog.close();
      const parent = card.parentNode;
      const next = card.nextSibling;
      const position = get('#ch-detail').scrollTop;
      dialog.append(card);
      expand.textContent = 'Schließen';
      dialog.showModal();
      dialog.onclose = () => {
        if (view !== detail) {
          card.remove();
          return;
        }
        parent.insertBefore(card, next);
        expand.textContent = 'Vergrößern';
        get('#ch-detail').scrollTop = position;
        expand.focus({ preventScroll: true });
      };
    }, 'ui-control');
    card.append(node('div', 'ch-head', node('h3', '', title), expand), body);
    get('#ch-analysis').append(card);
    async function load() {
      body.replaceChildren(status('Wird geladen …'));
      try {
        const data = await request(view.url('propagation') + (topology ? '&topology=true&candidates=true' : ''), view);
        if (view !== detail) return;
        if (topology) drawTopology(body, view, data);
        else {
          drawPropagation(body, view, data);
          if (view.map) {
            view.resize = new ResizeObserver(() => view.map.invalidateSize({ animate: false }));
            view.resize.observe(view.map.getContainer());
          }
        }
      } catch {
        if (view === detail) body.replaceChildren(action('Grafik erneut laden', load, 'ui-control'));
      }
    }
    load();
  }

  function selectMessage(message) {
    closeDetail();
    const view = detail = {
      controller: new AbortController(), message, selected: null,
      // Both projections identify receptions by the same archive row ID.
      select(id) {
        this.selected = id;
        this.highlightMap?.(id);
        this.highlightGraph?.(id);
      },
      url: (part, cursor = message.detail_cursor) =>
        '/api/archive/messages/' + message.id + '/' + part + '?' + new URLSearchParams({channel: current.name, cursor}),
    };
    get('.message[aria-pressed=true]')?.setAttribute('aria-pressed', false);
    get('#message-' + message.id + ' .message').setAttribute('aria-pressed', true);
    get('#ch-detail').scrollTop = 0;
    get('#ch-reference').textContent = message.text;
    get('#ch-stamp').textContent = receptionFormat.format(message.first_received * 1000);
    graphic(view, 'Ausbreitungskarte', false);
    graphic(view, 'Pfadverlauf', true);
    const list = node('ul', 'ch-receipts');
    const next = action('Weitere Empfänge laden', load, 'ui-control');
    get('#ch-analysis').append(node('section', 'ch-card', node('h3', '', 'Observer-Empfänge'),
      node('p', '', 'RSSI und SNR gelten für den letzten Hop zum Observer.'), list, next));
    let cursor = message.detail_cursor;
    async function load() {
      next.disabled = true;
      next.textContent = 'Empfänge werden geladen …';
      try {
        const data = await request(view.url('receptions', cursor), view);
        if (detail !== view) return;
        list.append(...data.items.map(item => receptionRow(view, item, message.first_received, data.hops)));
        cursor = data.next_cursor;
        next.hidden = !cursor;
        next.textContent = data.search_limited ? 'Empfangssuche fortsetzen' : 'Weitere Empfänge laden';
      } catch {
        next.textContent = 'Empfänge erneut laden';
      } finally {
        next.disabled = false;
      }
    }
    load();
  }

  get("#ch-update").onclick = () => selectMessage(detail.message);
  const atEnd = () => scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 32;
  scroll.onscroll = () => {
    end.hidden = atEnd();
    if (end.hidden) end.textContent = 'Zum Ende ↓';
  };
  end.onclick = () => { scroll.scrollTop = scroll.scrollHeight; };
  more.onclick = () => loadPage(current, 'older');
  get('#ch-refresh').onclick = () => current ? choose(current.name) : open();
  get('#ch-filter').oninput = event => {
    const term = event.target.value.trim().toLowerCase();
    for (const [name, row] of channels) row.hidden = !name.toLowerCase().includes(term);
  };

  function choose(name) {
    current?.controller.abort();
    closeDetail();
    current = {name, controller: new AbortController(), messages: new Map(), patches: new Map()};
    if (channels.get(name).hidden) {
      get('#ch-filter').value = '';
      for (const row of channels.values()) row.hidden = false;
    }
    for (const [key, row] of channels) row.setAttribute('aria-current', name === key);
    get('#ch-title').textContent = name.startsWith('#') ? name : '# ' + name;
    results.replaceChildren();
    more.hidden = end.hidden = true;
    info.textContent = 'Nachrichten werden geladen …';
    loadPage(current, 'initial');
  }

  async function loadPage(view, mode) {
    if (view.busy) return;
    view.busy = true;
    const live = mode === 'live', older = mode === 'older';
    more.disabled = true;
    const params = new URLSearchParams({channel: view.name});
    if (live) {
      params.set('cursor', view.live);
      params.set('live', 'true');
    } else if (older) params.set('cursor', view.cursor);
    try {
      const data = await request('/api/archive/messages?' + params, view);
      if (view !== current) return;
      if (data.reset) return choose(view.name);
      const follow = !older && (!live || atEnd());
      const height = scroll.scrollHeight;
      const batch = document.createDocumentFragment();
      let added = 0;
      for (const item of live ? data.items.sort((a,b) => a.id - b.id) : data.items.reverse()) {
        const previous = view.messages.get(item.id);
        if (previous) {
          Object.assign(previous, item);
          const row = get('#message-' + item.id);
          row.querySelector('.message-meta').replaceWith(messageMeta(previous));
          if (detail?.message === previous) {
            get('#ch-update').hidden = false;
          }
        } else if (live && !item.new) {
          view.patches.set(item.id, item);
        } else {
          const message = view.patches.get(item.id) || item;
          view.patches.delete(item.id);
          view.messages.set(item.id, message);
          const date = new Date(message.first_received * 1000);
          const row = messageRow(message, date);
          batch.append(row);
          added++;
        }
      }
      if (!live) {
        view.cursor = data.next_cursor;
        more.hidden = !view.cursor;
        more.textContent = data.search_limited ? 'Suche fortsetzen' : 'Ältere Nachrichten laden';
      }
      if (!older) view.live = data.live_cursor;
      if (older) {
        results.prepend(batch);
        scroll.scrollTop += scroll.scrollHeight - height;
      } else {
        results.append(batch);
        if (follow) {
          if (panel.hidden) view.pendingEnd = true;
          else end.onclick();
        }
        else if (added) {
          end.hidden = false;
          end.textContent = 'Neue Nachrichten ↓';
        }
      }
      const last = results.lastElementChild;
      info.textContent = last ? view.messages.size + ' Nachrichten geladen' :
        view.cursor ? 'Suche noch nicht abgeschlossen' : 'Keine Nachrichten';
      if (last && !older) {
        const channel = channels.get(view.name);
        channel.dataset.latest = data.latest;
        channel.querySelector('small').textContent = last.querySelector('.message-text').textContent;
        if (!detail) selectMessage(view.messages.get(Number(last.id.slice(8))));
      }
    } catch (error) {
      if (view === current) {
        if (error.status === 409 && live) return choose(view.name);
        info.textContent = 'Laden fehlgeschlagen · Bitte aktualisieren';
      }
    } finally {
      view.busy = false;
      if (view === current) more.disabled = false;
    }
  }

  async function activity() {
    if (loading) return;
    loading = true;
    try {
      const response = await fetch('/api/mobile/activity', {cache: 'no-store'});
      if (!response.ok) return;
      for (const [name, stamp] of Object.entries(await response.json())) {
        const row = channels.get(name);
        if (!row || stamp == null) continue;
        const date = new Date(stamp * 1000);
        const time = row.querySelector('time');
        time.textContent = date.toDateString() === new Date().toDateString()
          ? timeFormat.format(date) : date.toLocaleDateString('de-DE', {day:'2-digit', month:'2-digit'});
        time.title = receptionFormat.format(date);
        if (row.dataset.latest && Number(row.dataset.latest) < stamp) row.querySelector('small').textContent = '';
        row.dataset.latest = stamp;
      }
    } catch { /* Retry during the next activity refresh. */ }
    finally { loading = false; }
  }

  window.addEventListener('popstate', () => {
    if (dialog.open) dialog.close();
  });

  let lastPath = '/channels';
  function followLocation() {
    if (panel.hidden) return;
    lastPath = location.pathname;
    const slug = lastPath.slice('/channels/'.length);
    const name = slug ? decodeURIComponent(slug) : channels.keys().next().value;
    if (!channels.has(name)) {
      info.textContent = 'Kanal nicht verfügbar';
      return;
    }
    if (current?.name !== name) choose(name);
    else {
      if (current.pendingEnd) {
        current.pendingEnd = false;
        end.onclick();
      }
      if (current.live) loadPage(current, 'live');
    }
  }

  async function open() {
    lastPath = location.pathname;
    if (channels.size) return followLocation();
    if (loading) return;
    loading = true;
    try {
      const response = await fetch('/api/channels');
      if (!response.ok) throw new Error();
      const names = (await response.json()).channels;
      get('#ch-count').textContent = names.length;
      for (const name of names) {
        const row = node('a', 'ch-channel');
        row.href = '/channels/' + encodeURIComponent(name);
        row.addEventListener('click', event => {
          if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          if (location.pathname !== row.pathname) history.pushState(null, '', row.pathname);
          followLocation();
        });
        row.append(node('strong', '', name.startsWith('#') ? name : '# ' + name),
          node('time', ''), node('small', ''));
        channels.set(name, row);
        get('#ch-list').append(row);
      }
      if (names.length) followLocation();
      else info.textContent = 'Keine Kanäle konfiguriert';
    } catch {
      info.textContent = 'Kanäle konnten nicht geladen werden · Bitte aktualisieren';
    } finally { loading = false; }
    if (current) activity();
  }

  const visible = () => current && !panel.hidden && !document.hidden;
  setInterval(() => {
    if (visible() && current.live) loadPage(current, 'live');
  }, 4000);
  setInterval(() => { if (visible()) activity(); }, 30000);
  return {open, path: () => lastPath};
})();
