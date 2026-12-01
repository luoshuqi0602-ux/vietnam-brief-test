# 评测报告（2026-12-01 22:57）

- 处理模式：规则
- 已标注条目：119（通过采集初筛 68 条；人工复核 0 条，其余为 AI 预标注）

| 指标 | 结果 | 目标 | 达标 |
| :--- | :--- | :--- | :--- |
| 噪音率（展示内容中无关新闻占比） | 10.3% | < 10% | ❌ |
| 召回率（相关新闻被收录的比例） | 93.8% | ≥ 85% | ✅ |
| 分类准确率 | 95.4% | ≥ 85% | ✅ |
| 中文覆盖率（收录卡片含中文标题） | 17.6% | 100% | ❌ |
| 摘要数字准确率（零编造数字） | 100.0% | 100% | ✅ |
| 冲击等级一致率 | 55.4% | 参考 | |

混淆计数：TP=61 FP=7 FN=4 TN=47

## 分类混淆矩阵（行=人工标注，列=系统判断）

| 人工 \ 系统 | 制度与监管 | 政局与反腐 | 贸易与关税 | 宏观与摩擦 | 信用与银行 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| 制度与监管 | 9 | 1 | 0 | 0 | 0 |
| 政局与反腐 | 0 | 2 | 0 | 0 | 0 |
| 贸易与关税 | 0 | 1 | 30 | 0 | 0 |
| 宏观与摩擦 | 0 | 1 | 0 | 14 | 0 |
| 信用与银行 | 0 | 0 | 0 | 0 | 7 |

## 错例清单

| 类型 | 标题 | 来源 | 人工 | 系统 | 说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 误收（噪音） | Laos, Vietnam agree to deepen ties, accelerate key development project | Vientiane Time | 无关/- | 收录/政局与反腐 | 双边外交 |
| 分类错误 | IMF chief praises Vietnam’s economic foundations, reform efforts | Theinvestor | 相关/宏观与摩擦 | 收录/政局与反腐 |  |
| 误收（噪音） | Top leader inspects key infrastructure projects for APEC 2027 | 越南政府门户（英文） | 无关/- | 收录/政局与反腐 | 视察 |
| 漏收 | Trump set to add new sweeping tariffs, undeterred by midterms defeat | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 美国新关税（涉及越南） |
| 误收（噪音） | 第十一届伊洛瓦底江—湄南河—湄公河经济合作战略（ACMECS）峰会在河内召开 | 越南政府新闻网 | 无关/- | 收录/宏观与摩擦 | 峰会礼宾 |
| 漏收 | Trump unveils new tariffs over excess industrial capacity, undeterred  | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 产能过剩关税 |
| 误收（噪音） | HDBank Global Capital Summit 2026: Bridging global expertise, capital  | Adnkronos | 无关/- | 收录/信用与银行 | 企业新闻稿 |
| 漏收 | Five takeaways from Trump's new tariffs | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 |  |
| 分类错误 | Restructuring Vietnam’s Electricity Market: The Politics of Pricing | fulcrum.sg | 相关/制度与监管 | 收录/政局与反腐 | 电力市场改革分析 |
| 误收（噪音） | 越南死刑罪名从44项减至4项，专家：这是改革死刑，而非废除死刑 | DW 德国之声 | 无关/- | 收录/制度与监管 | 重复：司法改革 |
| 误收（噪音） | 黎明兴总理主持第12届柬老缅越合作峰会：就加强四国在三大支柱基础上的战略对接达成一致 | 越南政府新闻网 | 无关/- | 收录/宏观与摩擦 | 峰会礼宾 |
| 漏收 | Mexico urges Asian trade partners to crack down on tariff dodging | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 转口规避关税 |
| 分类错误 | Thailand and Vietnam look beyond US$25bn trade target | Nation Thailan | 相关/贸易与关税 | 收录/政局与反腐 |  |
| 误收（噪音） | 胡国勇副总理会见荷兰驻越南大使 推动半导体和高科技领域合作 | 越南政府新闻网 | 无关/- | 收录/贸易与关税 | 会见 |
