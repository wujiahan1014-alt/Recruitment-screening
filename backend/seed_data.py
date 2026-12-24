"""本地造数据：职位与简历全部本地生成，不接任何外部数据源。

简历的「技能」与「项目经历」分开成两个字段，作为两维匹配度的依据。
"""
from __future__ import annotations

from . import db

# ============================================================== 在招职位（6 个）
JOBS: list[dict] = [
    {
        "job_name": "后端开发工程师",
        "salary_min": 20,
        "salary_max": 30,
        "salary_text": "20-30K",
        "status": "在招",
        "requirements": (
            "负责核心交易链路的服务端设计与开发。要求熟练掌握 Java 与 Spring Boot / Spring Cloud 微服务体系，"
            "能独立完成从需求拆解到上线的全流程；熟悉 MySQL 索引与慢 SQL 优化、Redis 缓存设计；"
            "熟悉 Kafka / RocketMQ 等消息队列，理解分布式事务与最终一致性；"
            "有高并发场景（QPS 千级以上）经验，熟悉 Docker 与 Kubernetes 部署；"
            "具备良好的工程素养，能推动接口规范与稳定性建设。"
        ),
        "skills": [
            "Java", "Spring Boot", "Spring Cloud", "微服务", "MySQL", "Redis",
            "Kafka", "消息队列", "分布式", "高并发", "Docker", "Kubernetes",
        ],
    },
    {
        "job_name": "数据分析师",
        "salary_min": 18,
        "salary_max": 25,
        "salary_text": "18-25K",
        "status": "在招",
        "requirements": (
            "负责业务指标体系搭建与专题分析，输出可落地的经营决策建议。"
            "要求精通 SQL，能独立完成复杂口径的取数与校验；熟练使用 Python / Pandas 做数据清洗与分析；"
            "熟悉 Hive / Spark 等大数据工具，能沉淀分层数仓表；"
            "掌握 A/B 实验设计与显著性判断，能识别指标异动并归因；"
            "熟练使用 Tableau 或同类 BI 工具产出可视化看板，具备把分析结论讲清楚的能力。"
        ),
        "skills": [
            "SQL", "Python", "Pandas", "Hive", "Spark", "Tableau",
            "指标体系", "A/B测试", "数据可视化", "业务分析",
        ],
    },
    {
        "job_name": "测试开发工程师",
        "salary_min": 16,
        "salary_max": 22,
        "salary_text": "16-22K",
        "status": "暂停",
        "requirements": (
            "负责质量保障体系建设与测试工具平台开发。要求熟练使用 Python 编写自动化测试，"
            "熟悉 Pytest 测试框架与接口自动化方案；掌握 Selenium / Appium 等 UI 自动化工具；"
            "熟悉 Jenkins 持续集成流水线，能在 Kubernetes 环境中维护测试任务；"
            "具备性能测试与压测经验，能定位瓶颈并给出优化建议。"
        ),
        "skills": [
            "Python", "Pytest", "Selenium", "接口自动化", "Jenkins",
            "Kubernetes", "性能测试", "CI/CD", "Appium",
        ],
    },
    {
        "job_name": "前端开发工程师",
        "salary_min": 18,
        "salary_max": 28,
        "salary_text": "18-28K",
        "status": "在招",
        "requirements": (
            "负责中后台与数据可视化产品的前端研发。要求熟练掌握 Vue 或 React 框架并理解其原理，"
            "熟悉 TypeScript 与工程化构建（Webpack / Vite）；"
            "具备组件化与状态管理设计能力，能沉淀可复用组件库；"
            "熟悉前端性能优化手段（首屏加载、渲染性能、打包体积治理）；"
            "有 Node.js 服务端渲染或 BFF 经验者优先。"
        ),
        "skills": [
            "Vue", "React", "TypeScript", "Webpack", "Vite", "Node.js",
            "组件化", "性能优化", "状态管理",
        ],
    },
    {
        "job_name": "大数据开发工程师",
        "salary_min": 25,
        "salary_max": 35,
        "salary_text": "25-35K",
        "status": "在招",
        "requirements": (
            "负责离线与实时数据链路建设。要求熟悉 Hive / Spark 离线计算，"
            "掌握 Flink 实时计算与 Kafka 数据接入；"
            "具备数仓分层建模能力（ODS/DWD/DWS/ADS），能治理数据质量与元数据；"
            "熟悉 Java 或 Scala 开发，能对 Spark 任务做性能调优；"
            "有亿级数据量处理经验者优先。"
        ),
        "skills": [
            "Hive", "Spark", "Flink", "Kafka", "数仓建模", "Java",
            "Scala", "实时计算", "数据治理", "性能调优",
        ],
    },
    {
        "job_name": "算法工程师（推荐方向）",
        "salary_min": 30,
        "salary_max": 45,
        "salary_text": "30-45K",
        "status": "在招",
        "requirements": (
            "负责推荐系统召回与排序算法研发。要求扎实的机器学习与深度学习基础，"
            "熟悉推荐算法（协同过滤、双塔召回、DIN/DeepFM 等）并有线上落地经验；"
            "熟练使用 Python 与 PyTorch 搭建训练与推理链路；"
            "具备特征工程与离线/在线特征一致性治理能力；"
            "熟悉 Spark 处理大规模样本，能独立完成 A/B 实验与效果归因。"
        ),
        "skills": [
            "Python", "机器学习", "深度学习", "推荐算法", "PyTorch",
            "特征工程", "Spark", "A/B测试", "排序模型",
        ],
    },
]


# ============================================================== 候选人简历（10 份）
RESUMES: list[dict] = [
    {
        "name": "张伟",
        "years": 5,
        "expect_salary": "26K",
        "education": "本科 · 计算机科学与技术",
        "current_title": "高级后端开发工程师",
        "skills": [
            "Java", "Spring Boot", "Spring Cloud", "微服务", "MySQL", "Redis",
            "Kafka", "消息队列", "分布式事务", "Docker", "Kubernetes", "高并发",
            "MyBatis", "Nacos", "JVM调优",
        ],
        "projects": [
            {
                "name": "电商订单中台重构",
                "role": "核心开发 / 模块负责人",
                "period": "2022.03 - 2023.08",
                "desc": (
                    "主导订单履约链路的服务拆分，把单体应用按领域拆成订单、库存、履约三个 Spring Cloud 微服务，"
                    "用 Nacos 做注册与配置中心。针对大促期间的下单峰值，引入 Redis 预扣库存 + Kafka 异步削峰，"
                    "将下单接口 P99 从 850ms 降到 210ms，支撑 QPS 1.2 万。"
                    "设计基于本地消息表 + 定时补偿的分布式事务方案，解决库存与订单的最终一致性问题，"
                    "上线后资损类工单下降 92%。"
                ),
                "tech": ["Java", "Spring Cloud", "微服务", "Redis", "Kafka", "MySQL", "高并发", "分布式事务"],
            },
            {
                "name": "统一支付网关",
                "role": "后端开发",
                "period": "2021.05 - 2022.02",
                "desc": (
                    "负责聚合支付网关的渠道适配层开发，对接微信、支付宝、银联等 7 个渠道，"
                    "抽象统一的下单/退款/对账接口。使用 MyBatis 做分库分表路由，MySQL 单表控制在 2000 万行以内；"
                    "引入 Sentinel 做渠道级熔断降级，并基于 Docker + Kubernetes 完成灰度发布，"
                    "使新渠道接入周期从 10 人日压缩到 3 人日。"
                ),
                "tech": ["Java", "Spring Boot", "MySQL", "Docker", "Kubernetes", "MyBatis"],
            },
            {
                "name": "JVM 稳定性专项",
                "role": "技术负责人",
                "period": "2023.09 - 2024.03",
                "desc": (
                    "牵头排查线上频繁 Full GC 问题，通过 MAT 分析堆转储定位到大对象缓存泄漏，"
                    "重构本地缓存并调整 G1 参数，Full GC 频次由日均 40 次降至 2 次以内。"
                    "沉淀 JVM 监控看板与告警规则，被三个业务线复用。"
                ),
                "tech": ["Java", "JVM调优", "MySQL"],
            },
        ],
    },
    {
        "name": "李静",
        "years": 4,
        "expect_salary": "22K",
        "education": "硕士 · 应用统计",
        "current_title": "高级数据分析师",
        "skills": [
            "SQL", "Python", "Pandas", "Hive", "Spark", "Tableau", "指标体系",
            "A/B测试", "数据可视化", "用户增长", "NumPy", "统计学", "漏斗分析",
        ],
        "projects": [
            {
                "name": "用户增长指标体系与看板",
                "role": "分析负责人",
                "period": "2022.06 - 2023.10",
                "desc": (
                    "从 0 搭建覆盖拉新、激活、留存、变现四条链路的指标体系，定义 68 个原子指标与统一口径，"
                    "用 Hive 沉淀 DWS 层宽表，通过 Tableau 输出 5 张总裁办周会看板，"
                    "把「日活下滑」类问题的定位时间从 3 天缩短到 2 小时。"
                ),
                "tech": ["SQL", "Hive", "Tableau", "指标体系", "数据可视化"],
            },
            {
                "name": "会员定价 A/B 实验平台",
                "role": "实验设计与分析",
                "period": "2023.03 - 2024.01",
                "desc": (
                    "负责会员套餐改价的实验设计与效果评估，用 Python + Pandas 完成样本量计算与分层抽样，"
                    "基于双样本 t 检验与 bootstrap 判断显著性，累计跑通 23 组实验，"
                    "推动年卡定价上浮 8% 且续费率未下降，年化增收约 1400 万。"
                ),
                "tech": ["Python", "Pandas", "A/B测试", "统计学", "SQL"],
            },
            {
                "name": "渠道投放归因分析",
                "role": "分析师",
                "period": "2021.09 - 2022.05",
                "desc": (
                    "用 Spark 处理日均 2 亿条曝光点击日志，构建马尔可夫链归因模型，"
                    "识别出 3 个高消耗低转化渠道，投放预算重新分配后 ROI 提升 26%。"
                ),
                "tech": ["Spark", "SQL", "Python", "业务分析"],
            },
        ],
    },
    {
        "name": "王磊",
        "years": 7,
        "expect_salary": "32K",
        "education": "本科 · 软件工程",
        "current_title": "后端架构师",
        "skills": [
            "Go", "Java", "gRPC", "微服务", "MySQL", "Redis", "Kafka", "消息队列",
            "分布式", "高并发", "Kubernetes", "Docker", "服务治理", "链路追踪",
        ],
        "projects": [
            {
                "name": "IM 长连接网关",
                "role": "架构设计与核心开发",
                "period": "2021.02 - 2022.11",
                "desc": (
                    "设计基于 Go + gRPC 的长连接接入层，单集群稳定承载 300 万在线连接、"
                    "峰值 80 万 QPS 消息投递。用 Redis 做路由表与在线状态，Kafka 承接离线消息与多端同步，"
                    "通过一致性哈希 + 动态扩缩容解决连接迁移抖动问题。"
                ),
                "tech": ["Go", "gRPC", "Redis", "Kafka", "高并发", "分布式"],
            },
            {
                "name": "计费与账务系统",
                "role": "技术负责人",
                "period": "2022.12 - 2024.05",
                "desc": (
                    "从单体计费系统升级为微服务架构，拆出计量、计价、账务、结算四个域，"
                    "基于 MySQL 分库分表 + TCC 分布式事务保证账务准确，"
                    "引入对账补偿任务后资金差错率降至百万分之一以下，日均处理账单 4000 万条。"
                ),
                "tech": ["Java", "微服务", "MySQL", "分布式", "消息队列", "Kubernetes"],
            },
        ],
    },
    {
        "name": "陈思远",
        "years": 3,
        "expect_salary": "21K",
        "education": "本科 · 数字媒体技术",
        "current_title": "前端开发工程师",
        "skills": [
            "Vue", "React", "TypeScript", "Webpack", "Vite", "Node.js", "组件化",
            "性能优化", "Pinia", "ECharts", "低代码",
        ],
        "projects": [
            {
                "name": "低代码表单引擎",
                "role": "前端负责人",
                "period": "2022.07 - 2023.12",
                "desc": (
                    "基于 Vue3 + TypeScript 设计 Schema 驱动的表单渲染引擎，抽象 24 个基础组件与联动规则引擎，"
                    "用 Pinia 管理复杂表单状态。沉淀为内部组件库并接入 Vite 构建，"
                    "使运营侧活动页开发从平均 5 人日降到 0.5 人日。"
                ),
                "tech": ["Vue", "TypeScript", "组件化", "Vite", "Pinia", "低代码"],
            },
            {
                "name": "实时监控大屏",
                "role": "前端开发",
                "period": "2021.08 - 2022.06",
                "desc": (
                    "用 React + ECharts 实现 4K 大屏可视化，通过 WebSocket 增量推送替代轮询，"
                    "针对 2000+ 数据点做虚拟滚动与 Canvas 分层渲染，"
                    "把首屏加载从 6.2s 优化到 1.4s，长期稳定运行不卡顿。"
                ),
                "tech": ["React", "Webpack", "性能优化", "数据可视化"],
            },
        ],
    },
    {
        "name": "刘芳",
        "years": 8,
        "expect_salary": "24K",
        "education": "本科 · 信息安全",
        "current_title": "测试开发专家",
        "skills": [
            "Python", "Pytest", "Selenium", "Appium", "接口自动化", "Jenkins",
            "Kubernetes", "Docker", "性能测试", "CI/CD", "Locust", "测试平台开发",
        ],
        "projects": [
            {
                "name": "一体化自动化测试平台",
                "role": "平台负责人",
                "period": "2021.04 - 2023.03",
                "desc": (
                    "用 Python + Pytest 搭建接口自动化平台，支持用例录制、断言模板与数据驱动，"
                    "覆盖 1800+ 接口用例，接入 Jenkins 流水线实现提交即触发，"
                    "回归测试耗时从 8 小时压缩到 35 分钟，拦截线上缺陷 60 余个。"
                ),
                "tech": ["Python", "Pytest", "接口自动化", "Jenkins", "CI/CD", "测试平台开发"],
            },
            {
                "name": "全链路压测与容量评估",
                "role": "性能测试负责人",
                "period": "2023.04 - 2024.06",
                "desc": (
                    "基于 Locust 设计全链路压测方案，在 Kubernetes 中动态拉起 200 个压测节点，"
                    "复现大促 3 倍流量场景，定位到库存服务的连接池瓶颈，"
                    "推动扩容参数调整后系统承载能力提升 2.5 倍。"
                ),
                "tech": ["性能测试", "Locust", "Kubernetes", "Python"],
            },
        ],
    },
    {
        "name": "赵鹏",
        "years": 5,
        "expect_salary": "35K",
        "education": "硕士 · 计算机技术",
        "current_title": "算法工程师",
        "skills": [
            "Python", "机器学习", "深度学习", "推荐算法", "PyTorch", "特征工程",
            "Spark", "A/B测试", "排序模型", "TensorFlow", "用户画像",
        ],
        "projects": [
            {
                "name": "信息流双塔召回模型",
                "role": "算法负责人",
                "period": "2022.02 - 2023.07",
                "desc": (
                    "用 PyTorch 搭建用户-内容双塔召回模型，引入多兴趣向量与负采样优化，"
                    "基于 Spark 处理日均 30 亿条曝光样本并构建 200 维特征，"
                    "上线后召回覆盖率提升 18%，人均阅读时长提升 9.4%。"
                ),
                "tech": ["Python", "PyTorch", "推荐算法", "深度学习", "Spark", "特征工程"],
            },
            {
                "name": "精排 DeepFM 模型迭代",
                "role": "算法工程师",
                "period": "2023.08 - 2024.06",
                "desc": (
                    "负责精排模型从 LR 到 DeepFM 的迭代，设计交叉特征与序列特征，"
                    "建立离线 AUC 到线上 CTR 的一致性校验流程，"
                    "通过 A/B 实验验证后线上 CTR 提升 6.8%，并沉淀特征工程规范文档。"
                ),
                "tech": ["机器学习", "深度学习", "特征工程", "A/B测试", "排序模型", "Python"],
            },
            {
                "name": "用户画像标签体系",
                "role": "算法工程师",
                "period": "2021.03 - 2022.01",
                "desc": (
                    "用 Spark 构建 500+ 标签的用户画像体系，覆盖兴趣、消费力、活跃度三类标签，"
                    "为推荐与增长投放提供统一的特征底座。"
                ),
                "tech": ["Spark", "用户画像", "特征工程", "Python"],
            },
        ],
    },
    {
        "name": "孙悦",
        "years": 2,
        "expect_salary": "15K",
        "education": "本科 · 软件工程",
        "current_title": "测试工程师",
        "skills": [
            "Python", "Pytest", "接口自动化", "JMeter", "功能测试", "SQL",
            "Postman", "缺陷管理",
        ],
        "projects": [
            {
                "name": "订单中心接口自动化",
                "role": "测试开发",
                "period": "2023.05 - 2024.04",
                "desc": (
                    "用 Python + Pytest 编写订单核心链路接口用例 420 条，"
                    "通过 Postman 做前置调试、SQL 做数据校验，接入 Jenkins 每日定时执行，"
                    "在版本发布前稳定拦截回归缺陷。"
                ),
                "tech": ["Python", "Pytest", "接口自动化", "SQL", "Jenkins"],
            },
            {
                "name": "营销活动性能摸底",
                "role": "测试工程师",
                "period": "2024.05 - 2024.12",
                "desc": (
                    "使用 JMeter 对秒杀活动做单接口与场景压测，输出 TPS 与响应时间基线报告，"
                    "协助开发定位到限流阈值配置过低的问题。"
                ),
                "tech": ["JMeter", "性能测试", "功能测试"],
            },
        ],
    },
    {
        "name": "周航",
        "years": 9,
        "expect_salary": "38K",
        "education": "本科 · 信息与计算科学",
        "current_title": "大数据开发专家",
        "skills": [
            "Hive", "Spark", "Flink", "Kafka", "数仓建模", "Java", "Scala",
            "实时计算", "数据治理", "性能调优", "ClickHouse", "调度系统",
        ],
        "projects": [
            {
                "name": "实时数仓建设",
                "role": "数据负责人",
                "period": "2021.06 - 2023.09",
                "desc": (
                    "基于 Flink + Kafka 搭建实时数仓，按 ODS/DWD/DWS/ADS 四层建模，"
                    "支撑实时大屏与风控规则共 60+ 下游任务，端到端延迟稳定在 5 秒内，"
                    "日均处理 120 亿条消息。"
                ),
                "tech": ["Flink", "Kafka", "实时计算", "数仓建模", "Java"],
            },
            {
                "name": "离线链路性能治理",
                "role": "技术负责人",
                "period": "2023.10 - 2025.02",
                "desc": (
                    "针对 Spark 任务积压问题做系统性调优，通过小文件合并、数据倾斜打散与"
                    "动态资源分配，把核心链路从 6 小时压到 90 分钟，年节省集群成本约 200 万。"
                ),
                "tech": ["Spark", "Hive", "Scala", "性能调优", "数据治理"],
            },
            {
                "name": "数据质量与元数据治理",
                "role": "数据治理负责人",
                "period": "2020.02 - 2021.05",
                "desc": (
                    "建立表级/字段级数据质量规则 300 余条，接入调度系统做任务级血缘追踪，"
                    "把数据问题平均发现时间从 T+2 缩短到 30 分钟。"
                ),
                "tech": ["数据治理", "Hive", "调度系统", "数仓建模"],
            },
        ],
    },
    {
        "name": "吴敏",
        "years": 4,
        "expect_salary": "25K",
        "education": "硕士 · 软件工程",
        "current_title": "后端开发工程师",
        "skills": [
            "Python", "FastAPI", "Django", "PostgreSQL", "Redis", "Celery",
            "微服务", "Docker", "MySQL", "RESTful", "LangChain", "RAG",
        ],
        "projects": [
            {
                "name": "AI 客服知识库",
                "role": "后端负责人",
                "period": "2023.02 - 2024.08",
                "desc": (
                    "用 FastAPI 搭建检索增强问答服务，基于 LangChain + RAG 实现文档切分、"
                    "向量检索与重排，用 Celery + Redis 做异步解析队列，"
                    "知识库文档解析从小时级降到分钟级，客服一次解决率提升 21%。"
                ),
                "tech": ["Python", "FastAPI", "Redis", "Celery", "RAG", "LangChain"],
            },
            {
                "name": "风控规则引擎",
                "role": "后端开发",
                "period": "2021.09 - 2023.01",
                "desc": (
                    "基于 Django + PostgreSQL 实现可配置规则引擎，支持规则热更新与灰度，"
                    "用 Redis 做特征缓存，单笔决策耗时稳定在 30ms 以内，日均决策 800 万次。"
                ),
                "tech": ["Python", "Django", "PostgreSQL", "Redis", "微服务"],
            },
        ],
    },
    {
        "name": "郑凯",
        "years": 6,
        "expect_salary": "30K",
        "education": "本科 · 计算机科学与技术",
        "current_title": "资深后端开发工程师",
        "skills": [
            "C++", "Linux", "分布式", "高并发", "MySQL", "Redis", "Kafka",
            "网络编程", "性能优化", "内存管理", "Docker", "消息队列",
        ],
        "projects": [
            {
                "name": "交易撮合引擎",
                "role": "核心开发",
                "period": "2021.01 - 2023.06",
                "desc": (
                    "用 C++ 实现内存撮合引擎，设计无锁订单簿与批量撮合算法，"
                    "单机撮合吞吐达 60 万笔/秒、平均延迟 8 微秒；"
                    "通过 Redis 做行情快照、Kafka 做成交回报分发，保证崩盘恢复后订单零丢失。"
                ),
                "tech": ["C++", "高并发", "分布式", "Redis", "Kafka", "Linux"],
            },
            {
                "name": "行情推送网关",
                "role": "后端开发",
                "period": "2023.07 - 2025.01",
                "desc": (
                    "负责 Level-2 行情推送服务，基于 Linux epoll 与内存池做零拷贝优化，"
                    "单节点支撑 50 万长连接，推送延迟 P99 控制在 20ms 以内；"
                    "用 Docker 完成多机房部署与快速扩缩容。"
                ),
                "tech": ["C++", "Linux", "网络编程", "性能优化", "Docker", "高并发"],
            },
        ],
    },
]


def _build_full_text(r: dict) -> str:
    """把结构化简历还原成简历全文（入库保存，供语义匹配与检索）。"""
    lines = [
        f"姓名：{r['name']}",
        f"学历：{r['education']}",
        f"当前岗位：{r['current_title']}",
        f"工作年限：{r['years']} 年",
        f"期望薪资：{r['expect_salary']}",
        "",
        "技能：" + "、".join(r["skills"]),
        "",
        "项目经历：",
    ]
    for p in r["projects"]:
        lines.append(f"【{p['name']}】{p['period']} | {p['role']}")
        lines.append(f"技术栈：{'、'.join(p['tech'])}")
        lines.append(p["desc"])
        lines.append("")
    return "\n".join(lines).strip()


def seed(force: bool = False) -> dict:
    """写入本地造数据。force=True 时清空后重建。"""
    db.init_db()
    if force:
        with db.get_conn() as conn:
            for t in ("interviews", "matches", "resumes", "jobs", "chat_messages"):
                conn.execute(f"DELETE FROM {t}")
            conn.execute("DELETE FROM sqlite_sequence")
    else:
        if db.list_jobs() and db.list_resumes():
            return db.stats()

    for job in JOBS:
        db.insert_job(job)

    with db.get_conn() as conn:
        existing = {row["name"] for row in conn.execute("SELECT name FROM resumes")}
    for r in RESUMES:
        if r["name"] in existing:
            continue
        db.insert_resume({**r, "full_text": _build_full_text(r), "source_file": "seed_builtin.txt"})

    return db.stats()


if __name__ == "__main__":  # pragma: no cover
    print(seed(force=True))
