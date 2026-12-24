"""语义匹配引擎：技术点匹配度 + 项目匹配度 + 可溯源的理由。

设计要点
--------
1. **技术点匹配度** —— 以职位「技能关键词」为基准，看简历「技能」列的加权覆盖。
   分四级命中：技能列精确 > 技能列同义词 > 全文/项目技术栈出现 > 未命中。
2. **项目匹配度** —— 项目经历文本与岗位要求的语义相似度（自实现 TF-IDF + 余弦），
   叠加「项目技术栈对岗位关键词的覆盖率」。不依赖任何外部模型或 MCP。
3. **理由** —— 全部由真实命中项拼装：命中的技能名、最相关的真实项目名与原文句子、缺口技能。
   有 LLM 时仅做润色，证据集合不变，保证不空夸。
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .config import PROJECT_WEIGHT, TECH_WEIGHT

# ============================================================ 技能同义词词表
# 左：规范名（与职位 skills 保持一致的写法）；右：可识别的别名（小写、去空格比对）
SKILL_ALIASES: dict[str, list[str]] = {
    "Java": ["java", "jdk", "jvm", "j2ee"],
    "Spring Boot": ["springboot", "spring-boot", "springboot框架"],
    "Spring Cloud": ["springcloud", "spring-cloud"],
    "微服务": ["微服务", "服务拆分", "服务化", "microservice", "soa"],
    "MySQL": ["mysql", "关系型数据库", "分库分表", "慢sql", "sql优化"],
    "Redis": ["redis", "缓存", "分布式缓存"],
    "Kafka": ["kafka", "消息队列", "mq", "rocketmq", "rabbitmq", "消息中间件"],
    "消息队列": ["kafka", "rocketmq", "rabbitmq", "消息队列", "mq", "消息中间件", "异步削峰"],
    "分布式": ["分布式", "分布式事务", "最终一致性", "分布式锁", "tcc"],
    "高并发": ["高并发", "大流量", "qps", "削峰", "限流", "熔断", "压测"],
    "Docker": ["docker", "容器化", "镜像"],
    "Kubernetes": ["kubernetes", "k8s", "容器编排"],
    "SQL": ["sql", "查询语句", "取数"],
    "Python": ["python", "py"],
    "Pandas": ["pandas", "numpy", "dataframe"],
    "Hive": ["hive", "hivesql", "离线数仓"],
    "Spark": ["spark", "sparksql", "pyspark"],
    "Flink": ["flink", "实时计算", "流式计算"],
    "Tableau": ["tableau", "bi工具", "powerbi", "帆软", "superset"],
    "指标体系": ["指标体系", "指标口径", "北极星指标", "原子指标"],
    "A/B测试": ["a/b测试", "ab测试", "abtest", "ab实验", "实验设计", "显著性"],
    "数据可视化": ["数据可视化", "可视化", "看板", "大屏", "dashboard"],
    "业务分析": ["业务分析", "专题分析", "归因", "漏斗分析", "经营分析"],
    "Pytest": ["pytest", "unittest", "测试框架"],
    "Selenium": ["selenium", "web自动化"],
    "Appium": ["appium", "app自动化"],
    "接口自动化": ["接口自动化", "接口测试", "api自动化"],
    "Jenkins": ["jenkins", "持续集成", "流水线"],
    "CI/CD": ["ci/cd", "cicd", "持续集成", "持续交付", "流水线"],
    "性能测试": ["性能测试", "压测", "jmeter", "locust", "负载测试", "全链路压测"],
    "Vue": ["vue", "vue2", "vue3", "vuex", "pinia"],
    "React": ["react", "next.js", "nextjs"],
    "TypeScript": ["typescript", "ts"],
    "Webpack": ["webpack", "rollup"],
    "Vite": ["vite", "esbuild"],
    "Node.js": ["node.js", "nodejs", "node", "bff", "服务端渲染", "ssr"],
    "组件化": ["组件化", "组件库", "可复用组件"],
    "性能优化": ["性能优化", "首屏", "渲染性能", "体积治理", "懒加载"],
    "状态管理": ["状态管理", "redux", "pinia", "vuex", "mobx"],
    "数仓建模": ["数仓建模", "数仓分层", "ods", "dwd", "dws", "ads", "维度建模"],
    "Scala": ["scala"],
    "实时计算": ["实时计算", "flink", "流式计算", "实时数仓"],
    "数据治理": ["数据治理", "数据质量", "元数据", "血缘"],
    "性能调优": ["性能调优", "调优", "数据倾斜", "小文件", "资源分配", "jvm调优"],
    "机器学习": ["机器学习", "ml", "lr", "xgboost", "lightgbm", "gbdt"],
    "深度学习": ["深度学习", "deep learning", "神经网络", "din", "deepfm", "embedding"],
    "推荐算法": ["推荐算法", "召回", "协同过滤", "双塔", "排序模型", "精排", "推荐系统"],
    "PyTorch": ["pytorch", "torch", "tensorflow", "tf"],
    "特征工程": ["特征工程", "特征处理", "特征一致性", "样本构建"],
    "排序模型": ["排序模型", "精排", "ctr", "粗排", "deepfm", "din"],
    "Go": ["go", "golang"],
    "C++": ["c++", "cpp"],
    "Linux": ["linux", "epoll", "内核", "shell"],
    "网络编程": ["网络编程", "socket", "epoll", "tcp", "零拷贝"],
}

def _norm_key(s: str) -> str:
    """归一化：小写、去空格与常见分隔符。"""
    return re.sub(r"[\s\-_·、,，;；/\\()（）\[\]{}]+", "", (s or "").lower())


# 反查：别名 -> 规范名
_ALIAS_TO_CANON: dict[str, str] = {}
for _canon, _aliases in SKILL_ALIASES.items():
    _ALIAS_TO_CANON[_norm_key(_canon)] = _canon
    for _a in _aliases:
        _ALIAS_TO_CANON.setdefault(_norm_key(_a), _canon)


# ======================================================= 技能族（用于可迁移度）
# 同一族内的技术栈互相可迁移：C++ 后端投 Java 后端岗，技术点不至于归零。
SKILL_FAMILY: dict[str, str] = {
    # 后端（Java 生态）
    "Java": "backend", "Spring Boot": "backend", "Spring Cloud": "backend", "微服务": "backend",
    "MyBatis": "backend", "Nacos": "backend", "JVM调优": "backend", "服务治理": "backend",
    # 后端（通用）
    "MySQL": "backend", "Redis": "backend", "Kafka": "backend", "消息队列": "backend",
    "分布式": "backend", "高并发": "backend", "Docker": "backend", "Kubernetes": "backend",
    "Go": "backend", "C++": "backend", "Linux": "backend", "网络编程": "backend",
    "gRPC": "backend", "PostgreSQL": "backend", "Django": "backend", "FastAPI": "backend",
    "Celery": "backend", "性能优化": "backend", "内存管理": "backend", "链路追踪": "backend",
    # 数据
    "SQL": "data", "Pandas": "data", "Hive": "data", "Spark": "data", "Tableau": "data",
    "指标体系": "data", "A/B测试": "data", "数据可视化": "data", "业务分析": "data",
    "数仓建模": "data", "Flink": "data", "数据治理": "data", "性能调优": "data",
    "ClickHouse": "data", "调度系统": "data", "Scala": "data", "统计学": "data",
    "NumPy": "data", "用户增长": "data", "漏斗分析": "data", "Python": "data",
    # 前端
    "Vue": "frontend", "React": "frontend", "TypeScript": "frontend", "Webpack": "frontend",
    "Vite": "frontend", "Node.js": "frontend", "组件化": "frontend", "Pinia": "frontend",
    "ECharts": "frontend", "低代码": "frontend", "状态管理": "frontend",
    # 测试
    "Pytest": "test", "Selenium": "test", "Appium": "test", "接口自动化": "test",
    "Jenkins": "test", "CI/CD": "test", "性能测试": "test", "Locust": "test",
    "JMeter": "test", "测试平台开发": "test", "功能测试": "test", "Postman": "test",
    "缺陷管理": "test",
    # 算法
    "机器学习": "algo", "深度学习": "algo", "推荐算法": "algo", "PyTorch": "algo",
    "特征工程": "algo", "排序模型": "algo", "TensorFlow": "algo", "用户画像": "algo",
}
_FAMILY_MEMBERS: dict[str, set[str]] = {}
for _s, _f in SKILL_FAMILY.items():
    _FAMILY_MEMBERS.setdefault(_f, set()).add(_s)

FAMILY_LABEL = {"backend": "后端技术栈", "data": "数据技术栈", "frontend": "前端技术栈",
                "test": "测试技术栈", "algo": "算法技术栈"}

FAMILY_CREDIT_PER_SKILL = 0.3   # 可迁移的部分分
FAMILY_CREDIT_CAP = 2.0         # 可迁移分最多顶 2 个技能，避免过度宽容
FAMILY_MIN_SKILLS = 3           # 候选人在该族至少有 3 项技能才认定可迁移



# ================================================================ 分词 / 相似度
_EN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#.\-]*|[0-9]+(?:\.[0-9]+)?")
_CN_RE = re.compile(r"[\u4e00-\u9fff]+")
_STOP = {
    "负责", "参与", "要求", "熟悉", "熟练", "掌握", "具备", "以及", "并且", "能够", "完成",
    "相关", "经验", "能力", "工作", "使用", "通过", "进行", "实现", "设计", "开发", "优化",
    "熟悉使用", "我们", "岗位", "职责", "优先", "以上", "有以", "独立", "良好", "一定",
}


def tokenize(text: str) -> list[str]:
    """技术文本分词：英文/数字按词，中文取 2-gram，并回挂技术词表命中项。"""
    text = text or ""
    tokens: list[str] = []
    low = text.lower()

    for m in _EN_RE.finditer(low):
        tok = m.group(0).strip(".-")
        if len(tok) > 1 or tok.isdigit():
            tokens.append(tok)

    for m in _CN_RE.finditer(text):
        seg = m.group(0)
        for i in range(len(seg) - 1):
            tokens.append(seg[i : i + 2])
        if len(seg) == 1:
            tokens.append(seg)

    # 技术词表命中项作为强特征（权重翻倍）
    for alias, canon in _ALIAS_TO_CANON.items():
        if _hit_alias(text, alias):
            tokens.append(f"#tech#{canon}")
            tokens.append(f"#tech#{canon}")

    return [t for t in tokens if t not in _STOP]


def _tfidf_vectors(docs: list[list[str]]) -> list[dict[str, float]]:
    n = len(docs)
    df: Counter = Counter()
    for d in docs:
        df.update(set(d))
    out = []
    for d in docs:
        tf = Counter(d)
        total = sum(tf.values()) or 1
        vec = {}
        for t, c in tf.items():
            idf = math.log((1 + n) / (1 + df[t])) + 1.0
            vec[t] = (1 + math.log(c)) / total * idf
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        out.append({t: v / norm for t, v in vec.items()})
    return out


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(t, 0.0) for t, v in a.items())


def _sentences(text: str) -> list[str]:
    parts = re.split(r"[。；;\n\r]+", text or "")
    return [p.strip() for p in parts if len(p.strip()) > 6]


# ================================================================ 技能命中判定
def _skill_hit_level(job_skill: str, resume: dict) -> tuple[int, str]:
    """返回 (命中等级 0/1/2/3, 命中方式说明)。等级越高代表证据越强。"""
    target = _norm_key(job_skill)
    aliases = {target}
    for a in SKILL_ALIASES.get(job_skill, []):
        aliases.add(_norm_key(a))

    skill_norms = {_norm_key(s) for s in resume.get("skills", [])}
    if target in skill_norms:
        return 3, "技能栏直接命中"

    for a in aliases:
        for sn in skill_norms:
            if a and (a == sn or (len(a) >= 3 and (a in sn or sn in a))):
                return 2, "技能栏同义命中"

    projects = resume.get("projects") or []
    proj_text = " ".join(
        f"{p.get('name','')} {' '.join(p.get('tech', []) or [])} {p.get('desc','')}" for p in projects
    )
    full = f"{proj_text} {resume.get('full_text','')} {resume.get('current_title','')}"
    for a in aliases:
        if _hit_alias(full, a):
            return 1, "项目/简历正文提及"

    return 0, "未命中"


_LEVEL_WEIGHT = {3: 1.0, 2: 0.85, 1: 0.55, 0: 0.0}
_LEVEL_LABEL = {3: "技能栏命中", 2: "同义命中", 1: "正文提及", 0: "缺失", -1: "可迁移"}


def canon_of(skill: str) -> str:
    """把任意写法归一成规范技能名；无法归一时返回原值。"""
    return _ALIAS_TO_CANON.get(_norm_key(skill), (skill or "").strip())


def _family_counts(resume: dict) -> Counter:
    """统计候选人在各技能族中的技能数量。"""
    counts: Counter = Counter()
    for sk in resume.get("skills") or []:
        fam = SKILL_FAMILY.get(canon_of(sk))
        if fam:
            counts[fam] += 1
    return counts


def _transferable_family(job_skill: str, fam_counts: Counter) -> str | None:
    """该岗位技能所属族里，候选人是否具备可迁移的技能储备。"""
    fam = SKILL_FAMILY.get(job_skill)
    if fam and fam_counts.get(fam, 0) >= FAMILY_MIN_SKILLS:
        return fam
    return None



# ================================================================ 主计算函数
CALIB_K = 0.22  # 余弦相似度软饱和系数，用于把原始 cos 映射到 0~1


def _calibrate(cos: float) -> float:
    cos = max(0.0, cos)
    return cos / (cos + CALIB_K)


def score_pair(job: dict, resume: dict, corpus: list[list[str]] | None = None) -> dict:
    """计算单个 (职位, 简历) 的两维匹配度与可溯源理由。"""
    job_skills: list[str] = job.get("skills") or []
    projects: list[dict] = resume.get("projects") or []

    # ---------- 1. 技术点匹配度 ----------
    hit_skills, missing_skills, hit_detail, transferable = [], [], [], []
    fam_counts = _family_counts(resume)
    acc = 0.0
    credit_left = FAMILY_CREDIT_CAP
    skill_detail: list[dict] = []

    for s in job_skills:
        lvl, how = _skill_hit_level(s, resume)
        if lvl == 0:
            fam = _transferable_family(s, fam_counts)
            if fam and credit_left > 0:
                credit = min(FAMILY_CREDIT_PER_SKILL, credit_left)
                credit_left -= credit
                acc += credit
                transferable.append(s)
                skill_detail.append({
                    "skill": s, "level": 0.5, "label": f"{FAMILY_LABEL.get(fam, fam)}可迁移",
                    "family": fam, "score": round(credit * 100 / len(job_skills), 1),
                })
                continue
            missing_skills.append(s)
            skill_detail.append({"skill": s, "level": 0, "label": "缺失", "score": 0})
            continue
        acc += _LEVEL_WEIGHT[lvl]
        skill_detail.append({
            "skill": s, "level": lvl, "label": _LEVEL_LABEL[lvl],
            "score": round(_LEVEL_WEIGHT[lvl] * 100 / len(job_skills), 1),
        })
        if lvl >= 2:
            hit_skills.append(s)
        else:
            hit_detail.append({"skill": s, "how": how})

    tech_raw = acc / len(job_skills) if job_skills else 0.0

    # 年限微调：以 3 年为基准，每多 1 年 +0.8 分，最多 ±3 分
    years = float(resume.get("years") or 0)
    seniority = max(-3.0, min(3.0, (years - 3.0) * 0.8))
    tech_score = max(0.0, min(100.0, tech_raw * 100.0 + seniority))

    # ---------- 2. 项目匹配度 ----------
    job_text = f"{job.get('job_name','')} {job.get('requirements','')} {' '.join(job_skills)}"
    job_tokens = tokenize(job_text)

    proj_sims: list[tuple[float, int]] = []
    for idx, p in enumerate(projects):
        p_text = f"{p.get('name','')} {p.get('role','')} {' '.join(p.get('tech', []) or [])} {p.get('desc','')}"
        proj_sims.append((0.0, idx))  # 占位，下面统一向量化

    all_docs = [job_tokens] + [
        tokenize(f"{p.get('name','')} {p.get('role','')} {' '.join(p.get('tech', []) or [])} {p.get('desc','')}")
        for p in projects
    ]
    extra = corpus or []
    vecs = _tfidf_vectors(all_docs + extra) if len(all_docs) > 1 else []
    if vecs:
        job_vec = vecs[0]
        for idx in range(len(projects)):
            proj_sims[idx] = (cosine(job_vec, vecs[1 + idx]), idx)

    proj_sims.sort(reverse=True)
    sims = [s for s, _ in proj_sims if s > 0]
    if sims:
        best = sims[0]
        rest = sims[1:4]
        mean_rest = sum(rest) / len(rest) if rest else best
        semantic_raw = 0.72 * best + 0.28 * mean_rest
    else:
        semantic_raw = 0.0
    semantic = _calibrate(semantic_raw)

    # 项目技术栈对岗位关键词的覆盖率（在项目文本里出现的岗位技能）
    if job_skills:
        proj_blob = _norm_key(
            " ".join(
                f"{p.get('name','')} {' '.join(p.get('tech', []) or [])} {p.get('desc','')}" for p in projects
            )
        )
        proj_hits = [
            s
            for s in job_skills
            if any(_norm_key(a) in proj_blob for a in [s] + SKILL_ALIASES.get(s, []))
        ]
        proj_cov = len(proj_hits) / len(job_skills)
    else:
        proj_hits, proj_cov = [], 0.0

    project_score = max(0.0, min(100.0, (0.55 * semantic + 0.45 * proj_cov) * 100.0))

    total_score = tech_score * TECH_WEIGHT + project_score * PROJECT_WEIGHT

    # ---------- 3. 证据与理由 ----------
    best_proj = None
    if projects and proj_sims:
        best_proj = projects[proj_sims[0][1]]
        best_sim = proj_sims[0][0]
    else:
        best_sim = 0.0

    evidence = []
    for sim, idx in proj_sims[:2]:
        p = projects[idx]
        quote = _pick_quote(job, p)
        evidence.append(
            {
                "project": p.get("name", ""),
                "role": p.get("role", ""),
                "period": p.get("period", ""),
                "tech": p.get("tech", []),
                "quote": quote,
                "similarity": round(_calibrate(sim), 3),
                "matched_skills": [s for s in (p.get("tech") or []) if s in job_skills],
            }
        )

    reason = build_reason(
        job=job,
        resume=resume,
        tech_score=tech_score,
        project_score=project_score,
        hit_skills=hit_skills,
        hit_detail=hit_detail,
        missing_skills=missing_skills,
        best_proj=best_proj,
        evidence=evidence,
        proj_cov=proj_cov,
        transferable=transferable,
        fam_counts=fam_counts,
    )

    return {
        "job_id": job["id"],
        "resume_id": resume["id"],
        "tech_score": round(tech_score, 1),
        "project_score": round(project_score, 1),
        "total_score": round(total_score, 1),
        "reason": reason,
        "hit_skills": hit_skills,
        "soft_hits": [h["skill"] for h in hit_detail],
        "transferable_skills": transferable,
        "missing_skills": missing_skills,
        "project_hits": proj_hits,
        "evidence": evidence,
        "detail": {
            "skills": skill_detail,
            "semantic": round(semantic, 3),
            "project_coverage": round(proj_cov, 3),
            "years": years,
            "family_counts": dict(fam_counts),
        },
    }


_QUOTE_SKIP = re.compile(r"^\s*(技术栈|技术标签|技术选型|开发环境|所用技术|技术方案|环境|工具)\s*[:：]")


def _hit_alias(blob: str, alias: str) -> bool:
    """短英文别名（ts/ml/go…）必须词边界命中，避免误伤。"""
    a = alias.strip()
    if len(a) < 2:
        return False
    if all(ord(c) < 128 for c in a):
        if len(a) <= 3:
            low = blob.lower()
            return bool(re.search(rf"(?<![a-z0-9+#]){re.escape(a)}(?![a-z0-9+#])", low))
        return _norm_key(a) in _norm_key(blob)
    return _norm_key(a) in _norm_key(blob)


def _pick_quote(job: dict, project: dict) -> str:
    """从项目描述中挑一句与岗位要求最贴近的原话（跳过「技术栈：」这类非叙述行）。"""
    sents = [s for s in _sentences(project.get("desc", "")) if not _QUOTE_SKIP.match(s)]
    if not sents:
        return re.sub(r"\s+", " ", project.get("desc", ""))[:80]
    job_vec_doc = tokenize(f"{job.get('requirements','')} {' '.join(job.get('skills') or [])}")
    docs = [job_vec_doc] + [tokenize(s) for s in sents]
    vecs = _tfidf_vectors(docs)
    best_i, best_s = 0, -1.0
    for i in range(len(sents)):
        s = cosine(vecs[0], vecs[1 + i])
        if s > best_s:
            best_s, best_i = s, i
    return sents[best_i]


# ================================================================ 理由生成
def build_reason(
    job: dict,
    resume: dict,
    tech_score: float,
    project_score: float,
    hit_skills: list[str],
    hit_detail: list[dict],
    missing_skills: list[str],
    best_proj: dict | None,
    evidence: list[dict],
    proj_cov: float,
    transferable: list[str] | None = None,
    fam_counts: Counter | None = None,
) -> str:
    """规则版理由：每一句都指向简历里的真实内容，绝不空夸。"""
    parts: list[str] = []
    transferable = transferable or []

    # 技术点
    if hit_skills:
        top = "、".join(hit_skills[:6])
        parts.append(f"技术点命中 {len(hit_skills)}/{len(job.get('skills') or [])} 项，{top} 与岗位技能关键词直接对口")
    else:
        parts.append(f"技能栏未命中岗位核心关键词（{ '、'.join((job.get('skills') or [])[:4]) } 等）")

    if hit_detail:
        soft = "、".join(h["skill"] for h in hit_detail[:3])
        parts.append(f"{soft} 未写在技能栏，但在项目经历中有实际使用痕迹")

    if transferable and fam_counts:
        fam = SKILL_FAMILY.get(transferable[0], "")
        cnt = (fam_counts or Counter()).get(fam, 0)
        parts.append(
            f"{'、'.join(transferable[:3])} 未直接命中，但候选人具备 {cnt} 项{FAMILY_LABEL.get(fam, fam)}技能，"
            f"存在可迁移性（这部分按部分分计）"
        )

    # 项目
    if best_proj:
        ev = evidence[0] if evidence else None
        quote = (ev or {}).get("quote", "") or best_proj.get("desc", "")[:60]
        parts.append(
            f"项目侧最贴合的是《{best_proj.get('name','')}》"
            f"（{best_proj.get('period','')}，{best_proj.get('role','')}）：{quote}"
        )
        mt = [s for s in (best_proj.get("tech") or []) if s in (job.get("skills") or [])]
        if mt:
            parts.append(f"该项目技术栈中的 {'、'.join(mt[:5])} 正是岗位要求项")

    if proj_cov >= 0.5:
        parts.append(f"岗位关键词在项目经历中的覆盖率为 {int(proj_cov*100)}%")
    elif proj_cov > 0:
        parts.append(f"岗位关键词在项目经历中仅覆盖 {int(proj_cov*100)}%，项目相关性偏弱")

    # 缺口
    if missing_skills:
        parts.append(f"主要缺口：{'、'.join(missing_skills[:4])}")
    else:
        parts.append("技能关键词无缺口")

    # 年限与期望薪资深
    years = resume.get("years") or 0
    parts.append(
        f"{years:g} 年经验，当前 {resume.get('current_title','未填写')}，期望 {resume.get('expect_salary','面议')}"
        f"（岗位 {job.get('salary_text','面议')}）"
    )

    score_note = (
        f"技术点 {tech_score:.0f} / 项目 {project_score:.0f}，"
        f"总分 {tech_score*TECH_WEIGHT + project_score*PROJECT_WEIGHT:.0f}"
    )
    return "；".join(parts) + f"。综合：{score_note}。"


# ================================================================ 批量计算
def score_all(job: dict, resumes: list[dict], persist: bool = True) -> list[dict]:
    """对一个职位下的全部简历打分，可选写回 matches 表。"""
    if not resumes:
        return []
    corpus = [
        tokenize(
            f"{r.get('full_text','')} {' '.join(r.get('skills') or [])}"
        )
        for r in resumes
    ]
    results = [score_pair(job, r, corpus=corpus) for r in resumes]
    for m in results:
        r = next(x for x in resumes if x["id"] == m["resume_id"])
        m["resume_name"] = r["name"]
        m["years"] = r.get("years")
        m["expect_salary"] = r.get("expect_salary")
        m["education"] = r.get("education")
        m["current_title"] = r.get("current_title")
        m["resume_skills"] = r.get("skills", [])
        if persist:
            from . import db

            db.upsert_match({k: v for k, v in m.items() if k != "detail"})
    results.sort(key=lambda x: x["total_score"], reverse=True)
    return results


def resume_fit_jobs(resume: dict, jobs: list[dict] | None = None, top_k: int = 5) -> list[dict]:
    """反向：这份简历适合哪些岗位。"""
    from . import db

    jobs = jobs or db.list_jobs()
    out = []
    for j in jobs:
        m = score_pair(j, resume)
        m["job_name"] = j["job_name"]
        m["salary_text"] = j["salary_text"]
        m["status"] = j["status"]
        m["job_requirements"] = j.get("requirements", "")
        out.append(m)
    out.sort(key=lambda x: x["total_score"], reverse=True)
    return out[:top_k]
