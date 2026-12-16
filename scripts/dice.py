#!/usr/bin/env python3
"""高階劇本殺・微規則 AP 資源制 通用骰子、壓力計、心防與角色面板工具（無第三方依賴）"""

import argparse
import random
import re
import sys


def parse_and_roll(expr: str):
    s = expr.strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d+)d(\d+)([+-]\d+)?", s)
    if not m:
        raise ValueError(f"無法解析骰式：{expr}（範例：2d6+2、1d6）")
    num = int(m.group(1))
    sides = int(m.group(2))
    mod = int(m.group(3)) if m.group(3) else 0
    if num < 1 or num > 100 or sides < 2 or sides > 1000:
        raise ValueError("骰子數量或面數超出合理範圍。")
    rolls = [random.randint(1, sides) for _ in range(num)]
    return rolls, mod, sum(rolls) + mod


def do_risk_check(trait_mod: int, extra_mod: int = 0, trait_name: str = "對應特質",
                  action: str = "高風險行動", pressure_name: str = "壓力計", composure_name: str = "心防"):
    d1 = random.randint(1, 6)
    d2 = random.randint(1, 6)
    raw = d1 + d2
    total = raw + trait_mod + extra_mod

    mod_parts = []
    if trait_mod != 0:
        mod_parts.append(f"{trait_name}{trait_mod:+d}")
    if extra_mod != 0:
        mod_parts.append(f"環境修正{extra_mod:+d}")
    mod_str = " ".join(mod_parts) if mod_parts else "+0"

    if total >= 10:
        tier = "圓滿得手（10+）"
        effect = "完美達成目的，不留任何痕跡，無額外代價。"
    elif total >= 7:
        tier = "代價成功（7～9）"
        effect = f"依然達成目的或拿到線索，但須二選一付出代價：① 追加消耗 1 AP 善後；② 留下破綻／驚動旁人（或 {pressure_name} +1）。"
    else:
        tier = "失手露餡（6 以下）"
        effect = f"行動受阻（僅得殘缺情報或未能得手），立即觸發後果：遭盤查驅離、{pressure_name} +1，或 {composure_name} -1。"

    print(f"【2D6 風險判定】{action}")
    print(f"骰點：[{d1}, {d2}] = {raw}（{mod_str}） => 總計：{total}")
    print(f"結果：{tier}")
    print(f"後果：{effect}")


def do_pressure(current: int, delta: int, pressure_name: str = "壓力計"):
    new_val = max(0, min(10, current + delta))
    if new_val <= 3:
        tier = "尚屬安穩（0～3）"
        rule = "正常行動，每幕擁有 4 AP，執法方／權威方仍願聽其分說。"
    elif new_val <= 6:
        tier = "心生猜忌（4～6）"
        rule = "受到暗中盯梢，進出非己區域須先過一次 2D6 擺脫判定（或額外消耗 1 AP 繞路）。"
    elif new_val <= 9:
        tier = "嚴密監控（7～9）"
        rule = "遭到貼身看管與限制；每幕可用行動點降為 3 AP，且所有風險判定結果 -1。"
    else:
        tier = "徹底爆表（10・收押／出局）"
        rule = "權威方徹底翻臉，當場收押、奪權或逐出局（除非終局前被他方勢力強行救出或翻盤）。"

    print(f"【{pressure_name}結算】{current} ({delta:+d}) => {new_val} / 10")
    print(f"警戒狀態：{tier}")
    print(f"規則影響：{rule}")


def do_composure(current: int, loss: int, composure_name: str = "心防", pressure_name: str = "壓力計"):
    new_val = max(0, current - abs(loss))
    print(f"【{composure_name}結算】{current} (-{abs(loss)}) => {new_val} / 5")
    if new_val == 0:
        print(f"狀態：{composure_name}歸零・當場失態潰散！")
        print(f"後果：心理防線崩潰、語無倫次或露出致命破綻，立即使「{pressure_name} +2」，並失去本幕集合階段的主動質詢權（下幕開始時恢復至 2 點）。")
    elif new_val <= 2:
        print("狀態：瀕臨動搖（已接近失態邊緣，請謹慎應對逼問）。")
    else:
        print("狀態：鎮定自若，神色如常。")


ARCHETYPES = {
    "權勢型": ("權勢 +2 ｜ 機敏 +1 ｜ 身手 +0", "適合掌權者、大家長、高階主管、家族主事者；擅長以地位施壓與調度人脈。"),
    "身手型": ("身手 +2 ｜ 機敏 +1 ｜ 權勢 +0", "適合將門出身、保鑣、偵探、特工；擅長夜行潛入、撬鎖制敵與火場搶險。"),
    "機敏型": ("機敏 +2 ｜ 權勢 +1 ｜ 身手 +0", "適合醫師、學者、律師、情報掮客；擅長辨識毒理細節、無痕偽造與看穿謊言。"),
    "均衡型": ("權勢 +1 ｜ 身手 +1 ｜ 機敏 +1", "無明顯短板的全能角，適合靈活遊走於多方勢力之間。"),
}


def do_pregen(archetype: str, pressure_name: str = "壓力計", composure_name: str = "心防"):
    stats, desc = ARCHETYPES[archetype]
    print(f"# 通用高階劇本殺角色面板（{archetype}）")
    print(f"- **定位說明**：{desc}")
    print(f"- **三維特質（總和 +3）**：{stats}")
    print(f"- **每幕行動點（AP）**：4 AP（另享私下密會自由進行＋集合時 1 次免費察言）")
    print(f"- **{composure_name}**：5 / 5")
    print(f"- **初始{pressure_name}**：2 / 10（由 GM 暗記）")
    print(f"- **專屬底牌籌碼（×2）**：請依劇本背景設定 2 項「免擲骰扭轉局勢」的一次性特權。")


def main():
    parser = argparse.ArgumentParser(description="高階劇本殺・微規則 AP 資源制 通用結算工具")
    parser.add_argument("--risk", type=int, metavar="TRAIT_MOD", help="2D6 風險判定，提供對應特質加值（0, 1, 2）")
    parser.add_argument("--extra", type=int, default=0, help="環境或狀態額外修正（如空窗 +2、嚴密監控 -1）")
    parser.add_argument("--trait", type=str, default="對應特質", help="特質名稱（預設：權勢／身手／機敏）")
    parser.add_argument("--action", type=str, default="高風險行動", help="行動簡述")
    parser.add_argument("--roll", type=str, help="通用骰式（如 2d6+1、1d6）")
    parser.add_argument("--pressure", nargs=2, type=int, metavar=("CURRENT", "DELTA"), help="通用壓力計結算（當前值 變動量）")
    parser.add_argument("--pressure-name", type=str, default="壓力計", help="劇本換皮名稱（如「董事會警戒值」「警長懷疑度」）")
    parser.add_argument("--composure", nargs=2, type=int, metavar=("CURRENT", "LOSS"), help="心防結算（當前值 扣除量）")
    parser.add_argument("--composure-name", type=str, default="心防", help="劇本換皮名稱（如「冷靜值」「理智防線」）")
    parser.add_argument("--pregen", type=str, choices=list(ARCHETYPES.keys()), help="輸出通用微規則角色面板（Markdown）")

    args = parser.parse_args()
    ran = False

    if args.risk is not None or args.roll:
        import memory
        if memory.telegram_context():
            raise SystemExit("請以 table.py act 結算 Telegram 行動，避免重擲。")
    if args.risk is not None:
        do_risk_check(args.risk, args.extra, args.trait, args.action, args.pressure_name, args.composure_name)
        ran = True
    if args.roll:
        rolls, mod, total = parse_and_roll(args.roll)
        mod_str = f" {mod:+d}" if mod else ""
        print(f"【投骰】{args.roll} => {rolls}{mod_str} = {total}")
        ran = True
    if args.pressure:
        do_pressure(args.pressure[0], args.pressure[1], args.pressure_name)
        ran = True
    if args.composure:
        do_composure(args.composure[0], args.composure[1], args.composure_name, args.pressure_name)
        ran = True
    if args.pregen:
        do_pregen(args.pregen, args.pressure_name, args.composure_name)
        ran = True

    if not ran:
        parser.print_help()


if __name__ == "__main__":
    main()
