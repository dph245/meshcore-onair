(() => {
  const screen = document.querySelector('#screen');
  const title = document.querySelector('#bar-title');
  const brand = document.querySelector('#brand');
  const back = document.querySelector('#back');
  const channelsTab = document.querySelector('#channels-tab');
  const themeToggle = document.querySelector('#theme-toggle');
  const themeLabel = document.querySelector('#theme-label');
  const systemTheme = matchMedia('(prefers-color-scheme: dark)');
  const themeKey = 'onair-mobile-theme';
  const scrollPositions = new Map();
  const dateFormat = new Intl.DateTimeFormat('de-DE', {
    weekday: 'long', day: 'numeric', month: 'long', timeZone: 'UTC',
  });
  const shortDateFormat = new Intl.DateTimeFormat('de-DE', {
    day: '2-digit', month: '2-digit', timeZone: 'UTC',
  });
  const signalFormat = new Intl.NumberFormat('de-DE', { signDisplay: 'exceptZero' });
  const latestDate = demo[0].messages.at(-1).date;
  let current;
  let theme;

  function node(tag, className, ...children) {
    const element = document.createElement(tag);
    element.className = className;
    element.append(...children);
    return element;
  }

  function button(className, ...children) {
    const element = node('button', className, ...children);
    element.type = 'button';
    return element;
  }

  function timeLabel(message, label = message.time) {
    const time = node('time', '', label);
    time.dateTime = `${message.date}T${message.time}`;
    return time;
  }

  function totals(message) {
    return [
      new Set(message.receptions.map(receipt => receipt.observer)).size,
      new Set(message.receptions.map(receipt => receipt.path.join('/'))).size,
      message.receptions.length,
    ];
  }

  function receptionLabels(message) {
    const [observers, paths, receipts] = totals(message);
    return [
      `${observers} Observer`,
      `${paths} ${paths === 1 ? 'Pfad' : 'Pfade'}`,
      `${receipts} ${receipts === 1 ? 'Empfang' : 'Empfänge'}`,
    ];
  }

  function channelList() {
    const heading = node('h1', 'page-title', 'Kanäle');
    heading.tabIndex = -1;
    const list = node('ul', 'channel-list');
    for (const channel of demo) {
      const latest = channel.messages.at(-1);
      const when = latest.date === latestDate ? latest.time : shortDateFormat.format(new Date(latest.date));
      const row = button('channel-row',
        node('span', `channel-icon ${channel.tone}`, '#'),
        node('span', 'channel-copy',
          node('span', 'channel-name', channel.name),
          node('span', 'preview', node('strong', '', `${latest.sender}: `), latest.text)),
        node('span', 'channel-end', timeLabel(latest, when), node('span', 'chevron')));
      row.firstChild.setAttribute('aria-hidden', 'true');
      row.id = `channel-${channel.id}`;
      row.addEventListener('click', () => navigate({ channel: channel.id }));
      list.append(node('li', '', row));
    }
    return node('section', 'channels',
      node('div', 'section-title', heading, node('span', 'section-count', `${demo.length} Kanäle`)),
      list);
  }

  const senderTones = { Mira: 'mint', Jaro: 'blue', Nika: 'violet', Klee: 'sand', Lina: 'violet', Ivo: 'blue' };

  function messageBody(message) {
    const tone = senderTones[message.sender];
    return [
      node('span', 'message-heading', node('strong', `sender ${tone}`, message.sender), timeLabel(message)),
      node('span', 'message-text', message.text),
    ];
  }

  function chat(channel) {
    const timeline = node('div', 'timeline');
    let day;
    for (const message of channel.messages) {
      if (message.date !== day) {
        day = message.date;
        const date = node('time', '', dateFormat.format(new Date(day)));
        date.dateTime = day;
        timeline.append(node('div', 'day', date));
      }
      const [observers, paths] = receptionLabels(message);
      const bubble = button('message', ...messageBody(message),
        node('span', 'message-meta', node('span', '', observers), node('span', 'meta-divider'),
          node('span', '', paths), node('span', 'chevron')));
      bubble.id = `message-${message.id}`;
      bubble.addEventListener('click', () => navigate({ channel: channel.id, message: message.id }));
      const avatar = node('span', `avatar ${senderTones[message.sender]}`, message.sender.at(0));
      avatar.setAttribute('aria-hidden', 'true');
      timeline.append(node('div', 'message-row', avatar, bubble));
    }
    return timeline;
  }

  function receptionDetail(channel, message) {
    const reference = node('div', 'reference',
      node('p', 'reference-channel', `# ${channel.name} · ${shortDateFormat.format(new Date(message.date))}`),
      node('div', 'reference-body', ...messageBody(message)));
    const summary = node('ul', 'summary', ...receptionLabels(message).map(label => {
      const separator = label.indexOf(' ');
      return node('li', '', node('strong', '', label.slice(0, separator)), label.slice(separator));
    }));
    const list = node('ul', 'reception-list');
    for (const receipt of message.receptions) {
      const time = timeLabel(message, `${message.time}:${String(receipt.second).padStart(2, '0')}`);
      time.dateTime = `${message.date}T${time.textContent}`;
      const route = node('div', 'route',
        node('span', 'route-label', 'Pfad'),
        ...receipt.path.map(hop => node('code', 'hop', hop)));
      if (!receipt.path.length) route.append(node('span', '', 'Direkt'));
      list.append(node('li', 'reception',
        node('div', 'reception-heading', node('strong', '', receipt.observer), time),
        node('div', 'measurements',
          node('span', '', 'RSSI ', node('strong', '', `${signalFormat.format(receipt.rssi)} dBm`)),
          node('span', '', 'SNR ', node('strong', '', `${signalFormat.format(receipt.snr)} dB`))),
        route));
    }
    return node('section', 'details', reference, summary,
      node('h2', 'reception-title', 'Observer-Empfänge'), list);
  }

  function navigate(route) {
    history.pushState(route, '');
    render(route);
  }

  function render(route = {}) {
    const previous = current;
    if (previous) scrollPositions.set(previous.key, screen.scrollTop);

    const channel = demo.find(entry => entry.id === route?.channel);
    const message = channel?.messages.find(entry => entry.id === route?.message);
    const depth = message ? 2 : channel ? 1 : 0;
    const key = [channel?.id, message?.id].join('/');
    current = { key, channel, message, depth };

    back.hidden = title.hidden = !channel;
    brand.hidden = Boolean(channel);
    title.textContent = message ? 'Empfangsdetails' : channel ? `# ${channel.name}` : '';
    channelsTab.setAttribute('aria-current', depth === 0 ? 'page' : 'location');
    screen.replaceChildren(message ? receptionDetail(channel, message) : channel ? chat(channel) : channelList());
    screen.scrollTop = scrollPositions.get(key) ?? (depth === 1 ? screen.scrollHeight : 0);

    if (previous) {
      const trigger = depth < previous.depth && document.getElementById(
        channel ? `message-${previous.message?.id}` : `channel-${previous.channel.id}`);
      (trigger || (channel ? title : screen.querySelector('h1'))).focus({ preventScroll: true });
    }
  }

  function applyTheme() {
    const dark = theme ? theme === 'dark' : systemTheme.matches;
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    themeLabel.textContent = dark ? 'Hell' : 'Dunkel';
    themeToggle.setAttribute('aria-label', dark ? 'Helle Ansicht aktivieren' : 'Dunkle Ansicht aktivieren');
  }

  try {
    theme = localStorage.getItem(themeKey);
  } catch {
    // Die Systemdarstellung bleibt auch ohne Browserspeicher verfügbar.
  }
  applyTheme();
  systemTheme.addEventListener('change', applyTheme);
  themeToggle.addEventListener('click', () => {
    theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    applyTheme();
    try {
      localStorage.setItem(themeKey, theme);
    } catch {
      // Die Auswahl gilt für die geöffnete Seite.
    }
  });
  history.scrollRestoration = 'manual';
  back.addEventListener('click', () => history.back());
  channelsTab.addEventListener('click', () => {
    if (current.depth) history.go(-current.depth);
  });
  window.addEventListener('popstate', event => render(event.state));
  render(history.state);
})();
