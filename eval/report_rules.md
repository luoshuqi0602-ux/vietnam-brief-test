# 评测报告（2026-11-30 23:42）

- 处理模式：规则
- 已标注条目：119（人工复核 0 条，其余为 AI 预标注）

| 指标 | 结果 | 目标 | 达标 |
| :--- | :--- | :--- | :--- |
| 噪音率（展示内容中无关新闻占比） | 21.9% | < 10% | ❌ |
| 召回率（相关新闻被收录的比例） | 76.9% | ≥ 85% | ❌ |
| 分类准确率 | 81.5% | ≥ 85% | ❌ |
| 冲击等级一致率 | 55.4% | 参考 | |

混淆计数：TP=50 FP=14 FN=15 TN=40

## 分类混淆矩阵（行=人工标注，列=系统判断）

| 人工 \ 系统 | 制度与监管 | 政局与反腐 | 贸易与关税 | 宏观与摩擦 | 信用与银行 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| 制度与监管 | 9 | 1 | 0 | 0 | 0 |
| 政局与反腐 | 2 | 0 | 0 | 0 | 0 |
| 贸易与关税 | 0 | 1 | 27 | 2 | 1 |
| 宏观与摩擦 | 1 | 1 | 0 | 12 | 1 |
| 信用与银行 | 2 | 0 | 0 | 0 | 5 |

## 错例清单

| 类型 | 标题 | 来源 | 人工 | 系统 | 说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 漏收 | Moody's Upgrades Vietnam to Ba1 / Just 'One Notch Away' from Investmen | note | 相关/宏观与摩擦 | 采集过滤/宏观与摩擦 | 主权评级上调（博客转述） |
| 误收（噪音） | Is the Baloch Insurgency’s Landscape Fracturing Again? - The Diplomat  | 国际外媒越南政经 | 无关/- | 收录/宏观与摩擦 | 非越南 |
| 分类错误 | IMF chief praises Vietnam’s economic foundations, reform efforts | Theinvestor | 相关/宏观与摩擦 | 收录/政局与反腐 |  |
| 误收（噪音） | Top leader inspects key infrastructure projects for APEC 2027 | 越南政府门户（英文） | 无关/- | 收录/政局与反腐 | 视察 |
| 漏收 | China’s Chery and Vietnam’s Geleximco Open Car Plant Near Hanoi | The China-Glob | 相关/贸易与关税 | 采集过滤/贸易与关税 | 中资车企 FDI |
| 漏收 | Trump set to add new sweeping tariffs, undeterred by midterms defeat | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 美国新关税（涉及越南） |
| 分类错误 | Vietnam, Russia Deepen Energy Cooperation at APEC Summit | Global Banking | 相关/贸易与关税 | 收录/信用与银行 | 能源合作 |
| 误收（噪音） | 第十一届伊洛瓦底江—湄南河—湄公河经济合作战略（ACMECS）峰会在河内召开 | 越南政府新闻网 | 无关/- | 收录/宏观与摩擦 | 峰会礼宾 |
| 漏收 | Vietnam opens work opportunities for foreigners as new permit rules ta | Tuko News | 相关/制度与监管 | 采集过滤/制度与监管 | 外籍劳工许可新规 |
| 漏收 | Vietnam's capital estimates 2026 growth at 10.26 pct, says official | Xinhua | 相关/宏观与摩擦 | 采集过滤/宏观与摩擦 | 河内 GRDP |
| 分类错误 | Vietnam-China JV launches autos factory, starts building chip, robotic | Reuters | 相关/贸易与关税 | 收录/宏观与摩擦 |  |
| 漏收 | Trump unveils new tariffs over excess industrial capacity, undeterred  | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 产能过剩关税 |
| 分类错误 | LPBank cuts deposit rates, rolls out lending rate reductions in line w | Theinvestor | 相关/信用与银行 | 收录/制度与监管 | 银行跟随央行降息 |
| 漏收 | Chery starts production at Vietnam joint venture plant | Automotive Wor | 相关/贸易与关税 | 采集过滤/贸易与关税 |  |
| 误收（噪音） | Earning 1.5 million won a month, the 'Surprise Jang Dong-gun'… Launche | Money Today | 无关/- | 收录/宏观与摩擦 | 娱乐 |
| 误收（噪音） | Vietnam Hospital Merger Planned for Two Over-Capacity Ho Chi Minh City | Tech Times | 无关/- | 收录/政局与反腐 | 医院合并 |
| 误收（噪音） | HDBank Global Capital Summit 2026: Bridging global expertise, capital  | Adnkronos | 无关/- | 收录/信用与银行 | 企业新闻稿 |
| 漏收 | Five takeaways from Trump's new tariffs | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 |  |
| 分类错误 | Restructuring Vietnam’s Electricity Market: The Politics of Pricing | fulcrum.sg | 相关/制度与监管 | 收录/政局与反腐 | 电力市场改革分析 |
| 误收（噪音） | 越南死刑罪名从44项减至4项，专家：这是改革死刑，而非废除死刑 | DW 德国之声 | 无关/- | 收录/制度与监管 | 重复：司法改革 |
| 误收（噪音） | 黎明兴总理主持第12届柬老缅越合作峰会：就加强四国在三大支柱基础上的战略对接达成一致 | 越南政府新闻网 | 无关/- | 收录/宏观与摩擦 | 峰会礼宾 |
| 分类错误 | Vietnam only Southeast Asian market to see increase in IPO deals in 20 | news.tuoitre | 相关/宏观与摩擦 | 收录/信用与银行 | IPO 市场 |
| 漏收 | Chery's Vietnam joint venture plant begins production with initial ann | CnEVPost | 相关/贸易与关税 | 采集过滤/贸易与关税 | 重复：奇瑞工厂 |
| 分类错误 | Developer of Vietnam's largest airport Long Thanh ordered to vouch for | VnExpress Inte | 相关/政局与反腐 | 收录/制度与监管 | 国企工程问责 |
| 误收（噪音） | Vietnam's top leader predicts 'very large wave' of tourism to Phu Quoc | VnExpress Inte | 无关/- | 收录/政局与反腐 | 旅游 |
| 漏收 | Mexico urges Asian trade partners to crack down on tariff dodging | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 转口规避关税 |
| 分类错误 | LPBank cuts deposit rates, rolls out lending rate reductions in line w | Theinvestor | 相关/信用与银行 | 收录/制度与监管 | 重复：LPBank |
| 误收（噪音） | Woori Bank launches 'New WON' mobile banking app in Vietnam | 헤럴드경제 | 无关/- | 收录/信用与银行 | 银行 App |
| 漏收 | Vietnam IFC in Da Nang welcomes first members and products | VietnamPlus 越通 | 相关/制度与监管 | 采集过滤/制度与监管 | 国际金融中心 |
| 漏收 | UOA Group Wins Vietnam Land Auction in Thu Thiem | TipRanks | 相关/信用与银行 | 采集过滤/信用与银行 | 土地拍卖 |
| 分类错误 | Thailand and Vietnam look beyond US$25bn trade target | Nation Thailan | 相关/贸易与关税 | 收录/政局与反腐 |  |
| 漏收 | Stavian inaugurates 66.5-hectare industrial cluster in Hung Yen | VnExpress 财经 | 相关/贸易与关税 | 采集过滤/宏观与摩擦 | 工业园 |
| 误收（噪音） | 胡国勇副总理会见荷兰驻越南大使 推动半导体和高科技领域合作 | 越南政府新闻网 | 无关/- | 收录/贸易与关税 | 会见 |
| 漏收 | Building economic resilience for Vietnam's next growth phase | en.vneconomy | 相关/宏观与摩擦 | 采集过滤/制度与监管 | 分析 |
| 误收（噪音） | Chen Jining: The Tragedy of the ‘Potential Successor’ in Chinese Polit | 国际外媒越南政经 | 无关/- | 收录/宏观与摩擦 | 非越南 |
| 误收（噪音） | Vietnam's stock market: From two stocks to a launchpad for billionaire | Báo VietNamNet | 无关/- | 收录/宏观与摩擦 | 专题 |
| 分类错误 | Developer of Vietnam's largest airport Long Thanh ordered to vouch for | VnExpress Inte | 相关/政局与反腐 | 收录/制度与监管 | 重复：国企工程问责 |
| 漏收 | Vietnam-China JV launches autos factory, starts building chip, robotic | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 重复 |
| 误收（噪音） | Vietnam–China at APEC 2026: Opportunities in the Greater Bay Area and  | Vietnam Briefi | 无关/- | 收录/制度与监管 | 推广文 |
