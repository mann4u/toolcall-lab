from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .summary import format_percent


def render_terminal(summary: dict[str, Any]) -> str:
    """终端摘要：每个模型的通过数、失败数、异常数与覆盖率，再列失败位置。"""
    lines: list[str] = []
    lines.append(f"运行 {summary['run_id']} · 请求 {summary['request_count']} 次")
    lines.append("")
    for alias, stats in summary["models"].items():
        lines.append(f"模型 {alias}（{stats.get('model_name') or '未记录'}）")
        lines.append(
            f"  通过 {stats['passed']} · 失败 {stats['failed']} · 异常 {stats['errors']} · "
            f"不支持 {stats['unsupported']} · 未执行 {stats['not_executed']}"
        )
        lines.append(
            f"  可判定通过率 {format_percent(stats['pass_rate'])} "
            f"({stats['passed']}/{stats['decidable']}) · 覆盖率 {format_percent(stats['coverage'])} "
            f"({stats['decidable']}/{stats['planned']})"
        )
    if len(summary["models"]) > 1:
        common = summary["common"]
        lines.append("")
        lines.append(f"共同样本 {common['size']} 条：{', '.join(common['case_ids']) or '无'}")
        for alias, stats in common["models"].items():
            lines.append(
                f"  {alias}: {format_percent(stats['pass_rate'])} ({stats['passed']}/{stats['total']})"
            )

    failures = [
        (row["case_id"], alias, cell)
        for row in summary["matrix"]
        for alias, cell in row["cells"].items()
        if cell["status"] in {"fail", "error"}
    ]
    if failures:
        lines.append("")
        lines.append("失败位置")
        for case_id, alias, cell in failures:
            reasons = "；".join(_issue_text(issue) for issue in cell.get("issues", []))
            lines.append(f"  {case_id} [{alias}] {cell['status']}: {reasons or '未提供原因'}")
    return "\n".join(lines)


def _issue_text(issue: dict[str, Any]) -> str:
    code = issue.get("code", "issue")
    if "message" in issue:
        return f"{code}: {issue['message']}"
    if "path" in issue:
        return f"{code}: {issue['path']} 允许 {issue.get('allowed')} 实际 {issue.get('actual_value')}"
    if "expected_tool" in issue:
        return f"{code}: 预期 {issue['expected_tool']} 实际 {issue['actual_tool']}"
    return code


def render_markdown(summary: dict[str, Any]) -> str:
    """Markdown 报告：对齐矩阵、共同样本、失败摘要与运行限制。"""
    from .summary import escape_markdown

    aliases = list(summary["models"].keys())
    lines: list[str] = ["# toolcall-lab 报告", ""]
    lines.append(f"- 运行编号：`{summary['run_id']}`")
    lines.append(f"- 生成时间：{summary['created_at']}")
    lines.append(f"- 请求次数：{summary['request_count']}")
    lines.append("")

    lines.append("## 汇总")
    lines.append("")
    header = "| 项目 | " + " | ".join(aliases) + " |"
    lines.append(header)
    lines.append("|---|" + "---|" * len(aliases))
    rows = [
        ("计划用例", "planned", str),
        ("通过", "passed", str),
        ("失败", "failed", str),
        ("运行异常", "errors", str),
        ("不支持", "unsupported", str),
        ("未执行", "not_executed", str),
        ("可判定通过率", "pass_rate", format_percent),
        ("覆盖率", "coverage", format_percent),
    ]
    for label, key, formatter in rows:
        cells = [formatter(summary["models"][alias][key]) for alias in aliases]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines.append("")

    common = summary["common"]
    lines.append("## 共同样本")
    lines.append("")
    if common["size"] == 0:
        lines.append("暂无结果：没有所有模型都产生有效判定的用例。")
    else:
        lines.append(f"交集 {common['size']} 条：{', '.join(common['case_ids'])}")
        lines.append("")
        lines.append("| 模型 | 共同样本通过率 |")
        lines.append("|---|---|")
        for alias, stats in common["models"].items():
            lines.append(
                f"| {alias} | {format_percent(stats['pass_rate'])} ({stats['passed']}/{stats['total']}) |"
            )
    lines.append("")

    lines.append("## 结果矩阵")
    lines.append("")
    lines.append("| 用例 | " + " | ".join(aliases) + " |")
    lines.append("|---|" + "---|" * len(aliases))
    for row in summary["matrix"]:
        cells = [row["cells"][alias]["status"] for alias in aliases]
        lines.append(f"| {escape_markdown(row['case_id'])} | " + " | ".join(cells) + " |")
    lines.append("")

    lines.append("## 失败摘要")
    lines.append("")
    failures = [
        (row["case_id"], alias, cell)
        for row in summary["matrix"]
        for alias, cell in row["cells"].items()
        if cell["status"] in {"fail", "error"}
    ]
    if not failures:
        lines.append("没有失败或异常。")
    else:
        for case_id, alias, cell in failures:
            reasons = "；".join(escape_markdown(_issue_text(i)) for i in cell.get("issues", []))
            lines.append(f"- `{case_id}` [{alias}] {cell['status']}：{reasons or '未提供原因'}")
    lines.append("")

    lines.append("## 运行限制")
    lines.append("")
    lines.append("- 首版只评价第一轮工具调用决策，不执行工具、不回传模拟结果、不评价自然语言回答。")
    lines.append("- 横向结论只比较所有入选模型都有有效判定的共同用例，不能推断模型的全面排名。")
    lines.append("- 报告不包含凭据与认证头，但参数可能含有私人信息。")
    lines.append("")
    return "\n".join(lines)


def write_reports(
    summary: dict[str, Any], out_dir: Path
) -> tuple[Path, Path]:
    """写出 results.json 与 summary.md；目录不可写时抛出 OSError 由调用方处理。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "results.json"
    markdown_path = out_dir / "summary.md"
    json_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    markdown_path.write_text(render_markdown(summary), encoding="utf-8")
    return json_path, markdown_path
