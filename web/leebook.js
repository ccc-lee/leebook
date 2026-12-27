// leebook's page: sends edits and actions to the server, shows what comes back
// over the WebSocket while cells run. Began as rubook's script.
'use strict';
const form = document.getElementById('nb-form');
const main = document.getElementById('nb-main');
const book = form.dataset.book;
const $ = id => document.getElementById(id);
const store = {
  get(k) { try { return sessionStorage.getItem(book + k); } catch { return null; } },
  set(k, v) { try { sessionStorage.setItem(book + k, v); } catch { /* private mode */ } },
};

// ---- talking to the server ----

function say(text, bad) {
  const m = $('nb-msg');
  m.hidden = !text;
  m.textContent = text || '';
  m.className = bad ? 'msg bad' : 'msg';
}

// An action, with what was typed here since the server last heard: only that,
// so that a second tab does not write its older text over this one's.
function message(action) {
  const data = new URLSearchParams({ action, path: form.elements.path.value });
  for (const t of main.querySelectorAll('textarea')) if (t.value !== t.defaultValue) data.set(t.name, t.value);
  for (const s of main.querySelectorAll('select')) if (!s.selectedOptions[0].defaultSelected) data.set(s.name, s.value);
  return data;
}
function heard(data) {
  for (const [k, v] of data) {
    const el = form.elements[k];
    if (k.startsWith('src_') && el) el.defaultValue = v;
    if (k.startsWith('lang_') && el) for (const o of el.options) o.defaultSelected = o.value === v;
  }
}

async function act(action) {
  const data = message(action);
  const sent = new Map([...main.querySelectorAll('textarea')].map(t => [t.id, t.value]));
  let r;
  try {
    r = await fetch('/api/action?b=' + book, { method: 'POST', body: data });
  } catch {
    say('連不上 leebook，它可能已經關掉了', true);
    return null;
  }
  if (r.status === 410) { say('leebook 重新啟動過，這一頁已經失效。請先複製還沒儲存的內容，再從目錄重新開啟。', true); return null; }
  if (!r.ok) { say(await r.text(), true); return null; }
  const j = await r.json();
  heard(data);
  if (action === 'save' && j.ok) $('nb-saved').textContent = '';
  if (j.go) { location.href = j.go; return j; }
  if (j.main !== undefined) {
    replaceCells(j.main, sent);
    // Messages and answers come on different ways: what this answer does not
    // include yet happens again, and older messages will be passed over.
    shown = Math.max(shown, j.n);
    for (const m of recent) if (m.n > j.n) on[m.type](m);
  }
  if (j.path !== undefined && document.activeElement !== form.elements.path) form.elements.path.value = j.path;
  if (j.title) document.title = j.title;
  if (j.msg !== undefined) say(j.msg, !j.ok);
  return j;
}

// Puts new cells in place of the old, keeping what was typed after `sent`.
function replaceCells(html, sent) {
  const focus = document.activeElement && document.activeElement.id;
  const typed = new Map();
  const open = new Set();
  for (const t of main.querySelectorAll('textarea')) {
    if (sent && sent.has(t.id) && sent.get(t.id) !== t.value) typed.set(t.id, t.value);
    if (!t.classList.contains('code') && !t.hidden) open.add(t.id);
  }
  const at = document.activeElement && document.activeElement.selectionStart;
  const y = scrollY;
  stopTimers();
  main.innerHTML = html;
  for (const [id, v] of typed) if ($(id)) $(id).value = v;
  for (const id of open) if ($(id) && $('pv-' + id.slice(4))) showEditor(id.slice(4), true);
  decorate();
  scrollTo(0, y);
  const el = focus && $(focus);
  if (el) {
    el.focus({ preventScroll: true });
    if (typeof at === 'number' && el.setSelectionRange) try { el.setSelectionRange(at, at); } catch { /* not a text box */ }
  }
}

// After new cells are on the page.
function decorate() {
  for (const out of main.querySelectorAll('[id^="out-"]')) fillHtml(out);
  for (const c of main.querySelectorAll('.cell')) {
    const id = c.id.slice(5);
    if (store.get('fold' + id) === '1') $('body-' + id).style.display = 'none';
  }
  // Frames that were ready before this script say again how tall they are.
  for (const f of main.querySelectorAll('iframe.saved')) f.contentWindow.postMessage('height', '*');
  renderMath(main);
}

document.addEventListener('click', e => {
  const b = e.target.closest('[data-act]');
  if (b) {
    const a = b.dataset.act;
    $('menu-pop').hidden = true;
    if (a.startsWith('del:') && $('src-' + a.slice(4)).value.trim() && !confirm('刪除這個 cell？')) return;
    act(a).then(j => { if (j && /^(add|del|up|down|clear)/.test(a)) changed(); });
    return;
  }
  const menu = $('menu-pop');
  if (e.target.id === 'menu-btn') menu.hidden = !menu.hidden;
  else if (!menu.hidden && !menu.contains(e.target)) menu.hidden = true;
});
form.addEventListener('submit', e => e.preventDefault());

// ---- running: what the server says meanwhile ----

let shown = Number(form.dataset.n); // the last message that the page includes
const recent = []; // the latest ones
function hear(m) {
  if (!on[m.type]) return;
  if (m.n > shown || m.type === 'live') on[m.type](m);
  if (m.type === 'live') return;
  shown = Math.max(shown, m.n);
  recent.push(m);
  if (recent.length > 500) recent.shift();
}

function status(id, text, busy) {
  const s = $('st-' + id), c = $('cell-' + id);
  if (s) s.textContent = text;
  if (c) c.classList.toggle('busy', busy);
}

const MARK = /<!--(?:leebook|rubook)-html:/;
function append(id, text, err) {
  const box = $('out-' + id);
  if (!box || MARK.test(text)) return; // HTML shows when the cell is done
  let pre = box.lastElementChild;
  if (!pre || !pre.classList.contains('streaming') || pre.classList.contains('err') !== err) {
    pre = document.createElement('div');
    pre.className = 'out streaming' + (err ? ' err' : '');
    pre.appendChild(document.createElement('pre'));
    box.appendChild(pre);
  }
  pre.firstElementChild.append(text);
}

const on = {
  wait: m => m.cells.forEach(id => status(id, '[*]', true)),
  start(m) {
    status(m.cell, '[*]', true);
    const box = $('out-' + m.cell);
    if (box) { stopTimers(m.cell); box.replaceChildren(); }
  },
  out: m => append(m.cell, m.text, m.err),
  done(m) {
    status(m.cell, m.status, false);
    const c = $('cell-' + m.cell), box = $('out-' + m.cell);
    if (!c || !box) return;
    c.style.opacity = '';
    const lang = c.querySelector('select');
    if (lang && lang.value !== m.lang) { lang.value = m.lang; heard([['lang_' + m.cell, m.lang]]); }
    stopTimers(m.cell);
    box.innerHTML = m.out;
    fillHtml(box);
    renderMath(box);
    changed();
  },
  live: m => { frame = m.data; for (const [id, draw] of canvases) paint(id, draw); },
};

let ws = null, wasOpen = false, retry = 500;
function connect() {
  ws = new WebSocket(location.origin.replace(/^http/, 'ws') + '/ws?b=' + book);
  ws.onopen = () => {
    retry = 500;
    if (wasOpen) act('preview'); // what happened meanwhile
    wasOpen = true;
  };
  ws.onmessage = e => hear(JSON.parse(e.data));
  ws.onclose = () => { setTimeout(connect, retry); retry = Math.min(retry * 2, 10000); };
}

// ---- HTML that cells print ----

// Timers that the cells' scripts start, by cell, to stop when it runs again.
const timers = new Map();
function stopTimers(id) {
  for (const [k, list] of timers) if (id === undefined || k === String(id)) {
    for (const stop of list) stop();
    timers.delete(k);
  }
  for (const [cv] of canvases) if (!$(cv) || (id !== undefined && $('out-' + id) && $('out-' + id).contains($(cv)))) canvases.delete(cv);
}

function fillHtml(box) {
  const id = box.id.slice(4);
  for (const d of box.querySelectorAll('[data-html]')) {
    d.innerHTML = d.dataset.html;
    d.removeAttribute('data-html');
    for (const old of d.querySelectorAll('script')) {
      if (old.src || (old.type && old.type !== 'text/javascript')) {
        const s = document.createElement('script'); // set through innerHTML it would not run
        for (const a of old.attributes) s.setAttribute(a.name, a.value);
        s.textContent = old.textContent;
        old.replaceWith(s);
        continue;
      }
      const mine = [];
      timers.set(id, (timers.get(id) || []).concat(() => mine.forEach(f => f())));
      const every = (f, ms, ...a) => { const t = setInterval(f, ms, ...a); mine.push(() => clearInterval(t)); return t; };
      const later = (f, ms, ...a) => { const t = setTimeout(f, ms, ...a); mine.push(() => clearTimeout(t)); return t; };
      let stopped = false;
      mine.push(() => { stopped = true; });
      const next = f => requestAnimationFrame(t => { if (!stopped) f(t); });
      try {
        new Function('setInterval', 'setTimeout', 'requestAnimationFrame', old.textContent)(every, later, next);
      } catch (e) { console.error(e); append(id, String(e) + '\n', true); }
    }
  }
}

// Frames of HTML from the file tell how tall they are.
addEventListener('message', e => {
  if (!e.data || typeof e.data.leebookHeight !== 'number') return;
  for (const f of main.querySelectorAll('iframe.saved'))
    if (f.contentWindow === e.source) f.style.height = Math.min(e.data.leebookHeight + 4, 2000) + 'px';
});

// ---- live canvas ----

const canvases = new Map();
let frame; // the latest one
function paint(id, draw) {
  const cv = $(id);
  if (cv && frame !== undefined) try { draw(cv.getContext('2d'), frame, cv); } catch (e) { console.error(e); }
}
// In a cell's script: draws every frame that leebook_live(obj) sends.
window.leebookLive = (id, draw) => { canvases.set(id, draw); paint(id, draw); };
// Sends something to the running cell, which gets it from leebook_event().
window.leebookSend = (id, obj) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj)); };
window.rubookLive = window.leebookLive; // rubook's notebooks
window.rubookSend = window.leebookSend;

// ---- editing ----

let unsent = false, timer = null;
function changed() {
  unsent = true;
  $('nb-saved').textContent = '';
  clearTimeout(timer);
  timer = setTimeout(autosave, 2000);
}
async function autosave() {
  unsent = false;
  const j = await act('autosave');
  if (!j) unsent = true;
  else if (j.saved) $('nb-saved').textContent = '已自動儲存';
}
// The server keeps the notebook; only what was typed just now may be missing.
addEventListener('beforeunload', e => {
  if (!unsent) return;
  if (!navigator.sendBeacon('/api/action?b=' + book, message('autosave'))) e.preventDefault();
});

main.addEventListener('input', e => {
  if (!e.target.matches('textarea')) return;
  changed();
  if (!e.target.classList.contains('code')) return;
  // The cells below may no longer fit this one.
  let below = false;
  for (const c of main.querySelectorAll('.cell')) {
    if (below && c.querySelector('textarea.code')) c.style.opacity = '.55';
    if (c.contains(e.target)) below = true;
  }
});
main.addEventListener('change', e => { if (e.target.matches('select')) changed(); });

function showEditor(id, edit) {
  $('src-' + id).hidden = !edit;
  $('pv-' + id).hidden = edit;
}
async function toggleEdit(id) {
  const edit = $('src-' + id).hidden;
  showEditor(id, edit);
  if (edit) $('src-' + id).focus();
  else await act('preview');
}
function foldCell(id) {
  const b = $('body-' + id), folded = b.style.display === 'none';
  b.style.display = folded ? '' : 'none';
  store.set('fold' + id, folded ? '0' : '1');
}

const names = { forall: '∀', exists: '∃', alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', theta: 'θ',
  lambda: 'λ', mu: 'μ', pi: 'π', sigma: 'σ', tau: 'τ', phi: 'φ', omega: 'ω', Gamma: 'Γ', Delta: 'Δ', Lambda: 'Λ',
  Sigma: 'Σ', Omega: 'Ω', to: '→', leftarrow: '←', iff: '↔', Rightarrow: '⇒', mapsto: '↦', and: '∧', or: '∨', not: '¬',
  in: '∈', notin: '∉', subseteq: '⊆', subset: '⊂', cap: '∩', cup: '∪', emptyset: '∅', le: '≤', ge: '≥', ne: '≠',
  approx: '≈', equiv: '≡', vdash: '⊢', bot: '⊥', top: '⊤', circ: '∘', cdot: '·', times: '×', pm: '±', mid: '∣',
  langle: '⟨', rangle: '⟩', sum: '∑', prod: '∏', int: '∫', sqrt: '√', infty: '∞', partial: '∂', nabla: '∇',
  oplus: '⊕', otimes: '⊗', ell: 'ℓ', N: 'ℕ', Z: 'ℤ', Q: 'ℚ', R: 'ℝ', C: 'ℂ' };

document.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key === 's') {
    e.preventDefault();
    act('save').then(j => { if (j && !j.ok) $('menu-pop').hidden = false; });
    return;
  }
  const t = e.target;
  if (!t.matches || !t.matches('textarea[id^=src-]') || e.isComposing) return;
  const id = t.id.slice(4);
  if (e.key === 'Enter' && (e.shiftKey || e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    if (t.classList.contains('code')) act('run:' + id);
    else toggleEdit(id);
    if (e.shiftKey) {
      const all = [...main.querySelectorAll('textarea.code')];
      const next = all.find(x => t.compareDocumentPosition(x) & Node.DOCUMENT_POSITION_FOLLOWING);
      if (next) next.focus();
    }
  } else if (e.key === 'Tab' && !e.shiftKey) {
    e.preventDefault();
    const s = t.selectionStart, m = t.value.slice(0, s).match(/\\([A-Za-z]+)$/);
    if (m && names[m[1]]) t.setRangeText(names[m[1]], s - m[0].length, s, 'end');
    else t.setRangeText('  ', s, t.selectionEnd, 'end');
    t.dispatchEvent(new Event('input', { bubbles: true }));
  }
});

$('nb-search').addEventListener('input', e => {
  const q = e.target.value.toLowerCase();
  let first = true;
  for (const c of main.querySelectorAll('.cell')) {
    const hit = q && c.querySelector('textarea').value.toLowerCase().includes(q);
    c.style.outline = hit ? '2px solid #f39c12' : '';
    if (hit && first) { c.scrollIntoView({ behavior: 'smooth', block: 'center' }); first = false; }
  }
});

// ---- explanations ----

// A line that says what an unannotated line of Lean or Lee does.
const AUTO = [
  [/^--/, '註解：作者寫給人看的說明，不會執行。'],
  [/^import\s/, 'import：載入模組，把裡面的定義和定理拿來用。'],
  [/^open\s/, 'open：打開命名空間，之後寫名字不用加前綴。'],
  [/^namespace\s/, 'namespace：開始一個命名空間，裡面的名字會帶上這個前綴，避免撞名。'],
  [/^end\b/, 'end：結束目前的命名空間或區塊。'],
  [/^(theorem|lemma)\s/, 'theorem：宣告一個定理。冒號後面是結論，:= 後面是證明，會檢查證明真的成立。'],
  [/^def\s/, 'def：定義一個新的函數或概念，:= 後面是它的內容。'],
  [/^example\b/, 'example：一個不取名字的範例命題，證明它成立但不留下來重用。'],
  [/^axiom\s/, 'axiom：直接假設存在的東西，不定義、不證明。'],
  [/^inductive\s/, 'inductive：定義一個歸納型別，列出它所有可能的構造方式。'],
  [/^structure\s/, 'structure：定義一個結構型別，把幾個欄位打包在一起。'],
  [/^#check\b/, '#check：印出後面東西的型別。'],
  [/^#eval\b/, '#eval：直接計算後面的式子並印出結果。'],
  [/^\|\s/, '分支：處理其中一種情況，=> 後面是這個情況的證明或結果。'],
  [/\binduction\b/, 'induction：用數學歸納法證明，先證起點，再證「若 n 成立則 n+1 成立」。'],
  [/\bcases\b/, 'cases：分情況討論，把所有可能逐一處理。'],
  [/\bintro\b/, 'intro：把假設或變數拿進來，給它一個名字。'],
  [/\bexact\b/, 'exact：直接給出證明項，宣稱它正好就是目標。'],
  [/\bapply\b/, 'apply：套用一個定理或規則，把目標化約成它的前提。'],
  [/\brw\b/, 'rw：用等式改寫目標，把左邊換成右邊（或反過來）。'],
  [/\bsimp\b/, 'simp：用化簡規則自動化簡。'],
  [/\bomega\b/, 'omega：整數與自然數線性算術的自動證明器。'],
  [/\bdecide\b/, 'decide：直接計算出命題是真的。'],
  [/\brefine\b/, 'refine：給出證明的大框架，留幾個洞（?_）之後再補。'],
  [/\bobtain\b/, 'obtain：把存在量詞或合取的假設拆開，取出裡面的東西並命名。'],
  [/\bhave\b/, 'have：先證明一個中間事實，命名後在後面使用。'],
  [/\bconstructor\b/, 'constructor：目標是合取或結構時，分別證明每個部分。'],
  [/\bfun\b.*=>/, 'fun x => …：匿名函數，讀作「把 x 送到 …」。'],
  [/∀/, '∀ 是「對所有」：這句話對每一個這樣的東西都成立。'],
  [/∃/, '∃ 是「存在」：至少有一個這樣的東西滿足後面的條件。'],
  [/→/, '→ 是「蘊含」或函數箭頭：左邊成立（或輸入）時，右邊成立（或輸出）。'],
  [/∧/, '∧ 是「而且」：左右兩邊都要成立。'],
  [/∨/, '∨ 是「或者」：左右至少一邊成立。'],
  [/↔/, '↔ 是「若且唯若」：左右兩邊等價。'],
];

// The author's --@, #@ or //@ notes; without any, AUTO's for Lean and Lee.
function explain(src, lang) {
  const items = [];
  const add = t => { if (t && !items.includes(t)) items.push(t); };
  const lines = src.split('\n');
  for (const l of lines) { const m = l.match(/(?:--@|\/\/@|#@)\s*(.*)$/); if (m) add(m[1].trim()); }
  if (!items.length && (lang === 'lean' || lang === 'lee'))
    for (const l of lines) { const t = l.trim(), a = t && AUTO.find(p => p[0].test(t)); if (a) add(a[1]); }
  return items.length ? items : ['這段還沒有解說。在程式碼那一行的行尾加上 ' + ({ python: '#@', rust: '//@', javascript: '//@' }[lang] || '--@') + ' 解說 就會顯示在這裡。'];
}
function showExplain(id) {
  const box = $('explain-' + id), ul = document.createElement('ul'), h = document.createElement('h4');
  h.textContent = '整段解說';
  for (const t of explain($('src-' + id).value, $('cell-' + id).querySelector('select').value)) {
    const li = document.createElement('li');
    li.textContent = t;
    ul.append(li);
  }
  box.replaceChildren(h, ul);
  box.hidden = false;
}
function toggleExplain(id) {
  const box = $('explain-' + id);
  if (box.hidden) showExplain(id); else box.hidden = true;
}
main.addEventListener('click', e => {
  if (e.target.matches('textarea.code')) showExplain(e.target.id.slice(4));
});

// ---- TeX and diagrams (from a CDN; without it the source stays) ----

function renderMath(root) {
  if (window.renderMathInElement) for (const el of root.querySelectorAll('.preview:not([data-tex])')) {
    el.dataset.tex = '1';
    try {
      renderMathInElement(el, { throwOnError: false, delimiters: [
        { left: '$$', right: '$$', display: true }, { left: '$', right: '$', display: false },
        { left: '\\(', right: '\\)', display: false }, { left: '\\[', right: '\\]', display: true }] });
    } catch (e) { console.warn('katex', e); }
  }
  if (window.mermaid && root.querySelector('.mermaid:not([data-processed])')) {
    mermaid.initialize({ startOnLoad: false, securityLevel: 'strict' });
    Promise.resolve(mermaid.run({ nodes: root.querySelectorAll('.mermaid:not([data-processed])') }))
      .catch(e => console.warn('mermaid', e));
  }
}

decorate();
connect();
addEventListener('load', () => renderMath(main));
