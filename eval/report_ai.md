# 评测报告（2026-12-01 14:19）

- 处理模式：AI（Qwen/Qwen2.5-7B-Instruct）
- 已标注条目：150（人工复核 0 条，其余为 AI 预标注）

| 指标 | 结果 | 目标 | 达标 |
| :--- | :--- | :--- | :--- |
| 噪音率（展示内容中无关新闻占比） | 35.1% | < 10% | ❌ |
| 召回率（相关新闻被收录的比例） | 68.5% | ≥ 85% | ❌ |
| 分类准确率 | 65.8% | ≥ 85% | ❌ |
| 冲击等级一致率 | 47.9% | 参考 | |

混淆计数：TP=50 FP=27 FN=23 TN=50

## 分类混淆矩阵（行=人工标注，列=系统判断）

| 人工 \ 系统 | 制度与监管 | 政局与反腐 | 贸易与关税 | 宏观与摩擦 | 信用与银行 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| 制度与监管 | 6 | 1 | 0 | 6 | 0 |
| 政局与反腐 | 2 | 0 | 0 | 0 | 0 |
| 贸易与关税 | 0 | 1 | 21 | 8 | 1 |
| 宏观与摩擦 | 1 | 0 | 0 | 16 | 1 |
| 信用与银行 | 2 | 0 | 0 | 2 | 5 |

## 错例清单

| 类型 | 标题 | 来源 | 人工 | 系统 | 说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 漏收 | Moody's Upgrades Vietnam to Ba1 / Just 'One Notch Away' from Investmen | note | 相关/宏观与摩擦 | 采集过滤/宏观与摩擦 | 主权评级上调（博客转述） |
| 误收（噪音） | Is the Baloch Insurgency’s Landscape Fracturing Again? - The Diplomat  | 国际外媒越南政经 | 无关/- | 收录/宏观与摩擦 | 非越南 |
| 误收（噪音） | Nguyên Thủ tướng Phạm Minh Chính nhận danh hiệu Tiến sĩ danh dự | VietnamNet 政治 | 无关/- | 收录/政局与反腐 | 荣誉学位 |
| 误收（噪音） | Đưa sâm quý lên núi Hoàng Liên Sơn, mở hướng phát triển kinh tế dưới t | VietnamNet 财经 | 无关/- | 收录/信用与银行 | 农林软新闻 |
| 误收（噪音） | Shopee đưa văn hóa đại chúng vào hoạt động mua sắm kết hợp giải trí | VnExpress 越文财经 | 无关/- | 收录/宏观与摩擦 | 企业软文 |
| 分类错误 | Giao dịch tài sản mã hóa từ 1.000 USD phải nhận biết khách hàng | Dan Tri 财经 | 相关/制度与监管 | 收录/宏观与摩擦 | 加密资产 KYC 新规 |
| 漏收 | China’s Chery and Vietnam’s Geleximco Open Car Plant Near Hanoi | The China-Glob | 相关/贸易与关税 | 采集过滤/宏观与摩擦 | 中资车企 FDI |
| 漏收 | Trump set to add new sweeping tariffs, undeterred by midterms defeat | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 美国新关税（涉及越南） |
| 分类错误 | Vietnam, Russia Deepen Energy Cooperation at APEC Summit | Global Banking | 相关/贸易与关税 | 收录/信用与银行 | 能源合作 |
| 漏收 | 美国提议对欧盟商品征收最高可达20%的关税，对越南适用20%的关税税率 | TradingView | 相关/贸易与关税 | 分类剔除/宏观与摩擦 | 美对越 20% 关税 |
| 漏收 | Vietnam’s GDP per capita could reach $30,000 by 2045 | VnExpress 财经 | 相关/宏观与摩擦 | 分类剔除/宏观与摩擦 | 世行长期展望 |
| 漏收 | Lãi suất ngân hàng hôm nay 30/11/2026: Ngân hàng lớn hạ sâu lãi suất t | VietnamNet 财经 | 相关/宏观与摩擦 | 分类剔除/宏观与摩擦 | 存款利率下调 |
| 分类错误 | Doanh nghiệp đề xuất mở rộng nguồn thu từ pin lưu trữ điện | VnExpress 越文财经 | 相关/制度与监管 | 收录/宏观与摩擦 | 储能政策建议 |
| 漏收 | Vietnam opens work opportunities for foreigners as new permit rules ta | Tuko News | 相关/制度与监管 | 采集过滤/宏观与摩擦 | 外籍劳工许可新规 |
| 漏收 | What Pandora, Lego reveal about Vietnam’s next act for greener, smarte | The Business T | 相关/贸易与关税 | 分类剔除/宏观与摩擦 |  |
| 漏收 | Vietnam's capital estimates 2026 growth at 10.26 pct, says official | Xinhua | 相关/宏观与摩擦 | 采集过滤/宏观与摩擦 | 河内 GRDP |
| 漏收 | Vietnam-China JV launches autos factory, starts building chip, robotic | Reuters | 相关/贸易与关税 | 分类剔除/宏观与摩擦 |  |
| 漏收 | Vietnam's New Trading Rules for Foreign Investors | Global Advisor | 相关/制度与监管 | 分类剔除/宏观与摩擦 | 外资交易新规 |
| 漏收 | Trump unveils new tariffs over excess industrial capacity, undeterred  | Reuters | 相关/贸易与关税 | 采集过滤/宏观与摩擦 | 产能过剩关税 |
| 分类错误 | LPBank cuts deposit rates, rolls out lending rate reductions in line w | Theinvestor | 相关/信用与银行 | 收录/制度与监管 | 银行跟随央行降息 |
| 误收（噪音） | Thủ tướng Vanuatu và phu nhân đến Hà Nội | VietnamNet 政治 | 无关/- | 收录/政局与反腐 | 礼宾 |
| 误收（噪音） | Những vụ thao túng giá vàng bị phanh phui: Nhiều ngân hàng quốc tế phả | VietnamNet 财经 | 无关/- | 收录/信用与银行 | 非越南 |
| 误收（噪音） | Chuyên gia dự báo giá vàng tăng trở lại vào tuần tới | VnExpress 越文财经 | 无关/- | 收录/宏观与摩擦 | 行情预测 |
| 误收（噪音） | Lý do bất ngờ về nhiều cửa hàng xăng dầu ở miền Tây đóng cửa | Dan Tri 财经 | 无关/- | 收录/宏观与摩擦 | 地方加油站 |
| 漏收 | Chery starts production at Vietnam joint venture plant | Automotive Wor | 相关/贸易与关税 | 采集过滤/宏观与摩擦 |  |
| 误收（噪音） | Earning 1.5 million won a month, the 'Surprise Jang Dong-gun'… Launche | Money Today | 无关/- | 收录/宏观与摩擦 | 娱乐 |
| 误收（噪音） | Vietnam Hospital Merger Planned for Two Over-Capacity Ho Chi Minh City | Tech Times | 无关/- | 收录/政局与反腐 | 医院合并 |
| 误收（噪音） | HDBank Global Capital Summit 2026: Bridging global expertise, capital  | Adnkronos | 无关/- | 收录/信用与银行 | 企业新闻稿 |
| 漏收 | Five takeaways from Trump's new tariffs | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 |  |
| 分类错误 | Restructuring Vietnam’s Electricity Market: The Politics of Pricing | fulcrum.sg | 相关/制度与监管 | 收录/政局与反腐 | 电力市场改革分析 |
| 误收（噪音） | 越南死刑罪名从44项减至4项，专家：这是改革死刑，而非废除死刑 | DW 德国之声 | 无关/- | 收录/制度与监管 | 重复：司法改革 |
| 误收（噪音） | 黎明兴总理主持第12届柬老缅越合作峰会：就加强四国在三大支柱基础上的战略对接达成一致 | 越南政府新闻网 | 无关/- | 收录/宏观与摩擦 | 峰会礼宾 |
| 误收（噪音） | Thanh Hóa tìm giải pháp nâng cao năng lực quản trị chính quyền 2 cấp | VietnamNet 政治 | 无关/- | 收录/政局与反腐 | 地方治理 |
| 漏收 | Hai công ty sữa lớn tại Việt Nam sắp “chia tiền” hơn 3.300 tỷ đồng | Dan Tri 财经 | 相关/信用与银行 | 分类剔除/宏观与摩擦 | 乳企分红 |
| 分类错误 | Vietnam only Southeast Asian market to see increase in IPO deals in 20 | news.tuoitre | 相关/宏观与摩擦 | 收录/信用与银行 | IPO 市场 |
| 漏收 | Chery's Vietnam joint venture plant begins production with initial ann | CnEVPost | 相关/贸易与关税 | 采集过滤/贸易与关税 | 重复：奇瑞工厂 |
| 分类错误 | Developer of Vietnam's largest airport Long Thanh ordered to vouch for | VnExpress Inte | 相关/政局与反腐 | 收录/制度与监管 | 国企工程问责 |
| 误收（噪音） | Vietnam's top leader predicts 'very large wave' of tourism to Phu Quoc | VnExpress Inte | 无关/- | 收录/政局与反腐 | 旅游 |
| 漏收 | Mexico urges Asian trade partners to crack down on tariff dodging | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 转口规避关税 |
| 分类错误 | LPBank cuts deposit rates, rolls out lending rate reductions in line w | Theinvestor | 相关/信用与银行 | 收录/制度与监管 | 重复：LPBank |
| 漏收 | 美国拟对越南加征35%关税 越南加紧谈判求达协议 | 联合早报 | 相关/贸易与关税 | 分类剔除/宏观与摩擦 |  |
| 漏收 | Vietnam IFC in Da Nang welcomes first members and products | VietnamPlus 越通 | 相关/制度与监管 | 采集过滤/宏观与摩擦 | 国际金融中心 |
| 漏收 | UOA Group Wins Vietnam Land Auction in Thu Thiem | TipRanks | 相关/信用与银行 | 采集过滤/信用与银行 | 土地拍卖 |
| 分类错误 | Thailand and Vietnam look beyond US$25bn trade target | Nation Thailan | 相关/贸易与关税 | 收录/政局与反腐 |  |
| 漏收 | Stavian inaugurates 66.5-hectare industrial cluster in Hung Yen | VnExpress 财经 | 相关/贸易与关税 | 采集过滤/宏观与摩擦 | 工业园 |
| 误收（噪音） | 胡国勇副总理会见荷兰驻越南大使 推动半导体和高科技领域合作 | 越南政府新闻网 | 无关/- | 收录/贸易与关税 | 会见 |
| 误收（噪音） | Thời gian công tác trước bổ nhiệm có được tính trợ cấp một lần khi ngh | VietnamNet 政治 | 无关/- | 收录/政局与反腐 | 社保问答 |
| 误收（噪音） | Từ hộ nghèo đến chủ vườn cây tiền tỷ, nông dân Khánh Sơn đổi đời | VietnamNet 财经 | 无关/- | 收录/信用与银行 | 农业软新闻 |
| 分类错误 | 24 nhà máy thủy điện có thể mở rộng thêm 4.250 MW | VnExpress 越文财经 | 相关/制度与监管 | 收录/宏观与摩擦 | 水电扩容规划 |
| 误收（噪音） | Yếu tố khiến giá vàng chưa thể bứt phá trở lại | Dan Tri 财经 | 无关/- | 收录/宏观与摩擦 | 金价评论 |
| 漏收 | Building economic resilience for Vietnam's next growth phase | en.vneconomy | 相关/宏观与摩擦 | 采集过滤/制度与监管 | 分析 |
| 误收（噪音） | Chen Jining: The Tragedy of the ‘Potential Successor’ in Chinese Polit | 国际外媒越南政经 | 无关/- | 收录/宏观与摩擦 | 非越南 |
| 误收（噪音） | Vietnam's stock market: From two stocks to a launchpad for billionaire | Báo VietNamNet | 无关/- | 收录/宏观与摩擦 | 专题 |
| 误收（噪音） | Báo VietNamNet và Viện Hàn lâm Khoa học xã hội Việt Nam hợp tác lan tỏ | VietnamNet 政治 | 无关/- | 收录/政局与反腐 | 媒体合作 |
| 误收（噪音） | Giá vàng bật gần 230 USD từ đáy 15 tháng, đà hồi phục có bền? | VietnamNet 财经 | 无关/- | 收录/信用与银行 | 国际金价 |
| 误收（噪音） | Nhân viên ngân hàng làm TikToker huy động vốn | VnExpress 越文财经 | 无关/- | 收录/宏观与摩擦 | 软新闻 |
| 分类错误 | Developer of Vietnam's largest airport Long Thanh ordered to vouch for | VnExpress Inte | 相关/政局与反腐 | 收录/制度与监管 | 重复：国企工程问责 |
| 漏收 | Vietnam-China JV launches autos factory, starts building chip, robotic | Reuters | 相关/贸易与关税 | 采集过滤/贸易与关税 | 重复 |
| 误收（噪音） | Vietnam–China at APEC 2026: Opportunities in the Greater Bay Area and  | Vietnam Briefi | 无关/- | 收录/制度与监管 | 推广文 |
| 误收（噪音） | Hai phu nhân Thủ tướng Việt Nam, Thái Lan dạo Hồ Gươm, vẽ tranh Hàng T | VietnamNet 政治 | 无关/- | 收录/政局与反腐 | 礼宾 |
| 误收（噪音） | Cô gái người Mông đưa nông sản vùng cao lên mạng xã hội | VietnamNet 财经 | 无关/- | 收录/信用与银行 | 软新闻 |
| 分类错误 | Tiến sĩ công nghệ làm Tổng giám đốc Sunshine Group | VnExpress 越文财经 | 相关/信用与银行 | 收录/宏观与摩擦 | 企业高管任命 |
