#!/usr/bin/env python3
"""
COC 跑團記憶工具。

v2 記憶以 JSON 為源資料，Markdown 和 .apmsave.json 為匯出物。指令碼只負責
結構化儲存、渲染和校驗；劇情摘要由 Keeper/Agent 在關鍵節點寫入。
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - unavailable on Windows
    fcntl = None

try:
    import msvcrt
except ImportError:  # pragma: no cover - unavailable on POSIX
    msvcrt = None


ROOT = Path(__file__).resolve().parents[1]
LEGACY_SCENARIOS_DIR = ROOT / "scenarios"
LEGACY_SAVES_DIR = ROOT / "saves"
DATA_ENV = "AP_MYSTERY_DATA_DIR"
SAVE_FORMAT = "ap-mystery-trpg-skill-save"
SAVE_VERSION = 2
SCHEMA_VERSION = 2


RECORD_KINDS = ("scene", "clue", "status", "npc", "roll", "san", "clock", "decision", "note")
VISIBILITIES = ("public", "keeper")
ENTITY_TYPES = ("investigator", "npc", "location", "item")
THREAD_TYPES = ("open-question", "foreshadowing", "unresolved", "delayed-san", "hidden-roll")
THREAD_BUCKETS = {
    "open-question": "open_questions",
    "foreshadowing": "foreshadowing",
    "unresolved": "unresolved",
    "delayed-san": "delayed_san",
    "hidden-roll": "hidden_rolls",
}


EMPTY_MEMORY = {
    "schema_version": SCHEMA_VERSION,
    "meta": {
        "campaign": "",
        "era": "",
        "boundaries": "",
        "keeper_style": "",
        "player_characters": "",
        "created_at": "",
        "updated_at": "",
        "last_snapshot_at": "",
        "last_save_at": "",
    },
    "current": {
        "time": "",
        "location": "",
        "scene": "",
        "companions": "",
        "public_hook": "",
        "next_hook": "",
    },
    "journal": [],
    "state": {
        "investigators": {},
        "npcs": {},
        "locations": {},
        "items": {},
    },
    "clues": {},
    "threads": {
        "open_questions": {},
        "foreshadowing": {},
        "unresolved": {},
        "delayed_san": {},
        "hidden_rolls": {},
    },
    "clocks": {},
    "summaries": {
        "updated_at": "",
        "public": "",
        "keeper": "",
        "scene": "",
    },
}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def slugify(name):
    slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", name.strip(), flags=re.UNICODE)
    slug = re.sub(r"_+", "_", slug).strip("_")
    return slug or "campaign"


def default_data_dir(platform=None, environ=None, home=None):
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    if platform.startswith("win"):
        appdata = environ.get("APPDATA")
        if appdata:
            return Path(appdata).expanduser() / "ap-mystery-trpg-skill"
        userprofile = environ.get("USERPROFILE")
        if userprofile:
            return Path(userprofile).expanduser() / ".codex" / "data" / "ap-mystery-trpg-skill"
    return home / ".codex" / "data" / "ap-mystery-trpg-skill"


def telegram_context():
    path = Path(os.environ.get("AP_MYSTERY_WORKSPACE") or Path.cwd()) / ".bridge-trpg.json"
    if not path.exists():
        if os.environ.get("AP_MYSTERY_WORKSPACE"):
            raise SystemExit("缺少有效 Telegram 回合")
        return None
    ctx = json.loads(path.read_text(encoding="utf-8"))
    if str(ctx["chat_id"]) != path.parent.name:
        raise SystemExit("聊天室目錄不符")
    return ctx


def resolve_data_dir(args=None):
    if telegram_context():
        root = Path(os.environ.get("AP_MYSTERY_WORKSPACE") or Path.cwd()) / "trpg"
        if root.resolve() != root or getattr(args, "data_dir", None):
            raise SystemExit("Telegram 團檔目錄不可覆寫")
        for part in ("scenarios", "saves"):
            if (root / part).is_symlink():
                raise SystemExit("團檔子目錄不可為連結")
        return root
    raw = getattr(args, "data_dir", None) if args is not None else None
    if raw:
        return Path(raw).expanduser()
    env_value = os.environ.get(DATA_ENV)
    if env_value:
        return Path(env_value).expanduser()
    return default_data_dir()


def scenarios_dir(data_dir):
    return Path(data_dir) / "scenarios"


def saves_dir(data_dir):
    return Path(data_dir) / "saves"


def memory_paths(data_dir, name):
    slug = slugify(name)
    base = scenarios_dir(data_dir)
    return base / f"{slug}_memory.json", base / f"{slug}_memory.md"


def default_save_path(data_dir, name):
    slug = slugify(name)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return saves_dir(data_dir) / f"{slug}_{stamp}.apmsave.json"


def resolve_user_path(data_dir, path):
    output_path = Path(path).expanduser()
    if telegram_context() and not (Path(data_dir) / output_path).resolve().is_relative_to(Path(data_dir).resolve()):
        raise SystemExit("存檔路徑超出聊天目錄")
    if output_path.is_absolute():
        return output_path
    return Path(data_dir) / output_path


class MemoryLock:
    def __init__(self, data_dir, name):
        self.path = scenarios_dir(data_dir) / f".{slugify(name)}_memory.lock"
        self.handle = None
        self.mode = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+", encoding="utf-8")
        if fcntl:
            fcntl.flock(self.handle, fcntl.LOCK_EX)
            self.mode = "fcntl"
        elif msvcrt:
            self.handle.seek(0)
            if not self.handle.read(1):
                self.handle.write("0")
                self.handle.flush()
            self.handle.seek(0)
            msvcrt.locking(self.handle.fileno(), msvcrt.LK_LOCK, 1)
            self.mode = "msvcrt"
        else:
            print("警告: 當前平臺沒有可用檔案鎖，記憶寫入不會互斥。", file=sys.stderr)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.handle:
            if self.mode == "fcntl":
                fcntl.flock(self.handle, fcntl.LOCK_UN)
            elif self.mode == "msvcrt":
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            self.handle.close()


def merge_defaults(default, value):
    if isinstance(default, dict):
        result = deepcopy(default)
        if isinstance(value, dict):
            for key, item in value.items():
                result[key] = merge_defaults(default.get(key), item)
        return result
    return deepcopy(value) if value is not None else deepcopy(default)


def normalize_memory(memory):
    if not isinstance(memory, dict):
        raise SystemExit("記憶內容必須是 JSON 物件。")
    if memory.get("schema_version") != SCHEMA_VERSION:
        raise SystemExit("此檔案不是 v2 記憶。舊 v1 記憶請先用 archive-legacy 歸檔後重新建團。")
    for key, default in EMPTY_MEMORY.items():
        if key in memory and isinstance(default, (dict, list)) and not isinstance(memory[key], type(default)):
            raise SystemExit(f"記憶欄位型別不正確: {key}")
    for section in ("state", "threads"):
        for bucket, values in memory.get(section, {}).items():
            if bucket in EMPTY_MEMORY[section] and not isinstance(values, dict):
                raise SystemExit(f"記憶欄位型別不正確: {section}.{bucket}")
    legacy_hooks = "public_hook" not in memory.get("current", {})
    result = merge_defaults(EMPTY_MEMORY, memory)
    for section in ("meta", "current", "summaries"):
        if any(not isinstance(result[section][key], str) for key in EMPTY_MEMORY[section]):
            raise SystemExit(f"記憶中的 {section} 欄位必須是文字。")
    if not result["meta"]["campaign"].strip():
        raise SystemExit("記憶缺少團名。")
    collections = [result["clues"], result["clocks"]]
    for section in ("state", "threads"):
        for bucket in EMPTY_MEMORY[section]:
            if not isinstance(result[section][bucket], dict):
                raise SystemExit(f"記憶欄位型別不正確: {section}.{bucket}")
            collections.append(result[section][bucket])
    records = list(result["journal"])
    if any(not isinstance(entry, dict) or not isinstance(entry.get("text"), str) for entry in records):
        raise SystemExit("每條事件記錄必須包含文字 text。")
    for collection in collections:
        records.extend(collection.values())
    for record in records:
        if not isinstance(record, dict):
            raise SystemExit("記憶中的事件和狀態記錄必須是 JSON 物件。")
        for key, value in record.items():
            if key in {"tags", "alternate_paths"}:
                valid = isinstance(value, list) and all(isinstance(item, str) for item in value)
            elif key in {"id", "time", "visibility", "kind", "scene", "text", "type", "name", "public", "keeper", "status", "location", "notes", "updated_at", "source", "points_to", "key_inference", "next", "resolution", "progress", "trigger", "visible_sign"}:
                valid = isinstance(value, str)
            else:
                continue
            if not valid:
                raise SystemExit(f"記憶記錄欄位型別不正確: {key}")
    if legacy_hooks:
        # Old next_hook values may contain Keeper plans, including in cached summaries.
        # Keep that information private and rebuild only the player-facing caches.
        result["summaries"]["public"] = ""
        result["summaries"]["scene"] = ""
    return result


def memory_checksum(memory):
    payload = json.dumps(memory, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def write_text_atomic(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(content, encoding="utf-8")
    tmp_path.replace(path)


def write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    tmp_path.replace(path)


def load_memory(data_dir, name):
    json_path, _ = memory_paths(data_dir, name)
    if not json_path.exists():
        raise SystemExit(f"找不到 v2 記憶檔案: {json_path}")
    with json_path.open("r", encoding="utf-8") as f:
        doc = normalize_memory(json.load(f))
    if doc["meta"]["campaign"] != name:
        raise SystemExit("名稱正規化衝突，請使用原始團名")
    return doc


def save_memory(data_dir, memory, preserve_summaries=False):
    name = memory["meta"]["campaign"] or "campaign"
    json_path, md_path = memory_paths(data_dir, name)
    memory["meta"]["updated_at"] = now()
    if not preserve_summaries:
        # A later edit invalidates the cached snapshot, even within the same second.
        memory["summaries"] = deepcopy(EMPTY_MEMORY["summaries"])
    write_json_atomic(json_path, memory)
    # Never duplicate the GM record into a Telegram-facing Markdown file.
    write_text_atomic(md_path, build_public_summary(memory) if telegram_context() else render_markdown(memory))
    return json_path, md_path


def create_empty_memory(args):
    stamp = now()
    memory = deepcopy(EMPTY_MEMORY)
    memory["meta"].update({
        "campaign": args.name,
        "era": args.era or "",
        "boundaries": args.boundaries or "",
        "keeper_style": args.style or "",
        "player_characters": args.characters or "",
        "created_at": stamp,
        "updated_at": stamp,
    })
    memory["current"].update({
        "location": args.location or "",
        "scene": args.scene or "",
        "companions": "",
        "public_hook": args.public_hook or "",
        "next_hook": args.hook or "",
    })
    if args.recap:
        add_journal(memory, "public", "scene", args.recap)
    return memory


def next_id(items, prefix):
    max_seen = 0
    for key in items:
        match = re.fullmatch(rf"{re.escape(prefix)}-(\d+)", str(key))
        if match:
            max_seen = max(max_seen, int(match.group(1)))
    return f"{prefix}-{max_seen + 1:03d}"


def add_journal(memory, visibility, kind, text, scene=""):
    entry = {
        "id": next_id({item.get("id", ""): item for item in memory["journal"]}, "J"),
        "time": now(),
        "visibility": visibility,
        "kind": kind,
        "scene": scene or memory["current"].get("scene", ""),
        "text": text,
    }
    memory["journal"].append(entry)
    return entry


def entity_bucket(entity_type):
    return {
        "investigator": "investigators",
        "npc": "npcs",
        "location": "locations",
        "item": "items",
    }[entity_type]


def upsert_entity(memory, args):
    bucket = entity_bucket(args.type)
    key = args.id or slugify(args.entity)
    existing = memory["state"][bucket].get(key, {})
    entity = {
        "id": key,
        "type": args.type,
        "name": args.entity,
        "visibility": args.visibility or existing.get("visibility", "public"),
        "public": args.public if args.public is not None else existing.get("public", ""),
        "keeper": args.keeper if args.keeper is not None else existing.get("keeper", ""),
        "status": args.status if args.status is not None else existing.get("status", ""),
        "location": args.location if args.location is not None else existing.get("location", ""),
        "tags": split_csv(args.tags) if args.tags is not None else existing.get("tags", []),
        "notes": args.notes if args.notes is not None else existing.get("notes", ""),
        "updated_at": now(),
    }
    memory["state"][bucket][key] = entity
    return entity


def split_csv(value):
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def upsert_clue(memory, args):
    key = args.id or next_id(memory["clues"], "C")
    existing = memory["clues"].get(key, {})
    clue = {
        "id": key,
        "text": args.text if args.text is not None else existing.get("text", ""),
        "source": args.source if args.source is not None else existing.get("source", ""),
        "points_to": args.points_to if args.points_to is not None else existing.get("points_to", ""),
        "visibility": args.visibility or existing.get("visibility", "public"),
        "key_inference": args.key_inference if args.key_inference is not None else existing.get("key_inference", ""),
        "alternate_paths": split_csv(args.alternate_path) if args.alternate_path is not None else existing.get("alternate_paths", []),
        "updated_at": now(),
    }
    memory["clues"][key] = clue
    return clue


def upsert_thread(memory, args):
    bucket = THREAD_BUCKETS[args.type]
    key = args.id or next_id(memory["threads"][bucket], "T")
    existing = memory["threads"][bucket].get(key, {})
    thread = {
        "id": key,
        "type": args.type,
        "visibility": args.visibility or existing.get("visibility", "keeper"),
        "text": args.text if args.text is not None else existing.get("text", ""),
        "status": args.status if args.status is not None else existing.get("status", "open"),
        "next": args.next if args.next is not None else existing.get("next", ""),
        "resolution": args.resolution if args.resolution is not None else existing.get("resolution", ""),
        "updated_at": now(),
    }
    memory["threads"][bucket][key] = thread
    return thread


def upsert_clock(memory, args):
    key = args.id or next_id(memory["clocks"], "K")
    existing = memory["clocks"].get(key, {})
    clock = {
        "id": key,
        "name": args.clock if args.clock is not None else existing.get("name", ""),
        "visibility": args.visibility or existing.get("visibility", "keeper"),
        "progress": args.progress if args.progress is not None else existing.get("progress", ""),
        "trigger": args.trigger if args.trigger is not None else existing.get("trigger", ""),
        "visible_sign": args.visible if args.visible is not None else existing.get("visible_sign", ""),
        "next": args.next if args.next is not None else existing.get("next", ""),
        "status": args.status if args.status is not None else existing.get("status", "active"),
        "updated_at": now(),
    }
    memory["clocks"][key] = clock
    return clock


def visible_items(items, keeper=False):
    if keeper:
        return list(items.values())
    return [item for item in items.values() if item.get("visibility") == "public"]


def is_open(item):
    return item.get("status", "open").lower() not in {"resolved", "closed", "settled", "cancelled", "completed"}


def bullet_lines(items, empty="（暫無記錄）"):
    if not items:
        return [f"- {empty}"]
    return [f"- {item}" for item in items]


def render_entity_line(entity, keeper=False):
    pieces = [entity.get("name", "")]
    if keeper and entity.get("status"):
        pieces.append(f"狀態: {entity['status']}")
    if keeper and entity.get("location"):
        pieces.append(f"位置: {entity['location']}")
    if entity.get("public"):
        pieces.append(entity["public"])
    if keeper and entity.get("keeper"):
        pieces.append(f"Keeper: {entity['keeper']}")
    if keeper and entity.get("notes"):
        pieces.append(f"備註: {entity['notes']}")
    return "；".join(piece for piece in pieces if piece)


def render_clue_line(clue, keeper=False):
    pieces = [f"{clue.get('id')}: {clue.get('text', '')}"]
    if keeper and clue.get("source"):
        pieces.append(f"來源: {clue['source']}")
    if keeper and clue.get("points_to"):
        pieces.append(f"指向: {clue['points_to']}")
    if keeper and clue.get("key_inference"):
        pieces.append(f"關鍵推論: {clue['key_inference']}")
    if keeper and clue.get("alternate_paths"):
        pieces.append(f"替代路徑: {', '.join(clue['alternate_paths'])}")
    return "；".join(piece for piece in pieces if piece)


def render_thread_line(thread):
    pieces = [f"{thread.get('id')}: {thread.get('text', '')}"]
    if thread.get("status"):
        pieces.append(f"狀態: {thread['status']}")
    if thread.get("next"):
        pieces.append(f"下一步: {thread['next']}")
    if thread.get("resolution"):
        pieces.append(f"收束: {thread['resolution']}")
    return "；".join(piece for piece in pieces if piece)


def render_clock_line(clock):
    pieces = [f"{clock.get('id')}: {clock.get('name', '')}"]
    for label, key in [("進度", "progress"), ("觸發", "trigger"), ("可見跡象", "visible_sign"), ("下一步", "next"), ("狀態", "status")]:
        if clock.get(key):
            pieces.append(f"{label}: {clock[key]}")
    return "；".join(piece for piece in pieces if piece)


def latest_journal(memory, keeper=False, limit=8):
    entries = memory["journal"] if keeper else [entry for entry in memory["journal"] if entry.get("visibility") == "public"]
    return entries[-limit:]


def companions_for_display(memory):
    companions = memory["current"].get("companions")
    # Earlier init commands copied the player characters into companions.
    if companions == memory["meta"].get("player_characters"):
        return "未記錄"
    return companions or "未記錄"


def build_public_summary(memory):
    meta = memory["meta"]
    current = memory["current"]
    lines = [
        f"# {meta.get('campaign') or 'COC 跑團'} - 玩家可知續跑摘要",
        "",
        "## 當前落點",
        f"- 時代: {meta.get('era') or '未記錄'}",
        f"- 時間: {current.get('time') or '未記錄'}",
        f"- 地點: {current.get('location') or '未記錄'}",
        f"- 場景: {current.get('scene') or '未記錄'}",
        f"- 玩家調查員: {meta.get('player_characters') or '未記錄'}",
        f"- 同行者: {companions_for_display(memory)}",
        f"- 公開接續: {current.get('public_hook') or '從當前場景繼續'}",
        "",
        "## 最近公開事件",
    ]
    lines.extend(bullet_lines([entry["text"] for entry in latest_journal(memory, keeper=False, limit=6)]))
    lines.extend(["", "## 調查員和公開狀態"])
    investigators = visible_items(memory["state"]["investigators"], keeper=False)
    lines.extend(bullet_lines([render_entity_line(item) for item in investigators]))
    lines.extend(["", "## 已知線索"])
    clues = visible_items(memory["clues"], keeper=False)
    lines.extend(bullet_lines([render_clue_line(item) for item in clues]))
    lines.extend(["", "## 公開未解決事項"])
    public_threads = []
    for bucket in ("open_questions", "unresolved"):
        public_threads.extend(item for item in memory["threads"][bucket].values() if item.get("visibility") == "public" and is_open(item))
    lines.extend(bullet_lines([render_thread_line(item) for item in public_threads]))
    public_notes = [n["text"] for n in memory.get("table", {}).get("notes", []) if n["visibility"] == "public"]
    if public_notes:
        lines.extend(["", "## 公開團務", *bullet_lines(public_notes[-10:])])
    lines.extend(["", "## 續跑入口", "- 只用玩家可知內容做極短回顧。", "- 從當前場景繼續，不要重開劇情。", "- 在需要玩家決定時停下，按當前風格和玩家需要提供行動提示。"])
    return "\n".join(lines).strip() + "\n"


def build_keeper_summary(memory):
    meta = memory["meta"]
    current = memory["current"]
    lines = [
        f"# {meta.get('campaign') or 'COC 跑團'} - Keeper 續跑摘要",
        "",
        "## 當前控制面板",
        f"- Keeper 風格: {meta.get('keeper_style') or '平衡 Keeper'}",
        f"- 內容邊界: {meta.get('boundaries') or '未記錄'}",
        f"- 當前場景: {current.get('scene') or '未記錄'}",
        f"- 公開接續: {current.get('public_hook') or '未記錄'}",
        f"- Keeper 下一步安排: {current.get('next_hook') or '未記錄'}",
        "",
        "## 最近完整事件",
    ]
    lines.extend(bullet_lines([f"[{entry.get('visibility')}/{entry.get('kind')}] {entry.get('text')}" for entry in latest_journal(memory, keeper=True, limit=10)]))
    lines.extend(["", "## 狀態快照"])
    all_entities = []
    for bucket in ("investigators", "npcs", "locations", "items"):
        all_entities.extend(memory["state"][bucket].values())
    lines.extend(bullet_lines([render_entity_line(item, keeper=True) for item in all_entities]))
    lines.extend(["", "## 線索網路"])
    lines.extend(bullet_lines([render_clue_line(item, keeper=True) for item in memory["clues"].values()]))
    lines.extend(["", "## 未結算執行緒"])
    all_threads = []
    for bucket in ("open_questions", "foreshadowing", "unresolved", "delayed_san", "hidden_rolls"):
        all_threads.extend(item for item in memory["threads"][bucket].values() if is_open(item))
    lines.extend(bullet_lines([render_thread_line(item) for item in all_threads]))
    lines.extend(["", "## 威脅時鐘"])
    lines.extend(bullet_lines([render_clock_line(item) for item in memory["clocks"].values() if is_open(item)]))
    if "table" in memory:
        table = memory["table"]
        lines.extend(["", "## 幕後狀態", json.dumps({k: v for k, v in table.items() if k != "receipts"}, ensure_ascii=False)])
    lines.extend(["", "## 續跑前核對", "- 玩家可知摘要不要混入 Keeper Only 真相。", "- 先處理暗骰、隱藏 SAN、倒計時和敵方行動。", "- NPC 真實動機、當前位置和態度要與當前狀態一致。"])
    return "\n".join(lines).strip() + "\n"


def build_scene_summary(memory):
    current = memory["current"]
    latest_public = [entry["text"] for entry in latest_journal(memory, keeper=False, limit=3)]
    return "\n".join([
        f"當前場景: {current.get('scene') or '未記錄'}",
        f"地點: {current.get('location') or '未記錄'}",
        f"公開接續: {current.get('public_hook') or '從當前場景繼續'}",
        "最近公開變化:",
        *bullet_lines(latest_public),
    ]).strip() + "\n"


def refresh_summaries(memory, public_summary="", keeper_summary="", scene_summary=""):
    stamp = now()
    memory["summaries"] = {
        "updated_at": stamp,
        "public": public_summary or build_public_summary(memory),
        "keeper": keeper_summary or build_keeper_summary(memory),
        "scene": scene_summary or build_scene_summary(memory),
    }
    memory["meta"]["last_snapshot_at"] = stamp
    return memory["summaries"]


def write_save_file(data_dir, memory, output_path="", force=False):
    target = resolve_user_path(data_dir, output_path) if output_path else default_save_path(data_dir, memory["meta"]["campaign"])
    if target.exists() and not force:
        raise SystemExit(f"存檔已存在: {target}。如需覆蓋，請加 --force。")
    exported_at = now()
    memory_copy = normalize_memory(deepcopy(memory))
    memory_copy["meta"]["last_save_at"] = exported_at
    save_data = {
        "format": SAVE_FORMAT,
        "version": SAVE_VERSION,
        "exported_at": exported_at,
        "checksum": memory_checksum(memory_copy),
        "memory": memory_copy,
    }
    write_json_atomic(target, save_data)
    return target, save_data


def read_save_file(data_dir, path):
    save_path = resolve_user_path(data_dir, path)
    if not save_path.exists():
        raise SystemExit(f"找不到存檔檔案: {save_path}")
    with save_path.open("r", encoding="utf-8") as f:
        save_data = json.load(f)
    if save_data.get("format") != SAVE_FORMAT:
        raise SystemExit("存檔格式不正確，不是 ap-mystery-trpg-skill 存檔。")
    if save_data.get("version") != SAVE_VERSION:
        raise SystemExit(f"不支援的存檔版本: {save_data.get('version')}")
    raw_memory = save_data.get("memory")
    if not isinstance(raw_memory, dict):
        raise SystemExit("存檔缺少 memory 資料。")
    expected = save_data.get("checksum")
    # Verify the saved payload before adding defaults or migrating public caches.
    if expected and expected != memory_checksum(raw_memory):
        raise SystemExit("存檔校驗失敗，檔案可能被改動或複製損壞。")
    memory = normalize_memory(raw_memory)
    return memory, save_path


def markdown_section(title, lines):
    return [f"## {title}", "", *bullet_lines(lines), ""]


def render_markdown(memory):
    meta = memory["meta"]
    current = memory["current"]
    summaries = memory.get("summaries", {})
    lines = [
        f"# {meta.get('campaign') or 'COC 跑團'} - v2 戰役記憶",
        "",
        "> 玩家可知資訊可以回顧；Keeper 記憶不要直接展示給玩家。",
        "",
        "## 基本資訊",
        "",
        "| 項目 | 內容 |",
        "|---|---|",
        f"| 團名 / 模組名 | {meta.get('campaign', '')} |",
        f"| 時代 | {meta.get('era', '')} |",
        f"| 當前時間 | {current.get('time', '')} |",
        f"| 當前地點 | {current.get('location', '')} |",
        f"| 當前場景 | {current.get('scene', '')} |",
        f"| 玩家調查員 | {meta.get('player_characters') or '未記錄'} |",
        f"| 同行者 | {companions_for_display(memory)} |",
        f"| Keeper 風格 | {meta.get('keeper_style', '')} |",
        f"| 內容邊界 | {meta.get('boundaries', '')} |",
        f"| 公開接續 | {current.get('public_hook', '')} |",
        f"| Keeper 下一步安排 | {current.get('next_hook', '')} |",
        f"| 最近快照 | {meta.get('last_snapshot_at', '')} |",
        f"| 最近存檔 | {meta.get('last_save_at', '')} |",
        f"| 更新時間 | {meta.get('updated_at', '')} |",
        "",
        "## 玩家可知續跑摘要",
        "",
        build_public_summary(memory),
        "## Keeper 續跑摘要（不要直接展示給玩家）",
        "",
        summaries.get("keeper") or build_keeper_summary(memory),
        "## 最近場景摘要",
        "",
        summaries.get("scene") or build_scene_summary(memory),
    ]

    public_journal = [f"[{item.get('kind')}] {item.get('text')}" for item in memory["journal"] if item.get("visibility") == "public"]
    keeper_journal = [f"[{item.get('kind')}] {item.get('text')}" for item in memory["journal"] if item.get("visibility") == "keeper"]
    lines.extend(markdown_section("公開事件流水", public_journal))
    lines.extend(markdown_section("Keeper 事件流水", keeper_journal))

    for title, bucket, keeper in [
        ("調查員狀態", memory["state"]["investigators"], True),
        ("NPC 狀態", memory["state"]["npcs"], True),
        ("地點狀態", memory["state"]["locations"], True),
        ("物品狀態", memory["state"]["items"], True),
    ]:
        lines.extend(markdown_section(title, [render_entity_line(item, keeper=keeper) for item in bucket.values()]))

    lines.extend(markdown_section("線索表", [render_clue_line(item, keeper=True) for item in memory["clues"].values()]))

    for title, bucket in [
        ("公開問題", memory["threads"]["open_questions"]),
        ("伏筆", memory["threads"]["foreshadowing"]),
        ("未結算事項", memory["threads"]["unresolved"]),
        ("延遲 SAN", memory["threads"]["delayed_san"]),
        ("暗骰後果", memory["threads"]["hidden_rolls"]),
    ]:
        lines.extend(markdown_section(title, [render_thread_line(item) for item in bucket.values()]))

    lines.extend(markdown_section("威脅時鐘", [render_clock_line(item) for item in memory["clocks"].values()]))
    lines.extend([
        "## 下一輪前連續性檢查",
        "",
        "- [ ] 當前時間、地點、同行者一致。",
        "- [ ] HP/SAN/MP/狀態/物品一致。",
        "- [ ] 玩家已知線索沒有混入 Keeper Only 真相。",
        "- [ ] NPC 位置、態度、秘密一致。",
        "- [ ] 暗骰、延遲 SAN、威脅時鐘和未結算事項已記錄。",
        "- [ ] 公開接續提示清楚，Keeper 下一步安排保持隱藏。",
        "",
    ])
    return "\n".join(lines)


def print_recall(memory, keeper=False):
    meta = memory["meta"]
    current = memory["current"]
    summaries = memory.get("summaries", {})
    print(f"# 記憶回憶: {meta.get('campaign')}")
    print(f"- 時間: {current.get('time') or '未記錄'}")
    print(f"- 地點: {current.get('location') or '未記錄'}")
    print(f"- 場景: {current.get('scene') or '未記錄'}")
    print(f"- 玩家調查員: {meta.get('player_characters') or '未記錄'}")
    print(f"- 同行者: {companions_for_display(memory)}")
    print(f"- Keeper 風格: {meta.get('keeper_style') or '平衡 Keeper'}")
    print(f"- 公開接續: {current.get('public_hook') or '從當前場景繼續'}")
    print("\n## 玩家可知續跑摘要")
    print(build_public_summary(memory).strip())
    if keeper:
        print("\n## Keeper 續跑摘要（不要直接展示給玩家）")
        print((summaries.get("keeper") or build_keeper_summary(memory)).strip())
    print("\n## 繼續前檢查")
    print("- 只對玩家輸出玩家可知摘要。")
    print("- 先結算未處理狀態，再推進當前場景。")
    print("- 在需要玩家決定時停下，按當前風格和玩家需要提供行動提示。")


def archive_legacy_files(data_dir, force=False):
    archive_root = Path(data_dir) / "legacy_archive"
    copied = []
    sources = [
        (LEGACY_SCENARIOS_DIR, archive_root / "scenarios"),
        (LEGACY_SAVES_DIR, archive_root / "saves"),
    ]
    for source_dir, target_dir in sources:
        if not source_dir.exists():
            continue
        target_dir.mkdir(parents=True, exist_ok=True)
        for source in sorted(source_dir.iterdir()):
            if source.name in {".gitkeep", "README.md"} or source.name.startswith("."):
                continue
            if not source.is_file():
                continue
            target = target_dir / source.name
            if target.exists() and not force:
                raise SystemExit(f"歸檔目標已存在: {target}。如需覆蓋，請加 --force。")
            shutil.copy2(source, target)
            copied.append(target)
    return copied, archive_root


def cmd_init(args):
    data_dir = resolve_data_dir(args)
    with MemoryLock(data_dir, args.name):
        json_path, _ = memory_paths(data_dir, args.name)
        if json_path.exists() and not args.force:
            raise SystemExit(f"v2 記憶已存在: {json_path}。如需覆蓋，請加 --force。")
        memory = create_empty_memory(args)
        json_path, md_path = save_memory(data_dir, memory)
    print(f"已建立 v2 記憶: {json_path}")
    print(f"已匯出 Markdown: {md_path}")


def cmd_list(args):
    data_dir = resolve_data_dir(args)
    base = scenarios_dir(data_dir)
    base.mkdir(parents=True, exist_ok=True)
    files = sorted(base.glob("*_memory.json"))
    if not files:
        print("暫無 v2 記憶檔案。")
        return
    for path in files:
        try:
            with path.open("r", encoding="utf-8") as f:
                memory = normalize_memory(json.load(f))
            print(f"{memory['meta'].get('campaign') or path.name}\t{path}")
        except (json.JSONDecodeError, SystemExit):
            print(f"跳過非 v2 記憶: {path}")


def cmd_record(args):
    data_dir = resolve_data_dir(args)
    with MemoryLock(data_dir, args.name):
        memory = load_memory(data_dir, args.name)
        entry = add_journal(memory, args.visibility, args.kind, args.text, args.scene)
        json_path, md_path = save_memory(data_dir, memory)
    print(f"已記錄事件 {entry['id']}: {entry['text']}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")


def cmd_set_current(args):
    data_dir = resolve_data_dir(args)
    current_updates = {
        "time": args.time,
        "location": args.location,
        "scene": args.scene,
        "companions": args.companions,
        "public_hook": args.public_hook,
        "next_hook": args.hook,
    }
    meta_updates = {
        "keeper_style": args.style,
        "boundaries": args.boundaries,
        "player_characters": args.characters,
    }
    with MemoryLock(data_dir, args.name):
        memory = load_memory(data_dir, args.name)
        for key, value in current_updates.items():
            if value is not None:
                memory["current"][key] = value
        for key, value in meta_updates.items():
            if value is not None:
                memory["meta"][key] = value
        json_path, md_path = save_memory(data_dir, memory)
    print("已更新當前落點。")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")


def cmd_entity(args):
    data_dir = resolve_data_dir(args)
    with MemoryLock(data_dir, args.name):
        memory = load_memory(data_dir, args.name)
        entity = upsert_entity(memory, args)
        json_path, md_path = save_memory(data_dir, memory)
    print(f"已更新 {args.type}: {entity['name']} ({entity['id']})")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")


def cmd_clue(args):
    data_dir = resolve_data_dir(args)
    with MemoryLock(data_dir, args.name):
        memory = load_memory(data_dir, args.name)
        clue = upsert_clue(memory, args)
        json_path, md_path = save_memory(data_dir, memory)
    print(f"已更新線索 {clue['id']}: {clue['text']}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")


def cmd_thread(args):
    data_dir = resolve_data_dir(args)
    with MemoryLock(data_dir, args.name):
        memory = load_memory(data_dir, args.name)
        thread = upsert_thread(memory, args)
        json_path, md_path = save_memory(data_dir, memory)
    print(f"已更新執行緒 {thread['id']}: {thread['text']}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")


def cmd_clock(args):
    data_dir = resolve_data_dir(args)
    with MemoryLock(data_dir, args.name):
        memory = load_memory(data_dir, args.name)
        clock = upsert_clock(memory, args)
        json_path, md_path = save_memory(data_dir, memory)
    print(f"已更新威脅時鐘 {clock['id']}: {clock['name']}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")


def cmd_recall(args):
    data_dir = resolve_data_dir(args)
    with MemoryLock(data_dir, args.name):
        memory = load_memory(data_dir, args.name)
    print_recall(memory, keeper=args.keeper)


def cmd_snapshot(args):
    data_dir = resolve_data_dir(args)
    with MemoryLock(data_dir, args.name):
        memory = load_memory(data_dir, args.name)
        refresh_summaries(memory, args.public_summary, args.keeper_summary, args.scene_summary)
        save_path, save_data = write_save_file(data_dir, memory, args.output, args.force)
        memory["meta"]["last_save_at"] = save_data["exported_at"]
        save_memory(data_dir, memory, preserve_summaries=True)
    print(f"已生成 v2 快照: {save_path}")
    print(f"校驗值: {save_data['checksum']}")


def cmd_load(args):
    data_dir = resolve_data_dir(args)
    memory, save_path = read_save_file(data_dir, args.file)
    original_name = memory.get("meta", {}).get("campaign") or "campaign"
    target_name = args.name or original_name
    memory["meta"]["campaign"] = target_name
    if target_name != original_name:
        refresh_summaries(memory)
    with MemoryLock(data_dir, target_name):
        json_path, _ = memory_paths(data_dir, target_name)
        if json_path.exists() and not args.force:
            raise SystemExit(f"目標 v2 記憶已存在: {json_path}。如需覆蓋，請加 --force。")
        json_path, md_path = save_memory(data_dir, memory, preserve_summaries=True)
    print(f"已匯入 v2 存檔: {save_path}")
    print(f"原團名: {original_name}")
    print(f"當前團名: {target_name}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")


def cmd_archive_legacy(args):
    data_dir = resolve_data_dir(args)
    copied, archive_root = archive_legacy_files(data_dir, force=args.force)
    if not copied:
        print("沒有找到可歸檔的舊 v1 檔案。")
        return
    print(f"已歸檔舊 v1 檔案到: {archive_root}")
    for path in copied:
        print(path)


def add_common_parser(sub, name, **kwargs):
    parser = sub.add_parser(name, **kwargs)
    parser.add_argument("--data-dir", default="", help=f"資料目錄；優先於 {DATA_ENV}")
    return parser


def main():
    parser = argparse.ArgumentParser(description="高階劇本殺・微規則 AP 資源制 v2 記憶工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    init_p = add_common_parser(sub, "init", help="建立 v2 戰役記憶")
    init_p.add_argument("--name", required=True, help="團名或模組名")
    init_p.add_argument("--era", default="", help="時代")
    init_p.add_argument("--location", default="", help="初始地點")
    init_p.add_argument("--scene", default="", help="當前場景")
    init_p.add_argument("--characters", default="", help="玩家扮演的調查員；同行者用 set-current --companions 記錄")
    init_p.add_argument("--style", default="", help="Keeper 風格")
    init_p.add_argument("--boundaries", default="", help="內容邊界")
    init_p.add_argument("--public-hook", default="", help="玩家已知的場景接續提示")
    init_p.add_argument("--keeper-hook", "--hook", dest="hook", default="", help="Keeper 下一步安排；--hook 是相容別名")
    init_p.add_argument("--recap", default="", help="初始公開回顧")
    init_p.add_argument("--force", action="store_true", help="覆蓋已有 v2 記憶")
    init_p.set_defaults(func=cmd_init)

    list_p = add_common_parser(sub, "list", help="列出 v2 記憶檔案")
    list_p.set_defaults(func=cmd_list)

    record_p = add_common_parser(sub, "record", help="追加本輪事件")
    record_p.add_argument("--name", required=True, help="團名或模組名")
    record_p.add_argument("--visibility", choices=VISIBILITIES, default="public", help="玩家可知或 Keeper Only")
    record_p.add_argument("--kind", choices=RECORD_KINDS, required=True, help="事件型別")
    record_p.add_argument("--text", required=True, help="事件內容")
    record_p.add_argument("--scene", default="", help="事件所屬場景；預設當前場景")
    record_p.set_defaults(func=cmd_record)

    current_p = add_common_parser(sub, "set-current", help="更新當前落點")
    current_p.add_argument("--name", required=True, help="團名或模組名")
    current_p.add_argument("--time", default=None, help="當前時間")
    current_p.add_argument("--location", default=None, help="當前地點")
    current_p.add_argument("--scene", default=None, help="當前場景")
    current_p.add_argument("--companions", default=None, help="同行者")
    current_p.add_argument("--public-hook", default=None, help="玩家已知的場景接續提示")
    current_p.add_argument("--keeper-hook", "--hook", dest="hook", default=None, help="Keeper 下一步安排；--hook 是相容別名")
    current_p.add_argument("--style", default=None, help="Keeper 風格")
    current_p.add_argument("--boundaries", default=None, help="內容邊界")
    current_p.add_argument("--characters", default=None, help="調查員")
    current_p.set_defaults(func=cmd_set_current)

    entity_p = add_common_parser(sub, "entity", help="維護調查員、NPC、地點或物品狀態")
    entity_p.add_argument("--name", required=True, help="團名或模組名")
    entity_p.add_argument("--entity", required=True, help="實體名稱")
    entity_p.add_argument("--type", required=True, choices=ENTITY_TYPES, help="實體型別")
    entity_p.add_argument("--id", default="", help="實體 ID；預設由名稱生成")
    entity_p.add_argument("--visibility", choices=VISIBILITIES, default=None, help="新實體預設 public；更新時保留原值")
    entity_p.add_argument("--public", default=None, help="玩家可知狀態")
    entity_p.add_argument("--keeper", default=None, help="Keeper Only 狀態")
    entity_p.add_argument("--status", default=None, help="狀態")
    entity_p.add_argument("--location", default=None, help="當前位置")
    entity_p.add_argument("--tags", default=None, help="逗號分隔標籤")
    entity_p.add_argument("--notes", default=None, help="備註")
    entity_p.set_defaults(func=cmd_entity)

    clue_p = add_common_parser(sub, "clue", help="新增或更新線索")
    clue_p.add_argument("--name", required=True, help="團名或模組名")
    clue_p.add_argument("--id", default="", help="線索 ID；預設 C-001 遞增")
    clue_p.add_argument("--text", default=None, help="線索內容")
    clue_p.add_argument("--source", default=None, help="線索來源")
    clue_p.add_argument("--points-to", default=None, help="線索指向")
    clue_p.add_argument("--visibility", choices=VISIBILITIES, default=None, help="新線索預設 public；更新時保留原值")
    clue_p.add_argument("--key-inference", default=None, help="關鍵推論")
    clue_p.add_argument("--alternate-path", default=None, help="逗號分隔替代路徑")
    clue_p.set_defaults(func=cmd_clue)

    thread_p = add_common_parser(sub, "thread", help="維護問題、伏筆和未結算事項")
    thread_p.add_argument("--name", required=True, help="團名或模組名")
    thread_p.add_argument("--id", default="", help="執行緒 ID；預設 T-001 遞增")
    thread_p.add_argument("--type", required=True, choices=THREAD_TYPES, help="執行緒型別")
    thread_p.add_argument("--visibility", choices=VISIBILITIES, default=None, help="新執行緒預設 keeper；更新時保留原值")
    thread_p.add_argument("--text", default=None, help="執行緒內容")
    thread_p.add_argument("--status", default=None, help="狀態")
    thread_p.add_argument("--next", default=None, help="下一步")
    thread_p.add_argument("--resolution", default=None, help="收束方式")
    thread_p.set_defaults(func=cmd_thread)

    clock_p = add_common_parser(sub, "clock", help="維護威脅時鐘和敵方行動")
    clock_p.add_argument("--name", required=True, help="團名或模組名")
    clock_p.add_argument("--id", default="", help="時鐘 ID；預設 K-001 遞增")
    clock_p.add_argument("--clock", default=None, help="時鐘名稱")
    clock_p.add_argument("--visibility", choices=VISIBILITIES, default=None, help="新時鐘預設 keeper；更新時保留原值")
    clock_p.add_argument("--progress", default=None, help="當前進度")
    clock_p.add_argument("--trigger", default=None, help="觸發條件")
    clock_p.add_argument("--visible", default=None, help="玩家可感知跡象")
    clock_p.add_argument("--next", default=None, help="下一步")
    clock_p.add_argument("--status", default=None, help="狀態")
    clock_p.set_defaults(func=cmd_clock)

    recall_p = add_common_parser(sub, "recall", help="讀取續團摘要")
    recall_p.add_argument("--name", required=True, help="團名或模組名")
    recall_p.add_argument("--keeper", action="store_true", help="包含 Keeper Only 摘要")
    recall_p.set_defaults(func=cmd_recall)

    snapshot_p = add_common_parser(sub, "snapshot", help="生成續跑快照和 .apmsave.json")
    snapshot_p.add_argument("--name", required=True, help="團名或模組名")
    snapshot_p.add_argument("--public-summary", default="", help="玩家可知續跑摘要；不填則自動彙總")
    snapshot_p.add_argument("--keeper-summary", default="", help="Keeper 續跑摘要；不填則自動彙總")
    snapshot_p.add_argument("--scene-summary", default="", help="最近場景摘要；不填則自動彙總")
    snapshot_p.add_argument("--output", default="", help="輸出路徑；相對路徑按 data dir 解析")
    snapshot_p.add_argument("--force", action="store_true", help="覆蓋同名存檔")
    snapshot_p.set_defaults(func=cmd_snapshot)

    load_p = add_common_parser(sub, "load", help="匯入 v2 .apmsave.json")
    load_p.add_argument("--file", required=True, help=".apmsave.json 存檔路徑")
    load_p.add_argument("--name", default="", help="匯入後使用的新團名；預設沿用存檔團名")
    load_p.add_argument("--force", action="store_true", help="覆蓋已有同名 v2 記憶")
    load_p.set_defaults(func=cmd_load)

    archive_p = add_common_parser(sub, "archive-legacy", help="歸檔舊 v1 scenarios/saves 檔案")
    archive_p.add_argument("--force", action="store_true", help="覆蓋已有歸檔檔案")
    archive_p.set_defaults(func=cmd_archive_legacy)

    args = parser.parse_args()
    ctx = telegram_context()
    if ctx:
        if getattr(args, "keeper", False):
            raise SystemExit("Telegram 請使用 table.py view，禁止回傳幕後資料")
        if args.cmd in ("archive-legacy", "load") or getattr(args, "force", False):
            raise SystemExit("完整還原及覆寫限離線操作")
        if args.cmd == "snapshot" and (not ctx["host"] or args.output):
            raise SystemExit("限主持人建立本地快照")
        if ctx["private"] and args.cmd in ("record", "entity", "clue", "thread", "clock", "set-current"):
            raise SystemExit("私訊請使用 table.py note 或 act")
    args.func(args)


if __name__ == "__main__":
    main()
