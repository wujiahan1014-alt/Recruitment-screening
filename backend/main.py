"""招聘筛选助手 · FastAPI 服务

接口：
  POST /chat                    左侧对话区（SSE 流式）
  POST /resume/upload           手动上传简历 → 解析入库 → 顺带算好匹配度
  POST /job/create              录入职位（粘贴 JD 自动拆解 / 手工填写）
  GET  /job/list                右上职位列表
  GET  /match/list?job_id=      右下候选人匹配结果（技术分/项目分/总分/理由）
辅助：
  DELETE /job/{job_id}          删除职位（级联清理其匹配与面试）
  POST /job/status              切换职位在招/暂停
  GET  /interview/list         面试安排
  GET  /stats                  数据概览
  POST /db/reset               重置为本地造数据
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import traceback
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import agent, db, jd_parser, llm, matcher, resume_parser, seed_data
from .config import FRONTEND_DIR, UPLOAD_DIR

app = FastAPI(title="招聘筛选助手", version="1.0.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

ALLOWED_SUFFIX = {".txt", ".md", ".markdown", ".pdf", ".docx", ".doc", ".csv", ".json"}
MAX_SIZE = 10 * 1024 * 1024


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    seed_data.seed(force=False)


# ================================================================== 对话接口
def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@app.post("/chat")
async def chat(payload: dict = Body(default={})):
    message = (payload.get("message") or "").strip()
    session_id = payload.get("session_id") or "default"
    if not message:
        raise HTTPException(status_code=400, detail="message 不能为空")

    db.append_message(session_id, "user", message)

    async def gen():
        try:
            events = agent.handle(message, session_id)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            events = [{"type": "delta", "text": f"服务端处理出错：{traceback.format_exc().splitlines()[-1]}"}]

        collected: list[str] = []
        payloads: list[dict] = []
        try:
            for ev in events:
                if ev["type"] == "delta":
                    collected.append(ev["text"])
                    for chunk in _chunks(ev["text"]):
                        yield _sse({"type": "delta", "text": chunk})
                        await asyncio.sleep(0.012)
                else:
                    if ev["type"] == "payload":
                        payloads.append(ev.get("data", {}))
                    yield _sse(ev)
                    await asyncio.sleep(0.06)
            yield _sse({"type": "meta", "llm": llm.available(), "stats": db.stats()})
            yield _sse({"type": "done"})
            db.append_message(
                session_id, "assistant", "".join(collected),
                payloads[0] if payloads else None,
            )
        except asyncio.CancelledError:  # 客户端断开
            raise
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            yield _sse({"type": "delta", "text": "（流式输出中断）"})
            yield _sse({"type": "done"})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


_WORD = re.compile(r"[A-Za-z0-9+#.]+")


def _chunks(text: str, size: int = 12):
    """按标点/空格优先切分，避免把英文单词或数字截断。"""
    buf = ""
    for ch in text:
        buf += ch
        if len(buf) < size:
            continue
        if ch in "\n；。！？，、：":
            yield buf
            buf = ""
        elif ch == " " or (not buf[-2:-1].isascii() and not ch.isascii()):
            # 到词/句边界才切
            if not _word_cut(buf):
                yield buf
                buf = ""
            elif len(buf) >= size + 8:
                yield buf
                buf = ""
    if buf:
        yield buf


def _word_cut(buf: str) -> bool:
    """判断缓冲区末尾是否正处在一个英文单词/数字中间。"""
    tail = buf[-14:]
    m = _WORD.search(tail)
    return bool(m) and m.end() == len(tail) and tail[-1:].isascii() and tail[-1:].isalnum()


@app.post("/chat/history")
async def chat_history(payload: dict = Body(default={})):
    session_id = payload.get("session_id") or "default"
    return {"messages": db.load_messages(session_id, limit=50)}


# ============================================================== 简历上传接口
@app.post("/resume/upload")
async def upload_resume(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIX:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型 {suffix or '（无扩展名）'}，请上传 .txt/.md/.pdf/.docx",
        )
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(raw) > MAX_SIZE:
        raise HTTPException(status_code=400, detail="文件超过 10MB")

    safe_name = re.sub(r"[\\/:*?\"<>|\s]+", "_", file.filename or "resume")
    dest = UPLOAD_DIR / safe_name
    dest.write_bytes(raw)

    try:
        text = resume_parser.extract_text(dest)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not text.strip():
        raise HTTPException(
            status_code=422,
            detail="没能从文件里提取到文字（扫描件 PDF 需先转成文字版），请改用 .txt/.md/.docx 重试",
        )

    parsed = resume_parser.parse_resume_text(text, source_file=safe_name)

    # 可选：LLM 结构化增强，失败保留规则结果
    structured = llm.structure_resume(text)
    if structured:
        for key in ("name", "years", "expect_salary", "education", "current_title"):
            if structured.get(key):
                parsed[key] = structured[key]
        if structured.get("skills"):
            merged = list(dict.fromkeys(list(structured["skills"]) + parsed["skills"]))
            parsed["skills"] = merged
        if structured.get("projects"):
            kept = []
            for p in structured["projects"]:
                if not isinstance(p, dict) or not (p.get("desc") or p.get("name")):
                    continue
                kept.append({
                    "name": p.get("name") or "项目经历",
                    "role": p.get("role", ""),
                    "period": p.get("period", ""),
                    "desc": p.get("desc", ""),
                    "tech": p.get("tech") or resume_parser._detect_skills(f"{p.get('name','')} {p.get('desc','')}"),
                })
            if kept:
                parsed["projects"] = kept

    # 同名同文件 → 覆盖更新
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM resumes WHERE name = ? AND source_file = ?",
            (parsed["name"], safe_name),
        ).fetchone()
    if row:
        resume_id = row["id"]
        with db.get_conn() as conn:
            conn.execute(
                """UPDATE resumes SET skills=?, projects=?, years=?, expect_salary=?, education=?,
                   current_title=?, full_text=? WHERE id=?""",
                (
                    json.dumps(parsed["skills"], ensure_ascii=False),
                    json.dumps(parsed["projects"], ensure_ascii=False),
                    parsed["years"], parsed["expect_salary"], parsed["education"],
                    parsed["current_title"], parsed["full_text"], resume_id,
                ),
            )
        updated = True
    else:
        resume_id = db.insert_resume(parsed)
        updated = False

    resume = db.get_resume(resume_id)

    # 顺带算好全部职位的匹配度（两维分 + 理由写进 matches 表）
    matches = []
    for job in db.list_jobs():
        m = matcher.score_pair(job, resume)
        db.upsert_match({k: v for k, v in m.items() if k != "detail"})
        matches.append({
            "job_id": job["id"],
            "job_name": job["job_name"],
            "salary_text": job["salary_text"],
            "status": job["status"],
            "tech_score": m["tech_score"],
            "project_score": m["project_score"],
            "total_score": m["total_score"],
            "reason": m["reason"],
            "hit_skills": m["hit_skills"],
            "transferable_skills": m.get("transferable_skills", []),
            "missing_skills": m["missing_skills"],
        })
    matches.sort(key=lambda x: x["total_score"], reverse=True)

    # 页面上传后默认展示最适合的岗位
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO chat_messages(session_id, role, content, payload) VALUES(?,?,?,?)",
            ("default", "system", "", json.dumps({"kind": "upload", "resume_id": resume_id}, ensure_ascii=False)),
        )

    return {
        "ok": True,
        "updated": updated,
        "resume": {
            "id": resume_id,
            "name": resume["name"],
            "years": resume["years"],
            "expect_salary": resume["expect_salary"],
            "education": resume["education"],
            "current_title": resume["current_title"],
            "skills": resume["skills"],
            "projects": [{"name": p.get("name"), "period": p.get("period"),
                          "tech": p.get("tech", [])} for p in resume["projects"]],
            "source_file": safe_name,
        },
        "field_check": {
            "技能字段条数": len(resume["skills"]),
            "项目经历条数": len(resume["projects"]),
        },
        "matches": matches,
        "best_job_id": matches[0]["job_id"] if matches else None,
        "parsed_by": "llm" if structured else "rule",
    }


# ================================================================ 职位/匹配接口
@app.post("/job/create")
async def job_create(payload: dict = Body(default={})):
    """录入职位：粘贴 JD 全文自动拆解，也可指定各字段覆盖。

    入库后立刻对库内全部简历算一遍两维匹配度，右下角马上有人选。
    同名职位按 job_name 唯一键覆盖更新。
    """
    jd_text = (payload.get("jd_text") or "").strip()
    parsed = jd_parser.parse_jd_text(
        jd_text,
        job_name=payload.get("job_name") or "",
        salary_text=payload.get("salary_text") or "",
        requirements=payload.get("requirements") or "",
        skills=payload.get("skills") or None,
        status=payload.get("status") or "在招",
    )

    if not jd_text and not (payload.get("job_name") or "").strip():
        raise HTTPException(status_code=400, detail="请粘贴 JD 文本，或至少填写职位名称")
    if not parsed["job_name"]:
        raise HTTPException(
            status_code=422,
            detail="没能从文本里识别出职位名，请在「职位名称」里直接填写",
        )
    if not parsed["skills"]:
        raise HTTPException(
            status_code=422,
            detail="没能识别出技能关键词。技术点匹配度依赖这些关键词，请在 JD 中写明技能要求（如 Java、MySQL、Redis），或在「技能关键词」里手工填写",
        )

    existed = db.find_job_by_name(parsed["job_name"])
    job_id = db.insert_job(parsed)
    if not job_id:
        raise HTTPException(status_code=500, detail="职位写入失败")
    job = db.get_job(job_id)

    # 新职位 → 全量简历重算匹配，保证右下角立刻有候选人
    candidates = []
    for r in db.list_resumes():
        m = matcher.score_pair(job, r)
        db.upsert_match({k: v for k, v in m.items() if k != "detail"})
        candidates.append({
            "resume_id": r["id"],
            "name": r["name"],
            "years": r.get("years", 0),
            "current_title": r.get("current_title", ""),
            "expect_salary": r.get("expect_salary", ""),
            "tech_score": m["tech_score"],
            "project_score": m["project_score"],
            "total_score": m["total_score"],
            "reason": m["reason"],
            "hit_skills": m["hit_skills"],
            "transferable_skills": m.get("transferable_skills", []),
            "missing_skills": m["missing_skills"],
            "evidence": m["evidence"],
        })
    candidates.sort(key=lambda x: x["total_score"], reverse=True)

    return {
        "ok": True,
        "updated": bool(existed),
        "job": {
            "id": job["id"],
            "job_name": job["job_name"],
            "requirements": job["requirements"],
            "skills": job["skills"],
            "salary_text": job["salary_text"],
            "status": job["status"],
        },
        "parsed": {
            "job_name": parsed["auto"]["job_name"],
            "salary_text": parsed["auto"]["salary_text"],
            "skills": parsed["auto"]["skills"],
            "text_length": parsed["auto"]["text_length"],
        },
        "candidates": candidates[:5],
        "candidate_count": len(candidates),
    }


@app.get("/job/list")
async def job_list(status: str | None = Query(default=None)):
    jobs = db.list_jobs(status)
    counts = {}
    with db.get_conn() as conn:
        for row in conn.execute("SELECT job_id, COUNT(*) c FROM matches GROUP BY job_id"):
            counts[row["job_id"]] = row["c"]
    for j in jobs:
        j["match_count"] = counts.get(j["id"], 0)
        j["candidate_count"] = counts.get(j["id"], 0)
    return {"jobs": jobs, "total": len(jobs)}


@app.delete("/job/{job_id}")
async def job_delete(job_id: int):
    """删除职位；该职位下的匹配结果与面试安排由外键级联清理。"""
    if not db.get_job(job_id):
        raise HTTPException(status_code=404, detail="职位不存在")
    if not db.delete_job(job_id):
        raise HTTPException(status_code=500, detail="删除失败")
    return {"ok": True, "stats": db.stats()}


@app.post("/job/status")
async def job_status(payload: dict = Body(default={})):
    job_id = payload.get("job_id")
    status = payload.get("status") or ""
    if not job_id:
        raise HTTPException(status_code=400, detail="缺少 job_id")
    if status not in ("在招", "暂停"):
        raise HTTPException(status_code=400, detail="status 只能是「在招」或「暂停」")
    if not db.set_job_status(int(job_id), status):
        raise HTTPException(status_code=404, detail="职位不存在或状态未变更")
    return {"ok": True, "job": db.get_job(int(job_id))}


@app.get("/match/list")
async def match_list(job_id: int = Query(...), limit: int | None = Query(default=None)):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="职位不存在")
    rows = db.list_matches(job_id, limit=limit)
    with db.get_conn() as conn:
        rows_present = conn.execute(
            "SELECT DISTINCT resume_id FROM matches WHERE job_id = ?", (job_id,)
        ).fetchall()
        have = {r["resume_id"] for r in rows_present}
    missing = [r for r in db.list_resumes() if r["id"] not in have]
    for r in missing:  # 新上传或新职位：补齐缺口，保证右下角永远完整
        m = matcher.score_pair(job, r)
        db.upsert_match({k: v for k, v in m.items() if k != "detail"})
    if missing:
        rows = db.list_matches(job_id, limit=limit)

    out = []
    for m in rows:
        out.append({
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
            "updated_at": m.get("updated_at", ""),
        })
    return {
        "job": {"id": job["id"], "job_name": job["job_name"], "skills": job["skills"],
                "salary_text": job["salary_text"], "status": job["status"],
                "requirements": job["requirements"]},
        "rows": out,
        "total": len(out),
        "weights": {"tech": matcher.TECH_WEIGHT, "project": matcher.PROJECT_WEIGHT},
    }


# ==================================================================== 辅助接口
@app.get("/resume/list")
async def resume_list():
    rows = db.list_resumes()
    return {
        "resumes": [
            {k: v for k, v in r.items() if k != "full_text"} | {"projects_count": len(r["projects"])}
            for r in rows
        ],
        "total": len(rows),
    }


@app.get("/interview/list")
async def interview_list(job_id: int | None = Query(default=None)):
    rows = db.list_interviews(job_id)
    return {"interviews": rows, "total": len(rows)}


@app.get("/stats")
async def get_stats():
    s = db.stats()
    s["llm_enabled"] = llm.available()
    return s


@app.post("/db/reset")
async def db_reset():
    seed_data.seed(force=True)
    for job in db.list_jobs():
        matcher.score_all(job, db.list_resumes(), persist=True)
    return {"ok": True, "stats": db.stats()}


@app.get("/health")
async def health():
    return {"ok": True, "llm": llm.available(), "stats": db.stats()}


# ================================================================== 前端静态页
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    async def index():
        return FileResponse(str(FRONTEND_DIR / "index.html"))
else:  # pragma: no cover
    @app.get("/")
    async def index():  # noqa: F811
        return JSONResponse({"error": "前端目录缺失"}, status_code=500)
