from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from ..config.models import Case, ModelEntry, ToolDef
from ..evaluation.normalize import ActualCall, StandardResponse
from .base import AdapterError, build_chat_payload

Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


def _default_transport(
    url: str, headers: dict[str, str], body: bytes, timeout: float
) -> tuple[int, bytes]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise AdapterError("request_failed", f"不支持的服务地址协议：{parsed.scheme or '空'}")
    request = urllib.request.Request(  # noqa: S310 - 上面已限定 http/https
        url, data=body, headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()
    except urllib.error.URLError as exc:
        raise AdapterError("timeout" if "timed out" in str(exc.reason) else "request_failed", str(exc)) from exc
    except TimeoutError as exc:
        raise AdapterError("timeout", "请求超时") from exc


def normalize_chat_response(payload: Any) -> StandardResponse:
    """把 OpenAI 兼容响应归一化为 StandardResponse。"""
    if not isinstance(payload, dict):
        raise AdapterError("invalid_response", "响应顶层不是 JSON 对象")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise AdapterError("invalid_response", "响应缺少 choices")
    choice = choices[0]
    if not isinstance(choice, dict):
        raise AdapterError("invalid_response", "choices[0] 不是对象")
    finish_reason = choice.get("finish_reason")
    message = choice.get("message")
    if not isinstance(message, dict):
        raise AdapterError("invalid_response", "响应缺少 message")
    tool_calls = message.get("tool_calls") or []
    if not isinstance(tool_calls, list):
        raise AdapterError("invalid_response", "message.tool_calls 不是列表")
    calls: list[ActualCall] = []
    for index, item in enumerate(tool_calls):
        if not isinstance(item, dict):
            raise AdapterError("invalid_response", f"第 {index} 个 tool_call 不是对象")
        function = item.get("function")
        if not isinstance(function, dict) or not isinstance(function.get("name"), str):
            raise AdapterError("invalid_response", f"第 {index} 个 tool_call 缺少 function.name")
        raw_arguments = function.get("arguments", "")
        if not isinstance(raw_arguments, str):
            raw_arguments = json.dumps(raw_arguments, ensure_ascii=False)
        calls.append(ActualCall.from_raw(index, function["name"], raw_arguments))
    return StandardResponse(
        calls=calls,
        finish_reason=str(finish_reason or "stop"),
        runtime_error="响应被截断，无法取得完整调用列表" if finish_reason == "length" else None,
    )


class OpenAICompatibleAdapter:
    """OpenAI 兼容 Chat Completions 非流式适配器；关闭隐式重试。"""

    name = "openai-compatible"

    def __init__(self, transport: Transport | None = None, timeout: float = 30.0) -> None:
        self._transport = transport or _default_transport
        self._timeout = timeout

    def request_count(self) -> int:
        return 1

    def send(
        self, case: Case, tools: dict[str, ToolDef], entry: ModelEntry
    ) -> tuple[StandardResponse, dict[str, Any]]:
        payload = build_chat_payload(case, tools, entry)
        api_key = ""
        if entry.api_key_env:
            api_key = os.environ.get(entry.api_key_env, "")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        url = entry.base_url.rstrip("/") + "/chat/completions"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        status, raw = self._transport(url, headers, body, self._timeout)
        if status == 429:
            raise AdapterError("rate_limited", f"服务限流（HTTP {status}）")
        if status >= 400:
            raise AdapterError("http_error", f"服务返回 HTTP {status}")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AdapterError("invalid_response", f"响应不是合法 JSON：{exc}") from exc
        response = normalize_chat_response(data)
        return response, {
            "case_id": case.id,
            "model": payload["model"],
            "tool_count": len(payload["tools"]),
            "temperature": payload["temperature"],
            "max_tokens": payload["max_tokens"],
        }
