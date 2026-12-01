#!/usr/bin/env python3
"""评测打分：用当前版本的过滤 + 分类 + 摘要数字核对逻辑处理评测集，与人工标注（gold_*）对比。

用法：
  python3 scripts/eval_score.py            # AI 模式（.env 或环境变量中配置了大模型 Key 时自动启用）
  python3 scripts/eval_score.py --no-ai    # 强制规则模式

输出：终端摘要 + eval/report_ai.md / eval/report_rules.md（含错例清单）
"""

import argparse
import csv
import re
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
TARGETS = {
    "noise_rate": 0.10,
    "recall": 0.85,
    "category_acc": 0.85,
    "zh_rate": 1.00,
    "num_acc": 1.00,
}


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

    passed_map = {}
    articles_for_ai = []
    articles_all = []
    for r in rows:
        src = src_map.get(r["source_id"], default_src)
        passed = fetcher._is_empirical_worthy(src, r["raw_title"], r["raw_summary"], r["source_name"])
        passed_map[r["id"]] = passed
        art = {
            "id": r["id"],
            "raw_title": r["raw_title"],
            "raw_summary": r["raw_summary"],
            "source_name": r["source_name"],
            "lang": r["lang"],
            "category_hint": r["category_hint"],
            "published_at": r.get("published_at", ""),
        }
        articles_all.append(art)
        if passed:
            articles_for_ai.append(art)

    if llm_cfg:
        # 评测时不截断，全量通过 AI 处理所有通过采集过滤的候选条目
        eval_cfg = {**llm_cfg, "max_items": len(articles_for_ai) + 10}
        preds = summarizer.summarize_articles(articles_for_ai, llm_cfg=eval_cfg)
        for art in articles_all:
            if art["id"] not in preds:
                preds[art["id"]] = summarizer.process_heuristic(art)
    else:
        preds = summarizer.summarize_articles(articles_all, llm_cfg=None)

    tp = fp = fn = tn = 0
    cat_total = cat_ok = 0
    shock_total = shock_ok = 0
    zh_total = zh_ok = 0
    num_total = num_ok = 0
    confusion = defaultdict(Counter)
    errors = []

    for r in rows:
        passed = passed_map[r["id"]]
        p = preds[r["id"]]
        pred_rel = passed and p["is_relevant"]
        gold_rel = r["gold_relevant"].strip() == "1"

        if pred_rel:
            zh_total += 1
            if re.search(r"[\u4e00-\u9fff]", p.get("title", "")):
                zh_ok += 1
            num_total += 1
            src_text = f"{r['raw_title']} {r['raw_summary']}"
            _, is_num_clean = summarizer.verify_and_clean_numbers(
                p.get("summary", ""), src_text, published_at=r.get("published_at", "")
            )
            if is_num_clean:
                num_ok += 1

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
    zh_rate = zh_ok / zh_total if zh_total else None
    num_acc = num_ok / num_total if num_total else None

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
        f"- 已标注条目：{len(rows)}（通过采集初筛 {len(articles_for_ai)} 条；人工复核 {reviewed} 条，其余为 AI 预标注）",
        "",
        "| 指标 | 结果 | 目标 | 达标 |",
        "| :--- | :--- | :--- | :--- |",
        f"| 噪音率（展示内容中无关新闻占比） | {pct(noise)} | < 10% | {flag(noise, 'noise_rate', False)} |",
        f"| 召回率（相关新闻被收录的比例） | {pct(recall)} | ≥ 85% | {flag(recall, 'recall')} |",
        f"| 分类准确率 | {pct(cat_acc)} | ≥ 85% | {flag(cat_acc, 'category_acc')} |",
        f"| 中文覆盖率（收录卡片含中文标题） | {pct(zh_rate)} | 100% | {flag(zh_rate, 'zh_rate')} |",
        f"| 摘要数字准确率（零编造数字） | {pct(num_acc)} | 100% | {flag(num_acc, 'num_acc')} |",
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
        sysv = f"{'收录' if passed and p['is_relevant'] else ('采集过滤' if not passed else 'AI剔除')}/{config.CATEGORIES[p['category']]['label']}"
        title = r["raw_title"].replace("|", "/")[:70]
        lines.append(f"| {kind} | {title} | {r['source_name'][:14]} | {gold} | {sysv} | {r.get('gold_note', '').replace('|', '/')[:30]} |")

    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:19]))
    print(f"\n完整报告（含错例）→ {report_path}")


if __name__ == "__main__":
    main()
