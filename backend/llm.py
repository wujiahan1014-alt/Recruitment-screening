"""LLM 封装：ModelScope(魔搭) OpenAI 兼容接口。

未配置 API Key 时 `available()` 返回 False，上层自动走本地规则引擎，
功能不降级（只影响措辞的自然度）。可选接入，非必需依赖。
"""
from __future__ import annotations

import json
from typing import Any, Iterator

from .config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL


def available() -> bool:
    return bool(LLM_API_KEY)


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }


def complete(
    messages: list[dict],
    tools: list[dict] | None = None,
    temperature: float = 0.3,
    timeout: float = 60.0,
) -> dict:
    """非流式对话。返回 {"content": str, "tool_calls": list, "ok": bool}。"""
    if not available():
        return {"content": "", "tool_calls": [], "ok": False, "error": "未配置 LLM_API_KEY"}
    try:
        import httpx

        payload: dict[str, Any] = {
            "model": LLM_MODEL,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(f"{LLM_BASE_URL}/chat/completions", headers=_headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()
        msg = data["choices"][0]["message"]
        calls = []
        for c in msg.get("tool_calls") or []:
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append({"id": c.get("id", ""), "name": c["function"]["name"], "args": args})
        return {"content": msg.get("content") or "", "tool_calls": calls, "ok": True}
    except Exception as exc:  # noqa: BLE001 - 任何异常都降级到规则引擎
        return {"content": "", "tool_calls": [], "ok": False, "error": str(exc)}


def stream(messages: list[dict], temperature: float = 0.4, timeout: float = 60.0) -> Iterator[str]:
    """流式对话，逐片吐出文本。失败时直接结束（上层有规则兜底）。"""
    if not available():
        return
    try:
        import httpx

        payload = {
            "model": LLM_MODEL,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        with httpx.Client(timeout=timeout) as client:
            with client.stream(
                "POST", f"{LLM_BASE_URL}/chat/completions", headers=_headers(), json=payload
            ) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk in ("", "[DONE]"):
                        continue
                    try:
                        obj = json.loads(chunk)
                        delta = obj["choices"][0]["delta"].get("content") or ""
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue
                    if delta:
                        yield delta
    except Exception:  # noqa: BLE001
        return


def polish(instruction: str, facts: str, fallback: str) -> str:
    """让模型基于给定事实润色措辞。事实集由本地算法产出，模型不得引入新事实。"""
    if not available():
        return fallback
    sys_prompt = (
        "你是招聘筛选助手，负责把结构化匹配结果写成给 HR 看的中文点评。"
        "严格要求：只能使用用户提供的【事实】中的信息，不得编造任何技能、项目、公司或数字；"
        "必须点名具体的项目名与技能名；控制在 120 字以内；不要用 Markdown 标题。"
    )
    res = complete(
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"【事实】\n{facts}\n\n【任务】{instruction}"},
        ],
        temperature=0.4,
    )
    text = (res.get("content") or "").strip()
    return text or fallback


def structure_resume(text: str) -> dict | None:
    """可选：让模型把简历文本结构化成 JSON。失败返回 None，由规则解析兜底。"""
    if not available():
        return None
    sys_prompt = (
        "你是简历结构化抽取器。只输出 JSON，不要任何解释或代码块标记。"
        "JSON 结构：{\"name\":\"\",\"years\":0,\"expect_salary\":\"\",\"education\":\"\","
        "\"current_title\":\"\",\"skills\":[\"\"],\"projects\":[{\"name\":\"\",\"role\":\"\","
        "\"period\":\"\",\"desc\":\"\",\"tech\":[\"\"]}]}。"
        "skills 是技术名词列表；projects 里 desc 必须是简历原文，不得改写或编造；没有的信息留空。"
    )
    res = complete(
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": text[:6000]},
        ],
        temperature=0.1,
    )
    if not res.get("ok"):
        return None
    raw = (res.get("content") or "").strip()
    raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not data.get("skills"):
        return None
    return data
