'use strict';
const $ = id => document.getElementById(id);
const NAMES = {claude: 'Claude', gpt: 'GPT'};
const EFFORTS = {minimal: 'Minimal', low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra high', max: 'Max'};
const PLANS = {pro: 'Pro', max: 'Max', plus: 'Plus', prolite: 'Pro Lite', team: 'Team', business: 'Business', enterprise: 'Enterprise', free: 'Free'};
const IDEAS = ['Argue it out: monolith or microservices for a team of three', 'Find the weak spot in my plan', 'Which book on thinking is worth the time, and why'];
const S = {sessions: [], accounts: {}, settings: null, id: null, room: null, files: [], loading: 0};

// ---------------------------------------------------------------- small helpers

function el(tag, cls = '', text = '') {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = text;
  return e;
}
const provider = who => settings()?.participants.find(p => p.id === who)?.provider || who;
const personName = who => settings()?.participants.find(p => p.id === who)?.name || NAMES[who] || who;
const logo = key => NAMES[key] ? el('i', 'logo ' + key) : el('i', 'logo custom', key[0].toUpperCase());
const icon = path => {
  const span = el('span');
  span.innerHTML = `<svg viewBox="0 0 24 24"><path d="${path}"/></svg>`;
  return span.firstChild;
};
const CROSS = 'M6 6l12 12M18 6L6 18', PEN = 'M4 20l4.5-1L20 7.5 16.500 4 5 15.500z', BIN = 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13';
function tokens(n) {
  const [v, unit] = n < 1000 ? [n, ''] : n < 1e6 ? [n / 1000, 'k'] : [n / 1e6, 'M'];
  return v.toLocaleString('en-GB', {maximumFractionDigits: v < 100 && unit ? 1 : 0}) + unit;
}
const size = n => n < 1e6 ? Math.max(1, Math.round(n / 1000)) + ' KB' : (n / 1e6).toLocaleString('en-GB', {maximumFractionDigits: 1}) + ' MB';
const clock = t => new Date(t * 1000).toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'});
function duration(s) {
  s = Math.round(s);
  return s < 60 ? s + 's' : Math.floor(s / 60) + 'm ' + (s % 60) + 's';
}
function day(t) {
  const start = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const days = Math.round((start(new Date()) - start(new Date(t * 1000))) / 864e5);
  return days <= 0 ? 'Today' : days === 1 ? 'Yesterday' : days < 7 ? 'This week' : new Date(t * 1000).toLocaleDateString('en-GB', {month: 'long', year: 'numeric'});
}
function resets(t) {
  if (!t) return '';
  const far = t * 1000 - Date.now() > 20 * 36e5;
  return 'resets ' + new Date(t * 1000).toLocaleString('en-GB', far ? {day: 'numeric', month: 'short'} : {hour: '2-digit', minute: '2-digit'});
}
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const data = await r.json();
  if (!r.ok) throw Error(data.error || 'Something went wrong');
  return data;
}
const fail = e => { S.notice = e instanceof TypeError ? 'The chat server is not responding. Start it again.' : e.message; status(); };

// ---------------------------------------------------------------- markdown

const esc = s => s.replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
function inline(s) {
  const keep = [];
  const hold = h => '\0' + (keep.push(h) - 1) + '\0';
  s = esc(s).replace(/`([^`]+)`/g, (_, c) => hold('<code>' + c + '</code>'));
  s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, u) => hold(`<a href="${u}" target="_blank" rel="noreferrer noopener">${t}</a>`));
  s = s.replace(/https?:\/\/[^\s<>\0]*[^\s<>\0.,;:!?)]/g, u => hold(`<a href="${u}" target="_blank" rel="noreferrer noopener">${u}</a>`));
  s = s.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/(^|[\s(])[*_]([^\s*_](?:[^*_]*[^\s*_])?)[*_](?=$|[\s).,;:!?])/g, '$1<em>$2</em>');
  while (/\0\d+\0/.test(s)) s = s.replace(/\0(\d+)\0/g, (_, i) => keep[i]);
  return s;
}
const li = /^\s*([-*]|\d+[.)]) +/;
const indent = l => l.replace(/\t/g, '    ').search(/\S|$/);
function list(L, i) {  // a deeper item opens a list inside the current one
  const base = indent(L[i]), numbered = /^\s*\d/.test(L[i]), t = numbered ? 'ol' : 'ul';
  let h = '<' + t + (numbered ? ' start="' + parseInt(L[i].trim()) + '"' : '') + '>';
  while (i < L.length && li.test(L[i]) && indent(L[i]) >= base && indent(L[i]) < base + 2 && /^\s*\d/.test(L[i]) === numbered) {
    let text = L[i++].replace(li, ''), inside = '';
    for (;;) {
      const skip = i < L.length && !L[i].trim() ? 1 : 0, l = L[i + skip];
      if (l === undefined || !l.trim() || indent(l) < base + 2) break;
      i += skip;
      if (li.test(l)) {
        const [html, next] = list(L, i);
        inside += html;
        i = next;
      } else {
        if (inside || skip) inside += '<p>' + inline(l.trim()) + '</p>'; else text += ' ' + l.trim();
        i++;
      }
    }
    h += '<li>' + inline(text) + inside + '</li>';
    if (i + 1 < L.length && !L[i].trim() && li.test(L[i + 1]) && indent(L[i + 1]) >= base) i++;
  }
  return [h + '</' + t + '>', i];
}
function md(src) {
  const L = src.replace(/\0/g, '').split('\n');
  const cells = l => l.trim().replace(/^\||\|$/g, '').split('|').map(c => inline(c.trim()));
  let h = '', i = 0;
  while (i < L.length) {
    const l = L[i];
    if (/^\s*```/.test(l)) {
      const b = [];
      i++;
      while (i < L.length && !/^\s*```/.test(L[i])) b.push(L[i++]);
      i++;
      h += '<pre><code>' + esc(b.join('\n')) + '</code></pre>';
    } else if (/^#{1,6} /.test(l)) {
      h += '<h4>' + inline(l.replace(/^#+ /, '')) + '</h4>';
      i++;
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) {
      i++;
    } else if (/^\s*\|/.test(l) && /^\s*\|[\s:|-]+$/.test(L[i + 1] || '')) {
      h += '<div class="scroll"><table><tr>' + cells(l).map(c => '<th>' + c + '</th>').join('') + '</tr>';
      i += 2;
      while (i < L.length && /^\s*\|/.test(L[i])) h += '<tr>' + cells(L[i++]).map(c => '<td>' + c + '</td>').join('') + '</tr>';
      h += '</table></div>';
    } else if (li.test(l)) {
      const [html, next] = list(L, i);
      h += html;
      i = next;
    } else if (/^>/.test(l)) {
      const b = [];
      while (i < L.length && /^>/.test(L[i])) b.push(inline(L[i++].replace(/^> ?/, '')));
      h += '<blockquote>' + b.join('<br>') + '</blockquote>';
    } else if (!l.trim()) {
      i++;
    } else {
      const p = [inline(l)];
      i++;
      while (i < L.length && L[i].trim() && !/^(#{1,6} |>|\s*\||\s*```)/.test(L[i]) && !li.test(L[i])) p.push(inline(L[i++]));
      h += '<p>' + p.join('<br>') + '</p>';
    }
  }
  return h;
}

// ---------------------------------------------------------------- side panel

function drawList() {
  const box = $('list'), editing = box.querySelector('input');
  if (editing) return;
  box.replaceChildren();
  if (!S.sessions.length) box.append(el('div', 'empty', 'Your chats will appear here'));
  let last = '';
  for (const s of [...S.sessions].sort((a, b) => b.updated - a.updated)) {
    if (day(s.updated) !== last) box.append(el('h2', '', last = day(s.updated)));
    const row = el('div', 'item' + (s.id === S.id ? ' on' : ''));
    const name = el('button', 'name', s.title);
    name.title = s.title;
    name.onclick = () => open(s.id);
    if (s.busy && s.who) {
      const l = logo(s.provider || s.who);
      l.style.animation = 'turn 3s linear infinite';
      row.append(l);
    }
    row.append(name);
    for (const [path, label, act] of [[PEN, 'Rename', () => rename(row, name, s)], [BIN, 'Delete', () => remove(s)]]) {
      const b = el('button', 'act');
      b.title = b.ariaLabel = label;
      b.append(icon(path));
      b.onclick = act;
      row.append(b);
    }
    name.ondblclick = () => rename(row, name, s);
    box.append(row);
  }
}
function rename(row, name, s) {
  const input = el('input');
  input.value = s.title;
  name.replaceWith(input);
  input.focus();
  input.select();
  let done = false;
  const finish = save => {
    if (done) return;
    done = true;
    const title = input.value.trim();
    input.remove();
    if (save && title && title !== s.title) {
      s.title = title;
      api('/api/rename', {session: s.id, title}).catch(fail);
    }
    drawList();
    header();
  };
  input.onblur = () => finish(true);
  input.onkeydown = e => { if (e.key === 'Enter') finish(true); if (e.key === 'Escape') finish(false); };
}
function remove(s) {
  if (confirm(`Delete the chat “${s.title}”? It will be moved to data/trash.`)) api('/api/delete', {session: s.id}).catch(fail);
}
function drawLimits() {
  const box = $('limits');
  box.replaceChildren(el('h2', '', 'Limits left'));
  for (const who of ['claude', 'gpt']) {
    const a = S.accounts[who] || {}, card = el('div', 'limit ' + who), top = el('div', 'top');
    top.append(logo(who), el('span', '', NAMES[who]), el('small', '', PLANS[a.plan] || a.plan || ''));
    card.append(top);
    for (const l of a.limits || []) {
      const left = Math.max(0, Math.round(100 - l.used)), row = el('div', 'row' + (left <= 15 ? ' low' : ''));
      const label = l.minutes === 300 ? '5 hours' : l.minutes === 10080 ? 'Week' : l.minutes >= 1440 ? Math.round(l.minutes / 1440) + ' days' : Math.round(l.minutes / 60) + ' h';
      const bar = el('div', 'bar'), fill = el('i');
      fill.style.width = left + '%';
      bar.append(fill);
      row.append(el('span', '', label + (l.resets ? ' · ' + resets(l.resets) : '')), el('b', '', left + '%'), bar);
      row.title = `${left}% of the limit left` + (a.checked ? `, as of ${clock(a.checked)}` : '');
      card.append(row);
    }
    if (a.error) card.append(el('p', '', a.error));
    else if (!(a.limits || []).length) card.append(el('p', '', a.checked ? 'Limits are unknown' : 'Checking…'));
    box.append(card);
  }
}

// ---------------------------------------------------------------- messages

const usageText = u => `in ${tokens(u.input)}${u.cached ? ` (${tokens(u.cached)} cached)` : ''} · out ${tokens(u.output)}`;
const usageHint = u => 'Tokens in: ' + u.input.toLocaleString('en-GB') + ', of them read from cache: ' + u.cached.toLocaleString('en-GB')
  + '. Tokens out: ' + u.output.toLocaleString('en-GB') + (u.reasoning ? ', of them for thinking: ' + u.reasoning.toLocaleString('en-GB') : '') + '.';
const modelName = (who, id) => ((S.accounts[who] || {}).models || []).find(m => m.id === id)?.name || id || '';
const stepText = s => ({read: 'Reads ' + (s.detail || 'a file'), search: 'Searches ' + (s.detail ? 'for ' + s.detail : 'the web'), fetch: 'Opens ' + s.detail, edit: 'Edits ' + (s.detail || 'a file'), command: 'Runs a command'}[s.kind] || 'Works');

function fileView(file) {
  const url = `files/${S.id}/${encodeURIComponent(file.name)}`;
  if (file.kind === 'image' && !/\.(heic|heif|tiff?)$/i.test(file.name)) {
    const a = el('a'), img = el('img');
    a.href = img.src = url;
    a.target = '_blank';
    img.alt = file.name;
    a.append(img);
    return a;
  }
  if (file.kind === 'video' || file.kind === 'audio') {
    const m = el(file.kind);
    m.src = url;
    m.controls = true;
    m.preload = 'metadata';
    m.title = file.name;
    return m;
  }
  const a = el('a', 'chip');
  a.href = url;
  a.download = file.name;
  a.append(el('span', '', file.name), el('small', '', size(file.size)));
  return a;
}
function thought(m) {
  if (!m.think && !m.steps) return null;
  const d = el('details', 'think'), steps = m.steps || [], inner = el('div', 'inner');
  const n = steps.length;
  d.append(el('summary', '', 'Thoughts' + (n ? ` · ${n} ${n === 1 ? 'step' : 'steps'}` : '')));
  if (m.think) inner.innerHTML = md(m.think);
  if (n) {
    const ul = el('ul', 'steps');
    for (const s of steps) ul.append(el('li', '', stepText(s)));
    inner.append(ul);
  }
  d.append(inner);
  return d;
}
function face(who) {
  const f = el('div', 'face');
  f.append(logo(who));
  return f;
}
function view(m) {
  const box = el('div', 'msg ' + m.who);
  box.dataset.id = m.id;
  if (m.who === 'user') {
    if (m.files) {
      const shots = el('div', 'shots');
      shots.append(...m.files.map(fileView));
      box.append(shots);
    }
    if (m.text) {
      const b = el('div', 'bubble');
      b.innerHTML = md(m.text);
      box.append(b);
    }
    const meta = el('div', 'meta');
    if (m.added) meta.append(el('span', '', 'Added mid-talk ·'));
    meta.append(el('span', '', clock(m.time)));
    box.append(meta);
    return box;
  }
  const final = m.final || m.kind === 'summary', nod = m.verdict === 'agree' && !m.text;
  box.classList.toggle('final', !!final && !m.stopped);
  box.classList.toggle('nod', nod);
  const content = el('div', 'content'), head = el('div', 'head');
  head.append(el('b', '', (m.name || NAMES[m.who] || m.who) + (nod ? ' agrees' : '')));
  head.append(el('small', '', [nod ? '' : modelName(m.provider || m.who, m.model), duration(m.seconds), clock(m.time)].filter(Boolean).join(' · ')));
  if (final && !m.stopped) head.append(el('span', 'tag', 'Joint answer'));
  else if (m.verdict === 'agree' && !nod) head.append(el('span', 'tag', 'Agrees'));
  if (m.stopped) head.append(el('small', '', 'stopped'));
  content.append(head);
  const t = thought(m);
  if (t) content.append(t);
  if (m.text) {
    const body = el('div', 'body');
    body.innerHTML = md(m.text);
    content.append(body);
  }
  if (m.usage) {
    const foot = el('div', 'foot', usageText(m.usage));
    foot.title = usageHint(m.usage);
    content.append(foot);
  }
  box.append(face(m.provider || m.who), content);
  return box;
}
function hello() {
  const box = el('div', 'hello'), faces = el('div', 'faces'), ideas = el('div', 'ideas');
  const people = settings()?.participants;
  if (!people) return box;
  for (const p of people.slice(0, 5)) {
    const s = el('span');
    s.title = p.name;
    s.append(logo(p.provider));
    faces.append(s);
  }
  if (people.length > 5) faces.append(el('span', '', '+' + (people.length - 5)));
  faces.firstChild.after(el('span', 'you', 'You'));
  for (const text of IDEAS) {
    const b = el('button', '', text);
    b.onclick = () => { $('text').value = text; grow(); $('text').focus(); };
    ideas.append(b);
  }
  const intro = people.length === 1 ? 'Chat with ' + people[0].name + ' or add more participants in Models.'
    : settings().mode === 'group'
    ? 'Everyone shares the same conversation. Each model can reply to anyone or sit a turn out.'
    : 'One model answers, the others check it. They discuss the question and give you one joint answer. Cut in whenever you like.';
  box.append(faces, el('h2', '', 'Care to join?'), el('p', '', intro), ideas);
  return box;
}
function drawFeed() {
  const box = $('messages');
  box.replaceChildren();
  S.liveBox = null;
  if (!S.room || !S.room.messages.length) box.append(hello());
  else box.append(...S.room.messages.map(view));
  drawLive();
  bottom(true);
}
const nearBottom = () => $('feed').scrollHeight - $('feed').scrollTop - $('feed').clientHeight < 140;
const bottom = (force, was = nearBottom()) => { if (force || was) $('feed').scrollTop = $('feed').scrollHeight; };

// the message being written right now
const clean = text => text.replace(/\s*[*_`]*\[\[(AGREE|CONTINUE)\]\][*_`.]*/g, '').replace(/\s*\[(\[[A-Z]*\]?)?$/, '');
const seconds = live => Math.max(0, Math.round(Date.now() / 1000 - live.since));
function doing(live) {
  if (live.phase === 'text') return live.kind === 'summary' ? 'is writing the joint answer' : 'is writing';
  if (live.phase === 'tool' && live.step) return ({read: 'is reading a file', search: 'is searching the web', fetch: 'is opening a page', edit: 'is editing a file', command: 'is running a command'}[live.step.kind] || 'is working');
  return live.kind === 'summary' ? 'is summing up' : live.kind === 'talk' ? 'is checking and thinking' : 'is thinking';
}
function drawLive() {
  const live = S.room && S.room.live, was = nearBottom();
  if (!live) {
    if (S.liveBox) S.liveBox.remove();
    S.liveBox = null;
    return status();
  }
  let box = S.liveBox;
  if (!box || box.dataset.who !== live.who) {
    if (box) box.remove();
    box = S.liveBox = el('div', 'msg live ' + live.who);
    box.dataset.who = live.who;
    const content = el('div', 'content'), head = el('div', 'head');
    head.append(el('b', '', live.name), el('span', 'shine'), el('small'));
    content.append(head, el('div', 'stream'), el('div', 'body'));
    box.append(face(live.provider), content);
    $('messages').append(box);
  }
  const stream = box.querySelector('.stream'), body = box.querySelector('.body');
  const text = live.kind === 'group' ? ('[[PASS]]'.startsWith(live.text.trim()) ? '' : live.text) : clean(live.text);
  const lines = live.phase === 'tool' && live.step && live.step.detail ? live.think + '\n\n' + stepText(live.step) : live.think;
  stream.hidden = !lines.trim() || !!text;
  if (!stream.hidden) {
    stream.innerHTML = '<div>' + md(lines.slice(-1500)) + '</div>';
    stream.classList.toggle('long', stream.firstChild.offsetHeight > stream.clientHeight + 4);
  }
  if (text) body.innerHTML = md(text);
  else if (stream.hidden) body.innerHTML = '<span class="dots"><i></i><i></i><i></i></span>';
  else body.innerHTML = '';
  tick();
  bottom(false, was);
}
function tick() {
  const live = S.room && S.room.live;
  if (live && S.liveBox) {
    S.liveBox.querySelector('.shine').textContent = doing(live);
    S.liveBox.querySelector('small').textContent = duration(seconds(live)) + (live.tokens && live.phase !== 'text' ? ` · ~${tokens(live.tokens)} thinking tokens` : '');
  }
  status();
}
let frame = 0;
const soon = () => { frame = frame || requestAnimationFrame(() => { frame = 0; drawLive(); }); };

function status() {
  const box = $('status'), room = S.room, live = room && room.live;
  let parts = [], title = 'Threesome with models';
  if (S.notice) parts = [el('span', 'err', S.notice)];
  else if (live) {
    parts = [logo(live.provider), el('span', '', `${live.name} ${doing(live)} · ${duration(seconds(live))}`)];
    title = `${live.name} ${doing(live)}`;
  } else if (room && room.busy) parts = [el('span', '', 'Starting')];
  else if (room && room.error) {
    const again = el('button', '', 'Try again');
    again.onclick = () => api('/api/retry', {session: S.id, ...settings()}).catch(fail);
    parts = [el('span', 'err', room.error), again];
  }
  const key = parts.map(p => p.className + p.textContent).join('|');
  if (box.dataset.key !== key) {
    box.dataset.key = key;
    box.replaceChildren(...parts);
  }
  document.title = title;
  const busy = !!(room && room.busy), t = $('text');
  $('stop').hidden = !busy;
  t.placeholder = settings()?.mode === 'group' ? 'Message the group' : busy ? 'Cut in, they will take it into account' : 'Write a message';
  const pending = !settings() || !!S.waiting || S.sending || S.configuring;
  $('send').disabled = pending || (!t.value.trim() && !S.files.length) || S.files.some(f => f.wait);
  for (const b of document.querySelectorAll('.pick')) {
    b.disabled = pending || (busy && ['access', 'mode', 'participants'].includes(b.dataset.menu));
  }
}
function header() {
  const card = S.sessions.find(s => s.id === S.id), box = $('usage');
  $('title').textContent = card ? card.title : '';
  box.replaceChildren();
  const authors = new Map((S.room?.messages || []).map(m => [m.who, m]));
  for (const who of Object.keys(S.room?.usage || {})) {
    const u = S.room.usage[who];
    if (!u) continue;
    const span = el('span');
    const last = authors.get(who);
    const label = last?.name || personName(who);
    span.append(logo(last?.provider || provider(who)), document.createTextNode(`${label} · in ${tokens(u.input)} · out ${tokens(u.output)}`));
    span.title = `${label} in this chat, replies: ${u.turns}. ` + usageHint(u);
    box.append(span);
  }
}

// ---------------------------------------------------------------- message box

function grow() {
  const t = $('text');
  t.style.height = 'auto';
  t.style.height = t.scrollHeight + 'px';
  status();
}
const settings = () => S.room?.settings || S.draftSettings || S.settings;
const MODES = {joint: 'Joint answer', group: 'Group chat'};
function drawPicks() {
  const now = settings();
  if (!now) return;
  for (const b of document.querySelectorAll('.pick')) {
    const what = b.dataset.menu;
    b.replaceChildren();
    if (what === 'mode') {
      b.append(el('span', '', now.participants.length === 1 ? 'Solo' : MODES[now.mode] + ' · ' + Math.max(now.turns, now.participants.length)));
      b.title = 'Conversation mode and turn limit';
    } else if (what === 'access') {
      b.classList.toggle('editing', now.autoEdit);
      b.append(el('span', '', now.autoEdit ? 'Auto edits' : 'Read only'));
      b.title = now.autoEdit ? 'Claude Code and Codex can edit local files without asking' : 'Files in this chat only';
    } else {
      for (const p of now.participants.slice(0, 2)) b.append(logo(p.provider));
      b.append(el('span', '', 'Models · ' + now.participants.length));
      b.title = now.participants.map(p => p.name + ' · ' + (p.model || 'Default')).join('\n');
      b.ariaLabel = 'Models and participants';
    }
  }
}
function popup(button) {
  const box = $('popup'), what = button.dataset.menu, now = settings();
  closePopup();
  if (what === 'participants') { popup.last = ''; editPeople(); return; }
  if (popup.last === what) { popup.last = ''; return; }
  popup.last = what;
  button.classList.add('on');
  const option = (label, on, change) => {
    const b = el('button', on ? 'on' : '', label);
    b.type = 'button';
    b.onclick = () => { closePopup(); popup.last = ''; configure(change); };
    box.append(b);
  };
  if (what === 'mode') {
    box.append(el('h3', '', 'Conversation'));
    for (const [mode, label] of Object.entries(MODES)) option(label, now.mode === mode, {mode});
    box.append(el('h3', '', 'Turn limit'));
    const count = now.participants.length;
    const limits = [...new Set([2, 4, 6, 10, count, 2 * count, now.turns])].filter(n => n >= Math.max(2, count)).sort((a,b) => a-b);
    for (const n of limits) option(`up to ${n} turns`, Math.max(count, now.turns) === n, {turns: n});
  } else if (what === 'access') {
    box.append(el('h3', '', 'File access in this chat'));
    option('Read only', !now.autoEdit, {autoEdit: false});
    option('Auto edits', now.autoEdit, {autoEdit: true});
    box.append(el('p', '', 'With Auto edits, Claude Code and Codex can read and change local files without asking. GPT can run commands. Give the full path to edit an original.'));
  }
  box.hidden = false;
  box.style.left = Math.max(0, Math.min(button.offsetLeft, $('box').clientWidth - box.offsetWidth)) + 'px';
}
function closePopup() {
  $('popup').hidden = true;
  $('popup').replaceChildren();
  document.querySelectorAll('.pick.on').forEach(b => b.classList.remove('on'));
}
async function configure(change) {
  const id = S.id, mine = S.loading;
  S.configuring = true;
  S.notice = '';
  status();
  try {
    if (!id && 'autoEdit' in change) {
      S.draftSettings = {...settings(), ...change};
    } else {
      const r = await api('/api/settings', {...change, session: id});
      S.settings = r.defaults;
      if (mine !== S.loading) return;
      if (S.room) S.room.settings = r.settings;
      else S.draftSettings = {...r.settings, autoEdit: S.draftSettings?.autoEdit || false};
    }
    drawPicks();
    if (!S.room) drawFeed();
    return true;
  } catch (e) {
    if ($('people').open) $('peopleError').textContent = e.message;
    else fail(e);
    return false;
  }
  finally { S.configuring = false; status(); }
}
function drawChips() {
  $('chips').replaceChildren(...S.files.map(f => {
    const chip = el('div', 'chip' + (f.wait ? ' wait' : ''));
    if (f.preview) {
      const img = el('img');
      img.src = f.preview;
      img.alt = '';
      chip.append(img);
    }
    const x = el('button');
    x.type = 'button';
    x.ariaLabel = 'Remove ' + f.name;
    x.append(icon(CROSS));
    x.onclick = () => { S.files = S.files.filter(o => o !== f); drawChips(); };
    chip.append(el('span', '', f.name), el('small', '', f.wait ? 'preparing…' : size(f.size)), x);
    return chip;
  }));
  status();
}
async function upload(list) {
  S.notice = '';
  for (const file of list) {  // one by one: the first of them may create the chat
    const f = {name: file.name || 'pasted.png', size: file.size, wait: true, preview: /^image\/(png|jpeg|gif|webp)/.test(file.type) ? URL.createObjectURL(file) : ''};
    const target = S.id || S.draft || '';
    S.files.push(f);
    drawChips();
    try {
      const r = await fetch(`/api/upload?session=${target}&name=${encodeURIComponent(f.name)}`, {method: 'POST', headers: {'X-Threesome': '1'}, body: file});
      const data = await r.json();
      if (!r.ok) throw Error(data.error);
      if (!target) S.draft = data.session;
      Object.assign(f, data.file, {wait: false});
    } catch (e) {
      S.files = S.files.filter(o => o !== f);
      fail(e);
    }
    drawChips();
  }
}
async function send() {
  const t = $('text'), text = t.value.trim();
  if ($('send').disabled) return;
  S.sending = true;
  S.notice = '';
  status();
  try {
    const r = await api('/api/send', {...settings(), session: S.id || S.draft || null, text, files: S.files.map(f => f.name)});
    t.value = '';
    S.files = [];
    S.draft = null;
    drawChips();
    if (S.id !== r.session) await open(r.session);
    else bottom(true);
  } catch (e) { fail(e); }
  S.sending = false;
  grow();
}

// ---------------------------------------------------------------- state and events

async function open(id) {
  const mine = ++S.loading;
  closePopup();
  popup.last = '';
  document.body.classList.remove('open');
  S.notice = '';
  if (id !== S.id) {
    S.files = [];
    S.draft = S.draftSettings = null;
    drawChips();
  }
  S.id = id;
  S.waiting = [];
  status();
  let room = null;
  if (id) {
    try { room = await api('/api/session/' + id); } catch (e) { id = null; if (mine === S.loading) fail(e); }
  }
  if (mine !== S.loading) return;
  S.id = id;
  S.room = room;
  const waiting = S.waiting;
  S.waiting = null;
  history.replaceState(null, '', id ? '#' + id : location.pathname);
  drawFeed();
  if (room) for (const e of waiting) if (e.seq > room.seq) handle(e);
  drawList();
  drawPicks();
  header();
  grow();
  if (innerWidth > 820) $('text').focus();
}
function handle(e) {
  if (e.type === 'account') {
    S.accounts[e.who] = e.account;
    drawLimits();
    drawPicks();
    return;
  }
  if (e.type === 'deleted') {
    S.sessions = S.sessions.filter(s => s.id !== e.session);
    drawList();
    if (e.session === S.id) open(null);
    return;
  }
  if (e.type === 'session') {
    const i = S.sessions.findIndex(s => s.id === e.card.id);
    if (i < 0) S.sessions.push(e.card); else S.sessions[i] = e.card;
    drawList();
  }
  if (e.session !== S.id) return;
  if (S.waiting) { S.waiting.push(e); return; }
  const room = S.room;
  if (e.type === 'settings') {
    room.settings = e.settings;
    drawPicks();
    status();
  } else if (e.type === 'session') {
    Object.assign(room, {busy: e.card.busy, usage: e.usage, error: e.error});
    header();
    status();
  } else if (e.type === 'message') {
    const was = nearBottom();
    if (!room.messages.length) $('messages').replaceChildren();
    room.messages.push(e.message);
    if (e.message.who !== 'user') room.live = null;
    const box = view(e.message);
    $('messages').append(box);
    if (e.message.who === 'user' && S.liveBox) $('messages').append(S.liveBox);
    drawLive();
    bottom(e.message.who === 'user', was);
  } else if (e.type === 'update') {
    const i = room.messages.findIndex(m => m.id === e.message.id);
    room.messages[i] = e.message;
    document.querySelector(`.msg[data-id="${e.message.id}"]`)?.replaceWith(view(e.message));
  } else if (e.type === 'steered') {
    const meta = document.querySelector(`.msg[data-id="${e.id}"] .meta`);
    if (meta) meta.append(logo(provider(e.who)), el('span', '', personName(e.who) + ' has it'));
  } else if (e.type === 'live') {
    room.live = e.live;
    drawLive();
  } else if (e.type === 'delta' && room.live) {
    const live = room.live;
    if (e.field === 'tokens') live.tokens = e.value;
    else if (e.field === 'step') Object.assign(live, {step: e.value, phase: 'tool'});
    else { live[e.field] += e.value; live.phase = e.field; }
    soon();
  }
}
function connect() {
  const source = new EventSource('/api/events');
  source.onopen = async () => {  // also after a break: the state is read anew
    try {
      const state = await api('/api/state');
      if (!state.settings.participants) {
        S.notice = 'Restart the chat server and reload this page to use the new settings.';
        status();
        return;
      }
      Object.assign(S, {sessions: state.sessions, accounts: state.accounts, settings: state.settings, notice: ''});
      drawLimits();
      const wanted = S.id || location.hash.slice(1);
      await open(S.sessions.some(s => s.id === wanted) ? wanted : null);
    } catch (e) { fail(e); }
  };
  source.onmessage = e => handle(JSON.parse(e.data));
  source.onerror = () => { S.notice = 'The chat server is not responding. Start it again.'; status(); };
}

$('new').onclick = () => {
  S.draft = S.draftSettings = null;
  S.files = [];
  drawChips();
  open(null);
};
$('menu').onclick = () => document.body.classList.toggle('open');
$('shade').onclick = () => document.body.classList.remove('open');
$('text').oninput = grow;
$('text').onkeydown = e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
};
$('box').onsubmit = e => { e.preventDefault(); send(); };
$('stop').onclick = () => api('/api/stop', {session: S.id}).catch(fail);
$('attach').onclick = () => $('file').click();
$('file').onchange = e => { upload([...e.target.files]); e.target.value = ''; };
$('text').onpaste = e => {
  const files = [...e.clipboardData.files];
  if (files.length) { e.preventDefault(); upload(files); }
};
document.querySelectorAll('.pick').forEach(b => b.onclick = e => { e.stopPropagation(); popup(b); });
document.onclick = e => { if (!e.target.closest('#popup')) { closePopup(); popup.last = ''; } };
document.onkeydown = e => { if (e.key === 'Escape') { closePopup(); popup.last = ''; } };
let inside = 0;
const hasFiles = e => [...(e.dataTransfer?.types || [])].includes('Files');
ondragenter = e => { if (hasFiles(e)) { inside++; $('drop').hidden = false; } };
ondragleave = e => { if (hasFiles(e) && --inside <= 0) { inside = 0; $('drop').hidden = true; } };
ondragover = e => { if (hasFiles(e)) e.preventDefault(); };
ondrop = e => { if (hasFiles(e)) { e.preventDefault(); inside = 0; $('drop').hidden = true; upload([...e.dataTransfer.files]); } };
setInterval(() => { if (S.room && S.room.live) tick(); }, 1000);
setInterval(() => { if (!document.hidden) api('/api/state').then(s => { S.accounts = s.accounts; drawLimits(); }).catch(() => {}); }, 300000);
status();
connect();
