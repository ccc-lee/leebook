# leebook 對 Lee 的需求

用 Lee 2.19.0 寫 leebook 時遇到的限制與做法。都有辦法繞開，leebook 用釋出的 Lee（2.18 以上）就能編譯。

發現一個錯誤，已送 [ccc-lee/lee#3](https://github.com/ccc-lee/lee/pull/3)：macOS 的檔名不分大小寫，`import Markdown` 會找到 `markdown.lee`。leebook 的測試檔換了名字，不必等它合併。

| 需要什麼 | 現在怎麼做 |
|---|---|
| 邊執行邊讀輸出的子行程（`IO.Process` 要等程式結束才給輸出） | C：`fork`、`exec`、管線、訊號 |
| 同時等很多個 socket、管線與計時器（`Thread.runServer` 閒置時每毫秒醒來一次） | 沿用 `Std.Thread` 的 `Fiber`，自己寫排程迴圈，睡在 C 的 `poll` |
| `Utf8.decodeLossy` 處理大塊資料：5 MB 約 5 秒 | 輸出在 C 轉成合法的 UTF-8，用字串傳給 Lee |
| 像 Rust `include_str!` 那樣把檔案放進執行檔 | `tools/embed.sh` 產生 `native/web.h` |
| `where` 裡的函式看不到外層的參數 | 拆成最上層的函式，把參數傳進去 |
| `let x ← match ← e with`、`if … then ← e` 不能這樣寫 | 先用一個 `let` 取出值 |
| 編譯後的程式輸出到管線時，標準輸出要等緩衝區滿才送出，也沒有 `flush` | 在等待之前由 C 呼叫 `fflush` |
