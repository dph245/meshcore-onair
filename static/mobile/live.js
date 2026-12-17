// The shared mobile socket owns sequencing, visibility and reconnects.
function mobilePacketMonitor(screen, signal, node, action) {
  const groups = new Map();
  let visible = [], paused = false, dirty = false, ready = false, timer;
  let kind = '', query = '', limit = 40;
  const list = node('div', 'packet-list');
  const status = node('span', 'packet-count', 'Laden …');
  const pause = action('Pause', () => {
    paused = !paused;
    pause.textContent = paused ? 'Fortsetzen' : 'Pause';
    if (!paused) latest();
    else {
      jump.hidden = true;
      status.hidden = false;
      status.textContent = 'Pausiert';
    }
  }, 'packet-pause');
  pause.disabled = true;
  const filter = action('Filter', filters, 'packet-filter');
  const jump = action('Neue Empfänge ↑', latest, 'packet-jump');
  jump.hidden = true;
  const toolbar = node('div', 'packet-tools', status, jump, filter, pause);
  const sheet = node('dialog', 'packet-sheet');
  const {card, content, openSheet} = mobilePacketCards(node, action, sheet);
  screen.replaceChildren(toolbar, list, sheet);
  screen.scrollTop = 0;
  signal.addEventListener('abort', () => { clearTimeout(timer); sheet.close(); });
  screen.addEventListener('scroll', () => {
    if (screen.scrollTop === 0 && dirty) schedule();
  }, {signal, passive: true});
  sheet.addEventListener('close', () => { sheet.replaceChildren(); schedule(); });

  function filters() {
    const search = node('input', '');
    search.type = 'search';
    search.placeholder = 'Text, Kanal, Observer, Hash oder Hop';
    search.value = query;
    const types = new Set([kind, ...Array.from(groups.values(), g => g.latest.decoded.payload_name)]);
    types.delete('');
    const select = node('select', '', new Option('Alle Typen', ''));
    for (const type of [...types].sort()) select.add(new Option(type, type));
    select.value = kind;
    function apply(value, text) {
      kind = value;
      query = text.trim();
      filter.textContent = kind || query ? 'Filter •' : 'Filter';
      sheet.close();
      limit = 40;
      latest();
    }
    const form = node('form', '', node('label', '', 'Suche', search), node('label', '', 'Pakettyp', select),
      node('button', 'apply-filter', 'Anwenden'), action('Zurücksetzen', () => apply('', ''), ''));
    form.onsubmit = event => { event.preventDefault(); apply(select.value, search.value); };
    form.append(personal.presets('live', [search, select], () => form.requestSubmit(), {
      1: value => select.add(new Option(value, value)),
    }));
    openSheet('Filter', form);
  }

  function matches(group) {
    if (kind && group.latest.decoded.payload_name !== kind) return false;
    if (!query) return true;
    const term = query.toLowerCase();
    return group.receptions.some(p => [p.origin, p.origin_id, p.observer_hash, p.path,
      p.decoded.hops?.join(' '), p.decoded.group_channel, content(p.decoded)]
      .join(' ').toLowerCase().includes(term));
  }

  function draw() {
    const matchesNow = visible.filter(matches);
    const rows = matchesNow.slice(0, limit).map(card);
    if (!rows.length) rows.push(node('p', 'packet-empty', visible.length ? 'Keine passenden Pakete.' : 'Warte auf Pakete …'));
    if (matchesNow.length > limit) rows.push(action('Weitere Pakete', () => { limit += 40; draw(); }, 'archive-action'));
    // Insert new groups ahead of unchanged cards without detaching the latter.
    for (const [index, row] of rows.entries()) {
      if (list.children[index] !== row) list.insertBefore(row, list.children[index] || null);
    }
    while (list.children.length > rows.length) list.lastChild.remove();
    status.textContent = paused ? 'Pausiert' : matchesNow.length + ' Gruppen';
  }

  function latest() {
    screen.scrollTop = 0;
    if (!paused) {
      visible = [...groups.values()].reverse();
      dirty = false;
    }
    jump.hidden = true;
    status.hidden = false;
    draw();
  }

  function schedule() {
    if (!dirty || timer || signal.aborted) return;
    timer = setTimeout(() => {
      timer = null;
      if (paused || sheet.open) return;
      if (screen.scrollTop > 0) {
        jump.hidden = false;
        status.hidden = true;
      } else latest();
    }, 200);
  }

  function receive(frame) {
    if (frame.type === 'snapshot') {
      groups.clear();
      for (const group of frame.groups) groups.set(group.id, group);
      ready = true;
      pause.disabled = false;
    } else {
      if (!ready || !frame.receptions.length) return;
      for (const [index, packet] of frame.receptions.entries()) {
        const id = packet.group_id;
        const old = groups.get(id);
        const receptions = [...(old?.receptions || []), packet].slice(-frame.status.max_receptions);
        // Keep displayed cards immutable while paused or reading older packets.
        groups.delete(id);
        groups.set(id, {id, latest: packet, count: (old?.count || 0) + 1, receptions});
        const evicted = frame.evictions?.[index];
        if (evicted !== undefined) groups.delete(evicted);
      }
    }
    dirty = true;
    schedule();
  }
  return {receive};
}

// The archive passes exactly one reception per card, even for equal hashes.
function mobilePacketCards(node, action, sheet, archived = false) {
  const cards = new WeakMap();
  function openSheet(label, ...children) {
    const close = action('Schließen', () => sheet.close(), 'sheet-close');
    sheet.setAttribute('aria-label', label);
    sheet.replaceChildren(node('header', '', node('h2', '', label), close), ...children);
    sheet.showModal();
    sheet.scrollTop = 0;
  }

  function content(d) {
    return d.group_text ?? d.group_text_status ?? d.advert?.name ?? d.advert_status ?? d.payload_summary ?? '';
  }

  function snr(value) {
    if (!Number.isFinite(value)) return node('span', 'packet-snr', 'SNR —');
    const level = value < -2 ? 1 : value <= 0 ? 2 : 3;
    const bars = node('span', 'signal-bars level-' + level);
    bars.setAttribute('aria-hidden', 'true');
    for (let n = 1; n <= 3; n++) bars.append(node('i', n <= level ? 'filled' : ''));
    return node('span', 'packet-snr', value + ' dB', bars);
  }

  function route(d) {
    if (d.payload_type === 9) return 'TRACE';
    const count = d.hops?.length;
    if (count == null) return '—';
    const direct = [2, 3].includes(d.route_type);
    return (direct ? 'Rest ' : '') + count + (count === 1 ? ' Hop' : ' Hops');
  }

  function details(group) {
    const p = group.latest, d = p.decoded;
    const body = node('div', 'packet-body',
      node('strong', '', [d.payload_name, d.group_channel, d.route_name].filter(Boolean).join(' · ')),
      node('p', '', content(d)), node('p', '', d.scope_label || 'Scope unbekannt'),
      node('p', '', 'Hash · ' + (p.observer_hash || '—')),
      node('h3', '', archived ? 'Einzelempfang' : 'Empfänge · ' + group.receptions.length + ' von ' + group.count));
    for (const [index, item] of [...group.receptions].reverse().entries()) {
      const decoded = item.decoded;
      const record = node('details', 'packet-record');
      record.open = index === 0;
      record.append(node('summary', '', item.time + ' · ' + (item.origin || item.origin_id || 'Unbekannt'), snr(item.snr)),
        node('p', '', 'Observer-ID · ' + (item.origin_id || '—')),
        node('p', '', 'OnAir · ' + new Date(item.received_at).toLocaleString('de-DE')),
        node('p', '', 'RSSI · ' + (item.rssi == null ? '—' : item.rssi + ' dBm')),
        node('p', '', route(decoded) + ' · ' + (item.path || '—')));
      for (const [field, token] of Object.entries(decoded.ambiguous_peer_addresses || {})) {
        record.append(node('p', '', (field === 'sender' ? 'Sender' : 'Ziel') + ' ' + token + ' · mehrdeutig'));
      }
      for (const field of decoded.payload_fields || []) {
        record.append(node('p', '', field.label + ' · ' + field.value));
      }
      const raw = node('details', '', node('summary', '', 'Paketdaten · JSON'));
      raw.ontoggle = () => {
        if (raw.open && !raw.querySelector('pre')) raw.append(node('pre', '', JSON.stringify(item, null, 2)));
      };
      record.append(raw);
      body.append(record);
    }
    openSheet('Paketdetails', body);
  }

  function card(group) {
    if (cards.has(group)) return cards.get(group);
    const p = group.latest, d = p.decoded;
    const button = action('', () => details(group), 'packet-card');
    button.append(node('span', 'packet-head', node('time', '', archived ? new Date(p.received_at).toLocaleString('de-DE') : p.time),
      node('strong', 'type-' + d.payload_type, d.payload_name), node('span', '', d.group_channel || d.route_name || ''),
      node('b', '', archived ? '' : '×' + group.count)),
      node('span', 'packet-preview', content(d) || p.observer_hash || '—'),
      node('span', 'packet-foot', node('span', '', p.origin || p.origin_id || 'Unbekannt'),
        node('span', '', route(d)), snr(p.snr)));
    cards.set(group, button);
    return button;
  }

  return {card, content, openSheet};
}
