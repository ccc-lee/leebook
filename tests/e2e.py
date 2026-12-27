#!/usr/bin/env python3
"""Runs build/leebook and uses it as a browser would. Needs only Python 3 and
the languages it tests; those that are not installed are skipped and named."""
import base64, http.client, json, os, re, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time, unittest
from urllib.parse import urlencode, quote

os.environ.pop('PYTHONUNBUFFERED', None)  # it would hide output that is held back
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.environ.get('LEEBOOK', os.path.join(ROOT, 'build', 'leebook'))


class WS:
    """A WebSocket client: collects the server's messages."""

    def __init__(self, port, book, origin=None):
        self.s = socket.create_connection(('127.0.0.1', port))
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f'GET /ws?b={book} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                        f'Origin: {origin or f"http://127.0.0.1:{port}"}\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        self.buf = b''
        while b'\r\n\r\n' not in self.buf:
            d = self.s.recv(4096)
            if not d:
                break
            self.buf += d
        head, self.buf = self.buf.split(b'\r\n\r\n', 1)
        self.status = int(head.split()[1])
        self.got = []
        if self.status == 101:
            threading.Thread(target=self._read, daemon=True).start()

    def _n(self, n):
        while len(self.buf) < n:
            d = self.s.recv(65536)
            if not d:
                raise EOFError
            self.buf += d
        r, self.buf = self.buf[:n], self.buf[n:]
        return r

    def _read(self):
        try:
            while True:
                a, n = self._n(2)
                if n == 126:
                    n = struct.unpack('>H', self._n(2))[0]
                elif n == 127:
                    n = struct.unpack('>Q', self._n(8))[0]
                p = self._n(n)
                if a & 15 == 1:
                    self.got.append(json.loads(p))
        except (EOFError, OSError):
            pass

    def send(self, obj):
        p = json.dumps(obj).encode()
        m = os.urandom(4)
        n = bytes([128 | len(p)]) if len(p) < 126 else bytes([254]) + struct.pack('>H', len(p))
        self.s.sendall(b'\x81' + n + m + bytes(b ^ m[i % 4] for i, b in enumerate(p)))

    def wait(self, what, timeout=20):
        """The first message that `what` accepts."""
        end = time.time() + timeout
        while time.time() < end:
            for m in list(self.got):
                if what(m):
                    return m
            time.sleep(0.01)
        raise AssertionError(f'nothing came; got {self.got[-5:]}')


class Server:
    def __init__(self, *args, **kw):
        self.p = subprocess.Popen([EXE, '--port', '0', *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **kw)
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError(self.p.stderr.read())
        self.port = int(re.search(r':(\d+)/$', line.strip()).group(1))

    def ask(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=120)
        c.request(method, path, body, headers or {})
        r = c.getresponse()
        return r.status, dict(r.getheaders()), r.read().decode()

    def open(self, path=None):
        """Opens a file's page; the notebook's name."""
        s, h, _ = self.ask('GET', '/' if path is None else '/open?path=' + quote(path))
        assert s == 303, (s, _)
        return h['Location'].split('/b/')[1]

    def act(self, book, action, **form):
        s, _, b = self.ask('POST', f'/api/action?b={book}', urlencode({'action': action, **form}),
                           {'Content-Type': 'application/x-www-form-urlencoded'})
        assert s == 200, (s, b)
        return json.loads(b)

    def notebook(self, book):
        return json.loads(self.ask('GET', f'/export.ipynb?b={book}')[2])

    def run(self, book, cell, source=None):
        """Runs a cell to its end: (standard output, standard error, HTML)."""
        self.act(book, f'run:{cell}', wait=1, **({} if source is None else {f'src_{cell}': source}))
        return outputs(self.cell(book, cell))

    def cell(self, book, n):
        return self.notebook(book)['cells'][n - 1]

    def close(self):
        if self.p.poll() is None:
            self.p.send_signal(signal.SIGTERM)
            self.p.wait(10)
        self.p.stdout.close()
        self.p.stderr.close()


def outputs(c):
    out = err = html = ''
    for o in c['outputs']:
        if o['output_type'] == 'stream':
            t = ''.join(o['text'])
            if o['name'] == 'stderr':
                err += t
            else:
                out += t
        else:
            html += ''.join(o['data']['text/html'])
    return out, err, html


def needs(*tools):
    gone = [t for t in tools if not shutil.which(t)]
    return unittest.skipIf(gone, f'not installed: {", ".join(gone)}')


def code(*sources, lang='python', **meta):
    """A notebook of code cells."""
    return {'cells': [{'cell_type': 'code', 'id': f'c{i}', 'metadata': {}, 'execution_count': None, 'outputs': [], 'source': s}
                      for i, s in enumerate(sources)],
            'metadata': {'kernelspec': {'name': lang, 'language': lang, 'display_name': lang}, **meta}, 'nbformat': 4, 'nbformat_minor': 5}


class Base(unittest.TestCase):
    args = ()

    @classmethod
    def setUpClass(cls):
        cls.dir = os.path.realpath(tempfile.mkdtemp(prefix='leebook-test-'))
        cls.srv = Server(*cls.args, cwd=cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()
        shutil.rmtree(cls.dir)

    def write(self, name, nb):
        p = os.path.join(self.dir, name)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(nb if isinstance(nb, str) else json.dumps(nb))
        return p

    def new(self, *sources, lang='python'):
        self.write(self.id() + '.ipynb', code(*sources, lang=lang))
        return self.srv.open(os.path.join(self.dir, self.id() + '.ipynb'))


class Files(Base):
    def test_keeps_what_it_does_not_know(self):
        nb = code('print(1)', 'x')
        nb['metadata']['mine'] = {'a': [1, 2.50, None]}
        nb['cells'][0]['metadata'] = {'tags': ['t'], 'collapsed': True}
        nb['cells'][0]['outputs'] = [{'output_type': 'execute_result', 'execution_count': 3, 'metadata': {},
                                      'data': {'text/plain': ['1'], 'application/x': {'k': 1}}}]
        nb['cells'][0]['execution_count'] = 3
        nb['cells'].insert(0, {'cell_type': 'markdown', 'id': 'm', 'metadata': {}, 'source': '# 標題 "引號"\n\n\t<b>',
                               'attachments': {'a.png': {'image/png': 'QUJD'}}})
        nb['cells'].append({'cell_type': 'raw', 'id': 'r', 'metadata': {}, 'source': 'raw 😀'})
        p = self.write('keep.ipynb', nb)
        b = self.srv.open(p)
        self.assertTrue(self.srv.act(b, 'save', path=p)['ok'])
        with open(p, encoding='utf-8') as f:
            new = json.load(f)
        for c in new['cells']:
            c['source'] = ''.join(c['source'])
        self.assertEqual(new, nb)
        with open(p + '.bak', encoding='utf-8') as f:
            self.assertEqual(f.read(), json.dumps(nb))

    def test_edit_cells(self):
        b = self.new('a', 'b')
        self.srv.act(b, 'addcode:1', src_1='A')
        self.srv.act(b, 'addmd:0')
        self.srv.act(b, 'down:1')
        self.srv.act(b, 'del:2')
        nb = self.srv.notebook(b)
        self.assertEqual([''.join(c['source']) for c in nb['cells']], ['', 'A', '## 新章節'])
        self.assertEqual(len({c['id'] for c in nb['cells']}), 3)

    def test_autosave(self):
        p = self.write('auto.ipynb', code('1'))
        b = self.srv.open(p)
        self.assertTrue(self.srv.act(b, 'autosave', src_1='改過\r\n第二行')['saved'])
        with open(p, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['cells'][0]['source'], ['改過\n', '第二行'])
        self.srv.act(b, 'autosave', src_1='再改')
        with open(p + '.bak', encoding='utf-8') as f:
            self.assertEqual(json.load(f)['cells'][0]['source'], '1')

    def test_two_notebooks_do_not_mix(self):
        a, b = self.srv.open(self.write('a.ipynb', code('x = 1', 'print(x)'))), self.srv.open(self.write('b.ipynb', code('x = 2', 'print(x)')))
        self.srv.run(a, 1), self.srv.run(b, 1)
        self.assertEqual((self.srv.run(a, 2)[0], self.srv.run(b, 2)[0]), ('1\n', '2\n'))
        self.assertEqual(a, self.srv.open(os.path.join(self.dir, 'a.ipynb')))

    def test_folder(self):
        os.makedirs(os.path.join(self.dir, '子 目錄'), exist_ok=True)
        self.write('子 目錄/甲&乙.ipynb', code('1'))
        s, _, page = self.srv.ask('GET', '/browse?dir=' + quote(self.dir))
        self.assertIn('子 目錄/', page)
        s, _, page = self.srv.ask('GET', re.search(r'/browse\?dir=[^"]*%E5%AD%90[^"]*', page).group(0))
        self.assertIn('甲&amp;乙.ipynb', page)
        s, h, _ = self.srv.ask('GET', re.search(r'/open\?path=[^"]*', page).group(0))
        self.assertEqual(s, 303)

    def test_bad_file(self):
        s, _, page = self.srv.ask('GET', '/open?path=' + quote(self.write('bad.ipynb', '{"cells": [')))
        self.assertIn('ipynb 解析失敗', page)
        self.assertIn('沒有 cells', self.srv.ask('GET', '/open?path=' + quote(self.write('v3.ipynb', '{"worksheets": []}')))[2])

    def test_open_again_reads_the_file(self):
        p = self.write('again.ipynb', code('1'))
        b = self.srv.open(p)
        self.write('again.ipynb', code('2'))
        self.assertIn('go', self.srv.act(b, 'open', path=p))
        self.assertEqual(self.srv.cell(b, 1)['source'], ['2'])

    def test_large_notebook(self):
        b = self.new(*['# 註解 ' + 'x' * 200] * 500)
        big = {f'src_{i}': '字=1&2 ' * 300 for i in range(1, 501)}
        t = time.time()
        self.srv.act(b, 'preview', **big)
        self.assertLess(time.time() - t, 5)
        self.assertEqual(''.join(self.srv.cell(b, 500)['source']), '字=1&2 ' * 300)


class Python(Base):
    def test_state_values_errors(self):
        b = self.new('x = 20\nprint("一", end="")\nx + 1', 'print(x)\ny = 1/0', 'import sys\nprint("e", file=sys.stderr)\nx;')
        self.assertEqual(self.srv.run(b, 1), ('一21\n', '', ''))
        out, err, _ = self.srv.run(b, 2)
        self.assertEqual(out, '20\n')
        self.assertIn('line 2', err)
        self.assertIn('y = 1/0', err)
        self.assertNotIn('kernel.py', err)
        self.assertEqual(self.srv.run(b, 3), ('', 'e\n', ''))
        self.assertEqual(self.srv.cell(b, 3)['execution_count'], 3)

    def test_helpers(self):
        b = self.new('leebook_table([[1, "<b>"]], ["a", "b"])\nprint("後")', 'leebook_plot([1,2,3],[1,4,9])', 'v = leebook_slider("速度", 0, 10, 3)\nv',
                     'rubook_table([[1]])\ninput("?")')
        out, _, html = self.srv.run(b, 1)
        self.assertEqual(out.strip(), '後')
        self.assertIn('<td>&lt;b&gt;</td>', html)
        self.assertIn('<polyline', self.srv.run(b, 2)[2])
        out, _, html = self.srv.run(b, 3)
        self.assertEqual(out.strip(), '3')
        self.assertIn('type="range"', html)
        self.assertIn('EOFError', self.srv.run(b, 4)[1])

    def test_program_writes_to_the_terminal(self):
        b = self.new('import os, subprocess\nprint("甲", flush=True)\nos.system("echo 乙")\nsubprocess.run(["echo", "丙"])\nprint("丁")')
        out = self.srv.run(b, 1)[0]
        self.assertTrue(out.startswith('甲\n乙\n丙\n丁\n'), out)

    def test_streams_while_running(self):
        b = self.new('import time\nprint("先")\ntime.sleep(1)\nprint("後")')
        ws = WS(self.srv.port, b)
        self.srv.act(b, 'run:1')
        ws.wait(lambda m: m['type'] == 'out' and '先' in m['text'])
        self.assertFalse([m for m in ws.got if m['type'] == 'done'])
        self.assertIn('先', self.srv.ask('GET', f'/b/{b}')[2])  # and the page works meanwhile
        self.assertIn('後', ws.wait(lambda m: m['type'] == 'done')['out'])

    def test_stop_keeps_variables(self):
        b = self.new('z = 5', 'while True: pass', 'print(z)')
        ws = WS(self.srv.port, b)
        self.srv.run(b, 1)
        self.srv.act(b, 'runall')
        ws.wait(lambda m: m['type'] == 'start' and m['cell'] == 2)
        time.sleep(0.3)
        self.srv.act(b, 'stop')
        self.assertIn('KeyboardInterrupt', ws.wait(lambda m: m['type'] == 'done' and m['cell'] == 2)['out'])
        time.sleep(0.3)
        self.assertEqual(self.srv.cell(b, 3)['outputs'], [])  # the rest of "run all" was dropped
        self.assertEqual(self.srv.run(b, 3)[0], '5\n')

    def test_stop_one_that_does_not_listen(self):
        b = self.new('import signal, time\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\nwhile True: time.sleep(9)', 'print("新的")')
        ws = WS(self.srv.port, b)
        self.srv.act(b, 'run:1')
        ws.wait(lambda m: m['type'] == 'start')
        time.sleep(0.5)
        self.srv.act(b, 'stop')
        self.assertIn('已停止', ws.wait(lambda m: m['type'] == 'done')['out'])
        self.assertEqual(self.srv.run(b, 2)[0], '新的\n')

    def test_dies_and_restarts(self):
        b = self.new('q = 1\nimport os\nos._exit(3)', 'print("q" in globals())')
        self.assertIn('kernel 意外結束', self.srv.run(b, 1)[1])
        self.assertEqual(self.srv.run(b, 2)[0], 'False\n')
        self.srv.run(b, 1, 'q = 1')
        self.srv.act(b, 'restart')
        self.assertEqual(self.srv.run(b, 2)[0], 'False\n')

    def test_restart_while_running(self):
        b = self.new('import time\ntime.sleep(60)', 'print(1)')
        ws = WS(self.srv.port, b)
        self.srv.act(b, 'run:1')
        ws.wait(lambda m: m['type'] == 'start')
        time.sleep(0.3)
        self.srv.act(b, 'restart')
        ws.wait(lambda m: m['type'] == 'done')
        self.assertEqual(self.srv.run(b, 2)[0], '1\n')

    def test_much_output(self):
        b = self.new('print("行\\n" * 300000)', 'import sys\nsys.stdout.buffer.write(b"\\xff\\x00ok\\n")\nsys.stdout.write("😀" * 50000)')
        out = self.srv.run(b, 1)[0]
        self.assertEqual(out.count('行'), 300000)
        out = self.srv.run(b, 2)[0]
        self.assertTrue(out.startswith('\ufffd\ufffdok\n'))
        self.assertEqual(out.count('😀'), 50000)
        self.assertIn('輸出太長', self.srv.run(b, 1, 'print("x" * 5000000)')[0])

    def test_live_and_events(self):
        b = self.new('leebook_live({"x": 1})\ne = leebook_event(10)\nprint(e["k"])\nprint(leebook_event(0))')
        ws = WS(self.srv.port, b)
        self.srv.act(b, 'run:1')
        self.assertEqual(ws.wait(lambda m: m['type'] == 'live')['data'], {'x': 1})
        ws.send({'k': '值' * 100})
        self.assertIn('值' * 100 + '\nNone', ws.wait(lambda m: m['type'] == 'done')['out'])
        self.assertEqual(WS(self.srv.port, b).wait(lambda m: m['type'] == 'live')['data'], {'x': 1})

    def test_runs_in_the_notebooks_folder(self):
        b = self.new('import os\nprint(os.getcwd())')
        self.assertEqual(self.srv.run(b, 1)[0].strip(), self.dir)


@needs('node')
class JavaScript(Base):
    def test_cells(self):
        b = self.new('const a = 6, f = x => x * 7;\nclass P { v() { return f(a); } }\nconsole.log("😀", f(a));', 'console.log(new P().v());\nfoo.bar', 'x x',
                     'const { sep } = require("path");\nconst v = await new Promise(r => setTimeout(() => r(sep), 50));\nconsole.log(v);', 'console.log(v, sep);', lang='javascript')
        self.assertEqual(self.srv.run(b, 1)[0], '😀 42\n')
        self.assertEqual(self.srv.run(b, 1)[1], '')  # again, though `const`
        out, err, _ = self.srv.run(b, 2)
        self.assertEqual(out, '42\n')
        self.assertIn('cell-2.js:2', err)
        self.assertNotIn('kernel.js', err)
        self.assertIn('SyntaxError', self.srv.run(b, 3)[1])
        self.assertEqual(self.srv.run(b, 4)[0], '/\n')

    def test_async_is_waited_for(self):
        b = self.new('async function g() { await new Promise(r => setTimeout(r, 200)); console.log("好"); }\ng()', lang='javascript')
        self.assertEqual(self.srv.run(b, 1)[0], '好\n')

    def test_stop(self):
        b = self.new('var k = 3', 'while (true) {}', 'new Promise(() => setInterval(() => {}, 1000))', 'console.log(k)', lang='javascript')
        ws = WS(self.srv.port, b)
        self.srv.run(b, 1)
        for i in (2, 3):
            self.srv.act(b, f'run:{i}')
            ws.wait(lambda m: m['type'] == 'start' and m['cell'] == i)
            time.sleep(0.5)
            self.srv.act(b, 'stop')
            self.assertIn('已停止', ws.wait(lambda m: m['type'] == 'done' and m['cell'] == i)['out'])
        self.assertEqual(self.srv.run(b, 4)[0], '3\n')

    def test_live_and_events(self):
        b = self.new('leebookLive([1]);\nleebookEvent(9).then(e => console.log(e.k))', lang='javascript')
        ws = WS(self.srv.port, b)
        self.srv.act(b, 'run:1')
        self.assertEqual(ws.wait(lambda m: m['type'] == 'live')['data'], [1])
        ws.send({'k': 7})
        self.assertIn('7', ws.wait(lambda m: m['type'] == 'done')['out'])


@needs('rustc', 'cc')
class Rust(Base):
    def test_cells(self):
        b = self.new('fn sq(x: i64) -> i64 {\n\n    x * x\n}\nlet n = 5;\nprintln!("甲");', 'println!("{}", sq(n))', 'fn sq(x: i64) -> i64 { x + 1 }\nprintln!("{}", sq(n));',
                     'let s: i64 = "a";', '#[derive(Debug)]\nenum E { A, B }\nuse E::*;\nprintln!("{:?} {:?}", A, B); // 尾', 'let v: Vec<i32> = vec![];\nv[0];', lang='rust')
        self.assertEqual(self.srv.run(b, 1)[0], '甲\n')
        self.assertEqual(self.srv.run(b, 2), ('25\n', '', ''))  # not what cell 1 printed
        self.assertEqual(self.srv.run(b, 3)[0], '6\n')
        err = self.srv.run(b, 4)[1]
        self.assertIn('cell:1:14', err)
        self.assertRegex(err, r'(?m)^ *1 \| let s')
        self.srv.act(b, 'del:4')
        self.srv.act(b, 'run:5', wait=1)
        self.assertEqual(outputs(self.srv.notebook(b)['cells'][3])[0], 'A B\n')
        self.srv.act(b, 'run:6', wait=1)
        self.assertIn('panicked at cell:2:2', outputs(self.srv.notebook(b)['cells'][4])[1])

    def test_main_and_live(self):
        b = self.new('fn main() -> Result<(), String> {\n    println!("LEEBOOK_LIVE:{{\\"y\\":2}}");\n    Err("壞".into())\n}', lang='rust')
        ws = WS(self.srv.port, b)
        self.assertEqual(self.srv.run(b, 1), ('', 'Error: "壞"\n', ''))
        self.assertEqual(ws.wait(lambda m: m['type'] == 'live')['data'], {'y': 2})

    def test_stop(self):
        b = self.new('println!("開始"); loop {}', lang='rust')
        ws = WS(self.srv.port, b)
        self.srv.act(b, 'run:1')
        ws.wait(lambda m: m['type'] == 'out')
        self.srv.act(b, 'stop')
        self.assertIn('已停止', ws.wait(lambda m: m['type'] == 'done')['out'])


@needs('lee')
class Lee(Base):
    def test_cells(self):
        b = self.new('def sq (x : Nat) : Nat := x * x\n#eval sq 3', 'def bad : Nat := "x"', '\n#eval sq 4', '\ndef worse : Nat := "x"', 'def main : IO Unit := IO.println "主"', lang='lee')
        self.assertEqual(self.srv.run(b, 1), ('9\n', '', ''))
        self.assertIn('cell:1:18', self.srv.run(b, 2)[1])
        self.assertEqual(self.srv.run(b, 3), ('16\n', '', ''))  # without cell 2, which has an error
        err = self.srv.run(b, 4)[1]
        self.assertIn('cell:2:20', err)
        self.assertRegex(err, r'(?m)^ *2 \| def worse')
        self.assertIn('前面第 2 個', err)
        self.srv.act(b, 'del:4')
        self.srv.act(b, 'run:5', wait=1)
        self.assertEqual(outputs(self.srv.notebook(b)['cells'][3])[0], '主\n')


@needs('lean')
class Lean(Base):
    def test_cells(self):
        b = self.new('open Nat\ndef sq (x : Nat) : Nat := x * x\n#eval sq 3', 'def bad : Nat := "x"', '\n#eval sq 4\n#check succ_le_of_lt', '\ntheorem t : sq 2 = 5 := by decide',
                     'def main : IO Unit := IO.println "主"', lang='lean')
        self.assertEqual(self.srv.run(b, 1)[0], '9\n')
        self.assertIn('cell:1:17', self.srv.run(b, 2)[0])
        out, err, _ = self.srv.run(b, 3)
        self.assertEqual((out.split('\n')[0], err), ('16', ''))
        self.assertIn('succ_le_of_lt', out)
        out, err, _ = self.srv.run(b, 4)
        self.assertIn('cell:2:', out)
        self.assertIn('前面第 2 個', err)
        self.srv.act(b, 'del:4')
        self.srv.act(b, 'run:5', wait=1)
        self.assertEqual(outputs(self.srv.notebook(b)['cells'][3])[0], '主\n')


class Languages(Base):
    def test_magic_and_unknown(self):
        b = self.new('%%python\nprint(1); 1/0', 'x', lang='julia')
        out, err, _ = self.srv.run(b, 1)
        self.assertEqual(out, '1\n')
        self.assertIn('line 2', err)
        self.assertEqual(self.srv.cell(b, 1)['metadata']['leebook_lang'], 'python')
        self.assertIn('不能執行 julia', self.srv.run(b, 2)[1])

    def test_missing_program(self):
        srv = Server(cwd=self.dir, env={'PATH': '/nonexistent', 'HOME': self.dir})
        try:
            b = srv.open(self.write('gone.ipynb', code('1', lang='rust')))
            self.assertIn('找不到 rustc', srv.run(b, 1)[1])
        finally:
            srv.close()


class Safety(Base):
    def post(self, **h):
        return self.srv.ask('POST', f'/api/action?b={self.b}', 'action=run:1', h)[0]

    def setUp(self):
        self.b = self.new('open("ran", "w")')

    def test_other_sites_cannot_run_cells(self):
        me = f'127.0.0.1:{self.srv.port}'
        self.assertEqual(self.post(Origin='https://evil.example'), 403)
        self.assertEqual(self.post(Origin='null'), 403)
        self.assertEqual(self.post(Origin='http://127.0.0.1:1'), 403)
        self.assertEqual(self.post(Host='evil.example', Origin='http://evil.example'), 403)
        self.assertEqual(self.post(**{'Sec-Fetch-Site': 'cross-site'}), 403)
        self.assertEqual(self.srv.ask('GET', '/template/python', None, {'Sec-Fetch-Site': 'cross-site'})[0], 403)
        self.assertEqual(self.srv.ask('GET', '/', None, {'Host': 'evil.example'})[0], 403)
        self.assertEqual(WS(self.srv.port, self.b, 'https://evil.example').status, 403)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'ran')))
        self.assertEqual(self.post(Origin=f'http://{me}'), 200)
        self.assertEqual(self.post(Host='localhost', Origin='http://localhost'), 200)

    def test_html_from_the_file_is_framed(self):
        nb = code('1')
        nb['cells'][0]['outputs'] = [{'output_type': 'display_data', 'metadata': {}, 'data': {'text/html': '<script>steal("x")</script>'}}]
        page = self.srv.ask('GET', '/b/' + self.srv.open(self.write('evil.ipynb', nb)))[2]
        self.assertNotIn('<script>steal', page)
        self.assertNotIn('data-html="&lt;script', page)
        self.assertIn('<iframe class="saved" sandbox="allow-scripts" srcdoc=', page)

    def test_page_of_an_earlier_server(self):
        self.assertEqual(self.srv.ask('POST', '/api/action?b=old-1', 'action=autosave')[0], 410)
        self.assertEqual(self.srv.ask('GET', '/b/old-1')[0], 303)

    def test_odd_requests(self):
        for raw in (b'\r\n\r\n', b'GET /\r\n\r\n', b'\x00\xff' * 50 + b'\r\n\r\n', b'POST /api/action HTTP/1.1\r\nContent-Length: 99999999999\r\n\r\n'):
            s = socket.create_connection(('127.0.0.1', self.srv.port))
            s.sendall(raw)
            s.settimeout(5)
            s.recv(1000)
            s.close()
        idle = socket.create_connection(('127.0.0.1', self.srv.port))  # a browser's spare connection
        self.assertEqual(self.srv.ask('GET', '/health')[2], 'ok')
        idle.close()


class Export(Base):
    def test_html(self):
        nb = code('#@ 說明 <一>\nprint("<svg width=9></svg>")\nprint(1)')
        nb['cells'].insert(0, {'cell_type': 'markdown', 'id': 'm', 'metadata': {}, 'source': '# 第一章 A\n\n$x<y$'})
        b = self.srv.open(self.write('輸出 1.ipynb', nb))
        self.srv.run(b, 2)
        s, h, page = self.srv.ask('GET', f'/export.html?b={b}')
        self.assertIn(quote('輸出 1.html'), h['Content-Disposition'])
        for t in ('<a href="#第一章-a">第一章 A</a>', '<h1 id="第一章-a">', '<li>說明 &lt;一&gt;</li>', '<svg width=9></svg>', '$x&lt;y$', '✓'):
            self.assertIn(t, page)
        self.assertNotIn('/api/action', page)


class Start(unittest.TestCase):
    def test_new_file_port_in_use_and_end(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'new.ipynb')
            srv = Server(p, '--lang', 'python')
            b = srv.open()
            self.assertEqual(srv.run(b, 2)[0], '49\n')
            pid = int(srv.run(b, 2, 'import os\nprint(os.getpid())')[0])
            self.assertTrue(srv.act(b, 'autosave')['saved'])
            self.assertTrue(os.path.exists(p))
            r = subprocess.run([EXE, '--port', str(srv.port)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn('--port', r.stderr)
            self.assertEqual([x for x in os.listdir(os.path.realpath(tempfile.gettempdir())) if x == 'leebook-' + b.split('-')[0]], ['leebook-' + b.split('-')[0]])
            srv.close()
            self.assertEqual(srv.p.returncode, 0)
            self.assertFalse(os.path.exists(os.path.join(tempfile.gettempdir(), 'leebook-' + b.split('-')[0])))
            time.sleep(0.1)
            self.assertRaises(OSError, os.kill, pid, 0)

    def test_arguments(self):
        r = subprocess.run([EXE, '--help'], capture_output=True, text=True)
        self.assertEqual((r.returncode, '--allow-host' in r.stdout), (0, True))
        self.assertEqual(subprocess.run([EXE, '--nonsense'], capture_output=True).returncode, 2)
        with open(os.path.join(ROOT, 'lee.toml')) as f:
            v = re.search(r'version = "(.*)"', f.read()).group(1)
        self.assertEqual(subprocess.run([EXE, '-V'], capture_output=True, text=True).stdout, f'leebook {v}\n')

    def test_idle_sleeps(self):
        srv = Server()
        b = srv.open()
        ws = WS(srv.port, b)
        ticks = lambda: sum(float(x) for x in subprocess.run(['ps', '-o', 'time=', '-p', str(srv.p.pid)], capture_output=True, text=True).stdout.replace('-', ':').split(':')[-1:])
        t = ticks()
        time.sleep(2)
        self.assertLess(ticks() - t, 0.5)
        srv.close()


class Examples(Base):
    """Every example notebook runs from start to end."""
    LANGS = {'python': 'python3', 'javascript': 'node', 'rust': 'rustc', 'lee': 'lee', 'lean': 'lean'}

    def check(self, name):
        with open(os.path.join(ROOT, 'examples', name), encoding='utf-8') as f:
            nb = json.load(f)
        langs = {c['metadata'].get('leebook_lang', nb['metadata']['kernelspec']['language']) for c in nb['cells'] if c['cell_type'] == 'code'}
        gone = [l for l in langs if not shutil.which(self.LANGS[l])]
        if gone:
            self.skipTest('not installed: ' + ', '.join(gone))
        b = self.srv.open(self.write(name, nb))
        self.srv.act(b, 'runall', wait=1)
        page = self.srv.ask('GET', f'/b/{b}')[2]
        for c in self.srv.notebook(b)['cells']:
            if c['cell_type'] == 'code':
                self.assertEqual(outputs(c)[1], '', c['source'])
                self.assertIsNotNone(c['execution_count'])
        self.assertNotIn('ms ✗', page)
        return [outputs(c)[0] for c in self.srv.notebook(b)['cells'] if c['cell_type'] == 'code']

    def test_demo(self): self.assertEqual(self.check('demo.ipynb'), ['25\n'])
    def test_javascript(self): self.assertIn('[ 1, 4, 9 ]', self.check('javascript.ipynb')[-1])
    def test_lean(self): self.assertIn('5050', ''.join(self.check('lean.ipynb')))
    def test_lee(self): self.assertEqual(self.check('lee.ipynb')[0], '49\n')
    def test_live(self): self.assertEqual(self.check('live.ipynb')[-1], 'done\n')
    def test_mixed(self): self.assertEqual(self.check('mixed.ipynb'), ['25\n'] * 4)
    def test_python(self): self.assertIn('ana: 90', self.check('python.ipynb')[-1])
    def test_rust(self): self.assertIn('Ok(42)', self.check('rust.ipynb')[-1])


if __name__ == '__main__':
    unittest.main(verbosity=2)
