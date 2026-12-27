// leebook's JavaScript kernel. Reads one JSON object a line from standard
// input ({"run": source, "cell": id} or {"event": value, "n": k}); answers on
// descriptor 3. What a cell prints goes to standard output and error as is.
'use strict';
const fs = require('fs'), vm = require('vm'), path = require('path');
const { createRequire } = require('module');

const tell = o => fs.writeSync(3, JSON.stringify(o) + '\n');
const waiting = new Map();
let asked = 0, stop = null;

globalThis.require = createRequire(path.join(process.cwd(), 'cell.js'));
// Sends a frame to the page's leebookLive(id, draw).
globalThis.leebookLive = obj => tell({ live: obj });
// The next thing the page sent with leebookSend, or null after `wait` seconds.
globalThis.leebookEvent = (wait = 30) => new Promise(done => {
  waiting.set(++asked, done);
  tell({ event: wait, n: asked });
});
// Shows HTML or SVG.
globalThis.leebookHtml = s => console.log(`<!--leebook-html:start-->${s}<!--leebook-html:end-->`);
globalThis.rubookLive = globalThis.leebookLive; // rubook's notebooks
globalThis.rubookEvent = globalThis.leebookEvent;

// A cell can run again: `const` and `let` in the first column become `var`.
const again = src => src.replace(/^(const|let)(?=\s)/gm, 'var').replace(/^class\s+([\w$]+)/gm, 'var $1 = class $1');

function start(src, cell) {
  const options = { filename: `cell-${cell}.js`, breakOnSigint: true };
  const code = again(src);
  try {
    return new vm.Script(code, options).runInThisContext(options);
  } catch (e) {
    if (!(e instanceof SyntaxError) || !/\bawait\b/.test(src)) throw e;
    // `await` outside a function: run the cell as one, its variables global.
    const body = code.replace(/^var\s+([\w$]+)\s*=/gm, 'globalThis.$1 =')
      .replace(/^(async\s+)?function(\s*\*?\s*)([\w$]+)/gm, 'globalThis.$3 = $1function$2$3');
    return new vm.Script(`(async () => { ${body}\n})()`, options).runInThisContext(options);
  }
}

function explain(e) {
  if (!e || !e.stack) return String(e);
  const lines = String(e.stack).split('\n');
  const end = lines.findIndex(l => /^\s+at .*(node:|kernel\.js)/.test(l));
  return (end < 0 ? lines : lines.slice(0, end)).join('\n');
}

const flush = s => new Promise(done => s.write('', () => done()));

async function run(src, cell) {
  let ok = true;
  try {
    const r = start(src, cell);
    if (r && typeof r.then === 'function')
      await Promise.race([r, new Promise((_, no) => { stop = () => no(new Error('已停止')); })]);
  } catch (e) {
    ok = false;
    process.stderr.write((e && e.code === 'ERR_SCRIPT_EXECUTION_INTERRUPTED' ? '已停止' : explain(e)) + '\n');
  }
  stop = null;
  await flush(process.stdout);
  await flush(process.stderr);
  tell({ done: ok });
}

process.on('SIGINT', () => { if (stop) stop(); });
process.on('uncaughtException', e => process.stderr.write(explain(e) + '\n'));
process.on('unhandledRejection', e => process.stderr.write(explain(e) + '\n'));

let rest = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', d => {
  const lines = (rest + d).split('\n');
  rest = lines.pop();
  for (const l of lines) {
    const m = JSON.parse(l);
    if ('run' in m) run(m.run, m.cell);
    else if (waiting.has(m.n)) { waiting.get(m.n)(m.event); waiting.delete(m.n); }
  }
});
process.stdin.on('end', () => process.exit(0));
