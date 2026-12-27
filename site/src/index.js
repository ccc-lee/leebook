// leebook 的介紹頁，可以部署到 leecloud、rucloud 或 Cloudflare Workers。
// Worker 不能啟動 Python、Lean 這些程式，所以筆記本只在自己的電腦上執行。
const html = `<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>leebook — 多語言 ipynb 筆記本</title>
<style>body{font-family:system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 20px;line-height:1.7}
code{background:#f3f4f6;padding:2px 6px;border-radius:4px}pre{background:#111827;color:#e5e7eb;padding:16px;border-radius:8px;overflow:auto}</style>
</head><body>
<h1>leebook</h1>
<p>在自己的電腦上開啟、編輯、執行 <code>.ipynb</code>，一份筆記本可以混用 Lean、Python、Rust、JavaScript 與 Lee。
伺服器用 <a href="https://github.com/ccc-lee/lee">Lee</a> 語言寫成。</p>
<h2>安裝</h2>
<pre>cargo install lee
git clone https://github.com/ccc-lee/leebook && cd leebook
lee build
build/leebook examples        # 瀏覽器開 http://127.0.0.1:8766/</pre>
<p>說明與原始碼：<a href="https://github.com/ccc-lee/leebook">github.com/ccc-lee/leebook</a></p>
</body></html>`;

export default {
  async fetch() {
    return new Response(html, { headers: { 'content-type': 'text/html; charset=utf-8' } });
  },
};
