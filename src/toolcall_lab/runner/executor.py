from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..adapters.base import AdapterError
from ..config.models import Case, ModelEntry, ToolDef
from ..evaluation.evaluator import evaluate_case
from .plan import RunPlan, Task

SCHEMA_VERSION = "1.0"


@dataclass
class RunResult:
    """一次运行（可包含多个模型）的完整结果。"""

    run_id: str
    created_at: str
    model_settings: dict[str, dict[str, Any]]
    results: list[dict[str, Any]] = field(default_factory=list)
    request_log: list[dict[str, Any]] = field(default_factory=list)
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "created_at": self.created_at,
            "model_settings": self.model_settings,
            "results": self.results,
            "request_log": self.request_log,
        }


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def run_plan(
    plan: RunPlan,
    tools: dict[str, ToolDef],
    send: Callable[[Case, dict[str, ToolDef], ModelEntry], tuple[Any, dict[str, Any]]],
    model_settings: dict[str, dict[str, Any]],
) -> RunResult:
    """顺序执行计划，单任务失败不影响其余任务，且不重试。"""
    result = RunResult(
        run_id=new_run_id(),
        created_at=datetime.now().isoformat(timespec="seconds"),
        model_settings=model_settings,
    )
    for task in plan.tasks:
        _run_task(task, tools, send, result)
    return result


def _run_task(
    task: Task,
    tools: dict[str, ToolDef],
    send: Callable[[Case, dict[str, ToolDef], ModelEntry], tuple[Any, dict[str, Any]]],
    result: RunResult,
) -> None:
    case = task.case
    model = task.model
    log_entry: dict[str, Any] = {
        "case_id": case.id,
        "model": model.alias,
        "model_name": model.model,
        "attempt": 1,
    }
    if not model.supports_tools:
        outcome = _unsupported(case, model, "模型配置声明不支持工具声明")
        result.results.append(outcome)
        log_entry["outcome"] = "unsupported"
        result.request_log.append(log_entry)
        return
    try:
        response, meta = send(case, tools, model)
    except AdapterError as exc:
        log_entry["outcome"] = exc.kind
        log_entry["message"] = exc.message
        result.request_log.append(log_entry)
        result.results.append(
            {
                "case_id": case.id,
                "model": model.alias,
                "status": "error",
                "matched": [],
                "issues": [{"code": exc.kind, "message": exc.message}],
                "actual_calls": [],
                "expected_count": len(case.expected_calls),
                "actual_count": 0,
            }
        )
        return

    log_entry["outcome"] = "ok"
    log_entry["response_meta"] = meta
    result.request_log.append(log_entry)

    if len(case.expected_calls) > 1 and not model.supports_multiple_calls:
        outcome = _unsupported(case, model, "模型配置声明不支持多次工具调用")
        outcome["unsupported"] = True
        result.results.append(outcome)
        return

    evaluated = evaluate_case(case, tools, response, model=model.alias)
    result.results.append(evaluated)


def _unsupported(case: Case, model: ModelEntry, reason: str) -> dict[str, Any]:
    return {
        "case_id": case.id,
        "model": model.alias,
        "status": "unsupported",
        "matched": [],
        "issues": [{"code": "unsupported", "message": reason}],
        "actual_calls": [],
        "expected_count": len(case.expected_calls),
        "actual_count": 0,
    }


def write_run_result(path: Any, result: RunResult) -> None:
    payload = json.dumps(result.to_dict(), ensure_ascii=False, indent=2)
    path.write_text(payload + "\n", encoding="utf-8")
