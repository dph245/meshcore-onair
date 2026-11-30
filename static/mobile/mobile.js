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
  const archives = new Map();
  const tones = ['mint', 'blue', 'violet', 'sand'];
  const dateFormat = new Intl.DateTimeFormat('de-DE', {
    weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
  });
  const dayFormat = new Intl.DateTimeFormat('sv-SE', { dateStyle: 'short' });
  const timeFormat = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit' });
  let current;
  let channels;
  let channelScroll = 0;
  let theme;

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

  function notice(text, retry = null) {
    const line = node('p', '', text);
    line.setAttribute('role', 'status');
    const message = node('div', 'archive-notice', line);
    if (retry) message.append(action('Erneut versuchen', retry));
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
    for (const [index, name] of channels.entries()) {
      const row = action('', () => navigate(name), 'channel-row');
      row.replaceChildren(
        node('span', `channel-icon ${tones[index % tones.length]}`, '#'),
        node('span', 'channel-name', name),
        node('span', 'channel-end', node('span', 'chevron')));
      row.firstChild.setAttribute('aria-hidden', 'true');
      row.dataset.channel = name;
      list.append(node('li', '', row));
    }
    return node('section', 'channels',
      node('div', 'section-title', heading, node('span', 'section-count',
        `${channels.length} ${channels.length === 1 ? 'Kanal' : 'Kanäle'}`)),
      channels.length ? list : notice('Keine Kanäle verfügbar.'));
  }

  async function loadChannels(view) {
    screen.replaceChildren(status('Kanäle werden geladen …'));
    try {
      const result = await request('/api/channels', view);
      if (current !== view) return;
      channels = result.channels;
      showChannels(view);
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

  function counter(count, complete, singular, plural) {
    if (!complete && count === 0) return `${plural} unvollständig`;
    return `${complete ? '' : 'Mind. '}${count} ${count === 1 ? singular : plural}`;
  }

  function messageRow(message, date) {
    // MeshCore group text can carry a display name before the first ": ".
    const separator = message.text.indexOf(': ');
    const prefix = separator > 0 ? message.text.slice(0, separator) : '';
    const sender = prefix && !/[\r\n]/.test(prefix) ? prefix : '';
    const tone = tones[(sender.codePointAt(0) || 0) % tones.length];
    const avatar = node('span', `avatar ${tone}`, sender ? [...sender][0] : '#');
    avatar.setAttribute('aria-hidden', 'true');
    const time = node('time', '', timeFormat.format(date));
    time.dateTime = date.toISOString();
    time.title = 'OnAir-Empfangszeit';
    const meta = node('span', 'message-meta',
      node('span', '', counter(message.receptions, message.receptions_complete, 'Empfang', 'Empfänge')),
      node('span', 'meta-divider'),
      node('span', '', counter(message.paths, message.paths_complete, 'Pfadfolge', 'Pfadfolgen')));
    const bubble = node('div', 'message',
      node('div', 'message-heading', node('strong', `sender ${tone}`, sender), time),
      node('div', 'message-text', sender ? message.text.slice(separator + 2) : message.text), meta);
    const row = node('article', 'message-row', avatar, bubble);
    row.id = `message-${message.id}`;
    return row;
  }

  function timelineItems(messages) {
    const fragment = document.createDocumentFragment();
    let day;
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
    if (archive.messages.length || archive.cursor) {
      screen.append(node('p', 'details-unavailable', 'Empfangsdetails sind noch nicht verfügbar.'));
    }
    screen.scrollTop = initial ? screen.scrollHeight : archive.scroll;
  }

  async function loadPage(view, older = false) {
    const { archive } = view;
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
      const added = result.items.reverse();
      archive.messages = added.concat(archive.messages);
      archive.cursor = result.next_cursor;
      archive.limited = result.search_limited;
      if (!older) {
        archives.set(view.channel, archive);
        showArchive(view, true);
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
        archives.clear();
        screen.replaceChildren(notice('Der Archivstand hat sich geändert.', () => render(view.channel)));
      } else if (older) pagingControls(view, true);
      else screen.replaceChildren(notice('Nachrichten konnten nicht geladen werden.', () => loadPage(view)));
    }
  }

  function navigate(channel) {
    history.pushState({ channel }, '');
    render(channel);
  }

  function render(channel = null) {
    const previous = current;
    if (previous) {
      previous.controller.abort();
      if (previous.channel && archives.has(previous.channel)) previous.archive.scroll = screen.scrollTop;
      if (!previous.channel) channelScroll = screen.scrollTop;
    }

    const archive = channel ? archives.get(channel) : null;
    const view = current = { channel, archive, from: previous?.channel, controller: new AbortController() };
    back.hidden = title.hidden = !channel;
    brand.hidden = Boolean(channel);
    title.textContent = channel && !channel.startsWith('#') ? `# ${channel}` : channel || '';
    channelsTab.setAttribute('aria-current', channel ? 'location' : 'page');

    if (channel) {
      if (archive) showArchive(view, false);
      else {
        view.archive = { messages: [], scroll: 0 };
        loadPage(view);
      }
      if (previous) title.focus({ preventScroll: true });
    } else if (channels) showChannels(view);
    else loadChannels(view);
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
    if (current.channel) history.back();
  });
  window.addEventListener('popstate', event => render(event.state?.channel));
  render(history.state?.channel);
})();
