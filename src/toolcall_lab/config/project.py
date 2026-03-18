from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
from jsonschema.exceptions import SchemaError
from pydantic import ValidationError

from .errors import ConfigError
from .loader import load_yaml_file
from .models import Case, ModelEntry, ModelsFile, OneOfAssertion, ToolDef

_JSON_SCHEMA_VALIDATOR = jsonschema.Draft202012Validator


@dataclass
class Project:
    """一次本地检查的结果：有效对象与全部错误。"""

    tools: dict[str, ToolDef] = field(default_factory=dict)
    cases: list[Case] = field(default_factory=list)
    models: list[ModelEntry] = field(default_factory=list)
    case_files: dict[str, Path] = field(default_factory=dict)
    errors: list[ConfigError] = field(default_factory=list)


def _format_loc(loc: tuple[Any, ...]) -> str:
    parts: list[str] = []
    for item in loc:
        # pydantic 联合类型会在路径中插入成员类型名，这里跳过非字段片段
        if isinstance(item, int):
            parts.append(f"[{item}]")
        elif isinstance(item, str) and item and item[0].islower():
            parts.append(f".{item}" if parts else item)
    return "".join(parts)


def _pydantic_errors(exc: ValidationError, file: str, prefix: str = "") -> list[ConfigError]:
    errors: list[ConfigError] = []
    for item in exc.errors():
        path = _format_loc(tuple(item["loc"]))
        if prefix and path:
            path = f"{prefix}.{path}"
        elif prefix:
            path = prefix
        message = item["msg"]
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        errors.append(ConfigError(file, path, message))
    return errors


def _yaml_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix in {".yaml", ".yml"}
    )


def load_tools(directory: Path, project: Project) -> None:
    files = _yaml_files(directory)
    if not files:
        project.errors.append(ConfigError(str(directory), "", "未找到任何工具定义文件"))
        return
    for path in files:
        data, load_errors = load_yaml_file(path)
        if load_errors:
            project.errors.extend(load_errors)
            continue
        if not isinstance(data, dict):
            project.errors.append(ConfigError(str(path), "", "工具定义必须是 YAML 映射"))
            continue
        try:
            tool = ToolDef.model_validate(data)
        except ValidationError as exc:
            project.errors.extend(_pydantic_errors(exc, str(path)))
            continue
        if tool.name != path.stem:
            project.errors.append(
                ConfigError(str(path), "name", f"工具名 {tool.name!r} 与文件名 {path.stem!r} 不一致")
            )
            continue
        try:
            _JSON_SCHEMA_VALIDATOR.check_schema(tool.parameters)
        except SchemaError as exc:
            project.errors.append(ConfigError(str(path), "parameters", f"非法 JSON Schema：{exc.message}"))
            continue
        if tool.name in project.tools:
            project.errors.append(ConfigError(str(path), "name", f"重复的工具名 {tool.name!r}"))
            continue
        project.tools[tool.name] = tool


def load_cases(directory: Path, project: Project) -> None:
    files = _yaml_files(directory)
    if not files:
        project.errors.append(ConfigError(str(directory), "", "未找到任何用例文件"))
        return
    seen_ids: dict[str, str] = {}
    for path in files:
        data, load_errors = load_yaml_file(path)
        if load_errors:
            project.errors.extend(load_errors)
            continue
        if not isinstance(data, dict):
            project.errors.append(ConfigError(str(path), "", "用例必须是 YAML 映射"))
            continue
        try:
            case = Case.model_validate(data)
        except ValidationError as exc:
            project.errors.extend(_pydantic_errors(exc, str(path)))
            continue
        _check_case_references(case, path, project)
        if case.id in seen_ids:
            project.errors.append(
                ConfigError(str(path), "id", f"重复的用例编号 {case.id!r}，已在 {seen_ids[case.id]} 出现")
            )
            continue
        seen_ids[case.id] = str(path)
        project.case_files[case.id] = path
        project.cases.append(case)


def _check_case_references(case: Case, path: Path, project: Project) -> None:
    for index, tool_name in enumerate(case.tools):
        if tool_name not in project.tools:
            project.errors.append(
                ConfigError(str(path), f"tools[{index}]", f"未声明的工具 {tool_name!r}")
            )
    for index, call in enumerate(case.expected_calls):
        prefix = f"expected_calls[{index}]"
        if call.name not in case.tools:
            project.errors.append(
                ConfigError(str(path), f"{prefix}.name", f"预期调用的工具 {call.name!r} 不在候选列表中")
            )
        tool = project.tools.get(call.name)
        if tool is None:
            continue
        properties = tool.parameters.get("properties", {})
        for field_name, assertion in call.arguments.items():
            if field_name not in properties:
                project.errors.append(
                    ConfigError(
                        str(path),
                        f"{prefix}.arguments.{field_name}",
                        f"工具 {call.name!r} 未声明参数 {field_name!r}",
                    )
                )
                continue
            _check_assertion_values(
                path, f"{prefix}.arguments.{field_name}", assertion, properties[field_name], project
            )


def _check_assertion_values(
    path: Path, prefix: str, assertion: Any, field_schema: dict[str, Any], project: Project
) -> None:
    candidates: list[Any]
    if isinstance(assertion, OneOfAssertion):
        candidates = assertion.one_of
        for index, value in enumerate(candidates):
            _check_candidate(path, f"{prefix}.one_of[{index}]", value, field_schema, project)
    else:
        _check_candidate(path, f"{prefix}.equals", assertion.equals, field_schema, project)


def _check_candidate(
    path: Path, prefix: str, value: Any, field_schema: dict[str, Any], project: Project
) -> None:
    validator = _JSON_SCHEMA_VALIDATOR(field_schema)
    if not validator.is_valid(value):
        project.errors.append(
            ConfigError(str(path), prefix, f"预期取值 {value!r} 与工具定义的参数 Schema 矛盾")
        )


def load_models(path: Path, project: Project) -> None:
    data, load_errors = load_yaml_file(path)
    if load_errors:
        project.errors.extend(load_errors)
        return
    if not isinstance(data, dict):
        project.errors.append(ConfigError(str(path), "", "模型配置必须是 YAML 映射"))
        return
    try:
        models_file = ModelsFile.model_validate(data)
    except ValidationError as exc:
        project.errors.extend(_pydantic_errors(exc, str(path)))
        return
    seen: set[str] = set()
    for index, entry in enumerate(models_file.models):
        if entry.alias in seen:
            project.errors.append(
                ConfigError(str(path), f"models[{index}].alias", f"重复的模型别名 {entry.alias!r}")
            )
            continue
        seen.add(entry.alias)
        project.models.append(entry)


def load_project(root: Path, tools_dir: Path | None = None) -> Project:
    """读取 root 下的 tools/、cases/ 与可选 models.yaml；tools_dir 可覆盖工具目录。"""
    project = Project()
    if not root.exists():
        project.errors.append(ConfigError(str(root), "", "路径不存在"))
        return project
    load_tools(tools_dir or (root / "tools"), project)
    load_cases(root / "cases", project)
    models_path = root / "models.yaml"
    if models_path.is_file():
        load_models(models_path, project)
    if not project.cases and not project.errors:
        project.errors.append(ConfigError(str(root), "", "没有可用的用例"))
    return project
