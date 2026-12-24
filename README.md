# 招聘筛选助手

HR 上传 JD 与简历，助手做**语义匹配**，输出**两维打分**（技术点匹配度 / 项目匹配度）与**引用简历真实内容的推荐理由**，支持多候选人横向对比与一键约面试落库。

| 页面 | 对话区 | 约面试追问 |
| --- | --- | --- |
| ![候选人对比](docs/截图-候选人对比.png) | ![简历入库](docs/截图-简历入库.png) | ![约面试追问](docs/截图-约面试追问.png) |
| ![录入职位表单](docs/截图-录入职位表单.png) | ![职位解析结果](docs/截图-职位解析结果.png) | |

## 架构

```
backend/            FastAPI 服务（Python）
  config.py         配置 + .env 读取（LLM 可选）
  schema.sql        建表脚本
  db.py             SQLite 数据访问层
  seed_data.py      本地造数据：6 个职位 + 10 份简历
  resume_parser.py  简历解析：pdf/docx/txt/md → 技能列 + 项目经历列
  jd_parser.py      JD 解析：粘贴招聘文本 → 职位名/薪资/技能关键词/岗位要求
  matcher.py        两维匹配算法（TF-IDF 语义相似 + 技能加权覆盖）
  llm.py            ModelScope(魔搭) OpenAI 兼容客户端，缺 Key 自动降级
  tools.py          3 个工具：query_job / match_resume / arrange_interview
  agent.py          对话编排（工具调用循环 + SSE 事件流）
  main.py           接口层（对话 / 简历 / 职位 / 匹配 / 辅助）
frontend/           零依赖原生前端（HTML + CSS + JS）
data/recruit.db     SQLite 数据库
uploads/            上传的原始简历文件
```

## 快速开始

```bash
# 1. 依赖
.venv/Scripts/python.exe -m pip install -r requirements.txt

# 2. （可选）配置魔搭 API Key，让理由生成更自然
cp .env.example .env    # 填入 MODELSCOPE_API_KEY

# 3. 初始化数据并启动
.venv/Scripts/python.exe run.py
# 浏览器打开 http://127.0.0.1:8000
```

Windows 双击 `start.bat` 亦可。

## 接口

| 方法 | 路径 | 页面动作 |
| --- | --- | --- |
| POST | `/chat` | 左侧对话区（SSE 流式） |
| POST | `/resume/upload` | 手动上传简历 → 解析入库 → 顺带算好匹配度 |
| POST | `/job/create` | 录入职位：粘贴 JD 自动拆解（职位名/薪资/技能/要求），也可手工覆盖；同名覆盖更新 |
| GET | `/job/list` | 右上职位列表 |
| GET | `/match/list?job_id=` | 右下候选人匹配结果 |

辅助接口：`DELETE /job/{job_id}`（删除职位，级联清理匹配与面试）、`POST /job/status`（在招/暂停切换）、
`GET /interview/list`、`GET /stats`、`POST /db/reset`。

## 录入职位

页面右栏「+ 录入职位」→ 粘贴 JD 全文 →「解析并录入」：

- 自动拆出**职位名**（标签行 / 括号标题 / 职称特征词三级识别）、**薪资**（`25-40K`、`1.5-2.5万`、`年薪30-50w` 等写法归一化）、
  **技能关键词**（与简历解析共用同一套 54 项技术词表，两边能直接对齐打分）、**岗位要求**（剔除地点/薪资等元信息行，保留职责正文供项目匹配）。
- 识别不出职位名或技能关键词时会明确报错并提示手工补充，不会静默入库一条打不了分的职位。
- 入库后立刻对库内全部简历重算两维匹配度，右下角马上有人选；抽屉里可核对解析结果与候选人排名。
- `samples/jd/` 内置三份示例 JD（后端 / 数据分析 / 大模型算法）可直接复制粘贴试用。

## 工具

- `query_job(job_name)` — 查 JD 的岗位要求与技能关键词
- `match_resume(query)` — 语义匹配打分，返回技术点匹配度与项目匹配度两个分项
- `arrange_interview(job_id, resume_id, time)` — 约面试并落库

## 匹配算法

- **技术点匹配度**：岗位技能关键词加权覆盖。简历「技能」列命中权重 1.0，
  同义词命中 0.85，正文提及 0.55；未直接命中但具备同技术族（后端/数据/前端/测试/算法）
  技能储备的按 0.3 部分分计（最多顶 2 个技能，避免过度宽容）；最后按工作年限做 ±3 分微调。
- **项目匹配度**：项目经历文本 vs 岗位要求的 TF-IDF（英文词 + 中文 2-gram + 技术词强特征）余弦相似度，
  取最相关项目加权 ×0.55，叠加「项目技术栈对岗位关键词的覆盖率」×0.45。
- **总分** = 技术点 ×0.55 + 项目 ×0.45。
- **推荐理由**：由命中的真实技能名 + 最相关的真实项目（项目名 / 时间 / 角色 / 与岗位要求最贴近的一句原话）
  + 缺口技能拼装；配置了 LLM 时交由模型润色，但强制引用同一批真实证据，不允许编造。

## 验收对照

| 验收标准 | 实现位置 |
| --- | --- |
| 页面上传简历 → 解析入库，技能与项目经历分列 | `POST /resume/upload` → `resumes.skills` / `resumes.projects` 两列；抽屉里逐项展示解析结果 |
| 问「这岗有哪些人选」→ 多候选人对比，每人技术点 + 项目两个分项 | 对话 `match_resume` → 候选人卡片，总分 + 总进度条 + 技术/项目两条子进度条 |
| 推荐理由引用简历真实内容 | `matcher.build_reason`：命中技能名、最相关项目名/时间/角色、与岗位要求余弦相似度最高的一句项目原话、缺口技能 |
| 说「约某人面试」→ 时间没给全要追问，收齐才落库 | `tools.parse_interview_time` 解析日期与钟点，缺项返回 `need_more_time` 并沿用会话上下文，补齐后才 `INSERT interviews` |

## 目录

```
backend/   FastAPI 服务（config/db/schema/seed_data/resume_parser/jd_parser/matcher/llm/tools/agent/main）
frontend/  零依赖原生前端（index.html + style.css + app.js）
data/      SQLite 数据库 recruit.db（首次启动自动建库灌数）
uploads/   上传的原始简历
samples/   示例简历（可直接上传）与示例 JD（可粘贴录入）
docs/      运行截图
```
