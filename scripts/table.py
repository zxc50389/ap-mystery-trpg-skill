"""Atomic AP game operations. Each Telegram update carries one player decision."""
import argparse
import json
import secrets
from copy import deepcopy

import memory

TRAITS = ("權勢", "身手", "機敏")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def integer(value, low, high):
    require(type(value) is int and low <= value <= high, f"數值須為 {low}～{high} 的整數")
    return value


def label(value):
    require(isinstance(value, str) and value.strip(), "缺少文字或代號")
    return value.strip()


def new_table():
    return dict(act=1, finale=False, players={}, evidence={}, notes=[], receipts={})


def bind(table, uid, data):
    role = label(data.get("role"))
    players = table["players"]
    require(uid not in players and all(p["role"] != role for p in players.values()), "玩家或角色已綁定")
    values = data.get("traits", [1, 1, 1])
    require(isinstance(values, list) and len(values) == 3 and
            sum(integer(v, 0, 2) for v in values) == 3, "特質總和須為 3")
    ap = 2 if table["finale"] else 4
    players[uid] = dict(role=role, traits=dict(zip(TRAITS, values)), ap=ap, max_ap=ap,
                        composure=5, pressure=2, cards=[1, 2], pending=None,
                        faction="", observed=False, known=[], can_question=True)
    if data.get("handout"):
        note(table, uid, {"visibility": "player", "text": data["handout"]})
    return {"bound": role}


def note(table, uid, data):
    audience = data.get("visibility", "keeper")
    players = table["players"]
    entry = {"text": label(data.get("text")), "visibility": audience}
    if audience == "player":
        require(uid in players, "尚未綁定")
        entry["to"] = [uid]
    elif audience == "shared":
        targets = data.get("to")
        require(isinstance(targets, list) and targets and uid in players, "缺少收件人")
        entry["to"] = sorted({uid, *(str(i) for i in targets)})
        require(all(i in players for i in entry["to"]), "收件人未綁定")
    elif audience == "faction":
        faction = players.get(uid, {}).get("faction")
        require(faction, "尚未分配陣營")
        entry["to"] = [i for i, p in players.items() if p["faction"] == faction]
    else:
        require(audience in ("keeper", "public"), "未知可見範圍")
    table["notes"].append(entry)
    return {"recorded": True}


def view(table, uid=None):
    result = {"act": table["act"], "finale": table["finale"],
              "notes": [n["text"] for n in table["notes"]
                        if n["visibility"] == "public" or (uid and uid in n.get("to", []))]}
    if uid and uid in table["players"]:
        p = table["players"][uid]
        result["self"] = {k: deepcopy(v) for k, v in p.items() if k != "pressure"}
        result["clues"] = {key: table["evidence"][key]["text"] for key in p["known"]}
        # Restore the last decision after interruption without loading another player's log.
        for key, entry in reversed(table["receipts"].items()):
            if json.loads(key)[0] == uid and entry["op"] in ("act", "choose"):
                result["last_decision"] = {"act": entry["act"], "outcome": entry["result"]}
                break
        result["held"] = [key for key, c in table["evidence"].items() if c["owner"] == uid]
    return result


def damage(p, stress, loss):
    before = p["composure"]
    p["composure"] = max(0, before - loss)
    if before and not p["composure"]:
        stress += 2
        p["can_question"] = False
    p["pressure"] = min(10, max(0, p["pressure"] + stress))


def spend(p, cost):
    require(p["ap"] >= cost, "AP 不足")
    p["ap"] -= cost


def change_clue(table, uid, change):
    key = label(change.get("id"))
    op = change.get("op")
    evidence = table["evidence"]
    target = uid
    if op == "gain":
        require(key not in evidence, "證物編號已使用")
        evidence[key] = {"text": label(change.get("text")), "owner": uid, "destroyed": False}
    else:
        item = evidence.get(key)
        require(item and item["owner"] == uid and not item["destroyed"], "未持有該證物")
        if op == "destroy":
            item.update(owner=None, destroyed=True)
            return
        require(op in ("transfer", "share"), "未知證物操作")
        target = str(change.get("to"))
        require(target in table["players"] and target != uid, "收件人無效")
        if op == "transfer":
            item["owner"] = target
    known = table["players"][target]["known"]
    if key not in known:
        known.append(key)


def act(table, uid, data):
    p = table["players"][uid]
    require(p["pressure"] < 10, "已收押，須先處理劇情後果")
    kind = data.get("kind")
    costs = {"search": 1, "deep": 1, "risk": 1, "plant": 2,
             "meeting": 0, "observe": 0, "destroy": 2, "clean": 1}
    require(kind in costs, "未知行動")
    if kind == "observe":
        require(not p["observed"], "本幕已察言")
        p["observed"] = True
    change = data.get("clue")
    if change is not None:
        require(isinstance(change, dict), "證物格式錯誤")
        allowed = {"meeting": ("share", "transfer"), "clean": ("destroy",),
                   "destroy": ("destroy",), "plant": ("transfer",)}
        require(change.get("op") in allowed.get(kind, ("gain",)), "行動與證物操作不符")
    require(kind not in ("destroy", "clean") or change, "須指定銷毀證物")
    # Validate ownership and recipients before consuming randomness.
    if change:
        change_clue({"players": deepcopy(table["players"]), "evidence": deepcopy(table["evidence"])}, uid, change)
    spend(p, costs[kind] + integer(data.get("detour", 0), 0, 1))
    trait = "機敏" if kind == "plant" else data.get("trait")
    if kind in ("risk", "deep", "plant"):
        require(trait in TRAITS, "須指定特質")
    mod = p["traits"].get(trait, 0)
    risk = kind in ("risk", "plant") or (kind == "deep" and mod == 0)
    card = data.get("card")
    result = {"outcome": "success"}
    if card is not None:
        require(integer(card, 1, 2) in p["cards"], "籌碼已使用")
        p["cards"].remove(card)
    elif risk:
        extra = integer(data.get("extra", 0), -10, 10)
        dice = [secrets.randbelow(6) + 1 for _ in range(2)]
        score = sum(dice) + mod + extra - int(p["pressure"] >= 7)
        result.update(dice=dice, total=score)
        if score < 7:
            result["outcome"] = "failure"
            if data.get("failure") == "composure":
                damage(p, 0, 1)
            else:
                damage(p, 1, 0)
        elif score < 10:
            result["outcome"] = "cost"
            p["pending"] = ["ap", "pressure"] if p["ap"] else ["pressure"]
            result["choices"] = p["pending"]
    if change and result["outcome"] != "failure":
        change_clue(table, uid, change)
    return result


def apply(table, uid, op, data, host=False):
    players = table["players"]
    if op == "bind":
        return bind(table, uid, data)
    if op == "note":
        return note(table, uid, data)
    if op == "advance":
        require(host, "僅限主持人推進幕次")
        require(players and not any(p["pending"] for p in players.values()), "仍有未決代價或沒有玩家")
        require(not table["finale"], "已是終幕")
        table["act"] += 1
        table["finale"] = data.get("finale") is True
        for p in players.values():
            limit = 2 if table["finale"] else 3 if p["pressure"] >= 7 else 4
            if p["pressure"] >= 10:
                limit = 0
            p.update(ap=limit, max_ap=limit, observed=False, can_question=True, composure=p["composure"] or 2)
        return {"act": table["act"]}
    require(uid in players, "尚未綁定角色")
    p = players[uid]
    if op == "choose":
        choice = data.get("choice")
        require(p["pending"] and choice in p["pending"], "沒有這項待決代價")
        if choice == "ap":
            spend(p, 1)
        else:
            damage(p, 1, 0)
        p["pending"] = None
        return {"paid": choice}
    require(not p["pending"], "請先選擇上次行動的代價")
    if op == "act":
        return act(table, uid, data)
    if op == "effect":
        damage(p, integer(data.get("pressure", 0), -10, 10), integer(data.get("loss", 0), 0, 5))
        return {"applied": True}
    if op == "faction":
        require(host, "僅限主持人分配陣營")
        p["faction"] = label(data.get("name"))
        return {"assigned": True}
    raise ValueError("未知操作")


def autosave(root, doc):
    filename = memory.slugify(doc["meta"]["campaign"]) + ".autosave.apmsave.json"
    target = memory.saves_dir(root) / filename
    memory.write_save_file(root, doc, str(target.resolve()), force=True)


def execute(root, name, uid, event, op, data, private=False, host=False):
    require(isinstance(data, dict), "參數須為 JSON 物件")
    with memory.MemoryLock(root, name):
        doc = memory.load_memory(root, name)
        require(doc["meta"]["campaign"] == name, "團名不符")
        table = doc.setdefault("table", new_table())
        if op == "view":
            return view(table, uid if private else None)
        require(event and uid.isdigit() and int(uid) > 0, "缺少玩家或事件編號")
        # All player decisions share one slot. Changing parameters cannot reroll.
        slot = "decision" if op in ("act", "choose") else op
        key = json.dumps([uid, event, slot])
        existing = table["receipts"].get(key)
        if existing:
            require(existing["op"] == op and existing["data"] == data, "同一事件已結算，禁止更換參數")
            autosave(root, doc)
            return existing["result"]
        result = apply(table, uid, op, data, host)
        table["receipts"][key] = dict(op=op, data=data, result=result, act=table["act"])
        memory.save_memory(root, doc)
        autosave(root, doc)
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("op", choices=["bind", "act", "choose", "effect", "advance", "note", "view", "faction"])
    parser.add_argument("--name")
    parser.add_argument("--data-dir")
    parser.add_argument("--user")
    parser.add_argument("--event")
    parser.add_argument("--private", action="store_true")
    parser.add_argument("--data", default="{}", help="JSON object")
    args = parser.parse_args()
    ctx = memory.telegram_context()
    uid, event, private, host = args.user, args.event, args.private, True
    data = json.loads(args.data)
    require(isinstance(data, dict), "須提供 JSON 物件")
    if ctx:
        uid, event = str(ctx["user_id"]), str(ctx["update_id"])
        private, host = ctx["private"], ctx["host"]
        require(not args.private and not args.event, "Telegram 由 Bridge 決定事件和私訊範圍")
        if args.user:
            require(host and args.op in ("bind", "faction", "effect") and
                    int(args.user) in ctx["members"], "不可代替此玩家操作")
            uid = str(int(args.user))
        if not host and args.op == "effect" and integer(data.get("pressure", 0), -10, 10) < 0:
            raise ValueError("降低壓力須由主持人處理")
        if not private and args.op in ("act", "choose"):
            raise ValueError("請透過已連結的私訊提交玩家行動")
        if private and args.op == "note" and data.get("visibility") == "public":
            raise ValueError("私訊不得寫入公開摘要")
    root = memory.resolve_data_dir(args)
    name = args.name
    if not name:
        files = list(memory.scenarios_dir(root).glob("*_memory.json"))
        require(len(files) == 1, "請用 --name 指定團名")
        name = json.loads(files[0].read_text(encoding="utf-8"))["meta"]["campaign"]
    result = execute(root, name, uid or "", event, args.op, data, private, host)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        raise SystemExit(str(exc))
