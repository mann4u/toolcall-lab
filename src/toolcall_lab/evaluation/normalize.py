from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ActualCall:
    """按原始位置编号的一次实际调用。"""

    index: int
    name: str
    raw_arguments: str | None = None
    arguments: Any = None
    parse_error: str | None = None

    @classmethod
    def from_raw(cls, index: int, name: str, raw_arguments: str) -> ActualCall:
        """从原始参数 JSON 字符串构造；解析失败保留原因而不抛异常。"""
        try:
            parsed = json.loads(raw_arguments)
        except json.JSONDecodeError as exc:
            return cls(index=index, name=name, raw_arguments=raw_arguments, parse_error=str(exc))
        if not isinstance(parsed, dict):
            return cls(
                index=index,
                name=name,
                raw_arguments=raw_arguments,
                parse_error="参数 JSON 顶层必须是对象",
            )
        return cls(index=index, name=name, raw_arguments=raw_arguments, arguments=parsed)

    @classmethod
    def from_dict(cls, index: int, data: Any) -> ActualCall:
        if not isinstance(data, dict):
            raise ValueError(f"第 {index} 个调用必须是映射")
        name = data.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"第 {index} 个调用缺少 name")
        if "arguments" in data:
            arguments = data["arguments"]
            if isinstance(arguments, str):
                try:
                    parsed = json.loads(arguments)
                except json.JSONDecodeError as exc:
                    return cls(index=index, name=name, raw_arguments=arguments, parse_error=str(exc))
                if not isinstance(parsed, dict):
                    return cls(
                        index=index,
                        name=name,
                        raw_arguments=arguments,
                        parse_error="参数 JSON 顶层必须是对象",
                    )
                return cls(index=index, name=name, raw_arguments=arguments, arguments=parsed)
            if isinstance(arguments, dict):
                return cls(
                    index=index,
                    name=name,
                    raw_arguments=json.dumps(arguments, ensure_ascii=False),
                    arguments=arguments,
                )
            return cls(
                index=index,
                name=name,
                raw_arguments=json.dumps(arguments, ensure_ascii=False),
                parse_error="参数必须是 JSON 对象",
            )
        return cls(index=index, name=name, raw_arguments="", parse_error="缺少 arguments 字段")

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"index": self.index, "name": self.name}
        if self.arguments is not None:
            payload["arguments"] = self.arguments
        if self.parse_error is not None:
            payload["parse_error"] = self.parse_error
        return payload


@dataclass
class StandardResponse:
    """适配层归一化后的模型响应。"""

    calls: list[ActualCall] = field(default_factory=list)
    finish_reason: str = "stop"
    runtime_error: str | None = None

    @classmethod
    def from_dict(cls, data: Any) -> StandardResponse:
        if not isinstance(data, dict):
            raise ValueError("响应必须是映射")
        finish_reason = data.get("finish_reason", "stop")
        runtime_error = data.get("runtime_error")
        raw_calls = data.get("calls", [])
        if raw_calls is None:
            raw_calls = []
        if not isinstance(raw_calls, list):
            raise ValueError("calls 必须是列表")
        calls = [ActualCall.from_dict(index, item) for index, item in enumerate(raw_calls)]
        if runtime_error is None and finish_reason == "length":
            runtime_error = "响应被截断，无法取得完整调用列表"
        return cls(calls=calls, finish_reason=str(finish_reason), runtime_error=runtime_error)
