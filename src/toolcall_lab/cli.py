from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer
from rich.console import Console

from .adapters import FixtureAdapter, OpenAICompatibleAdapter
from .config.errors import ConfigError
from .config.models import Case, ModelEntry
from .config.project import Project, load_project
from .evaluation import StandardResponse, evaluate_case
from .reports import build_summary, render_terminal, write_reports
from .runner import RunResult, build_plan, run_plan

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_INVALID = 2
EXIT_RUNTIME = 3

app = typer.Typer(
    name="toolcall-lab",
    help="评测模型第一轮工具调用决策：是否调用、选对工具、参数是否正确。",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()
error_console = Console(stderr=True)


def _print_errors(errors: list[ConfigError]) -> None:
    for error in errors:
        error_console.print(f"[red]错误[/red] {error.format()}")


def _resolve_root(path: Path) -> Path:
    """接受项目根目录、cases 目录或单个用例文件，统一解析到项目根。"""
    if path.is_file():
        return path.parent.parent if path.parent.name == "cases" else path.parent
    if path.name == "cases":
        return path.parent
    return path


def _select_cases(project: Project, target: Path) -> list[Case] | None:
    """支持单个用例文件、cases 目录或项目根目录。"""
    if target.is_file():
        resolved = target.resolve()
        exact = [c for c in project.cases if project.case_files.get(c.id) == resolved]
        if exact:
            return exact
        by_stem = [c for c in project.cases if c.id == target.stem]
        return by_stem
    return list(project.cases)


def _select_models(project: Project, names: str | None) -> list[ModelEntry] | None:
    if not project.models:
        error_console.print("[red]错误[/red] 未找到 models.yaml 或模型配置为空")
        return None
    if names is None:
        return list(project.models)
    wanted = [name.strip() for name in names.split(",") if name.strip()]
    if not wanted:
        error_console.print("[red]错误[/red] 未指定任何模型别名")
        return None
    if len(set(wanted)) != len(wanted):
        error_console.print("[red]错误[/red] 模型别名列表中存在重复项")
        return None
    by_alias = {entry.alias: entry for entry in project.models}
    missing = [name for name in wanted if name not in by_alias]
    if missing:
        error_console.print(f"[red]错误[/red] 未声明的模型别名：{', '.join(missing)}")
        return None
    return [by_alias[name] for name in wanted]


def _make_sender(fixtures: Path | None) -> tuple[Any, Any]:
    if fixtures is not None:
        adapter = FixtureAdapter(fixtures)
        return adapter.send, adapter
    adapter = OpenAICompatibleAdapter()
    return adapter.send, adapter


def _execute(
    project: Project,
    cases: list[Case],
    models: list[ModelEntry],
    fixtures: Path | None,
) -> tuple[RunResult, list[str], list[str]] | None:
    if fixtures is not None and not fixtures.is_dir():
        _print_errors([ConfigError(str(fixtures), "", "固定响应目录不存在")])
        return None
    send, _adapter = _make_sender(fixtures)
    plan = build_plan(cases, models)
    settings = {
        entry.alias: {"model": entry.model, "settings": entry.generation_settings()}
        for entry in models
    }
    console.print(
        f"计划执行 {plan.summary()['case_count']} 条用例 × {len(models)} 个模型，"
        f"预计请求 {plan.expected_requests} 次"
    )
    run = run_plan(plan, project.tools, send, settings)
    return run, [c.id for c in cases], [m.alias for m in models]


def _exit_code(summary: dict[str, Any]) -> int:
    stats = list(summary["models"].values())
    if any(item["errors"] > 0 or item["unsupported"] > 0 for item in stats):
        return EXIT_RUNTIME
    if any(item["failed"] > 0 for item in stats):
        return EXIT_FAILED
    if all(item["decidable"] == 0 for item in stats):
        return EXIT_RUNTIME
    return EXIT_OK


def _emit(
    summary: dict[str, Any],
    out: Path | None,
) -> int:
    console.print(render_terminal(summary))
    if out is not None:
        try:
            json_path, markdown_path = write_reports(summary, out)
        except OSError as exc:
            error_console.print(f"[red]错误[/red] 报告写入失败：{exc}")
            return EXIT_RUNTIME
        console.print(f"已写入 {json_path} 与 {markdown_path}")
    return _exit_code(summary)


@app.command()
def check(path: Path = typer.Argument(Path("."), help="项目根目录、cases 目录或单个用例文件")) -> None:
    """只读本地文件，列出有效用例数、工具引用和错误位置。"""
    root = _resolve_root(path)
    project = load_project(root)
    if project.errors:
        _print_errors(project.errors)
        raise typer.Exit(EXIT_INVALID)
    console.print(f"有效用例 {len(project.cases)} 条，工具 {len(project.tools)} 个")
    if project.models:
        console.print(f"模型配置 {len(project.models)} 个：{', '.join(m.alias for m in project.models)}")
    console.print("配置检查通过，未发起任何请求")


@app.command()
def evaluate(
    case_file: Path = typer.Argument(..., help="用例文件"),
    response_file: Path = typer.Argument(..., help="固定模型响应 JSON"),
    tools_dir: Path | None = typer.Option(None, "--tools", help="工具定义目录"),
    model: str | None = typer.Option(None, "--model", help="结果中记录的模型标识"),
) -> None:
    """用固定响应离线评价一条用例。"""
    if not case_file.is_file():
        error_console.print(f"[red]错误[/red] {case_file}: evaluate 需要一个用例文件")
        raise typer.Exit(EXIT_INVALID)
    root = _resolve_root(case_file)
    project = load_project(root, tools_dir=tools_dir)
    if project.errors:
        _print_errors(project.errors)
        raise typer.Exit(EXIT_INVALID)

    cases = _select_cases(project, case_file)
    if not cases:
        error_console.print(f"[red]错误[/red] {case_file}: 未找到用例")
        raise typer.Exit(EXIT_INVALID)
    case = cases[0]

    try:
        payload: Any = json.loads(response_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        error_console.print(f"[red]错误[/red] {response_file}: 无法读取响应：{exc}")
        raise typer.Exit(EXIT_RUNTIME) from exc
    try:
        response = StandardResponse.from_dict(payload)
    except ValueError as exc:
        error_console.print(f"[red]错误[/red] {response_file}: {exc}")
        raise typer.Exit(EXIT_RUNTIME) from exc

    result = evaluate_case(case, project.tools, response, model=model)
    console.print_json(json.dumps(result, ensure_ascii=False))
    status = result["status"]
    raise typer.Exit(EXIT_OK if status == "pass" else EXIT_FAILED if status == "fail" else EXIT_RUNTIME)


@app.command()
def run(
    target: Path = typer.Argument(Path("cases"), help="用例文件、cases 目录或项目根目录"),
    model: str = typer.Option(..., "--model", help="模型别名，来自 models.yaml"),
    fixtures: Path | None = typer.Option(None, "--fixtures", help="固定响应目录，离线运行"),
    out: Path | None = typer.Option(None, "--out", help="报告输出目录"),
) -> None:
    """在一条或整组用例上运行一个模型。"""
    root = _resolve_root(target)
    project = load_project(root)
    if project.errors:
        _print_errors(project.errors)
        raise typer.Exit(EXIT_INVALID)
    cases = _select_cases(project, target)
    if not cases:
        error_console.print(f"[red]错误[/red] {target}: 没有可用用例")
        raise typer.Exit(EXIT_INVALID)
    if "," in model:
        error_console.print("[red]错误[/red] run 只接受一个模型别名，多模型请用 compare")
        raise typer.Exit(EXIT_INVALID)
    models = _select_models(project, model)
    if models is None:
        raise typer.Exit(EXIT_INVALID)
    executed = _execute(project, cases, models, fixtures)
    if executed is None:
        raise typer.Exit(EXIT_INVALID)
    run_result, case_ids, aliases = executed
    summary = build_summary(run_result, case_ids, aliases)
    raise typer.Exit(_emit(summary, out))


@app.command()
def compare(
    target: Path = typer.Argument(Path("cases"), help="用例文件、cases 目录或项目根目录"),
    models: str = typer.Option(..., "--models", help="模型别名，逗号分隔"),
    fixtures: Path | None = typer.Option(None, "--fixtures", help="固定响应目录，离线运行"),
    out: Path | None = typer.Option(None, "--out", help="报告输出目录"),
) -> None:
    """在相同用例集上逐个运行多个模型并按用例编号对齐。"""
    root = _resolve_root(target)
    project = load_project(root)
    if project.errors:
        _print_errors(project.errors)
        raise typer.Exit(EXIT_INVALID)
    cases = _select_cases(project, target)
    if not cases:
        error_console.print(f"[red]错误[/red] {target}: 没有可用用例")
        raise typer.Exit(EXIT_INVALID)
    selected = _select_models(project, models)
    if selected is None:
        raise typer.Exit(EXIT_INVALID)
    executed = _execute(project, cases, selected, fixtures)
    if executed is None:
        raise typer.Exit(EXIT_INVALID)
    run_result, case_ids, aliases = executed
    summary = build_summary(run_result, case_ids, aliases)
    raise typer.Exit(_emit(summary, out))


if __name__ == "__main__":
    app()
