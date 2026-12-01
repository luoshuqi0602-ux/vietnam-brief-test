# 越南金融实证政经简报

每天定时自动收集越南的政治、监管、贸易关税、宏观市场与银行信用新闻，用 AI 统一提炼成中文的「**标题 + 配图 + 1–2 行总结**」，按 5 个金融实证维度分类发布成网页。同时持续积累可导入 Stata / Python / Excel 的**事件底表**和 **Vietcombank 日度汇率序列**，并可推送到飞书、企业微信、Telegram 或邮件。

- **运行方式**：GitHub Actions 定时任务 + GitHub Pages，不需要服务器，不依赖个人电脑
- **更新频率**：每天北京时间约 08:00，也可随时手动运行
- **AI 中文提炼**：零配置支持免费大模型接口（Google Gemini AI Studio 免费版、硅基流动免费 Qwen 模型、Groq 免费版），也可随时切换为 DeepSeek / 通义千问 / OpenAI 等任意 OpenAI 兼容接口

## 文档

| 文档 | 适用对象 | 内容 |
| :--- | :--- | :--- |
| [部署指南](docs/部署指南.md) | 甲方 IT / 管理员 | 从零部署、权限设置、推送配置、上线验收、日常运维、常见问题 |
| [配置说明](docs/配置说明.md) | 运营 / 研究人员 | 修改信源、网站标题、条数、屏蔽词 |
| [更新记录](CHANGELOG.md) | 所有人 | 版本变更 |

## 功能概览

| 模块 | 说明 |
| :--- | :--- |
| 多源采集 | 越南政府官方门户（中/英）、VnExpress、越南央行/统计局/证监会/交易所相关报道、Reuters / Bloomberg / Nikkei Asia / FT 等外媒检索、中文财经媒体；开启 AI 后增加越南语大报 |
| 噪音过滤 | 剔除礼宾外交通稿、软广、行情报价页、娱乐体育、内容农场转载 |
| 去重与配图 | 跨媒体合并同一事件，优先保留权威来源；自动补抓原文配图 |
| 实证分类 | 制度与监管 / 贸易与关税 / 宏观与摩擦 / 政局与反腐 / 信用与银行；标注冲击等级、情绪得分、政策标记、核心实体 |
| 数据沉淀 | `events_dataset.csv` 事件底表、`fx_rates.csv` 汇率序列、`archive/` 往期存档 |
| 推送 | 飞书、企业微信（图文卡片）、Telegram、邮件 |
| 运维保障 | 运行健康检查（`status.json`），严重异常时不覆盖上一期网页并发告警；每次修改配置自动跑校验测试 |

## 目录结构

```text
├── .github/workflows/
│   ├── daily-brief.yml      # 每日定时：自检 → 抓取 → AI 提炼 → 生成网页 → 推送 → 发布
│   └── checks.yml           # 修改代码或配置后自动校验
├── config/settings.json     # 唯一需要日常修改的配置文件
├── app/                     # 程序源码（Python 3.9+，仅用标准库，无第三方依赖）
├── tests/                   # 离线自动化测试
├── docs/                    # 部署指南、配置说明
├── scripts/package_release.py  # 生成交付压缩包
├── local/                   # 乙方本机调试工具（macOS，可选，与云端运行无关）
├── data/                    # 运行数据库（自动生成）
└── output/                  # 网页与数据产出（自动生成）
```

## 本机运行（开发调试用）

```bash
python3 app/run.py                 # 生成一次 output/index.html
python3 app/run.py --serve --open  # 启动本地网页（http://127.0.0.1:8765），支持页面内刷新
python3 -m unittest discover -s tests -v   # 运行测试
python3 scripts/package_release.py         # 生成交付压缩包到 dist/
```
