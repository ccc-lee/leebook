# leebook's Python kernel. Reads one JSON object a line from standard input
# ({"run": source, "cell": id} or {"event": value, "n": k}); answers on
# descriptor 3. What a cell prints goes to standard output and error as is.
import ast, base64, html, io, json, linecache, os, signal, sys, time, traceback, types

_ctl = os.fdopen(3, 'w', encoding='utf-8')
os.set_inheritable(3, False)
_in = os.fdopen(os.dup(0), 'r', encoding='utf-8')
_null = os.open(os.devnull, os.O_RDONLY)
os.dup2(_null, 0)
sys.stdin = io.StringIO('')
sys.stdout.reconfigure(encoding='utf-8', errors='replace', write_through=True)
sys.stderr.reconfigure(encoding='utf-8', errors='replace', write_through=True)
sys.path[0] = ''
_START, _END = '<!--leebook-html:start-->', '<!--leebook-html:end-->'
_asked = 0


def _tell(o):
    _ctl.write(json.dumps(o) + '\n')
    _ctl.flush()


def leebook_html(s):
    """Shows HTML or SVG."""
    print(f'{_START}{s}{_END}')


def leebook_live(obj):
    """Sends a frame to the page's leebookLive(id, draw)."""
    _tell({'live': obj})


def leebook_event(wait=30):
    """The next thing the page sent with leebookSend, or None after `wait` seconds."""
    global _asked
    _asked += 1
    _tell({'event': wait, 'n': _asked})
    while True:
        line = _in.readline()
        if not line:
            raise EOFError('leebook has gone')
        m = json.loads(line)
        if m.get('n') == _asked:
            return m['event']


def leebook_slider(name, lo, hi, value=None, step=1):
    """A slider; moving it sends {'slider': name, 'value': v} (see leebook_event)."""
    v = lo if value is None else value
    n = html.escape(str(name))
    leebook_html(
        f'<label>{n} <input type="range" min="{lo}" max="{hi}" step="{step}" value="{v}" data-name="{n}" '
        'oninput="this.nextElementSibling.textContent=this.value;'
        'leebookSend(null,{slider:this.dataset.name,value:Number(this.value)})">'
        f' <span>{v}</span></label>')
    return v


def leebook_table(rows, header=None):
    """A table from rows of values."""
    row = lambda tag, cs: '<tr>' + ''.join(f'<{tag}>{html.escape(str(c))}</{tag}>' for c in cs) + '</tr>'
    leebook_html('<table class="nb-table">' + (row('th', header) if header else '')
                 + ''.join(row('td', r) for r in rows) + '</table>')


def leebook_plot(xs, ys, w=480, h=300):
    """A line through the points."""
    xs, ys = list(xs), list(ys)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    sx = lambda x: 45 + (x - x0) / ((x1 - x0) or 1) * (w - 60)
    sy = lambda y: h - 25 - (y - y0) / ((y1 - y0) or 1) * (h - 40)
    pts = ' '.join(f'{sx(x):.1f},{sy(y):.1f}' for x, y in zip(xs, ys))
    label = lambda x, y, a, t: f'<text x="{x}" y="{y}" text-anchor="{a}" font-size="11" fill="#666">{t:.4g}</text>'
    leebook_html(
        f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
        f'<path d="M45 {h - 25}H{w - 15}M45 {h - 25}V15" stroke="#bbb" fill="none"/>'
        f'<polyline fill="none" stroke="steelblue" stroke-width="2" points="{pts}"/>'
        + label(45, h - 8, 'start', x0) + label(w - 15, h - 8, 'end', x1)
        + label(41, h - 25, 'end', y0) + label(41, 20, 'end', y1) + '</svg>')


def display(*objs):
    """Shows values the way a notebook does."""
    for o in objs:
        for name in ('_repr_html_', '_repr_svg_'):
            f = None if isinstance(o, type) else getattr(o, name, None)
            s = f() if callable(f) else None
            if s:
                leebook_html(s)
                break
        else:
            print(repr(o))


def _figures():
    """Shows and closes the figures that matplotlib has open."""
    plt = sys.modules.get('matplotlib.pyplot')
    for n in (plt.get_fignums() if plt else []):
        b = io.BytesIO()
        plt.figure(n).savefig(b, format='png', bbox_inches='tight')
        leebook_html(f'<img src="data:image/png;base64,{base64.b64encode(b.getvalue()).decode()}">')
        plt.close(n)


_main = types.ModuleType('__main__')
sys.modules['__main__'] = _main
_g = _main.__dict__
for _f in (leebook_html, leebook_live, leebook_event, leebook_slider, leebook_table, leebook_plot):
    _g[_f.__name__] = _f
    _g[_f.__name__.replace('leebook_', 'rubook_')] = _f  # rubook's notebooks
_g['display'] = display


def _run(src, cell):
    name = f'<cell {cell}>'
    linecache.cache[name] = (len(src), None, [l + '\n' for l in src.split('\n')], name)
    try:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        tree = ast.parse(src, name)
        last = None
        if tree.body and isinstance(tree.body[-1], ast.Expr) and not src.rstrip().endswith(';'):
            last = ast.Expression(tree.body.pop().value)
        exec(compile(tree, name, 'exec'), _g)
        if last is not None:
            v = eval(compile(last, name, 'eval'), _g)
            if v is not None:
                _g['_'] = v
                display(v)
        _figures()
        return True
    except SystemExit as e:
        return e.code in (None, 0)
    except BaseException as e:
        tb = e.__traceback__
        while tb and tb.tb_frame.f_code.co_filename == __file__:
            tb = tb.tb_next
        traceback.print_exception(type(e), e, tb)
        return False
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)


signal.signal(signal.SIGINT, signal.SIG_IGN)
while True:
    _line = _in.readline()
    if not _line:
        break
    _m = json.loads(_line)
    if 'run' in _m:
        _ok = _run(_m['run'], _m['cell'])
        for _s in (sys.stdout, sys.stderr):
            try:
                _s.flush()
            except Exception:
                pass
        _tell({'done': _ok})
