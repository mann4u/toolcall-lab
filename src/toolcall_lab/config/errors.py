from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ConfigError:
    """一条可定位的配置错误：文件、字段路径与说明。"""

    file: str
    path: str
    message: str

    def format(self) -> str:
        if self.path:
            return f"{self.file}: {self.path}: {self.message}"
        return f"{self.file}: {self.message}"
