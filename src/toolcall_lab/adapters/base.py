from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..config.models import Case, ModelEntry, ToolDef


class AdapterError(Exception):
    """一次请求层面的失败：超时、拒绝服务、响应格式不可解析等。"""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


SendFn = Callable[[Case, dict[str, ToolDef], ModelEntry], tuple[Any, dict[str, Any]]]


def build_tools_payload(case: Case, tools: dict[str, ToolDef]) -> list[dict[str, Any]]:
    """只发送候选工具的公开定义，不发送用例编号、预期或判定信息。"""
    payload: list[dict[str, Any]] = []
    for name in case.tools:
        tool = tools[name]
        payload.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            }
        )
    return payload


def build_chat_payload(
    case: Case,
    tools: dict[str, ToolDef],
    entry: ModelEntry,
) -> dict[str, Any]:
    """OpenAI 兼容 Chat Completions 非流式请求体。"""
    return {
        "model": entry.model,
        "messages": [{"role": "user", "content": case.prompt}],
        "tools": build_tools_payload(case, tools),
        "tool_choice": "auto",
        "temperature": entry.temperature,
        "max_tokens": entry.max_tokens,
        "stream": False,
    }
