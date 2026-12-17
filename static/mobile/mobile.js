(() => {
  const screen = document.querySelector('#screen');
  const title = document.querySelector('#bar-title');
  const brand = document.querySelector('#brand');
  const back = document.querySelector('#back');
  const channelsTab = document.querySelector('#channels-tab');
  const meshTab = document.querySelector('#mesh-tab');
  const mapTab = document.querySelector('#map-tab');
  const liveTab = document.querySelector('#live-tab');
  const moreTab = document.querySelector('#more-tab');
  const connection = document.querySelector('#connection');
  const newMessages = document.querySelector('#new-messages');
  const systemTheme = matchMedia('(prefers-color-scheme: dark)');
  const themeKey = 'onair-mobile-theme';
  const archives = new Map();
  const activity = new Map();
  const signals = new Map();
  const tones = ['mint', 'blue', 'violet', 'sand'];
  const dateFormat = new Intl.DateTimeFormat('de-DE', {
    weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
  });
  const dayFormat = new Intl.DateTimeFormat('sv-SE', { dateStyle: 'short' });
  const shortDate = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit' });
  const timeFormat = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit' });
  const receptionFormat = new Intl.DateTimeFormat('de-DE', { dateStyle: 'short', timeStyle: 'medium' });
  const numberFormat = new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 });
  let current;
  let channels;
  let channelScroll = 0;
  let savedDetail;
  let leafletAssets;
  let theme;
  let epoch = 0;
  let activityEpoch = -1;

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

  function notice(text, retry = null, label = 'Erneut versuchen') {
    const line = node('p', '', text);
    line.setAttribute('role', 'status');
    const message = node('div', 'archive-notice', line);
    if (retry) message.append(action(label, retry));
    return message;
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

  function channelList() {
    const heading = node('h1', 'page-title', 'Kanäle');
    heading.tabIndex = -1;
    const list = node('ul', 'channel-list');
    const feedback = status('');
    const favorites = personal.favorites();
    const order = [...channels.entries()].sort((a, b) => Number(favorites.has(b[1])) - Number(favorites.has(a[1])));
    for (const [index, name] of order) {
      const row = action('', () => navigate(name), 'channel-row');
      row.replaceChildren(
        node('span', `channel-icon ${tones[index % tones.length]}`, '#'),
        node('span', 'channel-name', name),
        node('span', 'channel-end', node('time', 'channel-activity'), node('span', 'chevron')));
      row.firstChild.setAttribute('aria-hidden', 'true');
      row.dataset.channel = name;
      paintActivity(row, activity.get(name));
      const star = action(favorites.has(name) ? '★' : '☆', () => {
        personal.toggle(name, feedback);
        const replacement = channelList();
        screen.replaceChildren(replacement);
        const updated = [...replacement.querySelectorAll('.channel-row')].find(item => item.dataset.channel === name);
        updated.nextElementSibling.focus();
        replacement.lastChild.textContent = feedback.textContent;
      }, 'channel-star');
      star.setAttribute('aria-label', name + ' als Favorit');
      star.setAttribute('aria-pressed', String(favorites.has(name)));
      list.append(node('li', '', row, star));
    }
    return node('section', 'channels',
      node('div', 'section-title', heading, node('span', 'section-count',
        `${channels.length} ${channels.length === 1 ? 'Kanal' : 'Kanäle'}`)),
      channels.length ? list : notice('Keine Kanäle verfügbar.'), feedback);
  }

  function paintActivity(row, received) {
    const time = row.querySelector('time');
    if (received == null) {
      time.hidden = true;
      time.removeAttribute('datetime');
      time.textContent = '';
      return;
    }
    const date = new Date(received * 1000);
    const stamp = date.toISOString();
    if (time.dateTime === stamp) return;
    time.dateTime = stamp;
    time.textContent = dayFormat.format(date) === dayFormat.format(new Date())
      ? timeFormat.format(date) : shortDate.format(date);
    time.title = 'Letzter OnAir-Empfang';
    time.hidden = false;
  }

  async function loadChannels(view) {
    screen.replaceChildren(status('Kanäle werden geladen …'));
    try {
      const result = await request('/api/channels', view);
      if (current !== view) return;
      channels = result.channels;
      showChannels(view);
      scheduleSync();
    } catch {
      if (current === view) screen.replaceChildren(
        notice('Kanäle konnten nicht geladen werden.', () => loadChannels(view)));
    }
  }

  function showChannels(view) {
    screen.replaceChildren(channelList());
    screen.scrollTop = channelScroll;
    if (view.from) {
      const row = [...screen.querySelectorAll('.channel-row')].find(item => item.dataset.channel === view.from);
      (row || screen.querySelector('h1')).focus({ preventScroll: true });
    }
  }

  function atEnd() {
    return screen.scrollHeight - screen.clientHeight - screen.scrollTop <= 12;
  }

  function visibleAnchor(container) {
    const top = screen.getBoundingClientRect().top;
    let start = 0, end = container.children.length;
    while (start < end) {
      const middle = Math.floor((start + end) / 2);
      if (container.children[middle].getBoundingClientRect().bottom <= top) start = middle + 1;
      else end = middle;
    }
    const element = container.children[start];
    const offset = element?.getBoundingClientRect().top;
    return () => {
      if (element?.isConnected) screen.scrollTop += element.getBoundingClientRect().top - offset;
    };
  }

  function updateNewMessages() {
    const archive = !current.message && current.archive;
    if (archive && atEnd()) archive.hasNew = false;
    newMessages.hidden = !archive?.hasNew;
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
    const time = node('time', '', timeFormat.format(date));
    time.dateTime = date.toISOString();
    time.title = 'OnAir-Empfangszeit';
    const meta = node('span', 'message-meta',
      node('span', '', counter(message.receptions, message.receptions_complete, 'Empfang', 'Empfänge')),
      node('span', 'meta-divider'),
      node('span', '', counter(message.paths, message.paths_complete, 'Pfadfolge', 'Pfadfolgen')),
      node('span', 'chevron'));
    meta.lastChild.setAttribute('aria-hidden', 'true');
    const bubble = action('', () => navigate(current.channel, message.id), 'message');
    bubble.replaceChildren(
      node('span', 'message-heading', node('strong', `sender ${tone}`, sender), time),
      node('span', 'message-text', text), meta);
    const row = node('article', 'message-row', avatar, bubble);
    row.id = `message-${message.id}`;
    return row;
  }

  function timelineItems(messages, day) {
    const fragment = document.createDocumentFragment();
    for (const message of messages) {
      const date = new Date(message.first_received * 1000);
      const key = dayFormat.format(date);
      if (day !== key) {
        const label = node('time', '', dateFormat.format(date));
        label.dateTime = day = key;
        fragment.append(node('div', 'day', label));
      }
      fragment.append(messageRow(message, date));
    }
    return { fragment, lastDay: day };
  }

  function pagingControls(view, error = false) {
    const { archive, paging } = view;
    paging.replaceChildren();
    if (error) paging.append(status('Ältere Nachrichten konnten nicht geladen werden.'));
    else if (archive.limited) paging.append(status('Archivsuche noch unvollständig.'));
    if (archive.cursor) {
      const label = error ? 'Erneut versuchen' : archive.limited ? 'Archivsuche fortsetzen' : 'Ältere Nachrichten laden';
      paging.append(action(label, () => loadPage(view, true)));
    }
  }

  function showArchive(view, initial) {
    const { archive } = view;
    view.paging = node('div', 'archive-paging');
    view.timeline = node('div', 'timeline', timelineItems(archive.messages).fragment);
    pagingControls(view);
    screen.replaceChildren(view.paging, view.timeline);
    if (!archive.messages.length) {
      view.empty = notice(archive.cursor ? 'Bisher keine Nachrichten gefunden.' : 'Keine Nachrichten im Archiv.');
      screen.append(view.empty);
    }
    screen.scrollTop = initial ? screen.scrollHeight : archive.scroll;
    updateNewMessages();
  }

  async function loadPage(view, older = false) {
    const { archive } = view;
    const started = epoch;
    view.busy = true;
    const params = new URLSearchParams({ channel: view.channel });
    if (older) {
      params.set('cursor', archive.cursor);
      const control = view.paging.querySelector('button');
      control.disabled = true;
      control.textContent = 'Ältere Nachrichten werden geladen …';
      control.setAttribute('role', 'status');
    } else screen.replaceChildren(status('Nachrichten werden geladen …'));

    try {
      const result = await request(`/api/archive/messages?${params}`, view);
      if (current !== view) return;
      const added = result.items.reverse().map(item => {
        const refreshed = archive.patches.get(item.id);
        archive.patches.delete(item.id);
        return refreshed || item;
      }).filter(item => !archive.byId.has(item.id));
      for (const item of added) archive.byId.set(item.id, item);
      archive.messages = added.concat(archive.messages);
      archive.cursor = result.next_cursor;
      archive.limited = result.search_limited;
      if (!older) {
        Object.assign(archive, { liveCursor: result.live_cursor, latest: result.latest, epoch: started });
        archives.set(view.channel, archive);
        archive.scroll = view.restore?.timeline ?? 0;
        showArchive(view, view.restore?.timeline == null || view.restore.tail);
        if (view.message) {
          if (startMessage(view)) return;
          if (view.restore?.token && startMessage(view, view.restore.token, true)) return;
          missingDetail(view);
        }
        view.restore = null;
        return;
      }

      // Measure after loading, since the user may have scrolled during the request.
      const anchor = view.timeline.querySelector('.message-row');
      const top = anchor?.getBoundingClientRect().top;
      const { fragment, lastDay } = timelineItems(added);
      if (lastDay && view.timeline.firstChild?.firstChild.dateTime === lastDay) {
        view.timeline.firstChild.remove();
      }
      view.timeline.prepend(fragment);
      pagingControls(view);
      if (view.empty) {
        if (archive.messages.length) view.empty.remove();
        else if (!archive.cursor) view.empty.replaceChildren('Keine Nachrichten im Archiv.');
      }
      if (anchor) screen.scrollTop += anchor.getBoundingClientRect().top - top;
      else if (added.length) screen.scrollTop = screen.scrollHeight;
    } catch (error) {
      if (current !== view) return;
      if (error.status === 409) {
        invalidate();
      } else if (older) pagingControls(view, true);
      else screen.replaceChildren(notice('Nachrichten konnten nicht geladen werden.', () => loadPage(view)));
    } finally {
      if (current === view && !view.loadingDetail) {
        view.busy = false;
        scheduleSync();
      }
    }
  }

  function receptionRow(receipt, first, names) {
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
      node('div', 'route', node('span', 'route-label', route), ...(hops.childElementCount ? [hops] : [])));
  }

  function detailCounts(view) {
    const { message, cursor, received, observers, paths, missingObserver, missingPath } = view.detail;
    const metrics = [
      ['Empfänge', received, message.receptions, message.receptions_complete, false],
      ['Observer', observers.size, message.observers, message.observers_complete, missingObserver],
      ['Pfadfolgen', paths.size, message.paths, message.paths_complete, missingPath],
    ];
    metrics.forEach(([label, loaded, counted, complete, missing], index) => {
      const total = cursor ? Math.max(loaded, counted) : loaded;
      const partial = cursor ? !complete : missing;
      const value = `${partial ? '≥ ' : ''}${total}`;
      const count = view.summary.children[index]?.firstChild;
      if (!count) view.summary.append(node('li', '', node('strong', '', value), label));
      else if (count.textContent !== value) count.textContent = value;
    });
  }

  function detailPaging(view, error = false) {
    const { detail, paging } = view;
    paging.replaceChildren();
    if (error) paging.append(status('Weitere Empfänge konnten nicht geladen werden.'));
    else if (detail.limited) paging.append(status('Empfangssuche noch unvollständig.'));
    if (detail.cursor) {
      const label = error ? 'Erneut versuchen' : detail.limited ? 'Empfangssuche fortsetzen' : 'Weitere Empfänge laden';
      paging.append(action(label, () => loadDetail(view, true)));
    }
  }

  function showDetail(view) {
    const { message } = view.detail;
    const { sender, text, tone } = messageContent(message);
    const channel = message.channel.startsWith('#') ? message.channel : `# ${message.channel}`;
    const reference = node('div', 'reference',
      node('p', 'reference-channel', channel),
      node('div', 'reference-body', node('strong', `sender ${tone}`, sender || 'Absender unbekannt'),
        node('p', 'message-text', text)));
    view.summary = node('ul', 'summary');
    view.receptions = node('ul', 'reception-list');
    view.paging = node('div', 'archive-paging');
    view.section = node('section', 'details', reference, view.summary,
      action('Ausbreitungskarte', () => {
        const { channel, message } = current;
        history.pushState({ channel, message, propagation: true }, '');
        render(channel, message, null, true);
      }, 'propagation-entry'),
      action('Topologie und Empfangszeiten', () => {
        const { channel, message } = current;
        history.pushState({ channel, message, propagation: 'topology' }, '');
        render(channel, message, null, 'topology');
      }, 'propagation-entry topology-entry'),
      node('div', 'reception-intro', node('h2', 'reception-title', 'Observer-Empfänge'),
        node('p', '', 'RSSI und SNR gelten für die zuletzt empfangene Funkstrecke.')),
      view.receptions, view.paging);
    screen.replaceChildren(view.section);
    screen.scrollTop = 0;
  }

  function addReceptions(view, result) {
    const { detail, receptions } = view;
    for (const item of result.items) {
      if (detail.ids.has(item.id)) continue;
      detail.ids.add(item.id);
      detail.received++;
      if (item.origin_id) detail.observers.add(item.origin_id);
      else detail.missingObserver = true;
      if (item.hops) detail.paths.add(item.hops.join('/'));
      else detail.missingPath = true;
      const row = receptionRow(item, detail.message.first_received, result.hops);
      row.dataset.received = item.received_at;
      row.dataset.id = item.id;
      let start = 0, end = receptions.children.length;
      while (start < end) {
        const middle = Math.floor((start + end) / 2);
        const { received, id } = receptions.children[middle].dataset;
        if (+received < item.received_at || (+received === item.received_at && +id < item.id)) start = middle + 1;
        else end = middle;
      }
      receptions.insertBefore(row, receptions.children[start] || null);
    }
    detailCounts(view);
  }

  async function loadDetail(view, more = false) {
    const { detail } = view;
    view.busy = view.loadingDetail = true;
    if (more) {
      const control = view.paging.querySelector('button');
      control.disabled = true;
      control.textContent = 'Empfänge werden geladen …';
      control.setAttribute('role', 'status');
    } else screen.replaceChildren(status('Empfangsdetails werden geladen …'));
    try {
      const params = new URLSearchParams({ channel: view.channel, cursor: detail.cursor });
      if (detail.renew) params.set('renew', 'true');
      const result = await request(`/api/archive/messages/${view.message}/receptions?${params}`, view);
      if (view !== current || detail !== view.detail) return;
      if (!more && savedDetail?.detail.token === detail.token) {
        // The fresh request validates the policy before restoring history content.
        const { detail, section, summary, receptions, paging, scroll } = savedDetail;
        Object.assign(view, { detail, section, summary, receptions, paging });
        savedDetail = null;
        detailPaging(view);
        screen.replaceChildren(section);
        screen.scrollTop = scroll;
        if (view.returnFromMap) focusPropagationEntry(view);
        return;
      }
      if (!more) {
        if (detail.renew) {
          detail.token = detail.liveCursor = result.live_cursor;
          detail.renew = false;
        }
        detail.message = result.message;
        showDetail(view);
      }
      detail.cursor = result.next_cursor;
      detail.limited = result.search_limited;
      const restore = visibleAnchor(view.receptions);
      addReceptions(view, result);
      detailPaging(view);
      restore();
      if (!more && view.restore?.detail != null) screen.scrollTop = view.restore.detail;
      if (!more && view.returnFromMap) focusPropagationEntry(view);
      view.restore = null;
    } catch (error) {
      if (view !== current || detail !== view.detail) return;
      if (error.status === 409) {
        if (!view.restore) invalidate();
        else missingDetail(view);
      } else if (more) detailPaging(view, true);
      else screen.replaceChildren(notice('Empfangsdetails konnten nicht geladen werden.', () => {
        const fresh = view.archive.byId.get(view.message)?.detail_cursor;
        startDetail(view, fresh || detail.token, !fresh && detail.renew);
      }));
    } finally {
      if (view === current) {
        view.busy = view.loadingDetail = false;
        scheduleSync();
      }
    }
  }

  function startDetail(view, token = view.archive.byId.get(view.message)?.detail_cursor, renew = false) {
    if (!token) return false;
    view.detail = {
      token, cursor: token, liveCursor: token, renew, ids: new Set(),
      received: 0, observers: new Set(), paths: new Set(),
    };
    loadDetail(view);
    return true;
  }

  function startMessage(view, token = view.archive.byId.get(view.message)?.detail_cursor, renew = false) {
    if (!view.propagation) return startDetail(view, token, renew);
    if (!token) return false;
    showPropagation(view, token, renew);
    return true;
  }

  function focusPropagationEntry(view) {
    const selector = view.returnFromMap === 'topology' ? '.topology-entry' : '.propagation-entry';
    view.section.querySelector(selector).focus({ preventScroll: true });
  }

  // Keep the content-versioned URLs from the HTML. A failed module can be retried.
  const features = new Map();
  function featureScript(name) {
    if (!features.has(name)) {
      const template = document.querySelector('#mobile-features').content;
      const script = document.createElement('script');
      script.src = template.querySelector('script[src^="/static/' + name + '.js"]').src;
      features.set(name, new Promise((resolve, reject) => {
        script.onload = resolve;
        script.onerror = () => {
          features.delete(name);
          script.remove();
          reject(new Error(name));
        };
        document.head.append(script);
      }));
    }
    return features.get(name);
  }

  function loadFeature(view, names, start) {
    screen.replaceChildren(notice('Ansicht wird geladen …'));
    screen.scrollTop = 0;
    Promise.all(names.map(featureScript)).then(() => {
      if (current === view) start();
    }, () => {
      if (current === view) screen.replaceChildren(notice('Ansicht nicht verfügbar.',
        () => loadFeature(view, names, start)));
    });
  }

  function loadLeaflet() {
    if (leafletAssets) return leafletAssets;
    const template = document.querySelector('#leaflet-assets').content;
    const style = template.querySelector('link').cloneNode();
    const script = document.createElement('script');
    script.src = template.querySelector('script').src;
    leafletAssets = Promise.all([style, script].map(asset => new Promise((resolve, reject) => {
      asset.onload = resolve;
      asset.onerror = reject;
      document.head.append(asset);
    }))).catch(error => {
      style.remove();
      script.remove();
      leafletAssets = null;
      throw error;
    });
    return leafletAssets;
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

  function drawPropagation(view, result) {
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
    const all = action('Alle Pfade', () => select(null), 'propagation-all');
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
    let selected = null;
    function select(id) {
      selected = id;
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
    }

    for (const path of paths) {
      const observer = path.observer_name ?? points[path.observer]?.name;
      const timestamp = new Date(path.received_at * 1000);
      const time = node('time', '', receptionFormat.format(timestamp));
      time.dateTime = timestamp.toISOString();
      const button = action('', () => select(selected === path.id ? null : path.id), 'propagation-path');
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
    select(null);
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

  function drawTopology(result) {
    const { paths, limited } = result;
    const sender = { kind: 'sender', name: messageContent(result).sender || 'Absender unbekannt', depth: 0 };
    const nodes = [sender, ...result.nodes];
    const edges = new Map();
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
          hop = { kind: 'repeater', name: prefix, unresolved: true,
            issue: state === 'unknown' ? 'unbekannt' : 'mehrdeutig' };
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

    const width = Math.max(screen.clientWidth, columns.length * 92);
    const rows = Math.max(...columns.filter(Boolean).map(column => column.length));
    const height = Math.max(124, 47 + rows * 50);
    const diagram = svgNode('svg', { width, height, role: 'img',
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
      const short = label.length > 11 ? label.slice(0, 10).join('') + '…' : name;
      const symbol = kind === 'sender' ? svgNode('path', { d: 'M 0 -9 L 9 0 L 0 9 L -9 0 Z' })
        : kind === 'observer' ? svgNode('rect', { x: -7, y: -7, width: 14, height: 14, rx: 2 })
          : svgNode('circle', { r: 7 });
      station.element = svgNode('g', { class: `topology-station ${kind}${unresolved ? ' unresolved' : ''}`,
        transform: `translate(${x},${y})` }, svgNode('title', {}, issue ? `${name} · ${issue}` : name),
      symbol, svgNode('text', { y: 22 }, short));
      if (issue) station.element.append(svgNode('text', { y: 35, class: 'topology-issue' }, issue));
      stations.append(station.element);
    }
    diagram.append(stations);

    const viewport = node('div', 'topology-viewport', diagram);
    viewport.tabIndex = 0;
    viewport.setAttribute('role', 'region');
    viewport.setAttribute('aria-label', 'Topologiediagramm, horizontal und vertikal scrollbar');
    const all = action('Alle Pfade', () => select(null), 'propagation-all');
    const legend = node('div', 'propagation-legend',
      node('span', 'propagation-key sender', 'Absender'),
      node('span', 'propagation-key repeater', 'Repeater'),
      node('span', 'propagation-key observer', 'Observer'),
      node('span', 'propagation-key unresolved', 'Ungeklärt'));
    const intro = node('div', 'propagation-intro topology-intro', legend,
      node('p', '', 'Pfeile zeigen die Hop-Reihenfolge.'
        + (width > screen.clientWidth || rows > 4 ? ' Für weitere Stationen wischen.' : '')), all);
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
    function select(route) {
      if (selected) highlight(selected, false);
      selected = route;
      diagram.classList.toggle('path-selected', route !== null);
      all.setAttribute('aria-pressed', route === null);
      if (route) highlight(route, true);
    }

    for (const route of routes) {
      const { path, observer, chain } = route;
      const label = path.observer_name ?? observer.name;
      const hops = path.hops === null ? 'Pfad unbekannt' : !path.hops.length ? 'Direktempfang'
        : `${path.hops.length} ${path.hops.length === 1 ? 'Hop' : 'Hops'}`;
      const offset = node('time', 'reception-offset',
        `+${numberFormat.format(path.received_at - paths[0].received_at)} s`);
      offset.dateTime = new Date(path.received_at * 1000).toISOString();
      const button = route.button = action('', () => select(route === selected ? null : route), 'propagation-path');
      button.setAttribute('aria-pressed', 'false');
      button.append(node('span', 'propagation-path-heading', node('strong', '', label), offset),
        node('span', '', hops + (observer.unresolved ? ' · Observer ungeklärt' : '')));
      const sequence = route.sequence = node('p', 'topology-sequence', path.hops === null ? 'Nur der Empfang ist belegt.'
        : chain.map(station => station.issue ? `${station.name} (${station.issue})`
          : station === observer ? label : station.name).join(' → '));
      sequence.hidden = true;
      timeline.append(node('li', '', button, sequence));
    }
    select(null);
    screen.replaceChildren(section);
    screen.scrollTop = 0;
  }

  async function showPropagation(view, token, renew) {
    view.mapToken = token;
    const topology = view.propagation === 'topology';
    screen.replaceChildren(status(topology ? 'Topologie wird geladen …' : 'Ausbreitungskarte wird geladen …'));
    try {
      const params = new URLSearchParams({ channel: view.channel, cursor: token });
      if (renew) params.set('renew', 'true');
      if (topology) params.set('topology', 'true');
      const result = await request(`/api/archive/messages/${view.message}/propagation?${params}`, view);
      if (!topology && result.points.length) await loadLeaflet();
      if (view !== current) return;
      if (topology) drawTopology(result);
      else drawPropagation(view, result);
    } catch (error) {
      if (view !== current) return;
      view.map?.remove();
      view.map = null;
      if (error.status === 409) {
        if (view.restore) missingDetail(view);
        else invalidate();
      } else screen.replaceChildren(notice(topology ? 'Topologie konnte nicht geladen werden.'
        : 'Ausbreitungskarte konnte nicht geladen werden.',
        () => showPropagation(view, token, renew)));
    }
  }

  function missingDetail(view) {
    screen.replaceChildren(notice('Bitte die Nachricht erneut aus dem Archiv öffnen.',
      () => history.back(), view.propagation ? 'Zu den Empfangsdetails' : 'Zu den Nachrichten'));
    view.timeline = view.section = null;
  }

  function navigate(channel, message = null) {
    savedDetail = null;
    history.pushState({ channel, message }, '');
    render(channel, message);
  }

  const networkPages = new Map([
    ['repeaters', 'Repeater'], ['observers', 'Observer'], ['network', 'Netzwerkstatus'],
  ]);

  function render(channel = null, message = null, restore = null, propagation = false) {
    const previous = current;
    const mapToken = propagation && previous?.detail?.liveCursor;
    if (previous) {
      previous.controller.abort();
      previous.map?.remove();
      if (!restore && previous.message && previous.section) {
        previous.scroll = screen.scrollTop;
        savedDetail = previous;
      }
      if (!restore && previous.channel && !previous.message && archives.has(previous.channel)) {
        previous.archive.scroll = screen.scrollTop;
      }
      if (!previous.channel && !previous.menu && !previous.live && !previous.mesh && !previous.networkMap) channelScroll = screen.scrollTop;
    }

    const archive = channel ? archives.get(channel) : null;
    const view = current = { channel, message, archive, restore, propagation, from: previous?.channel,
      returnFromMap: previous?.propagation,
      controller: new AbortController() };
    view.syncOnEntry = channel ? archive && hasUnseen(channel, archive.latest)
      : channels?.some(name => hasUnseen(name, activity.get(name)));
    cancelSync();
    newMessages.hidden = true;
    const section = location.pathname.slice('/mobile/'.length);
    const network = networkPages.get(section);
    view.menu = Boolean(network) || ['/mobile/more', '/mobile/settings', '/mobile/archive'].includes(location.pathname);
    const live = location.pathname === '/mobile/live';
    view.mesh = location.pathname === '/mobile/meshlive';
    // Each delta consumer needs its own initial snapshot, including Live ↔ Mesh.
    view.deltaPage = live || view.mesh || (network && section !== 'repeaters') ? section : null;
    if (previous && previous.deltaPage !== view.deltaPage) {
      disconnect('Verbinden …');
      reconnectDelay = 1000;
      queueMicrotask(connect);
    }
    meshTab.removeAttribute('aria-current');
    mapTab.removeAttribute('aria-current');
    liveTab.removeAttribute('aria-current');
    moreTab.removeAttribute('aria-current');
    view.networkMap = location.pathname === '/mobile/map';
    if (live || view.networkMap || view.mesh) {
      channelsTab.removeAttribute('aria-current');
      (view.mesh ? meshTab : live ? liveTab : mapTab).setAttribute('aria-current', 'page');
      back.hidden = brand.hidden = true;
      title.hidden = false;
      title.textContent = view.mesh ? 'Mesh Live' : live ? 'Live' : 'Karte';
      if (live) view.live = mobilePacketMonitor(screen, view.controller.signal, node, action);
      else if (view.mesh) {
        const start = () => {
          view.live = mobileMesh(screen, view.controller.signal, node, action, loadLeaflet);
          connect();
        };
        // A policy refresh delivers its snapshot synchronously to the replacement view.
        if (typeof mobileMesh === 'function' && typeof MeshLiveModel === 'function') start();
        else loadFeature(view, ['meshlive-model', 'mobile/mesh'], start);
      } else loadFeature(view, ['mobile/map'], () =>
        mobileNetworkMap(screen, view.controller.signal, node, action, loadLeaflet));
      return;
    }
    if (view.menu) {
      channelsTab.removeAttribute('aria-current');
      moreTab.setAttribute('aria-current', location.pathname === '/mobile/more' ? 'page' : 'location');
      if (network) {
        brand.hidden = true;
        back.hidden = title.hidden = false;
        title.textContent = network;
        const start = () => {
          const monitor = mobileNetwork(section, screen, view.controller.signal, node, action);
          if (view.deltaPage) {
            view.live = monitor;
            connect();
          }
        };
        if (typeof mobileNetwork === 'function') start();
        else loadFeature(view, ['mobile/network'], start);
      } else if (location.pathname === '/mobile/archive') {
        brand.hidden = true;
        back.hidden = title.hidden = false;
        title.textContent = 'Archiv';
        loadFeature(view, ['mobile/archive'], () => mobileArchive(screen, view.controller.signal, node, action));
      } else showMenu();
      return;
    }
    back.hidden = title.hidden = !channel;
    brand.hidden = Boolean(channel);
    title.textContent = propagation === 'topology' ? 'Topologie' : propagation ? 'Ausbreitungskarte' : message ? 'Empfangsdetails'
      : channel && !channel.startsWith('#') ? `# ${channel}` : channel || '';
    channelsTab.setAttribute('aria-current', channel ? 'location' : 'page');

    if (channel && !archive) {
      view.archive = { messages: [], byId: new Map(), patches: new Map(), scroll: 0 };
      loadPage(view);
    } else if (message) {
      if (!startMessage(view, mapToken || undefined)
        && !(view.returnFromMap && previous.mapToken && startDetail(view, previous.mapToken, true))) missingDetail(view);
      title.focus({ preventScroll: true });
    } else if (channel) {
      showArchive(view, false);
      if (previous) {
        const trigger = document.querySelector(`#message-${previous.message} button`);
        (trigger || title).focus({ preventScroll: true });
      }
    } else if (channels) showChannels(view);
    else loadChannels(view);
    scheduleSync();
  }

  const batchDelay = 1250;
  const signalLifetime = 35000;
  let socket, sequence, archiveError, policyStatus, mqttConnected;
  let catchCommitUntil = 0;
  let reconnectTimer, handshakeTimer, reconnectDelay = 1000;
  let syncTimer, syncDue, syncController, nextSync = 0;
  let wake = 0, signalVersion = 0;
  let pageActive = true;

  function restorePosition(view) {
    return {
      timeline: view.message ? view.archive?.scroll : screen.scrollTop,
      detail: view.message && !view.propagation ? screen.scrollTop : null,
      token: view.mapToken || view.detail?.token,
      tail: !view.message && atEnd(),
    };
  }

  function invalidate() {
    const restore = restorePosition(current);
    archives.clear();
    savedDetail = null;
    activity.clear();
    activityEpoch = -1;
    epoch++;
    render(current.channel, current.message, restore, current.propagation);
  }

  function hasUnseen(name, latest) {
    const signal = signals.get(name);
    return signal && (latest == null || signal.time > latest || (signal.clockReversed && signal.time !== latest));
  }

  function pending(name, latest) {
    return performance.now() < signals.get(name)?.until && hasUnseen(name, latest);
  }

  function needsSync(view) {
    if (view.menu || view.live || view.mesh || view.networkMap) return false;
    if (view.channel) {
      const { archive } = view;
      return archive.liveCursor && (archive.epoch !== epoch || view.syncOnEntry || pending(view.channel, archive.latest)
        || view.checkDetail);
    }
    return channels && (activityEpoch !== epoch || view.syncOnEntry
      || channels.some(name => pending(name, activity.get(name))));
  }

  function cancelSync() {
    clearTimeout(syncTimer);
    syncTimer = null;
    syncController?.abort();
    syncController = null;
  }

  function scheduleSync(delay = batchDelay) {
    if (sequence == null || document.hidden || !pageActive || current.busy || syncController || !needsSync(current)) return;
    const due = Math.max(nextSync, performance.now() + delay);
    if (syncTimer != null && syncDue <= due) return;
    clearTimeout(syncTimer);
    syncDue = due;
    syncTimer = setTimeout(sync, Math.max(0, due - performance.now()));
  }

  function updateMessageCounters(row, message) {
    if (!row) return;
    const meta = row.querySelector('.message-meta').children;
    const counts = [
      counter(message.receptions, message.receptions_complete, 'Empfang', 'Empfänge'),
      counter(message.paths, message.paths_complete, 'Pfadfolge', 'Pfadfolgen'),
    ];
    for (const [index, value] of counts.entries()) {
      if (meta[index * 2].textContent !== value) meta[index * 2].textContent = value;
    }
  }

  function applyMessages(view, items) {
    if (!items.length) return;
    const { archive, timeline } = view;
    const onTimeline = !view.message && timeline;
    const follow = onTimeline && atEnd();
    const restore = onTimeline && !follow && visibleAnchor(timeline);
    const added = [];
    for (const item of items.sort((a, b) => a.id - b.id)) {
      const previous = archive.byId.get(item.id);
      if (item.id === view.message && view.section) view.checkDetail = true;
      if (previous) {
        Object.assign(previous, item);
        if (onTimeline) updateMessageCounters(document.getElementById(`message-${item.id}`), item);
      } else if (item.new) {
        archive.byId.set(item.id, item);
        archive.messages.push(item);
        added.push(item);
      } else archive.patches.set(item.id, item);
    }
    if (added.length) {
      archive.hasNew = !follow;
      if (onTimeline) {
        const lastDate = timeline.lastElementChild?.querySelector('time')?.dateTime;
        const day = lastDate && dayFormat.format(new Date(lastDate));
        timeline.append(timelineItems(added, day).fragment);
        view.empty?.remove();
      }
    }
    if (follow) screen.scrollTop = screen.scrollHeight;
    else if (restore) restore();
    updateNewMessages();
  }

  async function sync() {
    syncTimer = null;
    const view = current;
    if (view.busy || sequence == null || document.hidden || !pageActive || !needsSync(view)) return;
    const controller = syncController = new AbortController();
    const started = epoch;
    const previousWake = wake;
    nextSync = performance.now() + batchDelay;
    try {
      if (!view.channel) {
        const params = new URLSearchParams();
        if (activityEpoch === epoch) {
          const check = view.syncOnEntry ? hasUnseen : pending;
          for (const name of channels) if (check(name, activity.get(name))) params.append('channel', name);
        }
        const result = await request(`/api/mobile/activity?${params}`, { controller });
        if (controller.signal.aborted) return;
        for (const [name, latest] of Object.entries(result)) activity.set(name, latest);
        for (const row of screen.querySelectorAll('.channel-row')) paintActivity(row, activity.get(row.dataset.channel));
        activityEpoch = started;
        view.syncOnEntry = false;
      } else {
        const { archive } = view;
        if (archive.epoch !== epoch || view.syncOnEntry || pending(view.channel, archive.latest)) {
          const params = new URLSearchParams({ channel: view.channel, cursor: archive.liveCursor, live: 'true' });
          const result = await request(`/api/archive/messages?${params}`, { controller });
          if (controller.signal.aborted) return;
          if (result.reset) {
            archives.delete(view.channel);
            savedDetail = null;
            render(view.channel, view.message, restorePosition(view), view.propagation);
            return;
          }
          Object.assign(archive, { liveCursor: result.live_cursor, latest: result.latest, epoch: started });
          view.syncOnEntry = false;
          applyMessages(view, result.items);
        }
        if (view.checkDetail && !view.busy) {
          const params = new URLSearchParams({ channel: view.channel, cursor: view.detail.liveCursor, live: 'true' });
          const result = await request(`/api/archive/messages/${view.message}/receptions?${params}`, { controller });
          if (controller.signal.aborted) return;
          view.checkDetail = false;
          if (result.reset) {
            view.restore = restorePosition(view);
            startDetail(view, result.live_cursor);
            return;
          }
          view.detail.liveCursor = result.live_cursor;
          view.detail.token = archive.byId.get(view.message)?.detail_cursor ?? view.detail.token;
          if (result.items.length) {
            const restore = visibleAnchor(view.receptions);
            view.detail.message = result.message;
            addReceptions(view, result);
            restore();
          }
        }
      }
    } catch (error) {
      if (!controller.signal.aborted && error.status === 409) invalidate();
    } finally {
      if (syncController === controller) {
        syncController = null;
        if (previousWake !== wake) scheduleSync();
        else if (view.retryVersion !== signalVersion) {
          view.retryVersion = signalVersion;
          scheduleSync(6000);
        }
      }
    }
  }

  function setConnection(label, live = false) {
    if (connection.textContent !== label) connection.textContent = label;
    connection.toggleAttribute('data-live', live);
  }

  function channelSignal(name, marker) {
    if (!Array.isArray(marker)) return false;
    const [version, time, clockReversed] = marker;
    if (!Number.isSafeInteger(version) || !Number.isFinite(time)) return false;
    const previous = signals.get(name);
    if (previous && version <= previous.version) return false;
    signals.set(name, { version, time, clockReversed: clockReversed || (previous && time < previous.time),
      until: performance.now() + signalLifetime });
    return true;
  }

  function receive(event) {
    let frame;
    try { frame = JSON.parse(event.data); } catch { socket.close(); return; }
    if (!Number.isSafeInteger(frame?.seq)) { socket.close(); return; }
    if (sequence != null && frame.seq <= sequence) return;
    const snapshot = frame.type === 'snapshot';
    if (!snapshot && (frame.type !== 'delta' || sequence == null || frame.seq !== sequence + 1)) {
      setConnection('Verbinden …');
      sequence = null;
      cancelSync();
      socket.close();
      return;
    }
    clearTimeout(handshakeTimer);
    sequence = frame.seq;
    if (snapshot) {
      signals.clear();
      reconnectDelay = 1000;
      epoch++;
    }
    const status = frame.status ?? {};
    const nextPolicy = ['public_policy_revision', 'public_view_revision'].map((key, index) =>
      snapshot || Object.hasOwn(status, key) ? status[key] ?? null : policyStatus[index]);
    if (policyStatus && nextPolicy.some((value, index) => value !== policyStatus[index])) {
      signals.clear();
      invalidate();
      if (current.live && !snapshot) {
        // The discarded groups cannot be reconstructed from a delta alone.
        sequence = null;
        socket.close();
        return;
      }
    }
    policyStatus = nextPolicy;
    if (snapshot || frame.resync) {
      catchCommitUntil = performance.now() + 6500;
      if (!snapshot) epoch++;
    }
    if (snapshot || Object.hasOwn(status, 'connected')) mqttConnected = status.connected;
    setConnection(mqttConnected ? 'Live' : 'MQTT getrennt', mqttConnected === true);
    if (current.live) {
      repeaterMapVisibility.receive(frame);
      current.live.receive(frame);
      return;
    }
    let relevant = snapshot || frame.resync;
    for (const [name, marker] of Object.entries(frame.channels ?? {})) {
      if (channelSignal(name, marker)) relevant = true;
    }
    const committed = frame.committed === true;
    if (!snapshot && committed && performance.now() < catchCommitUntil) {
      epoch++;
      relevant = true;
    }
    if (archiveError && status.archive_error === false) {
      epoch++;
      relevant = true;
    }
    archiveError = status.archive_error;
    if (relevant) signalVersion++;
    if (relevant || committed) {
      wake++;
      scheduleSync();
    }
  }

  function connect() {
    if ((current.deltaPage && !current.live) || socket || document.hidden || !pageActive || !navigator.onLine) return;
    clearTimeout(reconnectTimer);
    setConnection('Verbinden …');
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const stream = socket = new WebSocket(`${protocol}//${location.host}/ws?stream=${current.live ? 'delta' : 'signal'}`);
    handshakeTimer = setTimeout(() => stream.close(), 12000);
    stream.onmessage = event => { if (socket === stream) receive(event); };
    stream.onerror = () => stream.close();
    stream.onclose = () => {
      if (socket !== stream) return;
      disconnect('Getrennt');
      if (!navigator.onLine) return;
      reconnectTimer = setTimeout(connect, reconnectDelay);
      reconnectDelay = Math.min(reconnectDelay * 2, 30000);
    };
  }

  function disconnect(label) {
    current?.live?.suspend?.();
    clearTimeout(reconnectTimer);
    clearTimeout(handshakeTimer);
    const stream = socket;
    socket = null;
    sequence = null;
    stream?.close();
    cancelSync();
    setConnection(label);
  }

  function applyTheme() {
    const dark = theme ? theme === 'dark' : systemTheme.matches;
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    document.querySelector('meta[name=theme-color]').content = dark ? '#182327' : '#ffffff';
    for (const option of screen.querySelectorAll('[data-theme-choice]')) {
      option.setAttribute('aria-pressed', option.dataset.themeChoice === theme);
    }
  }

  function selectTheme(value) {
    theme = value;
    applyTheme();
    try {
      if (theme) localStorage.setItem(themeKey, theme);
      else localStorage.removeItem(themeKey);
    } catch {
      // Die Auswahl gilt für die geöffnete Seite.
    }
  }

  function openSection(section, replace = false) {
    const path = '/mobile/' + section;
    if (location.pathname === path) return;
    if (replace) history.replaceState(null, '', path);
    else history.pushState({ fromMobile: true }, '', path);
    render();
  }

  const standalone = matchMedia('(display-mode: standalone)');
  let installPrompt, installed = standalone.matches || navigator.standalone;
  const installBox = node('section', 'install-box');
  function installStatus() {
    installBox.replaceChildren(node('h2', '', 'Startbildschirm'));
    if (installed || standalone.matches) {
      installBox.append(node('p', '', 'OnAir Mobile ist als App geöffnet oder installiert.'));
    } else if (!window.isSecureContext) {
      installBox.append(node('p', '', 'Öffne OnAir Mobile über HTTPS, um die App zu installieren.'));
    } else if (installPrompt) {
      installBox.append(action('OnAir installieren', async () => {
        const prompt = installPrompt;
        installPrompt = null;
        installStatus();
        try { await prompt.prompt(); } catch { /* Browser menu remains available. */ }
      }, 'install-app'));
    } else {
      installBox.append(node('p', '', 'Im Browsermenü „App installieren“ oder „Zum Startbildschirm hinzufügen“ wählen. Auf dem iPhone in Safari zuerst „Teilen“ öffnen.'));
    }
    installBox.append(node('p', '', 'Für aktuelle Daten ist eine Verbindung zu OnAir erforderlich.'));
  }
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    installPrompt = event;
    installStatus();
  });
  window.addEventListener('appinstalled', () => {
    installed = true;
    installPrompt = null;
    installStatus();
  });
  if (window.isSecureContext && 'serviceWorker' in navigator) {
    navigator.serviceWorker.register('/mobile/worker.js', {scope: '/mobile'}).catch(() => {
      // The online interface remains usable when service workers are disabled.
    });
  }

  const startStatus = node('p', '');
  startStatus.setAttribute('role', 'status');
  const startSelect = personal.start(new Map([
    ['/mobile/channels', 'Kanäle'], ['/mobile/live', 'Live'], ['/mobile/map', 'Karte'],
    ['/mobile/meshlive', 'Mesh Live'], ['/mobile/archive', 'Archiv'],
    ...Array.from(networkPages, ([key, label]) => ['/mobile/' + key, label]),
  ]), '/mobile', startStatus);

  function showMenu() {
    const settings = location.pathname === '/mobile/settings';
    brand.hidden = true;
    back.hidden = false;
    title.hidden = false;
    title.textContent = settings ? 'Einstellungen' : 'Mehr';
    const panel = node('section', 'preferences');
    if (settings) {
      panel.append(node('h2', '', 'Startansicht'), startSelect, startStatus, node('h2', '', 'Darstellung'));
      for (const [value, label] of [['', 'Wie auf dem Gerät'], ['light', 'Hell'], ['dark', 'Dunkel']]) {
        const option = action(label, () => selectTheme(value), 'theme-choice');
        option.dataset.themeChoice = value;
        panel.append(option);
      }
      panel.append(node('p', '', 'Die Auswahl gilt für OnAir Mobile in diesem Browser.'));
    } else {
      panel.append(action('Archiv', () => openSection('archive'), 'menu-archive'),
        ...Array.from(networkPages, ([key, label]) => action(label, () => openSection(key), 'menu-network')),
        action('Einstellungen', () => openSection('settings'), 'menu-link'), installBox);
      installStatus();
    }
    screen.replaceChildren(panel);
    screen.scrollTop = 0;
    applyTheme();
    title.focus({ preventScroll: true });
  }

  try {
    theme = localStorage.getItem(themeKey);
  } catch {
    // Die Systemdarstellung bleibt auch ohne Browserspeicher verfügbar.
  }
  if (!['light', 'dark'].includes(theme)) theme = '';
  applyTheme();
  systemTheme.addEventListener('change', applyTheme);
  history.scrollRestoration = 'manual';
  meshTab.addEventListener('click', () => openSection('meshlive'));
  mapTab.addEventListener('click', () => openSection('map'));
  liveTab.addEventListener('click', () => openSection('live'));
  moreTab.addEventListener('click', () => {
    if (current.menu && location.pathname !== '/mobile/more') back.click();
    else openSection('more');
  });
  back.addEventListener('click', () => {
    if (current.menu && !history.state?.fromMobile) {
      openSection(location.pathname === '/mobile/more' ? 'channels' : 'more', true);
    } else history.back();
  });
  channelsTab.addEventListener('click', () => {
    if (current.menu || current.live || current.mesh || current.networkMap) openSection('channels');
    else if (current.channel) history.go(current.propagation ? -3 : current.message ? -2 : -1);
  });
  window.addEventListener('popstate', event =>
    render(event.state?.channel, event.state?.message, null, event.state?.propagation));
  screen.addEventListener('scroll', () => { if (!newMessages.hidden && atEnd()) updateNewMessages(); }, { passive: true });
  newMessages.addEventListener('click', () => {
    screen.scrollTop = screen.scrollHeight;
    updateNewMessages();
    current.timeline?.lastElementChild?.querySelector('button')?.focus({ preventScroll: true });
  });
  window.addEventListener('online', connect);
  window.addEventListener('offline', () => disconnect('Getrennt'));
  window.addEventListener('pagehide', () => {
    pageActive = false;
    disconnect('Pausiert');
  });
  window.addEventListener('pageshow', () => {
    pageActive = true;
    connect();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) disconnect('Pausiert');
    else connect();
  });
  render(history.state?.channel, history.state?.message);
  if (document.hidden) setConnection('Pausiert');
  else if (!navigator.onLine) setConnection('Getrennt');
  else connect();
})();
