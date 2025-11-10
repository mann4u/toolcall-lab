from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer
from rich.console import Console

from .config.errors import ConfigError
from .config.project import load_project, load_tools
from .evaluation import StandardResponse, evaluate_case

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
    """用固定响应离线评价一条用例（v0.1：零调用与单次调用）。"""
    root = _resolve_root(case_file)
    project = load_project(root)
    if tools_dir is not None:
        project.tools = {}
        load_tools(tools_dir, project)
    if project.errors:
        _print_errors(project.errors)
        raise typer.Exit(EXIT_INVALID)

    case = next(
        (c for c in project.cases if project.case_files.get(c.id) == case_file.resolve()),
        None,
    )
    if case is None:
        case = next((c for c in project.cases if c.id == case_file.stem), None)
    if case is None:
        error_console.print(f"[red]错误[/red] {case_file}: 未找到用例")
        raise typer.Exit(EXIT_INVALID)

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
    raise typer.Exit(EXIT_OK if result["status"] == "pass" else EXIT_FAILED)


if __name__ == "__main__":
    app()
