from __future__ import annotations

from typing import Any

from jsonschema import Draft202012Validator

from ..config.models import Assertion, Case, EqualsAssertion, OneOfAssertion, ToolDef
from .normalize import ActualCall


def json_values_equal(left: Any, right: Any) -> bool:
    """按 JSON 值相等规则比较：布尔与数字不混用，字符串不隐式改写。"""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(
            json_values_equal(a, b) for a, b in zip(left, right, strict=True)
        )
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            json_values_equal(left[key], right[key]) for key in left
        )
    return left == right


def assertion_matches(assertion: Assertion, actual: Any, present: bool) -> bool:
    """字段缺失与显式 null 分开：缺失一律不满足断言。"""
    if not present:
        return False
    if isinstance(assertion, EqualsAssertion):
        return json_values_equal(assertion.equals, actual)
    if isinstance(assertion, OneOfAssertion):
        return any(json_values_equal(candidate, actual) for candidate in assertion.one_of)
    return False


def assertion_candidates(assertion: Assertion) -> list[Any]:
    if isinstance(assertion, OneOfAssertion):
        return list(assertion.one_of)
    return [assertion.equals]


def structure_issues(tool: ToolDef, call: ActualCall) -> list[dict[str, Any]]:
    """检查一次实际调用是否符合工具定义：JSON 语法、必填、类型与约束。"""
    issues: list[dict[str, Any]] = []
    if call.parse_error is not None:
        issues.append(
            {
                "code": "invalid_arguments",
                "actual": call.index,
                "tool": call.name,
                "message": f"参数 JSON 无法解析：{call.parse_error}",
            }
        )
        return issues
    validator = Draft202012Validator(tool.parameters)
    for error in sorted(validator.iter_errors(call.arguments), key=lambda e: list(e.path)):
        path = ".".join(str(part) for part in error.path)
        code = "schema"
        if error.validator == "required":
            code = "missing_argument"
        elif error.validator == "type":
            code = "argument_type"
        issues.append(
            {
                "code": code,
                "actual": call.index,
                "tool": call.name,
                "path": path,
                "message": error.message,
            }
        )
    return issues


def value_issues(
    case: Case, tool_name: str, expected_index: int, call: ActualCall
) -> list[dict[str, Any]]:
    """只对用例声明的字段做额外断言。"""
    expected = case.expected_calls[expected_index]
    issues: list[dict[str, Any]] = []
    arguments = call.arguments if isinstance(call.arguments, dict) else {}
    for field_name, assertion in expected.arguments.items():
        present = field_name in arguments
        actual = arguments.get(field_name)
        if not assertion_matches(assertion, actual, present):
            issues.append(
                {
                    "code": "value_mismatch",
                    "expected": expected_index,
                    "actual": call.index,
                    "tool": tool_name,
                    "path": field_name,
                    "allowed": assertion_candidates(assertion),
                    "actual_value": actual if present else None,
                    "present": present,
                }
            )
    return issues
