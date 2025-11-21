from __future__ import annotations

import json
from pathlib import Path

from toolcall_lab.config.project import load_project
from toolcall_lab.evaluation import StandardResponse, evaluate_case

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "responses"
PROJECT = load_project(ROOT)


def evaluate(case_id: str, response: dict | str) -> dict:
    case = next(c for c in PROJECT.cases if c.id == case_id)
    payload = json.loads(response) if isinstance(response, str) else response
    return evaluate_case(case, PROJECT.tools, StandardResponse.from_dict(payload))


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def test_t05_order_swapped_still_passes() -> None:
    forward = evaluate("weather_two_cities", fixture("two_calls_shanghai_hangzhou"))
    reversed_ = evaluate("weather_two_cities", fixture("two_calls_hangzhou_shanghai"))
    assert forward["status"] == "pass"
    assert reversed_["status"] == "pass"
    assert sorted((m["expected"], m["actual"]) for m in reversed_["matched"]) == [
        (0, 1),
        (1, 0),
    ]


def test_t05_indices_used_once() -> None:
    result = evaluate("weather_two_cities", fixture("two_calls_hangzhou_shanghai"))
    actuals = [m["actual"] for m in result["matched"]]
    expecteds = [m["expected"] for m in result["matched"]]
    assert sorted(actuals) == [0, 1]
    assert sorted(expecteds) == [0, 1]


def test_t05_duplicate_call_fails_with_missing_and_duplicate() -> None:
    result = evaluate("weather_two_cities", fixture("two_calls_shanghai_shanghai"))
    assert result["status"] == "fail"
    codes = [issue["code"] for issue in result["issues"]]
    assert "missing" in codes
    assert "duplicate" in codes
    assert len(result["matched"]) == 1
    # 一条用例只计一次失败：issues 是多条诊断，但只有一个最终状态
    assert result["status"] == "fail"


def test_t06_single_failure_count() -> None:
    result = evaluate("weather_two_cities", fixture("two_calls_shanghai_shanghai"))
    assert result["status"] == "fail"
    assert result["expected_count"] == 2
    assert result["actual_count"] == 2
    assert len(result["matched"]) == 1


def test_t07_overlapping_expectations_pass_in_any_order() -> None:
    first = evaluate("weather_overlap_shanghai", fixture("two_calls_shanghai_shanghai"))
    second = evaluate("weather_overlap_shanghai", fixture("two_calls_shanghaishi_shanghai"))
    assert first["status"] == "pass"
    assert second["status"] == "pass"
    assert len(first["matched"]) == 2
    assert len(second["matched"]) == 2


def test_t07_overlap_does_not_double_count_one_call() -> None:
    result = evaluate(
        "weather_overlap_shanghai",
        {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}]},
    )
    assert result["status"] == "fail"
    assert len(result["matched"]) == 1
    assert any(issue["code"] == "missing" for issue in result["issues"])


def test_t08_two_identical_expectations_one_call() -> None:
    result = evaluate(
        "weather_twice_shanghai",
        {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}]},
    )
    assert result["status"] == "fail"
    assert len(result["matched"]) == 1
    assert any(issue["code"] == "missing" for issue in result["issues"])
    assert not any(issue["code"] == "duplicate" for issue in result["issues"])


def test_t08_two_identical_expectations_two_calls_pass() -> None:
    result = evaluate("weather_twice_shanghai", fixture("two_calls_shanghai_shanghai"))
    assert result["status"] == "pass"
    assert len(result["matched"]) == 2


def test_multi_tool_order_independent() -> None:
    case = {
        "finish_reason": "tool_calls",
        "calls": [
            {"name": "get_time", "arguments": {"timezone": "Asia/Shanghai"}},
            {"name": "get_weather", "arguments": {"city": "上海"}},
        ],
    }
    project = load_project(ROOT)
    case_obj = next(c for c in project.cases if c.id == "weather_one_city")
    result = evaluate_case(
        case_obj,
        project.tools,
        StandardResponse.from_dict(case),
    )
    assert result["status"] == "fail"
    assert any(issue["code"] == "wrong_tool" for issue in result["issues"])
