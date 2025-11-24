from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class ToolDef(_Strict):
    """tools/<name>.yaml：工具说明与参数 JSON Schema。"""

    name: str
    description: str
    parameters: dict[str, Any]

    @field_validator("name")
    @classmethod
    def _name_pattern(cls, value: str) -> str:
        if not value or not all(ch.isalnum() or ch in "_-" for ch in value):
            raise ValueError("工具名只能包含字母、数字、下划线和连字符")
        return value

    @field_validator("parameters")
    @classmethod
    def _parameters_object(cls, value: dict[str, Any]) -> dict[str, Any]:
        if value.get("type") != "object":
            raise ValueError("parameters 必须是 type: object 的 JSON Schema")
        return value


class EqualsAssertion(_Strict):
    equals: Any


class OneOfAssertion(_Strict):
    one_of: list[Any] = Field(min_length=1)


Assertion = EqualsAssertion | OneOfAssertion


class ExpectedCall(_Strict):
    name: str
    arguments: dict[str, Assertion] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _no_conflicting_assertions(self) -> ExpectedCall:
        # 同一字段由联合类型保证只能写 equals 或 one_of 之一；
        # 这里再排除 one_of 中重复候选值造成的无意义断言。
        for field_name, assertion in self.arguments.items():
            if isinstance(assertion, OneOfAssertion):
                seen: list[Any] = []
                for item in assertion.one_of:
                    if any(_same_json_value(item, prev) for prev in seen):
                        raise ValueError(f"arguments.{field_name}.one_of 含有重复候选值")
                    seen.append(item)
        return self


class Case(_Strict):
    """cases/*.yaml：一条测试问题与预期调用。"""

    id: str
    prompt: str
    tools: list[str] = Field(min_length=1)
    expected_calls: list[ExpectedCall]

    @field_validator("id")
    @classmethod
    def _id_pattern(cls, value: str) -> str:
        if not value or not all(ch.isalnum() or ch in "_-" for ch in value):
            raise ValueError("用例编号只能包含字母、数字、下划线和连字符")
        return value

    @field_validator("tools")
    @classmethod
    def _no_duplicate_tools(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("候选工具列表中存在重复名称")
        return value


class ModelEntry(_Strict):
    alias: str
    model: str
    adapter: str
    base_url: str
    api_key_env: str
    temperature: float | None = None
    max_tokens: int | None = None
    supports_tools: bool = True
    supports_multiple_calls: bool = True

    @field_validator("adapter")
    @classmethod
    def _known_adapter(cls, value: str) -> str:
        if value != "openai-compatible":
            raise ValueError("首版只支持 openai-compatible 适配器")
        return value

    def generation_settings(self) -> dict[str, Any]:
        """可比较的生成设置，用于报告记录。"""
        return {
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "supports_tools": self.supports_tools,
            "supports_multiple_calls": self.supports_multiple_calls,
        }


class ModelsFile(_Strict):
    models: list[ModelEntry] = Field(min_length=1)


def _same_json_value(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _same_json_value(a, b) for a, b in zip(left, right, strict=True)
        )
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _same_json_value(left[k], right[k]) for k in left
        )
    return left == right
