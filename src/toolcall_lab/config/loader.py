from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .errors import ConfigError


def _find_duplicate_key(node: yaml.Node, path: str = "") -> tuple[str, str] | None:
    """在 YAML 节点树中查找重复的映射键，返回 (字段路径, 键名)。"""
    if isinstance(node, yaml.MappingNode):
        seen: set[str] = set()
        for key_node, value_node in node.value:
            key = key_node.value if isinstance(key_node, yaml.ScalarNode) else repr(key_node)
            field_path = f"{path}.{key}" if path else str(key)
            if key in seen:
                return field_path, str(key)
            seen.add(key)
            found = _find_duplicate_key(value_node, field_path)
            if found is not None:
                return found
    elif isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            found = _find_duplicate_key(item, f"{path}[{index}]")
            if found is not None:
                return found
    return None


def load_yaml_file(path: Path) -> tuple[Any, list[ConfigError]]:
    """读取 YAML 文件；语法错误与重复键都转成可定位的 ConfigError。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, [ConfigError(str(path), "", f"无法读取文件：{exc}")]
    try:
        node = yaml.compose(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"line {mark.line + 1}" if mark is not None else ""
        return None, [ConfigError(str(path), where, f"YAML 语法错误：{exc}")]
    if node is not None:
        duplicate = _find_duplicate_key(node)
        if duplicate is not None:
            field_path, key = duplicate
            return None, [ConfigError(str(path), field_path, f"重复的配置键 {key!r}")]
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"line {mark.line + 1}" if mark is not None else ""
        return None, [ConfigError(str(path), where, f"YAML 语法错误：{exc}")]
    return data, []
