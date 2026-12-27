#!/usr/bin/env python3
"""Uses the page in a real Chromium: `CHROMIUM=/path/to/chromium python3 tests/browser.py`.
Needs `pip install playwright`. Pictures go to $SHOTS when it is set."""
import json, os, sys, time, unittest
from playwright.sync_api import sync_playwright, expect
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e import Base, code, ROOT, outputs

SHOTS = os.environ.get('SHOTS')


class Page(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get('CHROMIUM'), args=['--no-sandbox'])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        super().tearDownClass()

    def show(self, nb, name=None):
        p = self.write((name or self.id()) + '.ipynb', nb)
        self.page = self.browser.new_page(viewport={'width': 1100, 'height': 800})
        self.errors = []
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))
        self.page.route('https://cdn.jsdelivr.net/**', lambda r: r.abort())
        self.b = self.srv.open(p)
        self.page.goto(f'http://127.0.0.1:{self.srv.port}/b/{self.b}')
        self.page.wait_for_function('ws && ws.readyState === 1')
        return self.page

    def tearDown(self):
        if SHOTS:
            self.page.screenshot(path=os.path.join(SHOTS, self.id().split('.')[-1] + '.png'), full_page=True)
        self.assertEqual(self.errors, [])
        self.page.close()

    def test_run_type_and_save(self):
        p = self.show(code('import time\nprint("先")\ntime.sleep(1.5)\nprint("後")', 'print(2)'))
        p.click('#src-1')
        p.keyboard.press('Shift+Enter')
        expect(p.locator('#cell-1')).to_have_class('cell busy')
        expect(p.locator('#out-1 pre')).to_have_text('先\n')
        self.assertEqual(p.evaluate('document.activeElement.id'), 'src-2')
        p.keyboard.press('ControlOrMeta+a')
        p.keyboard.type('print("\\\\alpha')
        p.keyboard.press('Tab')
        p.keyboard.type('")')
        expect(p.locator('#out-1 pre')).to_have_text('先\n後\n')
        expect(p.locator('#st-1')).to_contain_text('✓')
        self.assertEqual(p.input_value('#src-2'), 'print("\\α")')
        expect(p.locator('#nb-saved')).to_have_text('已自動儲存', timeout=6000)
        self.assertEqual(outputs(self.srv.cell(self.b, 1))[0], '先\n後\n')
        self.assertEqual(''.join(self.srv.cell(self.b, 2)['source']), 'print("\\α")')
        p.keyboard.press('ControlOrMeta+s')
        expect(p.locator('#nb-msg')).to_contain_text('已儲存')

    def test_stop_button(self):
        p = self.show(code('while True: pass', 'print(1)'))
        p.click('text=全部執行')
        expect(p.locator('#cell-1')).to_have_class('cell busy')
        time.sleep(0.3)
        p.click('text=停止')
        expect(p.locator('#out-1')).to_contain_text('KeyboardInterrupt')
        expect(p.locator('#cell-2')).to_have_class('cell')

    def test_edit_cells(self):
        nb = code('a')
        nb['cells'].insert(0, {'cell_type': 'markdown', 'id': 'm', 'metadata': {}, 'source': '# 標題\n\n- 一'})
        p = self.show(nb)
        p.dblclick('#pv-1')
        p.fill('#src-1', '## 改過 **粗**')
        p.click('#cell-1 >> text=編輯/預覽')
        expect(p.locator('#pv-1 h2 strong')).to_have_text('粗')
        p.click('#cell-1 [data-act^=addcode]')
        p.fill('#src-3', 'x = 1  #@ 解說一\n')
        p.click('#src-3')
        expect(p.locator('#explain-3 li')).to_have_text('解說一')
        p.click('#cell-3 [data-act^=down]')
        p.on('dialog', lambda d: d.accept())
        p.click('#cell-2 [data-act^=del]')
        expect(p.locator('.cell')).to_have_count(2)
        p.fill('#nb-search', 'X = 1')
        self.assertIn('solid', p.eval_on_selector('#cell-3', 'e => e.style.outline'))
        self.assertEqual([''.join(c['source']) for c in self.srv.notebook(self.b)['cells']][0], '## 改過 **粗**')

    def test_typing_while_cells_change(self):
        p = self.show(code('a', 'b'))
        p.evaluate("""() => { const f = window.fetch; window.fetch = async (...a) => { const r = await f(...a); await new Promise(d => setTimeout(d, 400)); return r; }; }""")
        p.click('#cell-1 [data-act^=addcode]')
        p.fill('#src-2', '打字中')
        expect(p.locator('.cell')).to_have_count(3)
        self.assertEqual(p.input_value('#src-2'), '打字中')

    def test_two_tabs_keep_each_others_text(self):
        p = self.show(code('a', 'b'))
        q = self.browser.new_page()
        q.goto(p.url)
        p.fill('#src-1', '甲')
        expect(p.locator('#nb-saved')).to_have_text('已自動儲存', timeout=6000)
        q.fill('#src-2', '乙')
        q.select_option('select[name=lang_2]', 'rust')
        expect(q.locator('#nb-saved')).to_have_text('已自動儲存', timeout=6000)
        q.close()
        cells = self.srv.notebook(self.b)['cells']
        self.assertEqual([c['source'] for c in cells], [['甲'], ['乙']])
        self.assertEqual(cells[1]['metadata'], {'leebook_lang': 'rust'})

    def test_leaving_right_after_typing(self):
        p = self.show(code('a'))
        p.unroute_all()  # a request that is looked at goes down with its page
        p.fill('#src-1', '剛打的')
        p.goto('about:blank')
        time.sleep(0.5)
        self.assertEqual(self.srv.cell(self.b, 1)['source'], ['剛打的'])

    def test_live_canvas_slider_and_scripts(self):
        with open(os.path.join(ROOT, 'examples', 'live.ipynb'), encoding='utf-8') as f:
            nb = json.load(f)
        nb['cells'][2]['source'] = 'leebook_live({"x": 100, "y": 100, "c": "#00ff00"})\nleebook_slider("s", 0, 10)\n'
        nb['cells'].append(dict(nb['cells'][2], id='z', source='print(leebook_event(20))'))
        p = self.show(nb)
        p.click('text=全部執行')
        expect(p.locator('#out-3 input[type=range]')).to_be_visible()
        expect(p.locator('#cell-4')).to_have_class('cell busy')
        self.assertEqual(p.evaluate("[...document.getElementById('cv').getContext('2d').getImageData(100, 100, 1, 1).data]"), [0, 255, 0, 255])
        p.fill('#out-3 input[type=range]', '7')
        expect(p.locator('#out-4')).to_contain_text("{'slider': 's', 'value': 7}")
        p.reload()  # the canvas comes back with the last frame
        p.wait_for_function("document.getElementById('cv') && document.getElementById('cv').getContext('2d').getImageData(100, 100, 1, 1).data[1] === 255")

    def test_html_of_a_file_cannot_reach_the_page(self):
        nb = code('1')
        nb['cells'][0]['outputs'] = [{'output_type': 'display_data', 'metadata': {}, 'data': {'text/html':
            '<p id=k style="height:300px">好</p><script>try{parent.document.title="pwned"}catch(e){k.textContent="blocked"}'
            'fetch("http://127.0.0.1:%d/api/action?b=x",{method:"POST"}).catch(()=>{})</script>' % self.srv.port}}]
        p = self.show(nb)
        expect(p.frame_locator('iframe.saved').locator('#k')).to_have_text('blocked')
        p.wait_for_function("document.querySelector('iframe.saved').offsetHeight > 250")
        self.assertNotEqual(p.title(), 'pwned')

    def test_folder_page(self):
        p = self.show(code('1'), 'folder')
        p.click('text=目錄')
        p.click('text=folder.ipynb')
        expect(p.locator('#src-1')).to_have_value('1')
        p.click('text=功能表')
        p.click('text=範本 Rust')
        expect(p.locator('#src-2')).to_contain_text('fn square')

    def test_rust_example(self):
        with open(os.path.join(ROOT, 'examples', 'rust.ipynb'), encoding='utf-8') as f:
            p = self.show(json.load(f), 'rust')
        p.click('text=全部執行')
        expect(p.locator('#nb-main')).to_contain_text('area = 3.14', timeout=20000)


if __name__ == '__main__':
    unittest.main(verbosity=2)
