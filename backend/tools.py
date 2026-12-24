"""3 个工具：query_job / match_resume / arrange_interview

工具签名与题目要求一致：
  query_job(job_name)                         查 JD 的岗位要求与技能关键词
  match_resume(query)                         语义匹配打分，返回技术点与项目两个分项
  arrange_interview(job_id, resume_id, time)  约面试并落库（时间给全才落库）
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from . import db, matcher

# ============================================================ 中文时间解析
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
           "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12}
_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


def _cn_int(s: str) -> int | None:
    s = s.strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s in _CN_NUM:
        return _CN_NUM[s]
    if s.startswith("十") and len(s) == 2:
        return 10 + _CN_NUM.get(s[1], 0)
    if s.endswith("十") and len(s) == 3:
        return _CN_NUM.get(s[0], 0) * 10 + _CN_NUM.get(s[1], 0)
    if len(s) == 3 and s[1] == "十":
        return _CN_NUM.get(s[0], 0) * 10 + _CN_NUM.get(s[2], 0)
    if len(s) == 2 and s[0] in _CN_NUM and s[1] in _CN_NUM:
        return _CN_NUM[s[0]] * 10 + _CN_NUM[s[1]]
    return None


def parse_interview_time(text: str, now: datetime | None = None) -> dict:
    """解析自然语言面试时间。

    返回 {"ok": bool, "dt": datetime|None, "missing": [...], "display": str, "issues": [...]}
    """
    now = now or datetime.now()
    raw = (text or "").strip()
    missing: list[str] = []
    issues: list[str] = []
    if not raw:
        return {"ok": False, "dt": None, "missing": ["日期", "具体时间"], "display": "",
                "issues": ["没有提供任何时间信息"]}

    target_date: date | None = None
    explicit_date = False

    # 1) 绝对日期 2026-09-25 / 2026年9月25日 / 2026/9/25
    m = re.search(r"(20\d{2})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})", raw)
    if m:
        try:
            target_date = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            explicit_date = True
        except ValueError:
            issues.append("日期不合法")

    # 2) 9月25日 / 9.25（无年份）
    if not explicit_date:
        m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", raw)
        if m:
            try:
                target_date = date(now.year, int(m.group(1)), int(m.group(2)))
                explicit_date = True
            except ValueError:
                issues.append("日期不合法")

    # 3) 相对日期：今天/明天/后天/大后天
    if not explicit_date:
        for kw, delta in (("大后天", 3), ("后天", 2), ("明天", 1), ("明日", 1), ("今天", 0), ("今日", 0)):
            if kw in raw:
                target_date = (now + timedelta(days=delta)).date()
                explicit_date = True
                break

    # 4) 下周/本周 + 周X
    if not explicit_date:
        m = re.search(r"(下{0,2}|本|这)\s*(?:个)?\s*周\s*([一二三四五六日天])", raw)
        if not m:
            m = re.search(r"周\s*([一二三四五六日天])", raw)
        if m:
            if m.lastindex and m.lastindex >= 2:
                prefix, wd = m.group(1), m.group(2)
            else:
                prefix, wd = "", m.group(1)
            base = now.date()
            if prefix == "下":
                base += timedelta(days=7)
            elif prefix == "下下":
                base += timedelta(days=14)
            days_ahead = (_WEEKDAY[wd] - base.weekday()) % 7
            if days_ahead == 0 and (prefix == "" and "周" in raw):
                days_ahead = 7 if "下周" in raw else 0
            target_date = base + timedelta(days=days_ahead)
            explicit_date = True

    # 5) 只有「下周」「这周」这种模糊说法 → 不构成完整日期
    if not explicit_date and re.search(r"(下周|下个星期|下周内|这周|本周|月底|下个月|找个时间|再约|待定|你定)", raw):
        issues.append("只给了模糊的时间范围，没有落到具体某一天")

    # --- 时间点 ---
    hour: int | None = None
    minute = 0
    ampm_ambiguous = False

    m = re.search(r"(\d{1,2})\s*[:：]\s*(\d{2})", raw)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*(?:点|时)(?!间)\s*(\d{1,2}|[一二三四五六七八九十]{1,2})?\s*分?", raw)
        if m:
            hour = _cn_int(m.group(1))
            if m.group(2):
                minute = _cn_int(m.group(2)) or 0
        else:
            if "中午" in raw:
                hour = 12
            elif "早上" in raw or "上午" in raw:
                hour = 9
                ampm_ambiguous = True
            elif "下午" in raw or "傍晚" in raw:
                hour = 14
                ampm_ambiguous = True
            elif "晚上" in raw:
                hour = 19
                ampm_ambiguous = True

    if hour is not None:
        period = None
        if re.search(r"下午|傍晚|晚上|中午", raw):
            period = "pm" if not re.search(r"中午", raw) else "noon"
        elif re.search(r"上午|早上|凌晨|凌晨", raw):
            period = "am"
        if period == "pm" and hour < 12:
            hour += 12
        if hour is not None and re.search(r"\d\s*[:：]", raw) and hour < 12 and re.search(r"下午|晚上", raw):
            hour += 12
        if hour > 23:
            hour = hour % 24

    # --- 装配 ---
    if target_date is None:
        missing.append("日期")
    if hour is None:
        missing.append("具体时间")
    elif ampm_ambiguous and not re.search(r"[:：]", raw):
        # 只说「上午/下午」没到小时 → 视为已给到小时（9点/14点），不再追问
        pass

    dt = None
    if target_date is not None and hour is not None:
        try:
            dt = datetime(target_date.year, target_date.month, target_date.day, hour, minute)
            if dt < now:
                issues.append(f"该时间早于当前时间（{now:%Y-%m-%d %H:%M}）")
                missing.append("有效日期")
        except ValueError:
            issues.append("时间不合法")
            missing.append("有效日期")

    display = ""
    if dt:
        wd = "一二三四五六日"[dt.weekday()]
        display = f"{dt:%Y-%m-%d}（周{wd}）{dt:%H:%M}"
    return {"ok": dt is not None and not missing, "dt": dt, "missing": missing,
            "display": display, "issues": issues}


# =============================================================== 工具 1：查 JD
def query_job(job_name: str) -> dict:
    """查 JD 的岗位要求与技能关键词。"""
    job = db.find_job_by_name(job_name)
    if not job:
        return {
            "ok": False,
            "tool": "query_job",
            "job_name": job_name,
            "error": f"职位库中找不到「{job_name}」",
            "available": [j["job_name"] for j in db.list_jobs()],
        }
    resumes = db.list_resumes()
    matched = sum(1 for r in resumes if matcher.score_pair(job, r)["total_score"] >= 60)
    return {
        "ok": True,
        "tool": "query_job",
        "job": {
            "id": job["id"],
            "job_name": job["job_name"],
            "requirements": job["requirements"],
            "skills": job["skills"],
            "salary_text": job["salary_text"],
            "status": job["status"],
        },
        "candidate_pool": len(resumes),
        "roughly_matched": matched,
    }


# ========================================================== 工具 2：语义匹配
def match_resume(query: str, job_id: int | None = None, top_n: int = 5) -> dict:
    """语义匹配打分。返回技术点匹配度与项目匹配度两个分项。

    自动判断方向：
      - query 命中职位名 → 该岗位下的候选人排行
      - query 命中候选人名 → 该候选人的岗位适配排行
    """
    query = (query or "").strip()
    job = db.get_job(job_id) if job_id else db.find_job_by_name(query)
    resume = db.find_resume_by_name(query) if not job or job_id is None else None

    # 明确指定了 job_id → 只看候选人
    if job_id and job:
        pass
    elif job:
        resume = None
    if job:
        resumes = db.list_resumes()
        if not resumes:
            return {"ok": False, "tool": "match_resume", "error": "简历库为空，请先在页面上传简历",
                    "mode": "job_to_candidates", "job": _job_brief(job), "rows": []}
        scored = matcher.score_all(job, resumes, persist=True)
        rows = [_row(m) for m in scored[:top_n]]
        return {
            "ok": True,
            "tool": "match_resume",
            "mode": "job_to_candidates",
            "job": _job_brief(job),
            "total_candidates": len(scored),
            "rows": rows,
            "summary": _summary(scored),
        }

    if resume:
        fits = matcher.resume_fit_jobs(resume, top_k=top_n)
        return {
            "ok": True,
            "tool": "match_resume",
            "mode": "resume_to_jobs",
            "resume": _resume_brief(resume),
            "rows": [_fit_row(f) for f in fits],
        }

    return {
        "ok": False,
        "tool": "match_resume",
        "error": f"没能从「{query}」中识别出职位或候选人",
        "known_jobs": [j["job_name"] for j in db.list_jobs()],
        "known_resumes": [r["name"] for r in db.list_resumes()],
    }


def _job_brief(job: dict) -> dict:
    return {
        "id": job["id"],
        "job_name": job["job_name"],
        "skills": job["skills"],
        "salary_text": job["salary_text"],
        "status": job["status"],
        "requirements": job.get("requirements", ""),
    }


def _resume_brief(r: dict) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "years": r["years"],
        "current_title": r["current_title"],
        "expect_salary": r["expect_salary"],
        "education": r["education"],
        "skills": r["skills"],
        "projects": [p.get("name") for p in (r.get("projects") or [])],
    }


def _row(m: dict) -> dict:
    return {
        "resume_id": m["resume_id"],
        "name": m["resume_name"],
        "years": m["years"],
        "current_title": m.get("current_title", ""),
        "expect_salary": m.get("expect_salary", ""),
        "education": m.get("education", ""),
        "tech_score": m["tech_score"],
        "project_score": m["project_score"],
        "total_score": m["total_score"],
        "reason": m["reason"],
        "hit_skills": m["hit_skills"],
        "transferable_skills": m.get("transferable_skills", []),
        "missing_skills": m["missing_skills"],
        "evidence": m["evidence"],
    }


def _fit_row(m: dict) -> dict:
    return {
        "job_id": m["job_id"],
        "job_name": m["job_name"],
        "salary_text": m["salary_text"],
        "status": m["status"],
        "tech_score": m["tech_score"],
        "project_score": m["project_score"],
        "total_score": m["total_score"],
        "reason": m["reason"],
        "hit_skills": m["hit_skills"],
        "transferable_skills": m.get("transferable_skills", []),
        "missing_skills": m["missing_skills"],
        "evidence": m["evidence"],
    }


def _summary(scored: list[dict]) -> dict:
    if not scored:
        return {}
    best = scored[0]
    return {
        "best_name": best["resume_name"],
        "best_total": best["total_score"],
        "close_count": sum(1 for s in scored if s["total_score"] >= 70),
        "avg_total": round(sum(s["total_score"] for s in scored) / len(scored), 1),
    }


# ========================================================== 工具 3：约面试
def arrange_interview(
    job_id: int | None,
    resume_id: int | None,
    time: str,
    job_name: str | None = None,
    resume_name: str | None = None,
    note: str = "",
) -> dict:
    """约面试并落库。时间缺项时返回 need_more_time=True 与追问话术，不落库。"""
    job = db.get_job(job_id) if job_id else (db.find_job_by_name(job_name) if job_name else None)
    resume = db.get_resume(resume_id) if resume_id else (
        db.find_resume_by_name(resume_name) if resume_name else None
    )

    if not job:
        return {"ok": False, "tool": "arrange_interview", "error": "没有确定职位，无法落库面试安排",
                "need": "job", "known_jobs": [j["job_name"] for j in db.list_jobs()]}
    if not resume:
        return {"ok": False, "tool": "arrange_interview", "error": "没有确定候选人，无法落库面试安排",
                "need": "resume", "known_resumes": [r["name"] for r in db.list_resumes()]}

    parsed = parse_interview_time(time or "")
    if not parsed["ok"]:
        ask_bits = []
        if "日期" in parsed["missing"]:
            ask_bits.append("具体哪一天")
        if "具体时间" in parsed["missing"]:
            ask_bits.append("几点（上午/下午或具体钟点）")
        if "有效日期" in parsed["missing"]:
            ask_bits.append("一个不早于当前时间的日期")
        question = f"要给 {resume['name']} 安排「{job['job_name']}」的面试，还缺 " + "、".join(ask_bits) + "，麻烦补充一下？"
        return {
            "ok": False,
            "tool": "arrange_interview",
            "need_more_time": True,
            "missing": parsed["missing"],
            "issues": parsed["issues"],
            "received": time,
            "job": _job_brief(job),
            "resume": _resume_brief(resume),
            "question": question,
        }

    dt: datetime = parsed["dt"]
    interview_id = db.insert_interview(job["id"], resume["id"], dt.strftime("%Y-%m-%d %H:%M"), note)
    match = db.get_match(job["id"], resume["id"])
    return {
        "ok": True,
        "tool": "arrange_interview",
        "interview_id": interview_id,
        "job": _job_brief(job),
        "resume": _resume_brief(resume),
        "interview_time": dt.strftime("%Y-%m-%d %H:%M"),
        "display": parsed["display"],
        "status": "待面试",
        "note": note,
        "match_snapshot": {
            "tech_score": (match or {}).get("tech_score"),
            "project_score": (match or {}).get("project_score"),
            "total_score": (match or {}).get("total_score"),
        } if match else None,
    }


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "query_job",
            "description": "查询职位 JD 的岗位要求与技能关键词。当 HR 提到某个岗位、想知道岗位要求时使用。",
            "parameters": {
                "type": "object",
                "properties": {"job_name": {"type": "string", "description": "职位名称，如「后端开发工程师」"}},
                "required": ["job_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "match_resume",
            "description": (
                "语义匹配打分。输入职位名或候选人名，返回技术点匹配度与项目匹配度两个分项及推荐理由。"
                "问「这岗有哪些人选」时传职位名；问「这人适合哪些岗」时传候选人名。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "职位名或候选人名"},
                    "top_n": {"type": "integer", "description": "返回条数，默认 5"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "arrange_interview",
            "description": (
                "给某位候选人安排面试并落库。必须同时具备职位、候选人、面试时间三要素；"
                "时间必须落到具体某天与具体钟点，缺失时不要调用，先向 HR 追问。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "job_id": {"type": "integer", "description": "职位 ID，未知可留空"},
                    "resume_id": {"type": "integer", "description": "简历 ID，未知可留空"},
                    "time": {"type": "string", "description": "面试时间，如「2026-09-24 14:00」或「明天下午3点」"},
                    "job_name": {"type": "string", "description": "职位名，job_id 未知时用"},
                    "resume_name": {"type": "string", "description": "候选人姓名，resume_id 未知时用"},
                },
                "required": ["time"],
            },
        },
    },
]


def call_tool(name: str, args: dict) -> dict:
    if name == "query_job":
        return query_job(**args)
    if name == "match_resume":
        return match_resume(**args)
    if name == "arrange_interview":
        return arrange_interview(**args)
    return {"ok": False, "error": f"未知工具 {name}"}
