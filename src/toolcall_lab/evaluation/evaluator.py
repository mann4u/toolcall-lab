from __future__ import annotations

from typing import Any

import networkx as nx

from ..config.models import Case, ToolDef
from .normalize import ActualCall, StandardResponse
from .rules import structure_issues, value_issues


def _pair_issues(
    case: Case, tools: dict[str, ToolDef], expected_index: int, call: ActualCall
) -> list[dict[str, Any]]:
    """一条预期与一次实际调用不能配对时的原因列表；空列表表示可以配对。"""
    expected = case.expected_calls[expected_index]
    if expected.name != call.name:
        return [
            {
                "code": "wrong_tool",
                "expected": expected_index,
                "actual": call.index,
                "expected_tool": expected.name,
                "actual_tool": call.name,
            }
        ]
    tool = tools.get(call.name)
    if tool is None:
        return [{"code": "undeclared_tool", "actual": call.index, "tool": call.name}]
    structural = structure_issues(tool, call)
    if structural:
        return structural
    value = value_issues(case, call.name, expected_index, call)
    if value:
        return value
    return []


def evaluate_case(
    case: Case,
    tools: dict[str, ToolDef],
    response: StandardResponse,
    model: str | None = None,
) -> dict[str, Any]:
    """评价单条用例的第一轮调用决策，返回统一结果结构。"""
    result: dict[str, Any] = {
        "case_id": case.id,
        "model": model,
        "status": "fail",
        "matched": [],
        "issues": [],
    }
    if response.runtime_error is not None:
        result["status"] = "error"
        result["issues"].append({"code": "runtime_error", "message": response.runtime_error})
        result["actual_calls"] = [call.to_dict() for call in response.calls]
        return result

    expected_count = len(case.expected_calls)
    actual_count = len(response.calls)
    result["expected_count"] = expected_count
    result["actual_count"] = actual_count
    result["actual_calls"] = [call.to_dict() for call in response.calls]

    if expected_count == 0 and actual_count == 0:
        result["status"] = "pass"
        return result

    graph = nx.Graph()
    expected_nodes = [("expected", i) for i in range(expected_count)]
    actual_nodes = [("actual", j) for j in range(actual_count)]
    graph.add_nodes_from(expected_nodes)
    graph.add_nodes_from(actual_nodes)

    reasons: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for i in range(expected_count):
        for j, call in enumerate(response.calls):
            issues = _pair_issues(case, tools, i, call)
            reasons[(i, j)] = issues
            if not issues:
                graph.add_edge(("expected", i), ("actual", j))

    matching = nx.bipartite.hopcroft_karp_matching(graph, top_nodes=expected_nodes)
    matched_pairs: list[tuple[int, int]] = []
    for node in expected_nodes:
        partner = matching.get(node)
        if partner is not None:
            matched_pairs.append((node[1], partner[1]))
    matched_pairs.sort()
    result["matched"] = [{"expected": i, "actual": j} for i, j in matched_pairs]

    if len(matched_pairs) == expected_count == actual_count:
        result["status"] = "pass"
        return result

    matched_expected = {i for i, _ in matched_pairs}
    matched_actual = {j for _, j in matched_pairs}
    result["issues"] = _explain(
        case, response, reasons, matched_expected, matched_actual, matched_pairs
    )
    return result


def _explain(
    case: Case,
    response: StandardResponse,
    reasons: dict[tuple[int, int], list[dict[str, Any]]],
    matched_expected: set[int],
    matched_actual: set[int],
    matched_pairs: list[tuple[int, int]],
) -> list[dict[str, Any]]:
    """先锁定正确配对，再解释剩余调用：唯一对应时给出字段级原因，否则只报遗漏与重复。"""
    issues: list[dict[str, Any]] = []
    unmatched_expected = [i for i in range(len(case.expected_calls)) if i not in matched_expected]
    unmatched_actual = [j for j in range(len(response.calls)) if j not in matched_actual]

    expected_names = {spec.name for spec in case.expected_calls}
    matched_tool_names = {case.expected_calls[i].name for i, _ in matched_pairs}
    actual_name_counts: dict[str, int] = {}
    for call in response.calls:
        actual_name_counts[call.name] = actual_name_counts.get(call.name, 0) + 1

    consumed_actual: set[int] = set()
    for j in list(unmatched_actual):
        call = response.calls[j]
        if call.name not in expected_names:
            issues.append(
                {
                    "code": "wrong_tool",
                    "actual": j,
                    "tool": call.name,
                    "message": f"调用了预期之外的工具 {call.name}",
                }
            )
            consumed_actual.add(j)

    for i in unmatched_expected:
        expected = case.expected_calls[i]
        same_name_actual = [
            j
            for j in unmatched_actual
            if j not in consumed_actual and response.calls[j].name == expected.name
        ]
        same_name_expected = [
            k for k in unmatched_expected if case.expected_calls[k].name == expected.name
        ]
        unique_pair = (
            len(same_name_actual) == 1
            and len(same_name_expected) == 1
            and expected.name not in matched_tool_names
            and actual_name_counts.get(expected.name) == 1
        )
        if unique_pair:
            j = same_name_actual[0]
            issues.extend(reasons.get((i, j), []))
            consumed_actual.add(j)
            continue
        issues.append(
            {
                "code": "missing",
                "expected": i,
                "tool": expected.name,
                "message": f"缺少对工具 {expected.name} 的一次预期调用",
            }
        )

    for j in unmatched_actual:
        if j in consumed_actual:
            continue
        call = response.calls[j]
        if call.name in expected_names:
            issues.append(
                {
                    "code": "duplicate",
                    "actual": j,
                    "tool": call.name,
                    "message": f"工具 {call.name} 的调用次数超出预期",
                }
            )

    if not issues:
        issues.append({"code": "count_mismatch", "message": "预期与实际调用数量不一致"})
    return issues
