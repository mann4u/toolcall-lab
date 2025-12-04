from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..config.models import Case, ModelEntry, ToolDef
from ..evaluation.normalize import ActualCall, StandardResponse
from .base import AdapterError


def _call_from_dict(index: int, data: Any) -> ActualCall:
    if not isinstance(data, dict):
        raise AdapterError("invalid_response", f"第 {index} 个调用必须是映射")
    name = data.get("name")
    if not isinstance(name, str) or not name:
        raise AdapterError("invalid_response", f"第 {index} 个调用缺少 name")
    arguments = data.get("arguments")
    if isinstance(arguments, str):
        return ActualCall.from_raw(index, name, arguments)
    return ActualCall.from_dict(index, data)


class FixtureAdapter:
    """固定响应适配器：按 <fixture_dir>/<case_id>__<model_alias>.json 或 <case_id>.json 读取。

    用于离线验证请求数量、任务隔离和评分入口，不发起任何网络请求。
    """

    name = "fixture"

    def __init__(self, fixture_dir: Path) -> None:
        self.fixture_dir = fixture_dir
        self.requests: list[dict[str, Any]] = []

    def request_count(self) -> int:
        return 1

    def _locate(self, case_id: str, alias: str) -> Path | None:
        for name in (f"{case_id}__{alias}.json", f"{case_id}.json"):
            path = self.fixture_dir / name
            if path.is_file():
                return path
        return None

    def send(
        self, case: Case, tools: dict[str, ToolDef], entry: ModelEntry
    ) -> tuple[StandardResponse, dict[str, Any]]:
        self.requests.append({"case_id": case.id, "model": entry.model})
        path = self._locate(case.id, entry.alias)
        if path is None:
            raise AdapterError("timeout", f"缺少固定响应：{case.id} / {entry.alias}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise AdapterError("invalid_response", f"固定响应不可读：{exc}") from exc
        if not isinstance(payload, dict):
            raise AdapterError("invalid_response", "固定响应必须是 JSON 对象")
        if payload.get("error"):
            kind = str(payload.get("error_kind", "request_failed"))
            raise AdapterError(kind, str(payload["error"]))
        calls = [
            _call_from_dict(index, item)
            for index, item in enumerate(payload.get("calls", []) or [])
        ]
        finish_reason = str(payload.get("finish_reason", "stop"))
        return StandardResponse(
            calls=calls,
            finish_reason=finish_reason,
            runtime_error="响应被截断，无法取得完整调用列表" if finish_reason == "length" else None,
        ), {"case_id": case.id, "model": entry.model}
