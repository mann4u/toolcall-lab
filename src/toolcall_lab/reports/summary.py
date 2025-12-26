from __future__ import annotations

from typing import Any

from ..runner.executor import RunResult

VERDICTS = {"pass", "fail"}
ERROR_STATUSES = {"error", "unsupported"}


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def build_summary(
    run: RunResult,
    case_ids: list[str],
    model_aliases: list[str],
) -> dict[str, Any]:
    """由同一份逐例结果生成统一汇总对象，三种报告只渲染它。"""
    by_key: dict[tuple[str, str], dict[str, Any]] = {
        (item["case_id"], item["model"]): item for item in run.results
    }
    models: dict[str, dict[str, Any]] = {}
    for alias in model_aliases:
        rows = [by_key.get((case_id, alias)) for case_id in case_ids]
        passed = sum(1 for row in rows if row and row["status"] == "pass")
        failed = sum(1 for row in rows if row and row["status"] == "fail")
        errors = sum(1 for row in rows if row and row["status"] == "error")
        unsupported = sum(1 for row in rows if row and row["status"] == "unsupported")
        planned = len(case_ids)
        not_executed = planned - (passed + failed + errors + unsupported)
        models[alias] = {
            "alias": alias,
            "model_name": run.model_settings.get(alias, {}).get("model"),
            "settings": run.model_settings.get(alias, {}).get("settings", {}),
            "planned": planned,
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "unsupported": unsupported,
            "not_executed": not_executed,
            "decidable": passed + failed,
            "pass_rate": _ratio(passed, passed + failed),
            "coverage": _ratio(passed + failed, planned),
        }

    common_ids = [
        case_id
        for case_id in case_ids
        if all(
            (by_key.get((case_id, alias)) or {}).get("status") in VERDICTS
            for alias in model_aliases
        )
    ]
    common: dict[str, Any] = {"case_ids": common_ids, "size": len(common_ids), "models": {}}
    for alias in model_aliases:
        passed = sum(
            1
            for case_id in common_ids
            if by_key[(case_id, alias)]["status"] == "pass"
        )
        common["models"][alias] = {
            "passed": passed,
            "total": len(common_ids),
            "pass_rate": _ratio(passed, len(common_ids)),
        }

    matrix: list[dict[str, Any]] = []
    for case_id in case_ids:
        row: dict[str, Any] = {"case_id": case_id, "cells": {}}
        for alias in model_aliases:
            item = by_key.get((case_id, alias))
            if item is None:
                row["cells"][alias] = {"status": "not_executed", "issues": []}
            else:
                row["cells"][alias] = {
                    "status": item["status"],
                    "issues": item.get("issues", []),
                    "matched": item.get("matched", []),
                }
        matrix.append(row)

    return {
        "schema_version": run.schema_version,
        "run_id": run.run_id,
        "created_at": run.created_at,
        "models": models,
        "common": common,
        "matrix": matrix,
        "results": run.results,
        "request_count": len(run.request_log),
    }


def format_percent(value: float | None) -> str:
    if value is None:
        return "暂无结果"
    return f"{value * 100:.1f}%"


def escape_markdown(value: Any) -> str:
    """转义参数中的表格分隔符与换行，避免破坏 Markdown 布局。"""
    text = "" if value is None else str(value)
    return (
        text.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r\n", "<br>")
        .replace("\n", "<br>")
        .replace("\r", "<br>")
    )
