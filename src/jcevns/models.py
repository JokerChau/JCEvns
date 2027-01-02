"""持久化数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import JcevnsError


@dataclass
class Kit:
    """一套环境配置（kit）。

    name 是配置里的键，不写进 JSON 的 kit 内容里。
    clear 之后各字段会变成空字符串 / 空列表，但 name 仍保留在配置中。
    """

    name: str
    language: str = ""
    compiler: str = ""
    constructor: str = ""
    generator: str = ""
    libraries: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "compiler": self.compiler,
            "constructor": self.constructor,
            "generator": self.generator,
            "libraries": list(self.libraries),
        }

    @classmethod
    def from_dict(cls, name: str, data: Any) -> "Kit":
        if not isinstance(data, dict):
            raise JcevnsError(f"配置文件中 kit “{name}” 的内容不是 JSON 对象")

        def text_field(key: str) -> str:
            value = data.get(key, "")
            if not isinstance(value, str):
                raise JcevnsError(f"配置文件中 kit “{name}” 的 {key} 字段必须是字符串")
            return value

        raw_libraries = data.get("libraries", [])
        if not isinstance(raw_libraries, list) or not all(
            isinstance(item, str) for item in raw_libraries
        ):
            raise JcevnsError(f"配置文件中 kit “{name}” 的 libraries 字段必须是字符串数组")

        return cls(
            name=name,
            language=text_field("language"),
            compiler=text_field("compiler"),
            constructor=text_field("constructor"),
            generator=text_field("generator"),
            libraries=list(raw_libraries),
        )

    def is_empty(self) -> bool:
        """是否已经被 clear 成空壳。"""
        return not (
            self.language
            or self.compiler
            or self.constructor
            or self.generator
            or self.libraries
        )
