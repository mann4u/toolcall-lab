from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from toolcall_lab.adapters import AdapterError, FixtureAdapter
from toolcall_lab.cli import app
from toolcall_lab.config.models import ModelEntry
from toolcall_lab.config.project import load_project

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo"
FIXTURES = ROOT / "tests" / "fixtures" / "responses"
RUNNER = CliRunner()


def test_evaluate_tools_dir_overrides_project_tools(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / "cases").mkdir(parents=True)
    (root / "cases" / "one.yaml").write_text(
        "id: one\nprompt: 查询上海天气\ntools: [get_weather]\n"
        "expected_calls:\n  - name: get_weather\n    arguments:\n      city: {equals: 上海}\n",
        encoding="utf-8",
    )
    result = RUNNER.invoke(
        app,
        [
            "evaluate",
            str(root / "cases" / "one.yaml"),
            str(FIXTURES / "one_call_shanghai.json"),
            "--tools",
            str(ROOT / "tools"),
        ],
    )
    assert result.exit_code == 0, result.output
    assert '"status": "pass"' in result.output


def test_evaluate_truncated_response_is_runtime_error(tmp_path: Path) -> None:
    response = tmp_path / "trunc.json"
    response.write_text('{"finish_reason": "length", "calls": []}', encoding="utf-8")
    result = RUNNER.invoke(
        app,
        ["evaluate", str(ROOT / "cases" / "weather_zero_call.yaml"), str(response)],
    )
    assert result.exit_code == 3, result.output
    assert '"status": "error"' in result.output


def test_compare_rejects_duplicate_and_empty_models() -> None:
    for models in ("model-a,model-a", "", " , "):
        result = RUNNER.invoke(
            app,
            [
                "compare",
                str(DEMO),
                "--models",
                models,
                "--fixtures",
                str(DEMO / "fixtures"),
            ],
        )
        assert result.exit_code == 2, (models, result.output)


def test_run_rejects_multiple_models() -> None:
    result = RUNNER.invoke(
        app,
        [
            "run",
            str(DEMO),
            "--model",
            "model-a,model-b",
            "--fixtures",
            str(DEMO / "fixtures"),
        ],
    )
    assert result.exit_code == 2, result.output
    assert "compare" in result.output


def test_missing_fixtures_dir_is_config_error() -> None:
    result = RUNNER.invoke(
        app,
        [
            "run",
            str(DEMO),
            "--model",
            "model-a",
            "--fixtures",
            str(DEMO / "no-such-dir"),
        ],
    )
    assert result.exit_code == 2, result.output
    assert "固定响应目录不存在" in result.output


def test_missing_root_is_config_error(tmp_path: Path) -> None:
    result = RUNNER.invoke(app, ["check", str(tmp_path / "missing")])
    assert result.exit_code == 2
    assert "路径不存在" in result.output


def test_missing_fixture_is_not_reported_as_timeout(tmp_path: Path) -> None:
    project = load_project(DEMO)
    adapter = FixtureAdapter(tmp_path)
    entry = ModelEntry(
        alias="model-a",
        model="example-model-a",
        adapter="openai-compatible",
        base_url="https://api.example.com/v1",
        api_key_env="MODEL_A_API_KEY",
    )
    try:
        adapter.send(project.cases[0], project.tools, entry)
    except AdapterError as exc:
        assert exc.kind == "missing_fixture"
    else:
        raise AssertionError("缺少固定响应时应当报错")


def test_unsupported_multiple_calls_does_not_send_request(tmp_path: Path) -> None:
    project = load_project(DEMO)
    case = next(c for c in project.cases if c.id == "demo_weather")
    entry = ModelEntry(
        alias="model-a",
        model="example-model-a",
        adapter="openai-compatible",
        base_url="https://api.example.com/v1",
        api_key_env="MODEL_A_API_KEY",
        supports_multiple_calls=False,
    )
    multi_case = case.model_copy(
        update={
            "expected_calls": [
                case.expected_calls[0],
                case.expected_calls[0],
            ]
        }
    )
    adapter = FixtureAdapter(DEMO / "fixtures")
    from toolcall_lab.runner import build_plan, run_plan

    plan = build_plan([multi_case], [entry])
    run_result = run_plan(plan, project.tools, adapter.send, {})
    assert run_result.results[0]["status"] == "unsupported"
    assert adapter.requests == []
    assert run_result.request_log[0]["outcome"] == "unsupported"


def test_summary_json_matches_models_and_common(tmp_path: Path) -> None:
    from toolcall_lab.reports import build_summary, write_reports
    from toolcall_lab.runner import build_plan, run_plan

    project = load_project(DEMO)
    adapter = FixtureAdapter(DEMO / "fixtures")
    settings = {
        entry.alias: {"model": entry.model, "settings": entry.generation_settings()}
        for entry in project.models
    }
    run_result = run_plan(
        build_plan(project.cases, project.models), project.tools, adapter.send, settings
    )
    summary = build_summary(
        run_result,
        [c.id for c in project.cases],
        [m.alias for m in project.models],
    )
    json_path, _md = write_reports(summary, tmp_path / "report")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["models"]["model-b"]["pass_rate"] == round(1 / 3, 4)
    assert payload["common"]["models"]["model-b"]["pass_rate"] == round(1 / 3, 4)
    assert payload["models"]["model-a"]["pass_rate"] == 1.0


def test_evaluate_rejects_directory(tmp_path: Path) -> None:
    result = RUNNER.invoke(
        app,
        [
            "evaluate",
            str(DEMO / "cases"),
            str(FIXTURES / "one_call_shanghai.json"),
        ],
    )
    assert result.exit_code == 2, result.output
    assert "evaluate" in result.output and "用例文件" in result.output


def test_unexpected_adapter_exception_is_isolated(tmp_path: Path) -> None:
    from toolcall_lab.runner import build_plan, run_plan

    project = load_project(DEMO)
    calls: list[str] = []

    def flaky(case, tools, model):
        calls.append(case.id)
        if case.id == "demo_weather":
            raise RuntimeError("模拟意外错误")
        adapter = FixtureAdapter(DEMO / "fixtures")
        return adapter.send(case, tools, model)

    selected = [c for c in project.cases if c.id in {"demo_weather", "demo_reimbursement"}]
    plan = build_plan(selected, project.models[:1])
    run_result = run_plan(plan, project.tools, flaky, {})
    assert len(run_result.results) == 2
    statuses = {item["case_id"]: item["status"] for item in run_result.results}
    assert statuses["demo_weather"] == "error"
    assert statuses["demo_reimbursement"] == "pass"
    failed = next(item for item in run_result.results if item["case_id"] == "demo_weather")
    assert failed["issues"][0]["code"] == "unexpected_error"
