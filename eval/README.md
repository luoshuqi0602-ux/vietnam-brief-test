# 评测集说明

评测集用来**量化**简报质量：每次改规则、改 AI 提示词或换模型，都用同一批标注好的新闻重新打分，看指标是变好还是变差。

## 文件

| 文件 | 说明 |
| :--- | :--- |
| `eval_set.csv` | 评测集：约 150 条从各信源随机抽取的真实新闻及人工标注 |
| `report_rules.md` | 规则模式（无 AI）的评测报告 |
| `report_ai.md` | AI 模式的评测报告（在 GitHub Actions 中运行「质量评测（AI 模式）」生成） |

## 如何复核标注（用 Excel 打开 eval_set.csv）

每条新闻有 4 个需要确认的字段。目前全部是 **AI 预标注**（`label_status = ai_prelabel`），请逐条检查，改对后把 `label_status` 改为 `reviewed`。

| 字段 | 取值 | 判断标准 |
| :--- | :--- | :--- |
| `gold_relevant` | `1` 相关 / `0` 无关 | **对金融实证研究有没有用**：涉及越南的政策法规、监管、关税贸易、宏观数据、市场价格、银行与企业信用、重要人事与反腐、大型投资，算相关；礼宾会见、领导视察讲话、软文广告、娱乐体育、地方民生软新闻、与越南无直接关系的新闻，算无关 |
| `gold_category` | `policy_reg` / `trade_fdi` / `macro_market` / `political_gov` / `corp_credit` | 相关新闻归入哪个维度：制度与监管 / 贸易与关税 / 宏观与摩擦 / 政局与反腐 / 信用与银行（无关的留空） |
| `gold_shock` | `high` / `medium` / `low` | 作为事件研究或准自然实验冲击的潜力：high = 明确的政策或市场冲击（如关税公布、评级调整、新法通过、央行行动）；medium = 值得跟踪的变化；low = 常规动态 |
| `gold_note` | 文字 | 可选，写判断理由，方便以后讨论标准 |

> [!TIP]
> 拿不准的条目，在 `gold_note` 里写上「待讨论」就行。标准需要两边对齐，评测集才有意义。

## 运行评测

```bash
python3 scripts/eval_score.py --no-ai                     # 规则模式，本机即可运行
python3 scripts/eval_score.py --out eval/report_ai.md     # AI 模式（需在 .env 中配置 AI）
python3 scripts/eval_build.py --size 250                  # 扩充评测集到 250 条（已有标注保留）
```

云端：GitHub 仓库 → Actions → 「质量评测（AI 模式）」→ Run workflow，运行完成后在本次运行页面直接看到报告。

## 目标指标

| 指标 | 含义 | 目标 |
| :--- | :--- | :--- |
| 噪音率 | 系统收录的新闻中，被标为无关的比例 | < 10% |
| 召回率 | 被标为相关的新闻中，系统收录的比例 | ≥ 85% |
| 分类准确率 | 相关新闻中，系统分类与人工一致的比例 | ≥ 85% |
