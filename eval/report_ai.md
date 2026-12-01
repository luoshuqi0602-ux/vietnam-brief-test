# 评测报告（2026-12-01 22:56）

- 处理模式：AI（Qwen/Qwen2.5-7B-Instruct）
- 已标注条目：150（通过采集初筛 85 条；人工复核 0 条，其余为 AI 预标注）

| 指标 | 结果 | 目标 | 达标 |
| :--- | :--- | :--- | :--- |
| 噪音率（展示内容中无关新闻占比） | 9.2% | < 10% | ✅ |
| 召回率（相关新闻被收录的比例） | 94.5% | ≥ 85% | ✅ |
| 分类准确率 | 91.8% | ≥ 85% | ✅ |
| 中文覆盖率（收录卡片含中文标题） | 100.0% | 100% | ✅ |
| 摘要数字准确率（零编造数字） | 100.0% | 100% | ✅ |
| 冲击等级一致率 | 41.1% | 参考 | |

混淆计数：TP=69 FP=7 FN=4 TN=70

## 分类混淆矩阵（行=人工标注，列=系统判断）

| 人工 \ 系统 | 制度与监管 | 政局与反腐 | 贸易与关税 | 宏观与摩擦 | 信用与银行 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| 制度与监管 | 10 | 1 | 1 | 1 | 0 |
| 政局与反腐 | 0 | 2 | 0 | 0 | 0 |
| 贸易与关税 | 0 | 0 | 30 | 1 | 0 |
| 宏观与摩擦 | 0 | 1 | 0 | 17 | 0 |
| 信用与银行 | 0 | 0 | 1 | 0 | 8 |

## 错例清单

| 类型 | 标题 | 来源 | 人工 | 系统 | 说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 分类错误 | IMF chief praises Vietnam’s economic foundations, reform efforts | Theinvestor | 相关/宏观与摩擦 | 收录/政局与反腐 |  |
| 误收（噪音） | Top leader inspects key infrastructure projects for APEC 2027 | 越南政府门户（英文） | 无关/- | 收录/政局与反腐 | 视察 |
| 分类错误 | Vietnam’s Vingroup plans industrial complex in Tarlac | Manila Standar | 相关/信用与银行 | 收录/贸易与关税 | Vingroup 对外投资 |
| 漏收 | Trump set to add new sweeping tariffs, undeterred by midterms defeat | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 美国新关税（涉及越南） |
| 误收（噪音） | 第十一届伊洛瓦底江—湄南河—湄公河经济合作战略（ACMECS）峰会在河内召开 | 越南政府新闻网 | 无关/- | 收录/宏观与摩擦 | 峰会礼宾 |
| 漏收 | Trump unveils new tariffs over excess industrial capacity, undeterred  | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 产能过剩关税 |
| 误收（噪音） | HDBank Global Capital Summit 2026: Bridging global expertise, capital  | Adnkronos | 无关/- | 收录/信用与银行 | 企业新闻稿 |
| 漏收 | Five takeaways from Trump's new tariffs | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 |  |
| 分类错误 | Restructuring Vietnam’s Electricity Market: The Politics of Pricing | fulcrum.sg | 相关/制度与监管 | 收录/政局与反腐 | 电力市场改革分析 |
| 误收（噪音） | Thanh Hóa tìm giải pháp nâng cao năng lực quản trị chính quyền 2 cấp | VietnamNet 政治 | 无关/- | 收录/政局与反腐 | 地方治理 |
| 漏收 | Mexico urges Asian trade partners to crack down on tariff dodging | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 转口规避关税 |
| 误收（噪音） | Tổng Bí thư, Chủ tịch nước làm việc với Ủy ban Quốc gia APEC 2027, tỉn | VietnamNet 政治 | 无关/- | 收录/政局与反腐 | 视察 |
| 分类错误 | Asian markets shrug off Trump’s tariff threats, even as Vietnam and ot | Fortune | 相关/贸易与关税 | 收录/宏观与摩擦 | 重复 |
| 误收（噪音） | 胡国勇副总理会见荷兰驻越南大使 推动半导体和高科技领域合作 | 越南政府新闻网 | 无关/- | 收录/贸易与关税 | 会见 |
| 分类错误 | 24 nhà máy thủy điện có thể mở rộng thêm 4.250 MW | VnExpress 越文财经 | 相关/制度与监管 | 收录/贸易与关税 | 水电扩容规划 |
| 误收（噪音） | Yếu tố khiến giá vàng chưa thể bứt phá trở lại | Dan Tri 财经 | 无关/- | 收录/宏观与摩擦 | 金价评论 |
| 分类错误 | Vietnam central bank steps up inspections to enforce interest rate cut | Theinvestor | 相关/制度与监管 | 收录/宏观与摩擦 | 央行检查利率执行 |
