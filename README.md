# leebook

在自己的電腦上開啟、編輯、執行 `.ipynb` 筆記本，一份筆記本可以混用 Lean、Python、Rust、JavaScript 與 Lee。伺服器用 [Lee](https://github.com/ccc-lee/lee) 語言寫成，是 [rubook](https://github.com/ccc-claude-opus/rubook)（Rust 版）的 Lee 版。

## 安裝

需要 Lee 2.18 以上與 C 編譯器，Linux 或 macOS。

```sh
cargo install lee
git clone https://github.com/ccc-lee/leebook
cd leebook
lee build                      # 產生 build/leebook
build/leebook examples         # 瀏覽器開 http://127.0.0.1:8766/
```

`build/leebook` 是單一執行檔，可以複製到任何地方。各語言只有在執行該語言的 cell 時才需要：`python3`、`node`（18 以上）、`rustc`、`lean`、`lee`。

```sh
leebook                        # 新筆記本
leebook 筆記.ipynb             # 開檔；檔案不存在就建立
leebook 資料夾                 # 從目錄頁點選
leebook --port 9000 --lang python
leebook --help
```

也可以用 Docker（不含 Lean）：`docker compose up --build`。

## 各語言怎麼執行

- **Python、JavaScript**：每份筆記本各有一個常駐程式，變數一直保留。Python 最後一行的值會顯示出來，matplotlib 的圖也會；JavaScript 最外層可以用 `await`。
- **Rust**：每個 cell 接在前面的 cell 之後，看得到前面的函數與變數，也可以重新定義。前面的 cell 會重新執行，但只顯示這一格的輸出。
- **Lee**：前面的 cell 加上這一格交給 `lee run`，只執行這一格的 `#eval` 與 `main`。
- **Lean**：每個 cell 編譯成一個模組，沒改過的不會重編。裝了 [rupm](https://github.com/ccc-claude-opus/rupm) 時，它註冊的模組可以直接 `import`。

前面有錯的 Lean 或 Lee cell 會先略過，並在訊息裡說明。錯誤訊息的行號都是 cell 裡的行號。

語言在 cell 上方的選單選，或在第一行寫 `%%python`、`%%rust` 等。第一行寫 `-- leebook: noexec` 的 cell 只供閱讀，不會執行。

## 功能

- **執行**：Shift+Enter 執行並跳到下一格，Ctrl+Enter 執行；輸出邊跑邊顯示；「■ 停止」中斷，Python 與 JavaScript 的變數還在。
- **儲存**：編輯後自動儲存，Ctrl+S 立刻儲存；第一次寫入前把原檔備份成 `.bak`。leebook 不認得的 metadata、附件與輸出會照原樣寫回。
- **解說**：在程式碼行尾或上一行寫 `--@`、`#@` 或 `//@` 加上說明，點程式碼就會整理成整段解說。
- **Markdown**：標題、清單、表格、程式碼、圖片，以及 KaTeX 數學式與 Mermaid 圖（從 CDN 載入，離線時顯示原始碼）。
- **編輯**：搜尋、摺疊、上下移動；`\alpha` 加 Tab 輸入 α；改過某一格之後，下面可能過時的 cell 會變淡。
- **匯出**：功能表可匯出 `.ipynb` 或單檔 HTML，看的人不用裝 leebook。

### HTML、圖表與 live canvas

任何語言印出 `<svg …>…</svg>`，或放在 `<!--leebook-html:start-->` 與 `<!--leebook-html:end-->` 之間的 HTML，都會直接顯示。

| Python | JavaScript | 作用 |
|---|---|---|
| `leebook_live(obj)` | `leebookLive(obj)` | 送一格畫面給頁面 |
| `leebook_event(秒)` | `await leebookEvent(秒)` | 等頁面送來的事件，逾時得到 `None`／`null` |
| `leebook_html(s)` | `leebookHtml(s)` | 顯示 HTML |
| `leebook_slider(名稱, 最小, 最大)`、`leebook_table(列)`、`leebook_plot(xs, ys)` | | 滑桿、表格、折線圖 |

頁面這一端，cell 印出的 HTML 裡用 `leebookLive('canvas 的 id', (ctx, d, cv) => { … })` 畫每一格，`leebookSend(null, obj)` 送事件給 cell。範例見 `examples/live.ipynb`。其他語言印一行 `LEEBOOK_LIVE:` 加 JSON 也能送畫面。

rubook 的筆記本不用改：`rubook_live`、`rubookLive` 等名稱與 `rubook-html` 標記一樣有效。

## 安全

cell 裡的程式會真的在你的電腦上執行。leebook 預設只聽 127.0.0.1，並拒絕其他網站送來的要求。檔案裡原本存的 HTML 輸出，在重新執行之前會放在碰不到 leebook 的框架裡。別人給的筆記本，請先看過再執行。

`--host 0.0.0.0` 會讓連得到這台電腦的人都能執行程式，而且沒有密碼。放在反向代理後面時，用 `--allow-host 名稱` 告訴 leebook 它的網域。

## 開發

```sh
lee check                      # 型別檢查
sh tools/embed.sh              # 改過 web/ 之後，更新 native/web.h
lee build && lee test          # 編譯、單元測試
python3 tests/e2e.py           # 實際開起來用一遍，也跑完所有範例
python3 tests/browser.py       # 在 Chromium 裡操作（需要 playwright）
```

| 檔案 | 內容 |
|---|---|
| `src/Notebook.lee`、`Markdown.lee`、`Page.lee` | ipynb、Markdown、網頁 |
| `src/Lang.lee`、`Kernel.lee` | 把 cell 變成程式並執行 |
| `src/Book.lee`、`Server.lee`、`Main.lee` | 開著的筆記本、HTTP 與 WebSocket、命令列 |
| `src/Sys.lee`、`native/leebook.c` | 排程與系統呼叫 |
| `web/` | 瀏覽器端，以及 Python、Node 的常駐程式 |
| `site/` | 介紹頁（Worker） |

設計見 [doc/roadmap.md](doc/roadmap.md)，對 Lee 的需求見 [doc/lee-needs.md](doc/lee-needs.md)。

授權：MIT。瀏覽器端與範例改自 rubook，原授權見 [LICENSE-rubook](LICENSE-rubook)。
