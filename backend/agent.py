"""对话编排：意图识别 → 工具调用 → 结构化结果 + 自然语言回复。

输出是一串「事件」，由 main.py 转成 SSE 推给前端：
  tool_call   调用了哪个工具、参数是什么
  tool_result 工具返回摘要（前端显示成工具卡片）
  delta       流式文本片段
  payload     结构化数据（候选人对比表 / 职位卡 / 面试回执），前端负责渲染
  done        本轮结束

LLM 可用时优先用模型做工具调用与措辞润色；不可用或失败时自动走本地规则引擎，
两条路径产出的**结构化结果完全一致**，只是文字措辞不同。
"""
from __future__ import annotations

import re
from typing import Any

from . import db, llm, tools

# 会话内的临时状态（追问用），进程内保存
_SESSIONS: dict[str, dict] = {}

HELP_TEXT = (
    "我是招聘筛选助手，可以帮你做这几件事：\n"
    "1. 查岗位：说「后端开发工程师的岗位要求」，我给出 JD 要求与技能关键词；\n"
    "2. 找人选：说「后端开发工程师有哪些合适的人选」，我会输出多候选人对比，"
    "每人给出技术点匹配度与项目匹配度两个分项，并说明理由；\n"
    "3. 看适配：说「张伟适合哪些岗位」，我反向给出他的岗位适配排行；\n"
    "4. 约面试：说「约张伟面试」，我会追问缺的时间信息，信息收齐后落库。\n"
    "也可以直接在页面上传简历，我会当场解析入库并算好匹配度。"
)


def get_state(session_id: str) -> dict:
    if session_id not in _SESSIONS:
        _SESSIONS[session_id] = _restore_state(session_id)
    return _SESSIONS[session_id]


def _restore_state(session_id: str) -> dict:
    """进程重启后从对话历史恢复上下文（例如上一次追问的职位/候选人）。"""
    state: dict[str, Any] = {}
    for msg in db.load_messages(session_id, limit=30):
        p = msg.get("payload") or {}
        if isinstance(p, dict) and p.get("kind") == "need_time":
            state["pending_interview"] = p.get("pending") or {}
        if isinstance(p, dict) and p.get("job", {}).get("id"):
            state["last_job_id"] = p["job"]["id"]
    return state


# ============================================================== 文本线索抽取
def _find_job_in_text(text: str) -> dict | None:
    jobs = db.list_jobs()
    best, best_len = None, 0
    for j in jobs:
        name = j["job_name"]
        if name in text and len(name) > best_len:
            best, best_len = j, len(name)
    if best:
        return best
    # 允许简称：后端开发 / 数据分析 / 测试开发 …
    for j in jobs:
        core = re.sub(r"(工程师|开发工程师|分析师|专家)$", "", j["job_name"])
        core = core.replace("（推荐方向）", "")
        if len(core) >= 2 and core in text and len(core) > best_len:
            best, best_len = j, len(core)
    return best


def _find_resume_in_text(text: str) -> dict | None:
    resumes = db.list_resumes()
    best, best_len = None, 0
    for r in resumes:
        if r["name"] in text and len(r["name"]) > best_len:
            best, best_len = r, len(r["name"])
    if best:
        return best
    # 脱敏写法「张*」「张某某」
    for r in resumes:
        head = r["name"][0]
        if re.search(rf"{head}\s*[*＊xX×]\s*(?![^\s])", text):
            return r
    return None


def _extract_time_phrase(text: str) -> str:
    """从整句里切出时间片段，例如「明天下午3点」「2026-09-25 14:00」。"""
    patterns = [
        r"(20\d{2}\s*[年\-/.]\s*\d{1,2}\s*[月\-/.]\s*\d{1,2}[日号]?\s*(?:[上下]午|晚上|中午|早上)?\s*(?:\d{1,2}\s*[:：]\s*\d{2}|\d{1,2}\s*[点时](?:\d{1,2}分?)?)?)",
        r"((?:今天|今日|明天|明日|后天|大后天|下{0,2}周[一二三四五六日天]|本?周[一二三四五六日天])(?:[上下]午|晚上|中午|早上)?\s*(?:\d{1,2}\s*[:：]\s*\d{2}|\d{1,2}\s*[点时](?:\d{1,2}分?)?)?)",
        r"((?:\d{1,2}\s*月\s*\d{1,2}\s*[日号])(?:[上下]午|晚上|中午|早上)?\s*(?:\d{1,2}\s*[:：]\s*\d{2}|\d{1,2}\s*[点时])?)",
        r"((?:[上下]午|晚上|中午)\s*(?:\d{1,2}\s*[:：]\s*\d{2}|\d{1,2}\s*[点时](?:\d{1,2}分?)?))",
    ]
    for p in patterns:
        m = re.search(p, text)
        if m:
            return m.group(1).strip()
    return ""


# ================================================================ 意图识别
INTENT_RULES: list[tuple[str, list[str]]] = [
    ("arrange", ["约面试", "约个面试", "约一下面试", "安排面试", "面试安排", "约他", "约她",
                 "约见", "面一下", "定个面试", "安排一下面试", "约候选人"]),
    ("resume_to_jobs", ["适合哪些岗", "适合什么岗", "适合哪个岗", "能做什么岗", "匹配哪些岗位",
                        "适合哪些职位", "能投什么岗", "适配岗位", "适合什么职位"]),
    ("job_detail", ["岗位要求", "jd", "职位要求", "任职要求", "技术要求", "岗位职责", "要求是什么",
                    "招聘要求", "岗位描述"]),
    ("compare", ["差在哪", "差别在哪", "区别在哪", "对比一下", "比较一下", "谁更合适", "谁更强",
                 "谁的技术", "谁的项目", "拉出来比", "横向对比", "谁最合适"]),
    ("job_to_candidates", ["有哪些人选", "有哪些人", "有哪些候选", "谁合适", "推荐人", "推荐候选",
                           "帮我找人", "找几个", "有哪些简历", "合适的人", "哪些人合适", "谁比较合适",
                           "候选人", "有合适的人吗", "筛一下", "有哪些人合适"]),
    ("help", ["你能做什么", "能干什么", "怎么用", "帮助", "help", "功能介绍"]),
]


def detect_intent(text: str) -> str:
    t = (text or "").strip().lower()
    if not t:
        return "help"
    for intent, kws in INTENT_RULES:
        for kw in kws:
            if kw.lower() in t:
                return intent
    if _find_resume_in_text(text) and re.search(r"(面|约)", text):
        return "arrange"
    if _find_job_in_text(text):
        return "job_to_candidates"
    if _find_resume_in_text(text):
        return "resume_to_jobs"
    return "unknown"


# ==================================================================== 主流程
def handle(user_text: str, session_id: str = "default") -> list[dict]:
    state = get_state(session_id)
    text = (user_text or "").strip()
    events: list[dict] = []

    # 1) 有未完成的约面试，且本条输入看起来是补时间 → 直接续上
    pending = state.get("pending_interview")
    if pending and _looks_like_time_only(text):
        events += _do_arrange(
            pending.get("job_id"), pending.get("resume_id"), text,
            job_name=pending.get("job_name"), resume_name=pending.get("resume_name"),
            state=state,
        )
        return events

    intent = detect_intent(text)

    if intent == "help":
        events.append({"type": "delta", "text": HELP_TEXT})
    elif intent == "job_detail":
        events += _do_job_detail(text, state)
    elif intent == "resume_to_jobs":
        events += _do_resume_to_jobs(text, state)
    elif intent == "compare":
        events += _do_compare(text, state)
    elif intent == "arrange":
        events += _do_arrange_from_text(text, state)
    elif intent == "job_to_candidates":
        events += _do_job_to_candidates(text, state)
    else:
        # 兜底：若上下文里有职位，就按该职位出人选；否则给引导
        if state.get("last_job_id"):
            events.append({"type": "delta", "text": "没太理解这句话，我先按上次的职位给你看候选人。\n"})
            events += _do_job_to_candidates("", state, force_job_id=state["last_job_id"])
        else:
            events.append({"type": "delta", "text": "没太理解你的意思。" + HELP_TEXT})
    return events


def _looks_like_time_only(text: str) -> bool:
    t = text.strip()
    if not t or len(t) > 24:
        return False
    if re.search(r"(岗位|人选|简历|适合|哪些|为什么|理由)", t):
        return False
    return bool(_extract_time_phrase(t)) or bool(re.search(r"(上午|下午|晚上|中午|点|周[一二三四五六日天]|明天|后天)", t))


# ------------------------------------------------------ 场景一：这岗有哪些人选
def _do_job_to_candidates(text: str, state: dict, force_job_id: int | None = None) -> list[dict]:
    events: list[dict] = []
    job = db.get_job(force_job_id) if force_job_id else _find_job_in_text(text)
    if not job:
        avail = "、".join(j["job_name"] for j in db.list_jobs())
        events.append({"type": "delta", "text": f"你指的是哪个岗位？目前职位库里有：{avail}。"})
        events.append({
            "type": "payload", "kind": "hint",
            "data": {"title": "请在在招职位里选一个", "options": [j["job_name"] for j in db.list_jobs()]},
        })
        return events

    # --- 工具 1：query_job ---
    events.append({"type": "tool_call", "tool": "query_job", "args": {"job_name": job["job_name"]},
                   "label": f"查询 JD：{job['job_name']}"})
    jd = tools.query_job(job["job_name"])
    events.append({"type": "tool_result", "tool": "query_job", "ok": jd["ok"],
                   "brief": f"岗位要求 {len(jd.get('job', {}).get('requirements', ''))} 字 · "
                            f"技能关键词 {len(jd.get('job', {}).get('skills', []))} 项 · "
                            f"当前简历库 {jd.get('candidate_pool', 0)} 份"})

    # --- 工具 2：match_resume ---
    events.append({"type": "tool_call", "tool": "match_resume",
                   "args": {"query": job["job_name"], "top_n": 5},
                   "label": f"语义匹配打分：{job['job_name']}"})
    res = tools.match_resume(job["job_name"], top_n=5)
    if not res.get("ok") or not res.get("rows"):
        events.append({"type": "tool_result", "tool": "match_resume", "ok": False,
                       "brief": res.get("error", "简历库为空")})
        events.append({"type": "delta", "text": "简历库还是空的，先在页面上传简历，我解析入库后马上就能给你排。"})
        return events

    rows = res["rows"]
    s = res["summary"]
    events.append({"type": "tool_result", "tool": "match_resume", "ok": True,
                   "brief": f"完成 {res['total_candidates']} 份简历的两维打分，"
                            f"≥70 分 {s['close_count']} 人，最高 {s['best_total']:.0f} 分（{s['best_name']}）"})

    state["last_job_id"] = job["id"]

    head = (
        f"「{job['job_name']}」（{job['salary_text']}，{job['status']}）现有 {res['total_candidates']} 份简历，"
        f"{s['close_count']} 位候选人比较接近（总分 ≥70），最高 {s['best_total']:.0f}%（{s['best_name']}）"
        + (f"，次高 {rows[1]['total_score']:.0f}%（{rows[1]['name']}）。" if len(rows) > 1 else "。")
        + f"\n岗位技能关键词：{'、'.join(job['skills'][:8])}。"
    )
    events.append({"type": "delta", "text": head})
    events.append({"type": "delta", "text": "\n\n" + _candidates_prose(rows)})

    events.append({
        "type": "payload", "kind": "candidates",
        "data": {
            "job": {"id": job["id"], "job_name": job["job_name"], "salary_text": job["salary_text"],
                    "status": job["status"], "skills": job["skills"]},
            "rows": rows,
            "summary": s,
        },
    })
    return events


def _short_reason(reason: str, limit: int = 3) -> str:
    """聊天气泡里只留最关键的几句，完整理由在候选人卡片的「理由」里。"""
    segs = [s for s in reason.split("；") if s.strip()]
    return "；".join(segs[:limit]).rstrip("。") + "。"


def _candidates_prose(rows: list[dict]) -> str:
    """多候选人对比的文字版：每人给出技术点与项目两个分项，理由引用真实内容。"""
    lines: list[str] = []
    for i, r in enumerate(rows[:4], 1):
        gap = "技术更强" if r["tech_score"] - r["project_score"] >= 8 else (
            "项目更贴" if r["project_score"] - r["tech_score"] >= 8 else "技术项目较均衡")
        lines.append(
            f"{i}. {r['name']}（{r['years']:g}年 · {r['current_title'] or '—'} · 期望{r['expect_salary'] or '面议'}）"
            f"总分 {r['total_score']:.0f}%，技术点 {r['tech_score']:.0f} / 项目 {r['project_score']:.0f}，{gap}。"
        )
        lines.append(f"   理由：{_short_reason(r['reason'])}")
    if len(rows) > 4:
        tail = "、".join(f"{r['name']}({r['total_score']:.0f}%)" for r in rows[4:])
        lines.append(f"{len(rows)}. 其余候选：{tail}，总分偏低，可作备选。")

    weak = [r for r in rows if r["tech_score"] < 70]
    if weak:
        lines.append(
            "\n技术点缺口集中在：" + "；".join(
                f"{r['name']} 缺 {'、'.join(r['missing_skills'][:3]) or '—'}" for r in weak[:3]
            )
        )
    return "\n".join(lines)


# ------------------------------------------------------ 场景二：这人适合哪些岗
def _do_resume_to_jobs(text: str, state: dict) -> list[dict]:
    events: list[dict] = []
    resume = _find_resume_in_text(text)
    if not resume:
        names = "、".join(r["name"] for r in db.list_resumes())
        events.append({"type": "delta", "text": f"你说的是哪位候选人？简历库里有：{names}。"})
        return events

    events.append({"type": "tool_call", "tool": "query_job", "args": {"job_name": "（全部在招职位）"},
                   "label": "拉取全部在招职位"})
    jobs = db.list_jobs()
    events.append({"type": "tool_result", "tool": "query_job", "ok": True,
                   "brief": f"取到 {len(jobs)} 个职位，其中在招 {sum(1 for j in jobs if j['status']=='在招')} 个"})

    events.append({"type": "tool_call", "tool": "match_resume",
                   "args": {"query": resume["name"], "top_n": 5},
                   "label": f"反向匹配：{resume['name']} × 全部职位"})
    res = tools.match_resume(resume["name"], top_n=5)
    if not res.get("ok"):
        events.append({"type": "tool_result", "tool": "match_resume", "ok": False, "brief": res.get("error", "")})
        events.append({"type": "delta", "text": "匹配失败：" + res.get("error", "未知错误")})
        return events

    rows = res["rows"]
    events.append({"type": "tool_result", "tool": "match_resume", "ok": True,
                   "brief": f"{resume['name']} 与 {len(rows)} 个职位完成两维打分，"
                            f"最高 {rows[0]['total_score']:.0f}%（{rows[0]['job_name']}）"})

    skill_line = "、".join(resume["skills"][:10])
    head = (
        f"{resume['name']}（{resume['years']:g}年 · {resume['current_title'] or '—'} · "
        f"{resume['education'] or '学历未填'} · 期望 {resume['expect_salary'] or '面议'}）"
        f"技能栏：{skill_line}。\n按两维匹配度排下来：\n"
    )
    for i, r in enumerate(rows[:5], 1):
        head += (f"{i}. {r['job_name']}（{r['salary_text']}）总分 {r['total_score']:.0f}%，"
                 f"技术点 {r['tech_score']:.0f} / 项目 {r['project_score']:.0f}\n")
    events.append({"type": "delta", "text": head})
    events.append({"type": "delta", "text": f"\n最推荐：{rows[0]['job_name']}。理由：{rows[0]['reason']}"})

    events.append({
        "type": "payload", "kind": "resume_fit",
        "data": {"resume": tools._resume_brief(resume), "rows": rows},
    })
    return events


# ------------------------------------------------------------ 场景三：追问对比
def _do_compare(text: str, state: dict) -> list[dict]:
    events: list[dict] = []
    job = _find_job_in_text(text) or (db.get_job(state["last_job_id"]) if state.get("last_job_id") else None)
    if not job:
        events.append({"type": "delta", "text": "先告诉我是哪个岗位，我再帮你做横向对比。"})
        return events

    events.append({"type": "tool_call", "tool": "match_resume",
                   "args": {"query": job["job_name"], "top_n": 5},
                   "label": f"取回 {job['job_name']} 的匹配明细做对比"})
    res = tools.match_resume(job["job_name"], top_n=5)
    rows = res.get("rows", [])
    if not rows:
        events.append({"type": "tool_result", "tool": "match_resume", "ok": False, "brief": "无数据"})
        events.append({"type": "delta", "text": "还没有该岗位的匹配数据。"})
        return events
    events.append({"type": "tool_result", "tool": "match_resume", "ok": True,
                   "brief": f"取回 {len(rows)} 条匹配明细"})

    state["last_job_id"] = job["id"]
    tech_leader = max(rows, key=lambda r: r["tech_score"])
    proj_leader = max(rows, key=lambda r: r["project_score"])
    tech_gap = [r for r in rows if r["tech_score"] < 70]

    lines = [f"「{job['job_name']}」候选人两维对比：\n"]
    for r in rows[:5]:
        tf = ("；可迁移 " + "、".join(r["transferable_skills"][:3])) if r.get("transferable_skills") else ""
        lines.append(
            f"· {r['name']}：技术点 {r['tech_score']:.0f} / 项目 {r['project_score']:.0f} / 总分 {r['total_score']:.0f}；"
            f"命中 {'、'.join(r['hit_skills'][:5]) or '无'}{tf}；缺口 {'、'.join(r['missing_skills'][:3]) or '无'}"
        )
    lines.append(
        f"\n技术点最强的是 {tech_leader['name']}（{tech_leader['tech_score']:.0f}），"
        f"项目最贴的是 {proj_leader['name']}（{proj_leader['project_score']:.0f}）。"
    )
    if tech_gap:
        lines.append(
            "技术点偏弱的是：" + "；".join(
                f"{r['name']} 缺 {'、'.join(r['missing_skills'][:3])}" for r in tech_gap[:3]
            )
        )
    ev = rows[0]["evidence"][0] if rows[0].get("evidence") else None
    if ev:
        lines.append(f"{rows[0]['name']} 的项目证据：《{ev['project']}》——{ev['quote']}")
    events.append({"type": "delta", "text": "\n".join(lines)})
    events.append({
        "type": "payload", "kind": "candidates",
        "data": {"job": tools._job_brief(job), "rows": rows, "summary": res.get("summary", {})},
    })
    return events


# ------------------------------------------------------------- 场景四：查岗位要求
def _do_job_detail(text: str, state: dict) -> list[dict]:
    events: list[dict] = []
    job = _find_job_in_text(text)
    if not job:
        events.append({"type": "delta", "text": "哪个岗位？现有：" + "、".join(j["job_name"] for j in db.list_jobs())})
        return events
    events.append({"type": "tool_call", "tool": "query_job", "args": {"job_name": job["job_name"]},
                   "label": f"查询 JD：{job['job_name']}"})
    jd = tools.query_job(job["job_name"])
    events.append({"type": "tool_result", "tool": "query_job", "ok": True,
                   "brief": f"技能关键词 {len(job['skills'])} 项 · 简历库 {jd.get('candidate_pool', 0)} 份"})
    state["last_job_id"] = job["id"]
    events.append({"type": "delta", "text":
                   f"「{job['job_name']}」（{job['salary_text']}，{job['status']}）\n"
                   f"岗位要求：{job['requirements']}\n"
                   f"技能关键词（{len(job['skills'])} 项）：{'、'.join(job['skills'])}\n"
                   f"简历库现有 {jd.get('candidate_pool', 0)} 份简历，其中约 {jd.get('roughly_matched', 0)} 份与该岗位匹配度 ≥60%。"})
    events.append({"type": "payload", "kind": "job", "data": tools._job_brief(job)})
    return events


# --------------------------------------------------------------- 场景五：约面试
def _do_arrange_from_text(text: str, state: dict) -> list[dict]:
    resume = _find_resume_in_text(text)
    job = _find_job_in_text(text)
    pending = state.get("pending_interview") or {}

    if not job and pending.get("job_id"):
        job = db.get_job(pending["job_id"])
    if not job and state.get("last_job_id"):
        job = db.get_job(state["last_job_id"])

    if not resume and pending.get("resume_name"):
        resume = db.find_resume_by_name(pending["resume_name"])

    if not resume:
        names = "、".join(r["name"] for r in db.list_resumes())
        events = [{"type": "delta", "text": f"要约哪位候选人面试？简历库里有：{names}。"}]
        return events

    time_phrase = _extract_time_phrase(text)
    # 句子只是「约张伟面试」，没带时间 → 传空串让工具追问
    return _do_arrange(
        job["id"] if job else None, resume["id"], time_phrase,
        job_name=job["job_name"] if job else None, resume_name=resume["name"], state=state,
    )


def _do_arrange(job_id, resume_id, time_text, job_name=None, resume_name=None, state=None) -> list[dict]:
    state = state if state is not None else {}
    events: list[dict] = []
    args = {"job_id": job_id, "resume_id": resume_id, "time": time_text}
    if job_name:
        args["job_name"] = job_name
    if resume_name:
        args["resume_name"] = resume_name
    events.append({"type": "tool_call", "tool": "arrange_interview", "args": args,
                   "label": "约面试并落库"})
    res = tools.arrange_interview(job_id=job_id, resume_id=resume_id, time=time_text,
                                  job_name=job_name, resume_name=resume_name)

    if res.get("need_more_time"):
        events.append({"type": "tool_result", "tool": "arrange_interview", "ok": False,
                       "brief": f"时间信息不全（缺 {'、'.join(res['missing'])}），未落库，已发起追问"})
        state["pending_interview"] = {
            "job_id": res["job"]["id"], "job_name": res["job"]["job_name"],
            "resume_id": res["resume"]["id"], "resume_name": res["resume"]["name"],
        }
        events.append({"type": "delta", "text": res["question"]})
        events.append({"type": "payload", "kind": "need_time",
                       "data": {"question": res["question"], "missing": res["missing"],
                                "received": res.get("received", ""), "issues": res.get("issues", []),
                                "pending": state["pending_interview"]}})
        return events

    if not res.get("ok"):
        events.append({"type": "tool_result", "tool": "arrange_interview", "ok": False,
                       "brief": res.get("error", "落库失败")})
        msg = res.get("error", "落库失败")
        if res.get("need") == "job":
            msg += "，职位可选：" + "、".join(res.get("known_jobs", [])[:6])
        events.append({"type": "delta", "text": msg})
        return events

    state.pop("pending_interview", None)
    events.append({"type": "tool_result", "tool": "arrange_interview", "ok": True,
                   "brief": f"已落库：interview #{res['interview_id']} · {res['interview_time']} · 状态 {res['status']}"})
    snap = res.get("match_snapshot") or {}
    snap_txt = ""
    if snap.get("total_score") is not None:
        snap_txt = (f"当前匹配度快照：总分 {snap['total_score']:.0f}%，"
                    f"技术点 {snap['tech_score']:.0f} / 项目 {snap['project_score']:.0f}。")
    events.append({"type": "delta", "text":
                   f"已为 {res['resume']['name']} 安排「{res['job']['job_name']}」的面试，"
                   f"时间 {res['display']}，状态「{res['status']}」，已写入 interviews 表"
                   f"（interview_id={res['interview_id']}）。{snap_txt}届时可在页面右下角查看该候选人明细。"})
    events.append({"type": "payload", "kind": "interview", "data": res})
    return events
