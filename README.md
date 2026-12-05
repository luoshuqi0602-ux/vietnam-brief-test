# 东盟 11 国金融实证政经简报

每天定时自动收集**东盟全部 11 个成员国**（越南、印尼、泰国、马来西亚、新加坡、菲律宾、柬埔寨、老挝、缅甸、文莱、东帝汶）的政治、监管、贸易关税、宏观市场与银行信用新闻，用 AI 统一提炼成中文的「**标题 + 配图 + 1–2 行总结 + 免梯子中文全文**」，按统一 5 个金融实证维度分类发布到一体化网页终端（左侧栏一键切换 11 国与东盟全景总览）。同时持续积累可导入 Stata / Python / Excel 的**单国及全东盟跨国面板事件底表**、**11 国日度汇率序列**与**每日严格单页 A4 投行宏观晨报 PDF**。

- **运行方式**：GitHub Actions 11 国矩阵并行 + GitHub Pages 一体化站点（零服务器）
- **更新频率**：每天北京时间 **08:30 / 12:00 / 18:00** 自动三更，支持手动按国别或全量触发
- **AI 中文提炼**：零配置支持免费大模型接口（Google Gemini、硅基流动免费 Qwen、Groq），也可切换 DeepSeek / 通义千问 / OpenAI 兼容接口

## 覆盖国家（东盟全部 11 国）

| 分组 | 国家 | 代码 | 配置文件 | 币种 |
| :--- | :--- | :--- | :--- | :--- |
| 核心经济体 ASEAN-6 | 🇻🇳 越南 / Vietnam | `vn` | `config/settings.json` | VND (Vietcombank) |
| 核心经济体 ASEAN-6 | 🇮🇩 印尼 / Indonesia | `id` | `config/countries/id.json` | IDR |
| 核心经济体 ASEAN-6 | 🇹🇭 泰国 / Thailand | `th` | `config/countries/th.json` | THB |
| 核心经济体 ASEAN-6 | 🇲🇾 马来西亚 / Malaysia | `my` | `config/countries/my.json` | MYR |
| 核心经济体 ASEAN-6 | 🇸🇬 新加坡 / Singapore | `sg` | `config/countries/sg.json` | SGD |
| 核心经济体 ASEAN-6 | 🇵🇭 菲律宾 / Philippines | `ph` | `config/countries/ph.json` | PHP |
| 新兴与前沿 CLMBT | 🇰🇭 柬埔寨 / Cambodia | `kh` | `config/countries/kh.json` | KHR |
| 新兴与前沿 CLMBT | 🇱🇦 老挝 / Laos | `la` | `config/countries/la.json` | LAK |
| 新兴与前沿 CLMBT | 🇲🇲 缅甸 / Myanmar | `mm` | `config/countries/mm.json` | MMK |
| 新兴与前沿 CLMBT | 🇧🇳 文莱 / Brunei | `bn` | `config/countries/bn.json` | BND |
| 新兴与前沿 CLMBT | 🇹🇱 东帝汶 / Timor-Leste | `tl` | `config/countries/tl.json` | USD (官方货币) |

## 目录结构

```text
├── .github/workflows/
│   ├── daily-brief.yml      # 每日三更：离线自检 → 11国矩阵并行抓取/AI/PDF → 总览汇编与发布
│   └── checks.yml           # 修改代码或配置后自动校验
├── config/
│   ├── settings.json        # 越南配置文件（向后兼容）
│   └── countries/*.json     # 其余 10 个东盟国家配置文件
├── app/                     # 程序源码（Python 3.9+，仅用标准库，无第三方 pip 依赖）
│   ├── run.py               # 单国/全东盟运行入口（支持 --country vn|id|...|all）
│   ├── assemble.py          # 东盟 11 国全景总览页、联合单页 PDF 与跨国面板 CSV 汇编
│   └── ...                  # config / fetcher / indicators / summarizer / storage / renderer / pdf_exporter / notifier
├── tests/                   # 离线自动化测试（含 11 国配置与汇编测试）
├── data/                    # 越南 news.db 与 data/countries/*.db
└── output/                  # 根目录越南站 + asean/ 总览站 + countries/<code>/ 其余 10 国独立站
```

## 本机运行（开发调试用）

```bash
python3 app/run.py --country vn                 # 仅运行越南
python3 app/run.py --country id,sg,th --assemble # 运行指定多国并更新东盟总览
python3 app/run.py --country all                # 一键运行东盟全部 11 国 + 总览页 + 联合 PDF
python3 app/run.py --country vn --serve --open  # 启动本地网页服务（左侧可直接切换已生成的全部国家）
python3 -m unittest discover -s tests -v        # 运行离线测试
```
