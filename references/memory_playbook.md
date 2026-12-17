# 團檔與續跑

## 寫入節流與合併原則

**不要普通對話或未改變狀態的閒聊每輪都寫 `memory.py`**。同一節點若有多筆順序寫入（例如 `table.py act` 後補寫 `table.py note`，或幕末合併寫入 `memory.py record` 與 `clock`），**一律用 `&&` 串接為單次 shell 呼叫順序執行**（禁止並行寫同一團檔，也避免拆成多次工具往返造成延遲）。

1. 依 `telegram.md` 開團，名詞換皮與公開進度分開存放。公開紀錄只含所有人都知道的事，GM 真相寫入 `keeper`。
2. 正式團每次行動使用 `table.py` 完成結算和自動存檔，不得用 `entity --status` 手寫 AP、心防、籌碼或壓力。隱密位置和待續問題用 `player`（僅在有新進展或待答問題時寫入，無變化不重複寫）。證物與筆記的接收範圍獨立於公開線索表。
3. 集合後用 `memory.py record --visibility public` 記錄當庭陳述並視需要以 `clock` 推進幕數，公開摘要不列幕後數值、位置與推論。完整團檔、快照和離線 Markdown 含秘密，僅供主持人保管。
4. 散團或明確要求存檔時再另建 `snapshot`。離線 GM 可用 `recall --keeper`，Telegram 使用 `recall` 和 `table.py view`，無狀態變化不重複寫快照。先處理未決代價。舊文字存檔不會自動推算角色數值，請先確認再綁定。
