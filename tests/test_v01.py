from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from toolcall_lab.cli import app
from toolcall_lab.config.project import load_project
from toolcall_lab.evaluation import StandardResponse, evaluate_case

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "responses"


def make_project(tmp_path: Path, tools: str, cases: str) -> Path:
    (tmp_path / "tools").mkdir(parents=True)
    (tmp_path / "cases").mkdir(parents=True)
    (tmp_path / "tools" / "get_weather.yaml").write_text(tools, encoding="utf-8")
    (tmp_path / "cases" / "case.yaml").write_text(cases, encoding="utf-8")
    return tmp_path


def evaluate_text(tmp_path: Path, tools: str, cases: str, response: dict) -> dict:
    root = make_project(tmp_path, tools, cases)
    project = load_project(root)
    assert not project.errors, [e.format() for e in project.errors]
    result = evaluate_case(project.cases[0], project.tools, StandardResponse.from_dict(response))
    return result


def test_t01_duplicate_id_and_undeclared_tool(tmp_path: Path) -> None:
    root = make_project(
        tmp_path,
        (ROOT / "tools" / "get_weather.yaml").read_text(encoding="utf-8"),
        "id: dup\nprompt: hi\ntools: [get_weather]\nexpected_calls: []\n",
    )
    (root / "cases" / "case2.yaml").write_text(
        "id: dup\nprompt: hi\ntools: [missing_tool]\nexpected_calls: []\n", encoding="utf-8"
    )
    project = load_project(root)
    messages = [error.format() for error in project.errors]
    assert any("case2.yaml" in m and "tools[0]" in m and "missing_tool" in m for m in messages)
    assert any("case.yaml" in m and "id" in m and "dup" in m for m in messages)


def test_t01_duplicate_yaml_key_and_empty_tools(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / "tools").mkdir(parents=True)
    (root / "cases").mkdir(parents=True)
    (root / "cases" / "dup_key.yaml").write_text(
        "id: a\nid: b\nprompt: hi\ntools: [get_weather]\nexpected_calls: []\n", encoding="utf-8"
    )
    (root / "cases" / "empty.yaml").write_text(
        "id: c\nprompt: hi\ntools: []\nexpected_calls: []\n", encoding="utf-8"
    )
    project = load_project(root)
    messages = [error.format() for error in project.errors]
    assert any("dup_key.yaml" in m and "id" in m for m in messages)
    assert any("empty.yaml" in m for m in messages)


def test_t01_check_exit_code_and_no_network(tmp_path: Path) -> None:
    root = make_project(
        tmp_path,
        (ROOT / "tools" / "get_weather.yaml").read_text(encoding="utf-8"),
        "id: ok\nprompt: hi\ntools: [get_weather]\nexpected_calls: []\n",
    )
    runner = CliRunner()
    result = runner.invoke(app, ["check", str(root)])
    assert result.exit_code == 0, result.output
    assert "有效用例 1 条" in result.output

    bad = make_project(
        tmp_path / "bad",
        (ROOT / "tools" / "get_weather.yaml").read_text(encoding="utf-8"),
        "id: bad\nprompt: hi\ntools: [nope]\nexpected_calls: []\n",
    )
    bad_result = runner.invoke(app, ["check", str(bad)])
    assert bad_result.exit_code == 2


TOOL_TEXT = (ROOT / "tools" / "get_weather.yaml").read_text(encoding="utf-8")
ZERO_CASE = "id: zero\nprompt: 你好\ntools: [get_weather]\nexpected_calls: []\n"
SINGLE_CASE = (
    "id: one\nprompt: 查询上海天气\ntools: [get_weather]\n"
    "expected_calls:\n  - name: get_weather\n    arguments:\n      city: {equals: 上海}\n"
)


def test_t02_zero_expected_empty_calls_pass(tmp_path: Path) -> None:
    result = evaluate_text(tmp_path, TOOL_TEXT, ZERO_CASE, {"finish_reason": "stop", "calls": []})
    assert result["status"] == "pass"
    assert result["matched"] == []


def test_t02_zero_expected_one_call_fail(tmp_path: Path) -> None:
    result = evaluate_text(
        tmp_path,
        TOOL_TEXT,
        ZERO_CASE,
        {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}]},
    )
    assert result["status"] == "fail"
    assert any(issue["code"] == "wrong_tool" for issue in result["issues"])


def test_t03_wrong_tool_name(tmp_path: Path) -> None:
    result = evaluate_text(
        tmp_path,
        TOOL_TEXT,
        SINGLE_CASE,
        {"finish_reason": "tool_calls", "calls": [{"name": "get_time", "arguments": {"timezone": "Asia/Shanghai"}}]},
    )
    assert result["status"] == "fail"
    assert any(issue["code"] == "wrong_tool" for issue in result["issues"])


def test_t03_missing_field(tmp_path: Path) -> None:
    result = evaluate_text(
        tmp_path,
        TOOL_TEXT,
        SINGLE_CASE,
        {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {}}]},
    )
    assert result["status"] == "fail"
    assert any(issue["code"] == "missing_argument" for issue in result["issues"])


def test_t03_wrong_type(tmp_path: Path) -> None:
    result = evaluate_text(
        tmp_path,
        TOOL_TEXT,
        SINGLE_CASE,
        {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": 123}}]},
    )
    assert result["status"] == "fail"
    assert any(issue["code"] == "argument_type" for issue in result["issues"])


def test_t03_invalid_json_arguments(tmp_path: Path) -> None:
    result = evaluate_text(
        tmp_path,
        TOOL_TEXT,
        SINGLE_CASE,
        {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": "{bad"}]},
    )
    assert result["status"] == "fail"
    assert any(issue["code"] == "invalid_arguments" for issue in result["issues"])


def test_t04_exact_value_pass(tmp_path: Path) -> None:
    result = evaluate_text(
        tmp_path,
        TOOL_TEXT,
        SINGLE_CASE,
        {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "上海"}}]},
    )
    assert result["status"] == "pass"
    assert result["matched"] == [{"expected": 0, "actual": 0}]


def test_t04_exact_value_mismatch(tmp_path: Path) -> None:
    result = evaluate_text(
        tmp_path,
        TOOL_TEXT,
        SINGLE_CASE,
        {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": "北京"}}]},
    )
    assert result["status"] == "fail"
    assert any(
        issue["code"] == "value_mismatch" and issue["path"] == "city"
        for issue in result["issues"]
    )


def test_t04_one_of_only_allows_listed_values(tmp_path: Path) -> None:
    case = (
        "id: one\nprompt: 查询上海天气\ntools: [get_weather]\n"
        "expected_calls:\n  - name: get_weather\n    arguments:\n"
        "      city: {one_of: [上海, 上海市]}\n"
    )
    for city, expected in (("上海", "pass"), ("上海市", "pass"), ("北京", "fail")):
        result = evaluate_text(
            tmp_path / city,
            TOOL_TEXT,
            case,
            {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": city}}]},
        )
        assert result["status"] == expected, city


def test_t04_bool_and_number_do_not_mix(tmp_path: Path) -> None:
    tool = (
        "name: get_weather\ndescription: x\nparameters:\n  type: object\n  properties:\n"
        "    city: {}\n  required: [city]\n  additionalProperties: false\n"
    )
    case = (
        "id: one\nprompt: x\ntools: [get_weather]\n"
        "expected_calls:\n  - name: get_weather\n    arguments:\n      city: {equals: 1}\n"
    )
    result = evaluate_text(
        tmp_path,
        tool,
        case,
        {"finish_reason": "tool_calls", "calls": [{"name": "get_weather", "arguments": {"city": True}}]},
    )
    assert result["status"] == "fail"


def test_cli_evaluate_offline(tmp_path: Path) -> None:
    root = make_project(
        tmp_path,
        TOOL_TEXT,
        "id: one\nprompt: 查询上海天气\ntools: [get_weather]\n"
        "expected_calls:\n  - name: get_weather\n    arguments:\n      city: {equals: 上海}\n",
    )
    runner = CliRunner()
    result = runner.invoke(
        app,
        ["evaluate", str(root / "cases" / "case.yaml"), str(FIXTURES / "one_call_shanghai.json")],
    )
    assert result.exit_code == 0, result.output
    assert '"status": "pass"' in result.output

    bad = runner.invoke(
        app,
        ["evaluate", str(root / "cases" / "case.yaml"), str(FIXTURES / "one_call_beijing.json")],
    )
    assert bad.exit_code == 1


def test_config_rejects_conflicting_assertions(tmp_path: Path) -> None:
    case = (
        "id: one\nprompt: x\ntools: [get_weather]\n"
        "expected_calls:\n  - name: get_weather\n    arguments:\n"
        "      city: {one_of: [上海, 上海]}\n"
    )
    root = make_project(tmp_path, TOOL_TEXT, case)
    project = load_project(root)
    assert any("one_of" in error.format() for error in project.errors)


def test_loader_rejects_duplicate_keys(tmp_path: Path) -> None:
    root = make_project(tmp_path, TOOL_TEXT, "id: a\nid: b\nprompt: x\ntools: [get_weather]\nexpected_calls: []\n")
    project = load_project(root)
    assert any("重复的配置键" in error.format() for error in project.errors)


def test_fixture_responses_are_valid_json() -> None:
    for path in FIXTURES.glob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
