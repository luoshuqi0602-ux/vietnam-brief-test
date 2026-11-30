#!/usr/bin/env python3
"""构建 / 扩充评测集：eval/eval_set.csv

从全部信源实时抓取（不过滤），按信源分层抽样，写入待标注的评测集。
已存在的条目（及其人工标注）会保留，新抽样的条目追加在后面。

用法：
  python3 scripts/eval_build.py              # 默认抽样 150 条
  python3 scripts/eval_build.py --size 200

标注字段（gold_*）说明见 eval/README.md。
"""

import argparse
import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from concurrent.futures import ThreadPoolExecutor  # noqa: E402

import config  # noqa: E402
import fetcher  # noqa: E402

EVAL_PATH = ROOT / "eval" / "eval_set.csv"
FIELDS = [
    "id", "source_id", "source_name", "lang", "category_hint", "raw_title", "raw_summary", "url", "published_at",
    "gold_relevant", "gold_category", "gold_shock", "gold_note", "label_status",
]


def load_existing():
    if not EVAL_PATH.exists():
        return []
    with EVAL_PATH.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=150, help="评测集目标总条数")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    existing = load_existing()
    have = {r["id"] for r in existing}
    need = max(0, args.size - len(existing))
    if need == 0:
        print(f"评测集已有 {len(existing)} 条，达到目标，无需新增。")
        return

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda s: fetcher._fetch_single_source(s, 25, apply_filter=False), config.SOURCES))

    by_source = {}
    for src, items, err in results:
        if err:
            print(f"  ! {src.name} 抓取失败：{err[:80]}")
            continue
        by_source[src.id] = [i for i in items if i["id"] not in have]

    rng = random.Random(args.seed)
    for items in by_source.values():
        rng.shuffle(items)
    picked = []
    # 按信源轮询抽样，保证覆盖面
    while len(picked) < need and any(by_source.values()):
        for sid in list(by_source):
            if by_source[sid] and len(picked) < need:
                picked.append(by_source[sid].pop())

    rows = existing + [
        {
            "id": it["id"], "source_id": it["source_id"], "source_name": it["source_name"], "lang": it["lang"],
            "category_hint": it["category_hint"], "raw_title": it["raw_title"], "raw_summary": it["raw_summary"][:500],
            "url": it["url"], "published_at": it["published_at"],
            "gold_relevant": "", "gold_category": "", "gold_shock": "", "gold_note": "", "label_status": "unlabeled",
        }
        for it in picked
    ]
    EVAL_PATH.parent.mkdir(exist_ok=True)
    with EVAL_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"评测集共 {len(rows)} 条（新增 {len(picked)} 条）→ {EVAL_PATH}")


if __name__ == "__main__":
    main()
