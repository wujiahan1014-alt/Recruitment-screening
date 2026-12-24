"""简历解析：把上传的文件拆成结构化字段。

输出结构（对应 resumes 表）：
  name / years / expect_salary / education / current_title
  skills   —— 独立一列，技术点匹配度的依据
  projects —— 独立一列，项目匹配度的依据（含项目名、角色、时间、描述、技术栈）
  full_text —— 简历全文，用于语义相似度与理由引用

支持 .txt / .md / .pdf / .docx。解析失败时会把全文整段落进 projects，
保证「上传即可入库、不影响后续匹配」。
"""
from __future__ import annotations

import re
from pathlib import Path

from .matcher import SKILL_ALIASES, _norm_key

# ------------------------------------------------------------------ 段落标题
SKILL_HEADERS = ["专业技能", "技术栈", "技能特长", "技术能力", "掌握技能", "核心技能", "技能清单", "技能"]
PROJECT_HEADERS = ["项目经历", "项目经验", "主要项目", "项目实践", "项目介绍", "项目"]
OTHER_HEADERS = [
    "教育背景", "教育经历", "学历", "工作经历", "工作经验", "实习经历", "获奖情况", "获奖经历",
    "证书", "自我评价", "个人简介", "个人信息", "联系方式", "求职意向", "个人优势", "工作技能",
    "基本信息", "语言能力", "培训经历",
]

_DATE_RANGE_RE = re.compile(
    r"(20\d{2}|19\d{2})\s*[.\-/年]?\s*(\d{1,2})?\s*(?:月)?\s*[-~—至到]\s*"
    r"((20\d{2}|19\d{2})\s*[.\-/年]?\s*(\d{1,2})?\s*(?:月)?|至今|现在|now)",
)
_TITLE_PATTERNS = [
    re.compile(r"^[【\[（(]\s*(.{2,40}?)\s*[】\]）)]"),
    re.compile(r"^《(.{2,40}?)》"),
    re.compile(r"^\s*(?:项目名称|项目名)\s*[:：]\s*(.{2,50})$"),
    re.compile(r"^\s*(?:\d{1,2})\s*[、.．)）]\s*(.{2,50})$"),
    re.compile(r"^\s*项目\s*[一二三四五六七八九十\d]+\s*[:：]?\s*(.{2,50})$"),
    re.compile(r"^\s*[（(]?\s*[一二三四五六七八九十]{1,3}\s*[)）]?\s*[、.．]\s*(.{2,50})$"),
]


# ============================================================== 文件文本提取
def extract_text(path: str | Path) -> str:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in {".txt", ".md", ".markdown", ".json", ".csv"}:
        return _read_text_best_effort(p)
    if suffix == ".pdf":
        return _read_pdf(p)
    if suffix in {".docx", ".doc"}:
        return _read_docx(p)
    raise ValueError(f"暂不支持的文件类型：{suffix}（支持 .txt/.md/.pdf/.docx）")


def _read_text_best_effort(p: Path) -> str:
    raw = p.read_bytes()
    for enc in ("utf-8", "utf-8-sig", "gb18030", "gbk", "big5", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _read_pdf(p: Path) -> str:
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(p))
        pages = [(page.extract_text() or "") for page in reader.pages]
        text = "\n".join(pages)
        if text.strip():
            return text
    except Exception:  # noqa: BLE001 - 解析失败降级
        pass
    return ""


def _read_docx(p: Path) -> str:
    try:
        import docx

        d = docx.Document(str(p))
        chunks = [para.text for para in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                chunks.append(" | ".join(cell.text.strip() for cell in row.cells))
        return "\n".join(chunks)
    except Exception:  # noqa: BLE001
        return ""


# ================================================================ 字段抽取工具
def _lines(text: str) -> list[str]:
    return [ln.strip() for ln in (text or "").replace("\r", "\n").split("\n")]


def _match_header(line: str, headers: list[str]) -> bool:
    """判断某行是否是章节标题（要求行短且以标题词为核心）。"""
    s = line.strip(" :：\t-—=#*【】[]")
    if not s or len(s) > 18:
        return False
    for h in headers:
        if s == h or s.startswith(h) and len(s) - len(h) <= 4:
            return True
    return False


def _section_text(text: str, headers: list[str]) -> str | None:
    """截取某个章节的正文。"""
    lines = _lines(text)
    start = None
    for i, ln in enumerate(lines):
        if _match_header(ln, headers):
            start = i + 1
            break
    if start is None:
        return None
    body: list[str] = []
    all_headers = SKILL_HEADERS + PROJECT_HEADERS + OTHER_HEADERS
    for ln in lines[start:]:
        if _match_header(ln, all_headers):
            break
        body.append(ln)
    out = "\n".join(body).strip()
    return out or None


def _extract_name(text: str) -> str:
    for pat in (r"姓\s*名\s*[:：]\s*([\u4e00-\u9fff]{2,4}|[A-Za-z][A-Za-z\s.]{1,30})",
                r"Name\s*[:：]\s*([A-Za-z][A-Za-z\s.]{1,30})"):
        m = re.search(pat, text)
        if m:
            return m.group(1).strip()
    for ln in _lines(text)[:6]:
        s = ln.strip()
        s2 = re.sub(r"[\s|·、,，]", "", s)
        if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", s2) and not any(
            k in s2 for k in ("简历", "个人信息", "求职", "应聘")
        ):
            return s2
    return "未命名候选人"


def _extract_years(text: str) -> float:
    pats = [
        r"(\d{1,2}(?:\.\d)?)\s*年(?:以上)?(?:的)?(?:工作)?(?:经验|经历|年限)",
        r"工作年限\s*[:：]?\s*(\d{1,2}(?:\.\d)?)",
        r"工作经验\s*[:：]?\s*(\d{1,2}(?:\.\d)?)\s*年",
        r"从业\s*(\d{1,2})\s*年",
    ]
    for p in pats:
        m = re.search(p, text)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    # 用工作起止年份兜底
    spans = _DATE_RANGE_RE.findall(text)
    years_found = []
    for sp in spans:
        try:
            y0 = int(sp[0])
            tail = sp[2] or ""
            m2 = re.search(r"(20\d{2}|19\d{2})", tail)
            y1 = int(m2.group(1)) if m2 else 2026
            if 1990 <= y0 <= 2030 and y1 >= y0:
                years_found.append(y1 - y0)
        except (ValueError, IndexError):
            continue
    return float(max(years_found)) if years_found else 0.0


def _extract_expect_salary(text: str) -> str:
    m = re.search(r"期望薪资\s*[:：]?\s*([0-9]{1,3}(?:\.[0-9])?\s*[-~至]?\s*[0-9]{0,3}\s*[kK千万]?)", text)
    if m:
        return re.sub(r"\s+", "", m.group(1)).upper()
    m = re.search(r"期望月薪\s*[:：]?\s*([0-9]{1,3}\s*[-~至]?\s*[0-9]{0,3}\s*[kK])", text)
    return re.sub(r"\s+", "", m.group(1)).upper() if m else ""


def _extract_education(text: str) -> str:
    m = re.search(r"(博士|硕士|研究生|本科|学士|大专|专科|高中)", text)
    deg = m.group(1) if m else ""
    m2 = re.search(r"(博士|硕士|研究生|本科|学士|大专|专科)[^\n]{0,30}?([\u4e00-\u9fff]{2,15}(?:大学|学院|理工大学|师范大学))", text)
    school = m2.group(2) if m2 else ""
    major_m = re.search(r"(?:专业|主修)\s*[:：]?\s*([\u4e00-\u9fffA-Za-z]{2,15})", text)
    major = major_m.group(1) if major_m else ""
    if not deg and not school:
        return ""
    parts = [p for p in (deg, school, major) if p]
    return " · ".join(parts)


def _extract_title(text: str) -> str:
    m = re.search(r"(?:当前|目前|现任)?(?:职位|岗位|职务|Title)\s*[:：]\s*([^\n，,。;；]{2,25})", text)
    if m:
        return m.group(1).strip()
    head = "\n".join(_lines(text)[:12])
    m = re.search(r"([\u4e00-\u9fff]{2,10}(?:工程师|架构师|分析师|开发|测试|主管|经理|专家|运营|产品经理))", head)
    return m.group(1) if m else ""


# ------------------------------------------------------------------- 技能抽取
def _is_ascii_key(k: str) -> bool:
    return all(ord(c) < 128 for c in k)


def _hit(blob: str, key: str) -> bool:
    """在文本中查找技能别名。短英文别名（ts/ml/go…）必须词边界命中，避免误伤。"""
    if not key or len(key) < 2:
        return False
    low = blob.lower()
    if _is_ascii_key(key):
        if len(key) <= 3:
            return bool(re.search(rf"(?<![a-z0-9+#]){re.escape(key)}(?![a-z0-9+#])", low))
        return key in _norm_key(blob)
    return key in _norm_key(blob)


def _detect_skills(blob: str) -> list[str]:
    """用技术词表从任意文本中扫出规范技能名。"""
    found: list[str] = []
    for canon, aliases in SKILL_ALIASES.items():
        keys = [_norm_key(canon)] + [_norm_key(a) for a in aliases]
        for k in keys:
            if _hit(blob, k):
                found.append(canon)
                break
    return found


# 含斜杠的技术名（A/B测试、CI/CD…）不能被当分隔符切开
_SLASH_TOKENS: list[str] = sorted(
    {c for c in SKILL_ALIASES if "/" in c}
    | {a for al in SKILL_ALIASES.values() for a in al if "/" in a},
    key=len,
    reverse=True,
)


def _protect_slashes(text: str) -> tuple[str, dict[str, str]]:
    mapping: dict[str, str] = {}
    out = text
    for i, tok in enumerate(_SLASH_TOKENS):
        if tok in out:
            ph = f"\x00{i}\x00"
            mapping[ph] = tok
            out = out.replace(tok, ph)
    return out, mapping


def _extract_skills(text: str) -> list[str]:
    """优先解析「技能」章节，再与全文扫描结果合并去重。"""
    ordered: list[str] = []
    seen: set[str] = set()

    def add(items: list[str]) -> None:
        for it in items:
            if it and it not in seen:
                seen.add(it)
                ordered.append(it)

    section = _section_text(text, SKILL_HEADERS)
    if section:
        safe, mapping = _protect_slashes(section)
        raw_items = re.split(r"[、,，;；/|·\n\t]|\s{2,}", safe)
        cleaned = []
        for it in raw_items:
            s = re.sub(r"^[\-\*\u2022•\d\.)\s]+", "", it).strip(" ：:（）()")
            for ph, tok in mapping.items():   # 还原被保护的斜杠技术名
                s = s.replace(ph, tok)
            if 1 < len(s) <= 24 and not re.search(r"[。；;]", s):
                cleaned.append(s)
        add([_canon(s) for s in cleaned])
        add(_detect_skills(section))

    add(_detect_skills(text))
    return ordered


def _canon(name: str) -> str:
    """把简历里的写法归一成规范技能名（能对上词表就对上，否则保留原样）。"""
    key = _norm_key(name)
    for canon, aliases in SKILL_ALIASES.items():
        if key == _norm_key(canon):
            return canon
        for a in aliases:
            if key == _norm_key(a):
                return canon
    return name


# ------------------------------------------------------------------- 项目抽取
def _looks_like_header(line: str) -> tuple[str, str] | None:
    """返回 (项目名, 剩余内容)。"""
    s = line.strip()
    if not s or len(s) > 90:
        return None
    for pat in _TITLE_PATTERNS:
        m = pat.match(s)
        if m:
            title = m.group(1).strip(" ：:【】[]")
            if 1 < len(title) <= 45:
                return title, s[m.end():].strip(" 　|·:：")
    if _DATE_RANGE_RE.search(s) and len(s) <= 60:
        title = _DATE_RANGE_RE.sub("", s).strip(" 　|·-—:：")
        if 2 <= len(title) <= 45:
            return title, s
    return None


def _extract_projects(text: str) -> list[dict]:
    section = _section_text(text, PROJECT_HEADERS)
    body = section
    if not body:
        # 没有「项目经历」标题时，用项目特征行兜底
        cand = [ln for ln in _lines(text) if _looks_like_header(ln)]
        if len(cand) >= 2:
            body = "\n".join(cand_and_between(text, cand))
    if not body:
        # 最终兜底：把较长段落整体作为一段项目经历，保证字段不为空
        paras = [p.strip() for p in re.split(r"\n{2,}", text) if len(p.strip()) > 60]
        body = "\n\n".join(paras[:3])
    if not body:
        return []

    lines = _lines(body)
    blocks: list[tuple[str | None, list[str]]] = []
    cur_title: str | None = None
    cur_lines: list[str] = []
    for ln in lines:
        head = _looks_like_header(ln)
        if head:
            if cur_title or cur_lines:
                blocks.append((cur_title, cur_lines))
            cur_title, rest = head
            cur_lines = [rest] if rest else []
        else:
            cur_lines.append(ln)
    if cur_title or cur_lines:
        blocks.append((cur_title, cur_lines))

    projects: list[dict] = []
    for idx, (title, blines) in enumerate(blocks):
        content = "\n".join([ln for ln in blines if ln.strip()]).strip()
        if not content and not title:
            continue
        if len(content) < 15 and not title:
            continue
        period_m = _DATE_RANGE_RE.search(content) or (_DATE_RANGE_RE.search(title) if title else None)
        period = ""
        if period_m:
            period = re.sub(r"\s*[-~—至到]\s*", " - ", period_m.group(0)).replace("年", ".").strip(". ")
        role_m = re.search(
            r"(?:担任|负责角色|角色|职位)\s*[:：]\s*([^\n，,。;；]{2,20})"
            r"|([\u4e00-\u9fff]{2,12}(?:负责人|负责人/核心开发|核心开发|主要负责人|技术负责人|开发工程师|算法工程师|测试工程师|分析师|架构师))",
            content,
        )
        role = ""
        if role_m:
            role = (role_m.group(1) or role_m.group(2) or "").strip()
        if not role:
            m2 = re.match(r"([\u4e00-\u9fff/A-Za-z\s]{2,20}?)\s*\|", content)
            if m2:
                role = m2.group(1).strip()
        tech_line = ""
        tm = re.search(r"技术栈\s*[:：]\s*([^\n]{2,120})", content)
        if tm:
            tech_line = tm.group(1)
        tech = _detect_skills(f"{title or ''} {tech_line} {content}")
        if not tech:
            tech = _detect_skills(content)
        projects.append(
            {
                "name": title or f"项目经历 {idx + 1}",
                "role": role,
                "period": period,
                "desc": content or (title or ""),
                "tech": tech,
            }
        )
    return projects


def cand_and_between(text: str, headers: list[str]) -> list[str]:
    lines = _lines(text)
    hs = {h.strip() for h in headers}
    keep, flag = [], False
    for ln in lines:
        if ln in hs:
            flag = True
            keep.append(ln)
            continue
        if _match_header(ln, SKILL_HEADERS + OTHER_HEADERS):
            flag = False
        if flag:
            keep.append(ln)
    return keep


# ==================================================================== 主入口
def parse_resume_text(text: str, source_file: str = "") -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("文件内容为空，无法解析")
    normalized = re.sub(r"[ \t\u3000]+", " ", text)
    skills = _extract_skills(normalized)
    projects = _extract_projects(normalized)
    return {
        "name": _extract_name(normalized),
        "years": _extract_years(normalized),
        "expect_salary": _extract_expect_salary(normalized),
        "education": _extract_education(normalized),
        "current_title": _extract_title(normalized),
        "skills": skills,
        "projects": projects,
        "full_text": text,
        "source_file": source_file,
    }


def parse_resume_file(path: str | Path) -> dict:
    p = Path(path)
    return parse_resume_text(extract_text(p), source_file=p.name)
