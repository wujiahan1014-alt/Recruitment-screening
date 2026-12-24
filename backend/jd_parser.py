"""JD（职位描述）解析：把 HR 丢进来的一段招聘文本拆成结构化职位字段。

输出结构（对应 jobs 表）：
  job_name     职位名
  salary_text  薪资展示文本（归一化成 20-30K 这类写法）
  salary_min / salary_max  薪资上下限（单位 K）
  requirements 岗位要求（清洗掉地点/公司等元信息后的正文，
               用于与简历项目经历做语义相似度，所以保留职责描述）
  skills       技能关键词（复用简历解析的同一套技术词表）

设计原则：技能关键词必须和简历侧共用词表，否则技术点匹配度无从对齐。
"""
from __future__ import annotations

import re

from .resume_parser import _canon, _detect_skills, _lines

# ---------------------------------------------------------------- 章节识别
SKILL_HEADERS = [
    "任职要求", "岗位要求", "职位要求", "任职资格", "技能要求", "能力要求",
    "我们希望你", "你需要具备", "招聘要求", "工作要求", "岗位技能", "技术要求",
]

# 只剔除纯元信息行；「岗位职责」这类正文要保留（项目匹配的语义依据）
_META_LINE_RE = re.compile(
    r"^\s*[·•\-*▪]?\s*[【\[]?\s*(岗位名称|职位名称|招聘岗位|招聘职位|"
    r"工作地点|上班地点|办公地点|办公地址|地点|城市|所属部门|部门|"
    r"汇报对象|薪资范围|薪资待遇|薪资|薪酬|待遇|招聘人数|发布日期|更新时间|"
    r"公司名称|公司简介|公司介绍|联系人|联系方式|联系电话|邮箱|简历投递|投递邮箱)"
    r"\s*[】\]]?\s*[:：]"
)

_POSITION_SUFFIX = (
    "工程师|架构师|分析师|开发|测试|主管|经理|专家|运营|产品经理|设计师|总监|"
    "研究员|科学家|顾问|实习生|专员|助理|负责人|开发工程师"
)
_POSITION_RE = re.compile(rf"[\u4e00-\u9fffA-Za-z0-9]{{2,14}}(?:{_POSITION_SUFFIX})")

# 职位名尾部的噪声（招聘状态、人数等）
_NAME_NOISE_RE = re.compile(
    r"[\s（(【\[]*(急招|急聘|热招|招聘|高薪|新增|储备|校招|社招|内推|"
    r"\d+\s*人|\d+\s*名|HC\s*\d*)[\s）)】\]]*$"
)

# 薪资：允许 ·13薪 / ×14薪 / *15薪 后缀
_SALARY_SUFFIX = r"(?:\s*[·x×*]\s*1[2-9]\s*薪)?"


# ============================================================== 字段抽取
def _clean_name(name: str) -> str:
    s = re.sub(r"\s+", " ", (name or "").strip())
    s = s.strip(" :：-—_|·,，。")
    # 只剥「没有配对左括号的孤立右括号」，保留「（推荐方向）」这类完整后缀
    for rp, lp in (("）", "（"), (")", "("), ("】", "【"), ("]", "[")):
        while s.endswith(rp) and lp not in s:
            s = s[:-1].rstrip(" :：-—_|·,，。")
    for _ in range(3):  # 连续噪声（如「招聘 3人」）
        new = _NAME_NOISE_RE.sub("", s).strip(" -—_|·,，。")
        if new == s:
            break
        s = new
    return s.strip()


def extract_job_name(text: str) -> str:
    """从 JD 文本里识别职位名。优先级：显式标签 > 书名/方括号标题 > 职称特征词 > 首行。"""
    if not text.strip():
        return ""

    m = re.search(
        r"^\s*[·•\-*]?\s*(?:岗位名称|职位名称|招聘岗位|招聘职位|岗位|职位)\s*[:：]\s*([^\n，,。；;]{2,30})",
        text,
        flags=re.M,
    )
    if m:
        name = _clean_name(m.group(1))
        if name:
            return name

    lines = [ln.strip() for ln in _lines(text) if ln.strip()]
    for ln in lines[:8]:
        s = ln.strip("#*＞> 　")
        m2 = re.fullmatch(r"[【\[（(]\s*(.{2,30}?)\s*[】\]）)]", s)
        if m2:
            name = _clean_name(m2.group(1))
            if name:
                return name

    for ln in lines[:8]:
        if len(ln) > 45:
            continue
        m3 = _POSITION_RE.search(ln)
        if m3:
            name = _clean_name(m3.group(0))
            if 2 <= len(name) <= 20:
                return name

    for ln in lines[:3]:
        if 2 <= len(ln) <= 20:
            return _clean_name(ln)
    return ""


def _fmt_k(v: float) -> str:
    return str(int(v)) if abs(v - int(v)) < 0.05 else f"{v:g}"


def extract_salary(text: str) -> tuple[str, int, int]:
    """返回 (展示文本, 下限K, 上限K)。识别不出来时返回空串。"""
    if not text.strip():
        return "", 0, 0
    flat = re.sub(r"[ \t\u3000]", "", text)

    # 20-30K / 20k~30k / 20-30k·13薪
    m = re.search(rf"(\d{{1,3}}(?:\.\d)?)[-~—至到](\d{{1,3}}(?:\.\d)?)[kK]{_SALARY_SUFFIX}", flat)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        tail = re.search(r"[·x×*]1[2-9]薪$", m.group(0))
        s = f"{_fmt_k(lo)}-{_fmt_k(hi)}K" + (f"·{tail.group(0)[1:]}" if tail else "")
        return s, int(lo), int(hi)

    # 1.5-2.5万 / 20-30万（按 14 薪折算不必要，直接 ×10 得到月 K 区间）
    m = re.search(r"(\d{1,3}(?:\.\d)?)[-~—至到](\d{1,3}(?:\.\d)?)[wW万]", flat)
    if m:
        lo, hi = float(m.group(1)) * 10, float(m.group(2)) * 10
        return f"{_fmt_k(lo)}-{_fmt_k(hi)}K", int(lo), int(hi)

    # 单个：30K以上 / 30K起 / 30K+
    m = re.search(r"(\d{1,3}(?:\.\d)?)[kK](?:以上|起|\+)", flat)
    if m:
        lo = float(m.group(1))
        return f"{_fmt_k(lo)}K 以上", int(lo), 0

    # 年薪 30-50w → 折算成月薪（12 个月）
    m = re.search(r"年薪(\d{1,3}(?:\.\d)?)[-~—至到](\d{1,3}(?:\.\d)?)[wW万]", flat)
    if m:
        lo, hi = float(m.group(1)) * 10 / 12, float(m.group(2)) * 10 / 12
        return f"{_fmt_k(lo)}-{_fmt_k(hi)}K", int(lo), int(hi)

    if re.search(r"面议|面谈|薪资面议|待遇面议", text):
        return "面议", 0, 0
    return "", 0, 0


def extract_skills(text: str) -> list[str]:
    """技能关键词：先扫「任职要求」等章节，再全文兜底，保证不漏也不重复。"""
    if not text.strip():
        return []
    ordered: list[str] = []
    seen: set[str] = set()

    def add(items: list[str]) -> None:
        for it in items:
            if it and it not in seen:
                seen.add(it)
                ordered.append(it)

    sec = _requirement_section(text)
    if sec:
        add(_detect_skills(sec))
    add(_detect_skills(text))
    return ordered


def _requirement_section(text: str) -> str | None:
    """截出「任职要求」类章节的正文。"""
    lines = _lines(text)
    start = None
    for i, ln in enumerate(lines):
        s = ln.strip(" :：\t-—=#*【】[]")
        if not s or len(s) > 18:
            continue
        for h in SKILL_HEADERS:
            if s == h or (s.startswith(h) and len(s) - len(h) <= 4):
                start = i + 1
                break
        if start is not None:
            break
    if start is None:
        return None
    body: list[str] = []
    for ln in lines[start:]:
        s = ln.strip(" :：\t-—=#*【】[]")
        if s and len(s) <= 18 and re.fullmatch(r"[\u4e00-\u9fff]{2,18}", s) and s.endswith(
            ("要求", "职责", "描述", "资格", "说明", "福利", "待遇", "信息", "团队")
        ):
            break
        body.append(ln)
    out = "\n".join(body).strip()
    return out or None


def clean_requirements(text: str, job_name: str = "") -> str:
    """清洗岗位要求正文：剔除地点/薪资/公司等元信息行，保留职责与要求。"""
    if not text.strip():
        return ""
    kept: list[str] = []
    for ln in _lines(text):
        s = ln.strip()
        if not s:
            continue
        if _META_LINE_RE.match(s):
            continue
        if job_name and _clean_name(s) == job_name and len(s) <= len(job_name) + 8:
            continue
        kept.append(s)
    body = "\n".join(kept).strip()
    # 清洗后过短说明几乎全是元信息，回退原文，避免项目匹配失去语义依据
    if len(body) < 30:
        return re.sub(r"\n{3,}", "\n\n", text.strip())
    return body


# ================================================================== 主入口
def parse_jd_text(
    text: str = "",
    *,
    job_name: str = "",
    salary_text: str = "",
    requirements: str = "",
    skills: list[str] | None = None,
    status: str = "在招",
) -> dict:
    """解析 JD。手工填写的字段优先级高于自动识别结果。"""
    raw = (text or "").strip()
    normalized = re.sub(r"[ \t\u3000]+", " ", raw) if raw else ""

    auto_name = extract_job_name(normalized)
    auto_salary, lo, hi = extract_salary(normalized)
    auto_skills = extract_skills(normalized)

    final_name = _clean_name(job_name) or auto_name

    final_salary = (salary_text or "").strip() or auto_salary
    if (salary_text or "").strip():  # 手工填的薪资也解析一次上下限
        _, lo2, hi2 = extract_salary(salary_text)
        lo, hi = lo2 or lo, hi2 or hi

    final_reqs = (requirements or "").strip() or clean_requirements(normalized, final_name)

    manual = [_clean_skill(s) for s in (skills or [])]
    manual = [s for s in manual if s]
    merged: list[str] = []
    for s in manual + auto_skills:
        if s not in merged:
            merged.append(s)

    return {
        "job_name": final_name,
        "salary_text": final_salary,
        "salary_min": lo,
        "salary_max": hi,
        "requirements": final_reqs,
        "skills": merged,
        "status": status if status in ("在招", "暂停") else "在招",
        # 调试/展示用：让前端能说明「哪些是自动识别的」
        "auto": {
            "job_name": auto_name,
            "salary_text": auto_salary,
            "skills": auto_skills,
            "text_length": len(raw),
        },
    }


def _clean_skill(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip()).strip(" ,，、;；/|")
    return _canon(s) if s else ""
