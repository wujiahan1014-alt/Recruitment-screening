"""全局配置：路径、LLM 接入参数。

LLM 走 ModelScope(魔搭) 的 OpenAI 兼容接口。未配置 API Key 时，
系统自动降级为本地规则引擎，全部功能（匹配、理由、追问）依然可用。
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = BASE_DIR / "uploads"
FRONTEND_DIR = BASE_DIR / "frontend"
DB_PATH = DATA_DIR / "recruit.db"

for _d in (DATA_DIR, UPLOAD_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _load_dotenv() -> None:
    """极简 .env 读取，避免额外依赖。"""
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_dotenv()

# ---- LLM 配置（可选） ----------------------------------------------------
# ModelScope 魔搭：https://api-inference.modelscope.cn/v1
# 也兼容 DashScope / DeepSeek / OpenAI 等任意 OpenAI 协议端点
LLM_API_KEY = (
    os.getenv("MODELSCOPE_API_KEY")
    or os.getenv("DASHSCOPE_API_KEY")
    or os.getenv("OPENAI_API_KEY")
    or ""
)
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api-inference.modelscope.cn/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "Qwen/Qwen3-235B-A22B-Instruct-2507")

# ---- 匹配权重 ------------------------------------------------------------
TECH_WEIGHT = 0.55   # 总分中技术点匹配度的权重
PROJECT_WEIGHT = 0.45  # 总分中项目匹配度的权重
