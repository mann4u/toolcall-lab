from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from toolcall_lab.adapters import AdapterError, FixtureAdapter, OpenAICompatibleAdapter
from toolcall_lab.adapters.base import build_chat_payload
from toolcall_lab.adapters.openai_compat import normalize_chat_response
from toolcall_lab.cli import app
from toolcall_lab.config.models import ModelEntry
from toolcall_lab.config.project import load_project
from toolcall_lab.evaluation import StandardResponse
from toolcall_lab.runner import build_plan, run_plan

ROOT = Path(__file__).resolve().parent.parent
TOOL_TEXT = (ROOT / "tools" / "get_weather.yaml").read_text(encoding="utf-8")

MODELS = [
    ModelEntry(
        alias="model-a",
        model="example-a",
        adapter="openai-compatible",
        base_url="https://api.example.com/v1",
        api_key_env="A_KEY",
    ),
    ModelEntry(
        alias="model-b",
        model="example-b",
        adapter="openai-compatible",
        base_url="https://api.example.com/v1",
        api_key_env="B_KEY",
    ),
]


def make_project(tmp_path: Path, count: int = 4) -> Path:
    (tmp_path / "tools").mkdir(parents=True, exist_ok=True)
    (tmp_path / "cases").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tools" / "get_weather.yaml").write_text(TOOL_TEXT, encoding="utf-8")
    templates = [
        ("c_zero", "你好", "[]", []),
        ("c_one", "查询上海天气", "[{name: get_weather, arguments: {city: {equals: 上海}}}]", [{"name": "get_weather", "arguments": {"city": "上海"}}]),
        ("c_two", "查询上海和杭州天气", "[{name: get_weather, arguments: {city: {equals: 上海}}}, {name: get_weather, arguments: {city: {equals: 杭州}}}]", [{"name": "get_weather", "arguments": {"city": "上海"}}, {"name": "get_weather", "arguments": {"city": "杭州"}}]),
        ("c_bad", "查询上海天气", "[{name: get_weather, arguments: {city: {equals: 上海}}}]", [{"name": "get_weather", "arguments": {"city": "北京"}}]),
    ]
    for case_id, prompt, expected, _calls in templates[:count]:
        text = f"id: {case_id}\nprompt: {prompt}\ntools: [get_weather]\nexpected_calls: {expected}\n"
        (tmp_path / "cases" / f"{case_id}.yaml").write_text(text, encoding="utf-8")
    (tmp_path / "models.yaml").write_text(
        "models:\n"
        "  - alias: model-a\n    model: example-a\n    adapter: openai-compatible\n"
        "    base_url: https://api.example.com/v1\n    api_key_env: A_KEY\n"
        "  - alias: model-b\n    model: example-b\n    adapter: openai-compatible\n"
        "    base_url: https://api.example.com/v1\n    api_key_env: B_KEY\n",
        encoding="utf-8",
    )
    return tmp_path


def write_fixture(fixture_dir: Path, case_id: str, alias: str, payload: dict) -> None:
    fixture_dir.mkdir(parents=True, exist_ok=True)
    (fixture_dir / f"{case_id}__{alias}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


def test_t09_four_cases_two_models_eight_requests(tmp_path: Path) -> None:
    root = make_project(tmp_path / "proj")
    fixtures = tmp_path / "fixtures"
    for case_id, calls in [
        ("c_zero", []),
        ("c_one", [{"name": "get_weather", "arguments": {"city": "上海"}}]),
        ("c_two", [{"name": "get_weather", "arguments": {"city": "上海"}}, {"name": "get_weather", "arguments": {"city": "杭州"}}]),
        ("c_bad", [{"name": "get_weather", "arguments": {"city": "北京"}}]),
    ]:
        for alias in ("model-a", "model-b"):
            write_fixture(fixtures, case_id, alias, {"finish_reason": "tool_calls", "calls": calls})
    project = load_project(root)
    plan = build_plan(project.cases, MODELS)
    assert plan.expected_requests == 8
    adapter = FixtureAdapter(fixtures)
    run_result = run_plan(plan, project.tools, adapter.send, {})
    assert len(run_result.request_log) == 8
    assert len(run_result.results) == 8
    assert all(entry["attempt"] == 1 for entry in run_result.request_log)
    assert len(adapter.requests) == 8


def test_t09_request_does_not_leak_expected_fields(tmp_path: Path) -> None:
    root = make_project(tmp_path / "proj")
    project = load_project(root)
    case = next(c for c in project.cases if c.id == "c_one")
    payload = build_chat_payload(case, project.tools, MODELS[0])
    text = json.dumps(payload, ensure_ascii=False)
    assert case.id not in text
    assert "expected_calls" not in text
    assert "equals" not in text
    assert payload["model"] == "example-a"
    assert payload["stream"] is False
    assert len(payload["tools"]) == 1


def test_t10_timeout_is_isolated(tmp_path: Path) -> None:
    root = make_project(tmp_path / "proj")
    fixtures = tmp_path / "fixtures"
    write_fixture(fixtures, "c_zero", "model-a", {"finish_reason": "stop", "calls": []})
    write_fixture(fixtures, "c_zero", "model-b", {"error": "请求超时", "error_kind": "timeout"})
    write_fixture(fixtures, "c_one", "model-a", {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}]})
    write_fixture(fixtures, "c_one", "model-b", {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}]})
    write_fixture(fixtures, "c_two", "model-a", {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}, {"name": "get_weather", "arguments": {"city": "杭州"}}]})
    write_fixture(fixtures, "c_two", "model-b", {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}, {"name": "get_weather", "arguments": {"city": "杭州"}}]})
    write_fixture(fixtures, "c_bad", "model-a", {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "北京"}}]})
    write_fixture(fixtures, "c_bad", "model-b", {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "北京"}}]})
    project = load_project(root)
    adapter = FixtureAdapter(fixtures)
    run_result = run_plan(build_plan(project.cases, MODELS), project.tools, adapter.send, {})
    assert len(run_result.results) == 8
    errors = [r for r in run_result.results if r["status"] == "error"]
    assert len(errors) == 1
    assert errors[0]["issues"][0]["code"] == "timeout"
    assert errors[0]["case_id"] == "c_zero"


def test_t11_broken_arguments_vs_truncated_response(tmp_path: Path) -> None:
    root = make_project(tmp_path / "proj")
    project = load_project(root)
    case = next(c for c in project.cases if c.id == "c_one")
    broken = normalize_chat_response(
        {
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "tool_calls": [
                            {"function": {"name": "get_weather", "arguments": "{bad"}}
                        ]
                    },
                }
            ]
        }
    )
    from toolcall_lab.evaluation import evaluate_case

    broken_result = evaluate_case(case, project.tools, broken)
    assert broken_result["status"] == "fail"
    assert any(issue["code"] == "invalid_arguments" for issue in broken_result["issues"])

    truncated = normalize_chat_response(
        {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {
                        "tool_calls": [
                            {"function": {"name": "get_weather", "arguments": "{\"city\": \"上"}}
                        ]
                    },
                }
            ]
        }
    )
    assert truncated.runtime_error is not None
    truncated_result = evaluate_case(case, project.tools, truncated)
    assert truncated_result["status"] == "error"


def test_t12_tool_call_does_not_execute_function(tmp_path: Path) -> None:
    root = make_project(tmp_path / "proj")
    project = load_project(root)
    executed: list[str] = []

    def transport(url: str, headers: dict, body: bytes, timeout: float) -> tuple[int, bytes]:
        executed.append(url)
        payload = {
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "tool_calls": [
                            {
                                "type": "function",
                                "function": {
                                    "name": "get_weather",
                                    "arguments": json.dumps({"city": "上海"}, ensure_ascii=False),
                                },
                            }
                        ]
                    },
                }
            ]
        }
        return 200, json.dumps(payload).encode("utf-8")

    adapter = OpenAICompatibleAdapter(transport=transport)
    case = next(c for c in project.cases if c.id == "c_one")
    response, meta = adapter.send(case, project.tools, MODELS[0])
    assert len(executed) == 1  # 只发一次请求，不触发第二轮
    assert isinstance(response, StandardResponse)
    assert len(response.calls) == 1
    assert meta["case_id"] == "c_one"
    # 没有调用任何工具函数：没有工具函数可被调用，这里确认结果里只有调用列表
    assert response.calls[0].arguments == {"city": "上海"}


def test_t10_cli_run_continues_after_timeout(tmp_path: Path) -> None:
    root = make_project(tmp_path / "proj")
    fixtures = tmp_path / "fixtures"
    write_fixture(fixtures, "c_zero", "model-b", {"error": "超时", "error_kind": "timeout"})
    write_fixture(fixtures, "c_one", "model-b", {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}]})
    write_fixture(fixtures, "c_two", "model-b", {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}, {"name": "get_weather", "arguments": {"city": "杭州"}}]})
    write_fixture(fixtures, "c_bad", "model-b", {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "北京"}}]})
    runner = CliRunner()
    result = runner.invoke(
        app,
        ["run", str(root), "--model", "model-b", "--fixtures", str(fixtures)],
    )
    assert result.exit_code == 3, result.output
    assert "超时" in result.output
    assert "通过 2" in result.output


def test_plan_order_and_settings() -> None:
    root = ROOT
    project = load_project(root)
    plan = build_plan(project.cases, MODELS)
    assert len(plan.tasks) == len(project.cases) * 2
    assert plan.expected_requests == len(project.cases) * 2
    summary = plan.summary()
    assert summary["models"] == ["model-a", "model-b"]


def test_adapter_rejects_non_http_scheme() -> None:
    entry = ModelEntry(
        alias="x",
        model="m",
        adapter="openai-compatible",
        base_url="file:///etc/passwd",
        api_key_env="X",
    )
    adapter = OpenAICompatibleAdapter()
    root = ROOT
    project = load_project(root)
    try:
        adapter.send(project.cases[0], project.tools, entry)
    except AdapterError as exc:
        assert exc.kind == "request_failed"
    else:
        raise AssertionError("应当拒绝非 http(s) 地址")
