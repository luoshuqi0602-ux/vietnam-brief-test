#!/usr/bin/env python3
"""评测打分：用当前版本的过滤 + 分类逻辑重新处理评测集，与人工标注（gold_*）对比，输出质量指标。

用法：
  python3 scripts/eval_score.py            # 规则模式（或 .env 中配置了 AI 时自动用 AI 模式）
  python3 scripts/eval_score.py --no-ai    # 强制规则模式

输出：终端摘要 + eval/report.md（含错例清单，便于针对性改进）
"""

import argparse
import csv
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import config  # noqa: E402
import fetcher  # noqa: E402
import summarizer  # noqa: E402

EVAL_PATH = ROOT / "eval" / "eval_set.csv"
REPORT_PATH = ROOT / "eval" / "report.md"
TARGETS = {"noise_rate": 0.10, "recall": 0.85, "category_acc": 0.85}


def pct(x):
    return "—" if x is None else f"{x * 100:.1f}%"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-ai", action="store_true")
    ap.add_argument("--out", default=str(REPORT_PATH), help="报告输出路径")
    args = ap.parse_args()
    report_path = Path(args.out)

    summarizer.load_dotenv(ROOT / ".env")
    llm_cfg = None if args.no_ai else summarizer.get_llm_config()

    with EVAL_PATH.open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r.get("gold_relevant", "").strip() in ("0", "1")]
    if not rows:
        print("评测集中还没有已标注的条目（gold_relevant 需为 0 或 1）。")
        return

    src_map = {s.id: s for s in config.SOURCES}
    if not llm_cfg:
        skipped = [r for r in rows if src_map.get(r["source_id"]) and src_map[r["source_id"]].requires_llm]
        rows = [r for r in rows if r not in skipped]
        if skipped:
            print(f"规则模式：跳过 {len(skipped)} 条仅在 AI 模式启用的越南语信源条目")
    default_src = config.NewsSource(id="x", name="x", url="https://x", lang="en", category_hint="mixed")
    articles = [
        {"id": r["id"], "raw_title": r["raw_title"], "raw_summary": r["raw_summary"], "source_name": r["source_name"],
         "lang": r["lang"], "category_hint": r["category_hint"]}
        for r in rows
    ]
    preds = summarizer.summarize_articles(articles, llm_cfg=llm_cfg)

    tp = fp = fn = tn = 0
    cat_total = cat_ok = 0
    shock_total = shock_ok = 0
    confusion = defaultdict(Counter)
    errors = []
    for r in rows:
        src = src_map.get(r["source_id"], default_src)
        passed = fetcher._is_empirical_worthy(src, r["raw_title"], r["raw_summary"], r["source_name"])
        p = preds[r["id"]]
        pred_rel = passed and p["is_relevant"]
        gold_rel = r["gold_relevant"].strip() == "1"
        if pred_rel and gold_rel:
            tp += 1
        elif pred_rel and not gold_rel:
            fp += 1
            errors.append(("误收（噪音）", r, p, passed))
        elif not pred_rel and gold_rel:
            fn += 1
            errors.append(("漏收", r, p, passed))
        else:
            tn += 1
        if gold_rel and r.get("gold_category"):
            cat_total += 1
            confusion[r["gold_category"]][p["category"]] += 1
            if p["category"] == r["gold_category"]:
                cat_ok += 1
            elif pred_rel:
                errors.append(("分类错误", r, p, passed))
        if gold_rel and r.get("gold_shock"):
            shock_total += 1
            shock_ok += int(p["shock_level"] == r["gold_shock"])

    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    noise = 1 - precision if precision is not None else None
    cat_acc = cat_ok / cat_total if cat_total else None
    shock_acc = shock_ok / shock_total if shock_total else None
    mode = f"AI（{llm_cfg['model']}）" if llm_cfg else "规则"
    reviewed = sum(1 for r in rows if r.get("label_status") == "reviewed")

    def flag(val, key, higher_better=True):
        if val is None:
            return ""
        ok = val >= TARGETS[key] if higher_better else val <= TARGETS[key]
        return "✅" if ok else "❌"

    lines = [
        f"# 评测报告（{datetime.now().strftime('%Y-%m-%d %H:%M')}）",
        "",
        f"- 处理模式：{mode}",
        f"- 已标注条目：{len(rows)}（人工复核 {reviewed} 条，其余为 AI 预标注）",
        "",
        "| 指标 | 结果 | 目标 | 达标 |",
        "| :--- | :--- | :--- | :--- |",
        f"| 噪音率（展示内容中无关新闻占比） | {pct(noise)} | < 10% | {flag(noise, 'noise_rate', False)} |",
        f"| 召回率（相关新闻被收录的比例） | {pct(recall)} | ≥ 85% | {flag(recall, 'recall')} |",
        f"| 分类准确率 | {pct(cat_acc)} | ≥ 85% | {flag(cat_acc, 'category_acc')} |",
        f"| 冲击等级一致率 | {pct(shock_acc)} | 参考 | |",
        "",
        f"混淆计数：TP={tp} FP={fp} FN={fn} TN={tn}",
        "",
        "## 分类混淆矩阵（行=人工标注，列=系统判断）",
        "",
    ]
    cats = list(config.CATEGORIES)
    lines.append("| 人工 \\ 系统 | " + " | ".join(config.CATEGORIES[c]["label"] for c in cats) + " |")
    lines.append("| :--- |" + " :---: |" * len(cats))
    for g in cats:
        lines.append(f"| {config.CATEGORIES[g]['label']} | " + " | ".join(str(confusion[g][c]) for c in cats) + " |")
    lines += ["", "## 错例清单", "", "| 类型 | 标题 | 来源 | 人工 | 系统 | 说明 |", "| :--- | :--- | :--- | :--- | :--- | :--- |"]
    for kind, r, p, passed in errors:
        gold = f"{'相关' if r['gold_relevant'] == '1' else '无关'}/{config.CATEGORIES.get(r['gold_category'], {}).get('label', '-')}"
        sysv = f"{'收录' if passed and p['is_relevant'] else ('采集过滤' if not passed else '分类剔除')}/{config.CATEGORIES[p['category']]['label']}"
        title = r["raw_title"].replace("|", "/")[:70]
        lines.append(f"| {kind} | {title} | {r['source_name'][:14]} | {gold} | {sysv} | {r.get('gold_note', '').replace('|', '/')[:30]} |")

    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:16]))
    print(f"\n完整报告（含错例）→ {report_path}")


if __name__ == "__main__":
    main()
