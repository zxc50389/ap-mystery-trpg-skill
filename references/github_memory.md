# GitHub 私有倉庫團檔同步（可選）

因高階劇本殺團檔內含完整幕後真相與各角色致命秘密，**建議僅使用獨立私有 GitHub 倉庫**（如 `yourname/AP-Mystery-Saves`），將存檔置於 `ap-mystery-saves` 分支。

```bash
python3 scripts/github_memory.py init --repo yourname/AP-Mystery-Saves
python3 scripts/github_memory.py push --name "<團名>" --include-keeper
python3 scripts/github_memory.py pull --name "<團名>"
```

僅在使用者明確授權目標倉庫與上傳範圍後才執行 `push`；日常存檔請使用本地 `scripts/memory.py snapshot`。
