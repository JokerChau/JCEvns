"""语言注册表与语言专属命令行字段定义。

现在支持 C 和 Cpp 两种语言；它们在底层共享工具链逻辑，但在 JCEvns 里是
两个独立的语言：有各自的 kit、环境变量前缀和命令参数。
"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import JcevnsError


@dataclass(frozen=True)
class Language:
    code: str
    display_name: str
    aliases: tuple[str, ...]
    env_prefix: str
    implemented: bool = True


@dataclass(frozen=True)
class FieldSpec:
    """一种语言的 kit 字段如何出现在 add / set 命令里。"""

    name: str
    flag: str
    short_flag: str | None
    metavar: str
    help: str
    set_help: str | None = None
    kind: str = "string"  # string / path_list
    required: bool = False

    @property
    def dest(self) -> str:
        # argparse 把参数值放在 field_<name> 属性里，避免和各命令的公共参数冲突。
        return f"field_{self.name}"


# TODO: 可扩展：接入新语言时在 LANGUAGES 增加一项（填写 code、别名、环境变量
# 前缀），并在 adapters.py 注册对应的 LanguageAdapter。未注册 / 未实现的语言在
# add / set / use 等命令入口会直接报“无法识别该语言”。
LANGUAGES: tuple[Language, ...] = (
    Language(
        code="c",
        display_name="C",
        aliases=("c",),
        env_prefix="C",
    ),
    Language(
        code="cpp",
        display_name="Cpp",
        aliases=("cpp", "c++", "cxx", "cplusplus"),
        env_prefix="CPP",
    ),
)

_BY_ALIAS: dict[str, Language] = {
    alias.casefold(): language for language in LANGUAGES for alias in language.aliases
}
_BY_CODE: dict[str, Language] = {language.code: language for language in LANGUAGES}


def supported_language_names() -> str:
    return "、".join(language.display_name for language in LANGUAGES if language.implemented)


def resolve_language(token: str) -> Language | None:
    """按名称或别名查找语言；大小写不敏感。"""
    return _BY_ALIAS.get(token.strip().casefold())


def get_language(code: str) -> Language | None:
    """按配置里保存的 code 查找语言。"""
    return _BY_CODE.get(code.casefold())


def require_implemented_language(token: str) -> Language:
    """add / set / use 等命令的语言入口：解析并确保该语言已经实现。"""
    language = resolve_language(token)
    if language is None or not language.implemented:
        raise JcevnsError(
            f"无法识别该语言：{token}（目前支持 {supported_language_names()}）"
        )
    return language


def language_tokens() -> str:
    """给帮助文本使用的语言名称列表。"""
    return "、".join(language.display_name for language in LANGUAGES)
