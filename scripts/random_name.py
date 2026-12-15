#!/usr/bin/env python3
"""多題材高階劇本殺隨機姓名生成器（支援古風宮廷／民國／現代都會／歐式莊園）"""

import argparse
import random

POOLS = {
    "palace": {
        "lead": ["烏拉那拉・靜姝", "鈕祜祿・明玥", "富察・知微", "赫舍里・舒瑤", "沈清婉", "蘇映雪", "顧昭華", "葉赫那拉・凝霜"],
        "support": ["翠微（宮女）", "秋菊（宮女）", "素心（宮女）", "曹進忠（總管太監）", "小順子（小太監）", "林致遠（御醫）", "周明遠（院判）"],
    },
    "republic": {
        "lead": ["沈慕白", "陸曼卿", "顧承澤", "林晚晴", "霍景深", "蘇韻如", "傅懷安", "葉青瀾"],
        "support": ["陳伯（老管家）", "阿福（車夫）", "周探長（巡捕房）", "白醫生（留洋醫師）", "翠紅（姨太太丫鬟）", "趙副官（督軍隨從）"],
    },
    "modern": {
        "lead": ["林紀衡", "陳語彤", "周彥辰", "蘇品妍", "江承翰", "許知夏", "高明軒", "唐若琳"],
        "support": ["吳秘書（特助）", "張法務（企業律師）", "李保全（夜班隊長）", "何醫師（私人醫生）", "劉會計（財務長）", "鄭記者（財經媒體）"],
    },
    "manor": {
        "lead": ["亞瑟・布萊克伍德", "艾莉諾・范斯", "朱利安・莫羅", "維多利亞・克勞福德", "塞巴斯蒂安・格雷", "克萊兒・杜邦"],
        "support": ["阿爾弗雷德（老管家）", "瑪莎（女僕長）", "亨利醫師（家庭醫生）", "托馬斯（園丁）", "格雷戈里（公證律師）"],
    },
}


def main():
    parser = argparse.ArgumentParser(description="多題材劇本殺隨機姓名生成器")
    parser.add_argument("--theme", choices=list(POOLS.keys()), default="modern",
                        help="題材：palace(古風宮廷)、republic(民國)、modern(現代都會)、manor(歐式莊園)")
    parser.add_argument("--role", choices=["lead", "support", "all"], default="all",
                        help="角色層級：lead(核心角色)、support(配角/僕役/執法者)、all(混合)")
    parser.add_argument("--count", type=int, default=5, help="生成數量")
    args = parser.parse_args()

    if args.role == "all":
        pool = POOLS[args.theme]["lead"] + POOLS[args.theme]["support"]
    else:
        pool = POOLS[args.theme][args.role]

    chosen = random.sample(pool, k=min(len(pool), max(1, args.count)))
    for i, name in enumerate(chosen, 1):
        print(f"{i}. {name}")


if __name__ == "__main__":
    main()
