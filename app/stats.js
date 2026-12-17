/* Engine counters are shared. Conversation figures come only from the visible branch. */
(() => {
  'use strict';
  const num = n => Number.isFinite(n) && n >= 0;
  const count = n => Number.isSafeInteger(n) && n >= 0;
  const fmt = n => n.toLocaleString(undefined, {maximumFractionDigits: 1});
  const seconds = n => n < 1 ? fmt(Math.round(n * 1000)) + ' ms' : fmt(n) + ' s';
  const size = n => n < 2 ** 30 ? fmt(Math.round(n / 2 ** 20)) + ' MiB' : fmt(n / 2 ** 30) + ' GiB';
  const age = n => n < 60 ? n + 's' : n < 3600 ? Math.floor(n / 60) + 'm ' + n % 60 + 's'
    : Math.floor(n / 3600) + 'h ' + Math.floor(n % 3600 / 60) + 'm';
  const tokens = (a, b) => [count(a) && fmt(a) + ' in', count(b) && fmt(b) + ' out'].filter(Boolean).join(' · ');
  function element(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(label, path) {
    const b = element('button', 'icon');
    b.title = label;
    b.setAttribute('aria-label', label);
    b.type = 'button';
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    const line = document.createElementNS(svg.namespaceURI, 'path');
    line.setAttribute('d', path);
    svg.append(line);
    b.append(svg);
    return b;
  }
  function branch(chat) {
    const messages = chat?.messages || [];
    const ids = new Set(messages.map(m => m.id));
    const total = {input: 0, output: 0, requests: 0, replies: 0};
    function add(u) {
      if (!count(u?.input) || !count(u?.output) || u.requests === 0) return false;
      total.input += u.input;
      total.output += u.output;
      total.requests += count(u.requests) ? u.requests : 1;
      return true;
    }
    for (const m of messages) {
      if (m.role !== 'assistant') continue;
      const t = m.trace;
      // An older measured turn cannot stand in for the latest reply.
      total.latest = t || {};
      if (t?.continuedFrom && !ids.has(t.continuedFrom)) add(t.priorUsage);
      if (!add(t?.usage)) continue;
      total.replies++;
    }
    return total;
  }
  function render(content, data, chat) {
    const parts = [];
    let group;
    function section(title) {
      group = element('div', 'stats-group');
      group.append(element('h3', '', title));
      parts.push(group);
    }
    function row(name, value) {
      if (!value) return;
      const line = element('div', 'stats-row');
      line.append(element('span', '', name), element('strong', '', value));
      group.append(line);
    }
    function bar(label, used, total) {
      if (!num(used) || !num(total) || !total || used > total) return;
      const meter = element('progress');
      meter.setAttribute('aria-label', label);
      meter.max = total;
      meter.value = used;
      group.append(meter);
    }
    function memory(label, m) {
      if (!m?.total || !num(m.used)) return row(label, 'Unavailable');
      row(label, size(m.used) + ' / ' + size(m.total));
      bar(label, m.used, m.total);
    }
    if (data) {
      section('Model');
      row('Selected', data.selected);
      if (data.online) {
        row(data.loaded ? 'Loaded ID' : 'Engine ID', data.model);
        row('Backend', data.backend);
      }
      row(data.configured ? 'Configured limit' : 'Context limit', data.context && fmt(data.context) + ' tokens');
    }
    const b = branch(chat);
    section('This chat · current branch');
    if (!b.latest) {
      group.append(element('p', '', 'Context use appears after the first measured reply.'));
    } else {
      const t = b.latest, u = t.usage, r = t.latest;
      if (count(r?.input) && count(r.output)) {
        const used = r.input + r.output;
        if (count(r.context) && r.context && used <= r.context) {
          row('Last draft context', fmt(used) + ' / ' + fmt(r.context) + ' · ' + fmt(100 * used / r.context) + '%');
          bar('Last draft context', used, r.context);
        } else {
          group.append(element('p', '', 'No matching context limit was recorded.'));
        }
        row('Draft tokens', tokens(r.input, r.output));
      } else {
        group.append(element('p', '', 'Context use wasn’t recorded for the latest reply.'));
      }
      if (b.replies) {
        row('Branch · all passes', tokens(b.input, b.output));
        row('Model requests', fmt(b.requests));
      }
      if (u && (b.replies > 1 || u.requests > 1)) row('Reply · all passes', tokens(u.input, u.output));
      if (u?.reasoning && count(u.reasoning)) row('Reply reasoning', fmt(u.reasoning) + ' out');
      if (num(t.seconds)) row('Latest reply time', seconds(t.seconds));
      if (typeof t.model === 'string' && /^[\w][\w .+·()\-]{0,95}$/.test(t.model) &&
          !/[a-zA-Z0-9]{32}|\b(?:bearer |sk-|api[_-]?key)/i.test(t.model) &&
          t.model !== data?.selected) row('Reply model', t.model);
      if (t.windowed) group.append(element('p', '', 'Earlier messages were trimmed for the last reply.'));
    }
    if (data) {
      const r = data.request;
      if (r) {
        section((r.live ? 'Current' : 'Last') + ' engine request · all chats');
        row('Tokens', tokens(r.input, r.output));
        const total = r.input + r.output;
        if (count(r.input) && count(r.output) && !data.configured && total <= data.context && data.context) {
          row('Input + output', fmt(total) + ' / ' + fmt(data.context) + ' · ' + fmt(100 * total / data.context) + '%');
          bar('Input and output tokens against context limit', total, data.context);
        }
        row(r.live ? 'Elapsed' : 'Duration', num(r.seconds) && seconds(r.seconds));
        if (num(r.speed) && r.speed) row('Generation', fmt(r.speed) + ' tokens/s');
      }
      if (data.averageSpeed) {
        if (!r) section('Engine · all chats');
        row('Average generation', fmt(data.averageSpeed) + ' tokens/s');
      }
      section('This computer');
      memory('GPU memory', data.gpu);
      if (num(data.gpu?.busy)) row('GPU utilization', fmt(data.gpu.busy) + '%');
      memory('System RAM', data.ram);
      if (data.process) {
        const p = data.process;
        row('Engine process', 'PID ' + p.pid + ' · up ' + age(p.uptime));
        if (num(p.rss)) row(data.backend === 'Strata' ? 'Launcher RSS' : 'Process RSS', size(p.rss));
        if (num(p.serviceMemory)) row('Service charge incl. cache', size(p.serviceMemory));
      }
    }
    content.replaceChildren(...parts);
  }
  function install(post, currentChat) {
    const quickNew = document.getElementById('quickNew');
    if (!quickNew || document.getElementById('statsButton')) return;
    const toggle = button('Chat statistics', 'M4 20V12M10 20V4M16 20V9M22 20V15');
    toggle.id = 'statsButton';
    toggle.setAttribute('aria-haspopup', 'dialog');
    toggle.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-controls', 'statsPanel');
    const panel = element('div');
    panel.id = 'statsPanel';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', 'Chat statistics');
    panel.hidden = true;
    const head = element('div', 'stats-head');
    const status = element('span', 'stats-state');
    status.setAttribute('role', 'status');
    const dismiss = button('Close statistics', 'M5 5l14 14M19 5 5 19');
    head.append(element('h2', '', 'Chat statistics'), status, dismiss);
    const content = element('div', 'stats-scroller');
    content.tabIndex = 0;
    panel.append(head, content);
    quickNew.before(toggle, panel);
    let timer, session = 0;
    function position() {
      const box = toggle.getBoundingClientRect();
      panel.style.top = Math.round(box.bottom + 8) + 'px';
      panel.style.right = Math.max(10, Math.min(innerWidth - panel.offsetWidth - 10, innerWidth - box.right)) + 'px';
    }
    function close(focus) {
      session++;
      clearTimeout(timer);
      panel.hidden = true;
      toggle.setAttribute('aria-expanded', 'false');
      if (focus) toggle.focus({preventScroll: true});
    }
    async function refresh(id) {
      if (panel.hidden || id !== session || document.hidden) return;
      let data;
      try { data = await post('stats'); } catch {}
      if (panel.hidden || id !== session) return;
      const label = !data ? 'Unavailable' : !data.online ? 'Offline' : data.loading ? 'Loading' : data.loaded === false ? 'Unloaded'
        : data.loaded === true ? 'Loaded' : 'Online';
      if (status.textContent !== label) status.textContent = label;
      status.dataset.active = String(data?.loaded === true);
      render(content, data, currentChat());
      timer = setTimeout(() => refresh(id), data?.request?.live ? 1000 : 3000);
    }
    toggle.onclick = () => {
      if (!panel.hidden) return close(true);
      panel.hidden = false;
      toggle.setAttribute('aria-expanded', 'true');
      status.textContent = 'Checking';
      status.dataset.active = 'false';
      content.replaceChildren();
      position();
      dismiss.focus({preventScroll: true});
      refresh(++session);
    };
    dismiss.onclick = () => close(true);
    function outside(e) {
      if (!panel.hidden && !panel.contains(e.target) && !toggle.contains(e.target)) close(false);
    }
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('focusin', outside, true);
    document.addEventListener('keydown', e => {
      if (!panel.hidden && e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        close(true);
      }
    }, true);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden && !panel.hidden) close(false);
    });
    window.addEventListener('resize', () => { if (!panel.hidden) position(); });
  }
  window.ChatStats = {install};
})();
