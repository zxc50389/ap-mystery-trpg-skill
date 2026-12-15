# v2 長團記憶與多方秘密隔離手冊

使用 `scripts/memory.py` 維護跨會話高階劇本殺長團，核心在於嚴格區分 `public`（公開劇情）與 `keeper`（GM 真相、各 HO 私密行動與暗記壓力計）。

## 記憶寫入時機
1. **開團初始化**：`init` 建立團檔，並以 `record --visibility keeper` 寫入本劇本的「名詞換皮對照表」（壓力計、心防、集合地名稱），確保續團時稱呼一致。
2. **每幕 4 AP 各自探索後**：以 `record --visibility keeper` 記錄各角色去向、毀證／栽贓與 2D6 破綻；以 `entity` 更新各 HO 的 `AP / 心防 / 剩餘籌碼 / 暗記壓力計`；以 `clue` 標記線索歸屬與存毀狀態。
3. **強制集合結束後**：以 `record --visibility public` 記下當庭呈遞的鐵證與權威方裁決；以 `clock` 推進四幕倒數。
4. **存檔與續團**：散團執行 `snapshot` 匯出 `.apmsave.json`；續團一律先執行 `recall --keeper`，但只向玩家唸出 `public` 摘要。
