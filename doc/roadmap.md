# leebook roadmap

leebook 是 [rubook](https://github.com/ccc-claude-opus/rubook) 的 Lee 語言版：在自己的電腦上開啟、編輯、執行 `.ipynb` 筆記本，cell 可以混用 Lean、Python、Rust、JavaScript、Lee。

## 設計

- **D1 伺服器用 Lee 寫。** HTTP、WebSocket、ipynb 讀寫、Markdown、頁面、各語言的執行方式都在 `src/*.lee`。瀏覽器端是 JavaScript 與 CSS（`web/`），Python 與 Node 的常駐程式各是一小段該語言的程式（`web/kernel.py`、`web/kernel.js`）。
- **D2 C 只做系統呼叫。** Lee 2.19 的標準函式庫還不能啟動「常駐、可以邊跑邊讀輸出」的子行程，也不能同時等很多個檔案描述子，所以 `native/leebook.c` 補上：`poll`、socket、`fork`/`exec`、訊號、暫存目錄。只用 POSIX，Linux 與 macOS 共用同一份，不需要別的函式庫。
- **D3 一個執行緒，很多條工作。** 用 `Std.Thread` 的協作式執行緒，換掉它的排程迴圈：所有工作都在等的時候睡在 `poll` 裡，閒置時不耗 CPU。
- **D4 輸出走標準輸出，控制走另一條管線。** Python 與 Node 的常駐程式用第 3 號描述子傳「執行完了」、live canvas 的畫面與事件，cell 印什麼都不會弄亂協定。
- **D5 每份筆記本各自獨立。** 同時開很多份，各有自己的分頁、kernel 與畫面。
- **D6 只服務自己的瀏覽器。** 預設只聽 127.0.0.1；檢查 `Host` 與 `Origin`，別的網站不能叫它執行程式。檔案裡存的 HTML 輸出在重新執行之前，放在沒有權限的 iframe 裡。
- **D7 不弄丟檔案內容。** 沒有重新執行的 cell 照原樣寫回輸出與 metadata；第一次寫入前備份成 `.bak`。

## 版本

- **v0.1** 伺服器、開啟與儲存 ipynb、目錄頁、Markdown、Python cell
- **v0.2** JavaScript、Rust、Lee、Lean cell；`%%python` 切換語言
- **v0.3** 執行中的輸出、停止、自動儲存、搜尋、快捷鍵、整段解說
- **v0.4** live canvas 雙向、`leebook_slider`、`leebook_table`、`leebook_plot`
- **v0.5** 匯出 ipynb 與靜態 HTML、Docker、展示站、CI（Linux 與 macOS）
