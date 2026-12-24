"""启动脚本：初始化数据库 → 灌入本地造数据 → 起服务。

用法：  .venv/Scripts/python.exe run.py [端口]
默认 http://127.0.0.1:8000
"""
from __future__ import annotations

import sys
import webbrowser

import uvicorn

from backend import db, matcher, seed_data
from backend.main import app

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000


def bootstrap() -> None:
    db.init_db()
    stats = seed_data.seed(force=False)
    print(f"[启动] 职位 {stats['jobs']} 个 / 简历 {stats['resumes']} 份 / 已有匹配 {stats['matches']} 条")
    total = 0
    for job in db.list_jobs():
        total += len(matcher.score_all(job, db.list_resumes(), persist=True))
    print(f"[启动] 两维匹配度已就绪，共 {total} 条 matches 记录")


if __name__ == "__main__":
    bootstrap()
    url = f"http://127.0.0.1:{PORT}"
    print(f"[启动] 招聘筛选助手 → {url}")
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001
        pass
    try:
        uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
    except KeyboardInterrupt:
        # Ctrl+C / 停止按钮属于正常关闭，不应抛出堆栈
        pass
    finally:
        print("\n[退出] 服务已停止。")
