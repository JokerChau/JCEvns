"""语言注册表：目前只实现 C/C++，其余语言保留为扩展点。"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import JcevnsError


@dataclass(frozen=True)
class Language:
    code: str
    display_name: str
    aliases: tuple[str, ...]
    implemented: bool = False


# TODO: 可扩展：接入新语言时，在 LANGUAGES 中新增一项并设 implemented=True，
# 同时为该语言提供环境变量 / CMake 预设 / 路径识别适配器（见 compilers.py、
# environment.py、presets.py 中的 TODO）。未实现的语言统一返回“仍在开发中”。
LANGUAGES: tuple[Language, ...] = (
    Language(
        code="cpp",
        display_name="C/C++",
        aliases=("c", "c++", "cpp", "cxx", "cplusplus"),
        implemented=True,
    ),
    Language("java", "Java", ("java",)),
    Language("python", "Python", ("python", "py")),
    Language("rust", "Rust", ("rust", "rs")),
    Language("go", "Go", ("go", "golang")),
    Language("csharp", "C#", ("c#", "csharp", "cs")),
    Language("javascript", "JavaScript", ("javascript", "js")),
    Language("typescript", "TypeScript", ("typescript", "ts")),
    Language("kotlin", "Kotlin", ("kotlin", "kt")),
    Language("php", "PHP", ("php",)),
    Language("ruby", "Ruby", ("ruby", "rb")),
    Language("lua", "Lua", ("lua",)),
)

_BY_ALIAS: dict[str, Language] = {
    alias.lower(): language for language in LANGUAGES for alias in language.aliases
}
_BY_CODE: dict[str, Language] = {language.code: language for language in LANGUAGES}


def resolve_language(token: str) -> Language | None:
    """按名称或别名查找语言；找不到返回 None。"""
    return _BY_ALIAS.get(token.strip().lower())


def get_language(code: str) -> Language | None:
    """按配置里保存的 code 查找语言。"""
    return _BY_CODE.get(code)


def require_implemented_language(token: str) -> Language:
    """add / set --language 使用：解析并确保语言已经实现。"""
    language = resolve_language(token)
    if language is None:
        raise JcevnsError(f"未知语言：{token}")
    if not language.implemented:
        # 计划里约定的提示语，原样输出。
        raise JcevnsError("仍在开发中")
    return language

