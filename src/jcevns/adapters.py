"""语言适配器注册表。

公共命令通过这里拿到语言专属的字段、环境构建和 IDE 行为；以后新增语言
只需要在 languages.py 登记语言，并在本文件注册适配器。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator, Protocol

from .cpp_language import CppAdapter
from .env_spec import KitEnvironment
from .errors import JcevnsError
from .languages import FieldSpec, Language, LANGUAGES
from .models import Kit


class LanguageAdapter(Protocol):
    language: Language
    fields: tuple[FieldSpec, ...]

    def default_fields(self) -> dict[str, Any]: ...
    def normalize_field(self, name: str, value: Any) -> Any: ...
    def build_environment(self, kit: Kit) -> KitEnvironment: ...
    def apply_ide(self, kit: Kit, project_dir: Path) -> str: ...
    def managed_variable_names(self) -> tuple[str, ...]: ...
    def tracked_variables(self) -> tuple[tuple[str, str], ...]: ...
    def path_variable(self) -> str: ...
    def extra_env_variable(self) -> str: ...


# TODO: 可扩展：新语言实现 LanguageAdapter 后在这里注册。
_ADAPTERS: dict[str, LanguageAdapter] = {
    language.code: CppAdapter(language)
    for language in LANGUAGES
    if language.code in ("c", "cpp")
}


def get_adapter(language_code: str) -> LanguageAdapter | None:
    return _ADAPTERS.get(language_code)


def iter_adapters() -> Iterator[LanguageAdapter]:
    for language in LANGUAGES:
        adapter = _ADAPTERS.get(language.code)
        if adapter is not None:
            yield adapter


def all_field_specs() -> dict[str, FieldSpec]:
    """所有已注册语言声明过的命令行字段，按字段名去重。"""
    fields: dict[str, FieldSpec] = {}
    for adapter in iter_adapters():
        for spec in adapter.fields:
            existing = fields.get(spec.name)
            if existing is not None and existing.flag != spec.flag:
                raise JcevnsError(
                    f"不同语言的字段 {spec.name} 使用了不同的参数名："
                    f"{existing.flag} / {spec.flag}"
                )
            fields.setdefault(spec.name, spec)
    return fields


def require_adapter(language_code: str) -> LanguageAdapter:
    adapter = get_adapter(language_code)
    if adapter is None:
        raise JcevnsError(f"语言 {language_code} 还没有可用的适配器")
    return adapter
