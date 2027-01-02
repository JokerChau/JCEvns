"""持久化数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import JcevnsError


@dataclass
class Kit:
    """一套环境配置（kit）。

    kit 的名称由配置结构里的键保存；language 是语言 code（例如 c、cpp）；
    其余字段全部放进 fields，由语言适配器决定有哪些键和如何校验。
    这样以后接入其它语言时不需要改动 Kit 的固定字段。
    """

    name: str
    language: str
    fields: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for key, value in self.fields.items():
            values[key] = list(value) if isinstance(value, list) else value
        return values

    @classmethod
    def from_dict(cls, name: str, language: str, data: Any) -> "Kit":
        if not isinstance(data, dict):
            raise JcevnsError(f"配置文件中 kit “{name}” 的内容不是 JSON 对象")
        for key, value in data.items():
            if not isinstance(key, str):
                raise JcevnsError(f"配置文件中 kit “{name}” 的字段名必须是字符串")
            if isinstance(value, str):
                continue
            if isinstance(value, list) and all(isinstance(item, str) for item in value):
                continue
            raise JcevnsError(
                f"配置文件中 kit “{name}” 的 {key} 字段必须是字符串或字符串数组"
            )
        return cls(name=name, language=language, fields=dict(data))

    def is_empty(self) -> bool:
        """是否已经被 clear 成空壳（语言和名字不算字段）。"""
        return not any(bool(value) for value in self.fields.values())
