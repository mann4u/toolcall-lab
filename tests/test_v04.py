from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from toolcall_lab.cli import app
from toolcall_lab.config.project import load_project
from toolcall_lab.evaluation import StandardResponse, evaluate_case
from toolcall_lab.reports import (
    build_summary,
    escape_markdown,
    format_percent,
    render_markdown,
    render_terminal,
    write_reports,
)
from toolcall_lab.runner import build_plan, run_plan

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo"


def _run_demo(out: Path) -> tuple[dict, object]:
    project = load_project(DEMO)
    assert not project.errors, [e.format() for e in project.errors]
    from toolcall_lab.adapters import FixtureAdapter

    adapter = FixtureAdapter(DEMO / "fixtures")
    plan = build_plan(project.cases, project.models)
    settings = {
        entry.alias: {"model": entry.model, "settings": entry.generation_settings()}
        for entry in project.models
    }
    run_result = run_plan(plan, project.tools, adapter.send, settings)
    summary = build_summary(
        run_result,
        [c.id for c in project.cases],
        [m.alias for m in project.models],
    )
    return summary, run_result


def test_t13_three_reports_consistent(tmp_path: Path) -> None:
    summary, _run = _run_demo(tmp_path)
    assert summary["models"]["model-a"]["pass_rate"] == 1.0
    assert summary["models"]["model-a"]["coverage"] == 1.0
    assert summary["models"]["model-b"]["coverage"] == 0.75
    assert summary["common"]["size"] == 3
    assert summary["common"]["models"]["model-a"]["pass_rate"] == 1.0
    assert summary["common"]["models"]["model-b"]["pass_rate"] == round(1 / 3, 4)

    terminal = render_terminal(summary)
    markdown = render_markdown(summary)
    assert "100.0%" in terminal and "75.0%" in terminal
    assert "100.0%" in markdown and "75.0%" in markdown
    assert "共同样本 3 条" in terminal
    assert "交集 3 条" in markdown

    json_path, md_path = write_reports(summary, tmp_path)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["models"]["model-b"]["pass_rate"] == round(1 / 3, 4)
    assert payload["common"]["models"]["model-b"]["pass_rate"] == round(1 / 3, 4)
    assert payload["models"]["model-a"]["pass_rate"] == 1.0
    assert payload["common"]["size"] == 3
    assert md_path.read_text(encoding="utf-8").startswith("# toolcall-lab 报告")


def test_t14_empty_common_sample_and_zero_denominator(tmp_path: Path) -> None:
    project = load_project(DEMO)
    from toolcall_lab.adapters import FixtureAdapter

    fixture_dir = tmp_path / "fixtures"
    fixture_dir.mkdir()
    for case in project.cases:
        for model in project.models:
            (fixture_dir / f"{case.id}__{model.alias}.json").write_text(
                json.dumps({"error": "请求超时", "error_kind": "timeout"}, ensure_ascii=False),
                encoding="utf-8",
            )
    adapter = FixtureAdapter(fixture_dir)
    plan = build_plan(project.cases, project.models)
    run_result = run_plan(plan, project.tools, adapter.send, {})
    summary = build_summary(
        run_result,
        [c.id for c in project.cases],
        [m.alias for m in project.models],
    )
    for alias in ("model-a", "model-b"):
        assert summary["models"][alias]["pass_rate"] is None
        assert summary["models"][alias]["coverage"] == 0.0
        assert summary["models"][alias]["errors"] == 4
    assert summary["common"]["size"] == 0
    assert summary["common"]["models"]["model-a"]["pass_rate"] is None
    assert format_percent(None) == "暂无结果"
    assert "暂无结果" in render_terminal(summary)
    assert "暂无结果" in render_markdown(summary)
    assert "null" in json.dumps(summary, ensure_ascii=False)


def test_t15_escape_newline_and_pipe(tmp_path: Path) -> None:
    project = load_project(DEMO)
    case = next(c for c in project.cases if c.id == "demo_weather")
    response = StandardResponse.from_dict(
        {
            "finish_reason": "tool_calls",
            "calls": [
                {"name": "get_weather", "arguments": {"city": "上|海\n换行"}}
            ],
        }
    )
    result = evaluate_case(case, project.tools, response, model="model-a")
    assert result["status"] == "fail"
    from toolcall_lab.runner import RunResult

    run_result = RunResult(
        run_id="r1",
        created_at="2026-01-01T00:00:00",
        model_settings={"model-a": {"model": "x", "settings": {}}},
        results=[result],
    )
    summary = build_summary(run_result, ["demo_weather"], ["model-a"])
    markdown = render_markdown(summary)
    assert "上\\|海<br>换行" in markdown
    assert "| 用例 |" in markdown
    assert escape_markdown("a|b\nc") == "a\\|b<br>c"


def test_t15_unwritable_output_dir(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    out = blocker / "sub"
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "compare",
            str(DEMO),
            "--models",
            "model-a,model-b",
            "--fixtures",
            str(DEMO / "fixtures"),
            "--out",
            str(out),
        ],
    )
    assert result.exit_code == 3, result.output
    assert "报告写入失败" in result.output


def test_cli_compare_writes_reports(tmp_path: Path) -> None:
    out = tmp_path / "reports"
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "compare",
            str(DEMO),
            "--models",
            "model-a,model-b",
            "--fixtures",
            str(DEMO / "fixtures"),
            "--out",
            str(out),
        ],
    )
    assert result.exit_code == 3, result.output
    assert (out / "results.json").is_file()
    assert (out / "summary.md").is_file()
    text = (out / "summary.md").read_text(encoding="utf-8")
    assert "100.0%" in text and "75.0%" in text


def test_cli_run_single_model(tmp_path: Path) -> None:
    out = tmp_path / "reports"
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "run",
            str(DEMO),
            "--model",
            "model-a",
            "--fixtures",
            str(DEMO / "fixtures"),
            "--out",
            str(out),
        ],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert payload["models"]["model-a"]["passed"] == 4


def test_report_excludes_credentials(tmp_path: Path) -> None:
    summary, _run = _run_demo(tmp_path)
    text = json.dumps(summary, ensure_ascii=False)
    assert "Bearer" not in text
    assert "api_key_env" not in text
    assert "MODEL_A_API_KEY" not in text


def test_exit_code_invalid_config(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / "tools").mkdir(parents=True)
    (root / "cases").mkdir(parents=True)
    (root / "cases" / "x.yaml").write_text(
        "id: x\nprompt: hi\ntools: [nope]\nexpected_calls: []\n", encoding="utf-8"
    )
    runner = CliRunner()
    result = runner.invoke(app, ["compare", str(root), "--models", "model-a"])
    assert result.exit_code == 2
