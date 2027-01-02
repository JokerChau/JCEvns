"""把 kit 配置换算成环境变量，并生成不同 shell 的生效代码。"""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

from .compilers import (
    resolve_compiler,
    resolve_constructor,
)
from .errors import JcevnsError
from .languages import get_language
from .msvc import capture_msvc_environment
from .models import Kit


@dataclass(frozen=True)
class KitEnvironment:
    """一套 kit 对应的环境描述。"""

    variables: dict[str, str]
    path_entries: tuple[str, ...]
    cmake_prefix_entries: tuple[str, ...]
    extra_variables: dict[str, str] = field(default_factory=dict)


def _is_case_insensitive() -> bool:
    return os.name == "nt"


def _dedupe(entries: Iterable[str], case_insensitive: bool) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        if not entry:
            continue
        key = entry.casefold() if case_insensitive else entry
        if key in seen:
            continue
        seen.add(key)
        result.append(entry)
    return result


def split_path_list(value: str | None, sep: str | None = None) -> list[str]:
    """把 PATH / CMAKE_PREFIX_PATH 一类列表拆成非空条目。"""
    if not value:
        return []
    return [entry for entry in value.split(sep or os.pathsep) if entry]


def merge_path_list(
    current: str | None,
    old_injected: str | None,
    new_entries: Sequence[str],
    *,
    sep: str | None = None,
    case_insensitive: bool | None = None,
) -> str:
    """移除旧 kit 注入的条目，再把新 kit 条目放到最前面。

    jcevns 每次切换都先在当前壳里删掉上一个 kit 注入的目录，避免来回
    切换后 PATH 越堆越长。
    """
    separator = sep or os.pathsep
    ci = _is_case_insensitive() if case_insensitive is None else case_insensitive

    old_keys = {
        entry.casefold() if ci else entry
        for entry in split_path_list(old_injected, separator)
    }
    current_entries = split_path_list(current, separator)
    kept: list[str] = []
    for entry in current_entries:
        key = entry.casefold() if ci else entry
        if key not in old_keys:
            kept.append(entry)

    merged = _dedupe([*new_entries, *kept], ci)
    return separator.join(merged)


def build_kit_environment(kit: Kit) -> KitEnvironment:
    """校验 kit 并算出 JCEVNS_* 变量、PATH 目录和 CMake 前缀目录。"""
    if kit.is_empty():
        raise JcevnsError(f"kit “{kit.name}” 已被清空，请先用 jcevns set 补全")
    if not (kit.language and kit.compiler and kit.constructor):
        raise JcevnsError(
            f"kit “{kit.name}” 配置不完整（缺少 language / compiler / constructor），"
            "请先用 jcevns set 补全"
        )

    language = get_language(kit.language)
    if language is None:
        raise JcevnsError(f"kit “{kit.name}” 使用了无法识别的语言：{kit.language}")
    if not language.implemented:
        raise JcevnsError("仍在开发中")

    compiler = resolve_compiler(kit.compiler)
    constructor = resolve_constructor(kit.constructor)

    libraries = _dedupe(kit.libraries, _is_case_insensitive())

    extra_variables: dict[str, str] = {}
    extra_path_entries: list[str] = []
    if compiler.kind == "msvc":
        if compiler.vcvars is None:
            raise JcevnsError("MSVC 配置缺少 vcvars64.bat；请重新设置 --compiler")
        msvc_env = capture_msvc_environment(compiler.vcvars)
        extra_variables = dict(msvc_env.variables)
        extra_path_entries = list(msvc_env.path_entries)

    path_entries = [
        str(compiler.bin_dir),
        *extra_path_entries,
        str(constructor.parent),
    ]
    # 可扩展：不同语言 / 库可能需要额外运行目录。当前约定是库根目录下
    # 的 bin/ 存在就加入 PATH（Qt 套件就是这种布局）。
    # TODO: 可扩展：Linux/macOS 动态库运行时路径（LD_LIBRARY_PATH /
    # DYLD_LIBRARY_PATH）可在各语言适配器中补充。
    for library in libraries:
        bin_dir = os.path.join(library, "bin")
        if os.path.isdir(bin_dir):
            path_entries.append(bin_dir)
    path_entries = _dedupe(path_entries, _is_case_insensitive())

    path_value = os.pathsep.join(path_entries)
    libraries_value = os.pathsep.join(libraries)
    cmake_prefix_value = os.pathsep.join(libraries)
    variables = {
        "JCEVNS_KIT": kit.name,
        "JCEVNS_LANGUAGE": kit.language,
        "JCEVNS_HOME": str(compiler.root),
        "JCEVNS_COMPILER": str(compiler.executable),
        "JCEVNS_CONSTRUCTOR": str(constructor),
        "JCEVNS_LIBRARIES": libraries_value,
        "JCEVNS_PATH": path_value,
        "JCEVNS_CMAKE_PREFIX_PATH": cmake_prefix_value,
        "JCEVNS_EXTRA_ENV": os.pathsep.join(
            sorted(extra_variables, key=str.casefold)
        ),
    }
    return KitEnvironment(
        variables=variables,
        path_entries=tuple(path_entries),
        cmake_prefix_entries=tuple(libraries),
        extra_variables=extra_variables,
    )


def build_child_environment(
    kit_env: KitEnvironment,
    base: Mapping[str, str],
) -> dict[str, str]:
    """生成给子进程（shell / run）使用的完整环境。"""
    result = dict(base)

    result["PATH"] = merge_path_list(
        base.get("PATH"),
        base.get("JCEVNS_PATH"),
        kit_env.path_entries,
    )
    prefix = merge_path_list(
        base.get("CMAKE_PREFIX_PATH"),
        base.get("JCEVNS_CMAKE_PREFIX_PATH"),
        kit_env.cmake_prefix_entries,
    )
    if prefix:
        result["CMAKE_PREFIX_PATH"] = prefix
    else:
        result.pop("CMAKE_PREFIX_PATH", None)

    # MSVC 的额外变量（INCLUDE/LIB/LIBPATH 等）需要根据上一次 kit 的清单清理，
    # 否则从 MSVC 切回 MinGW 时旧值会残留。只清理当前 kit 不提供的旧条目。
    old_extra = split_path_list(base.get("JCEVNS_EXTRA_ENV"))
    new_extra_keys = {key.casefold() for key in kit_env.extra_variables}
    fixed_keys = {key.casefold() for key in kit_env.variables}
    for name in old_extra:
        if name.casefold() in new_extra_keys or name.casefold() in fixed_keys:
            continue
        for existing in [key for key in result if key.casefold() == name.casefold()]:
            result.pop(existing, None)

    for name, value in kit_env.extra_variables.items():
        for existing in [key for key in result if key.casefold() == name.casefold()]:
            result.pop(existing, None)
        result[name] = value

    result.update(kit_env.variables)
    return result


def activation_overrides(
    kit_env: KitEnvironment,
    base: Mapping[str, str],
) -> dict[str, str | None]:
    """只取出 use 需要改动的变量；None 表示需要取消该变量。"""
    full = build_child_environment(kit_env, base)
    old_extra = split_path_list(base.get("JCEVNS_EXTRA_ENV"))
    new_extra_keys = {key.casefold() for key in kit_env.extra_variables}
    fixed_keys = {key.casefold() for key in kit_env.variables}
    removed = [
        name
        for name in old_extra
        if name.casefold() not in new_extra_keys
        and name.casefold() not in fixed_keys
    ]
    keys = [
        "PATH",
        "CMAKE_PREFIX_PATH",
        *kit_env.variables.keys(),
        *kit_env.extra_variables.keys(),
        *removed,
    ]
    overrides: dict[str, str | None] = {}
    seen: set[str] = set()
    for key in keys:
        folded = key.casefold()
        if folded in seen:
            continue
        seen.add(folded)
        overrides[key] = full.get(key)
    return overrides


def _powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def render_powershell_activation(
    overrides: Mapping[str, str | None],
    messages: Sequence[str] = (),
) -> str:
    """生成 PowerShell 5.1 / PowerShell 7 都能执行的赋值代码。

    messages 会变成 Write-Output 语句。这样在 shell 集成里，成功提示
    仍由被 eval 的脚本正常输出，不会以 stderr 的红色错误样式出现。
    """
    lines = ["# jcevns-eval"]
    for key, value in overrides.items():
        if value is None:
            lines.append(f"Remove-Item Env:{key} -ErrorAction SilentlyContinue")
        else:
            lines.append(f"$env:{key} = {_powershell_quote(value)}")
    for message in messages:
        lines.append(f"Write-Output {_powershell_quote(message)}")
    return "\n".join(lines) + "\n"


def render_posix_activation(
    overrides: Mapping[str, str | None],
    messages: Sequence[str] = (),
) -> str:
    """生成 bash / zsh 都能执行的 export 代码；messages 用 printf 输出。"""
    lines = ["# jcevns-eval"]
    for key, value in overrides.items():
        if value is None:
            lines.append(f"unset {key}")
        else:
            lines.append(f"export {key}={shlex.quote(value)}")
    for message in messages:
        lines.append(f"printf '%s\\n' {shlex.quote(message)}")
    return "\n".join(lines) + "\n"


def render_posix_global_script(kit_env: KitEnvironment) -> str:
    """生成 Linux/macOS 上由 shell 启动文件加载的 global 环境脚本。

    脚本不是简单写死 PATH：每次新开 shell 时，它先把上一个 kit 注入
    PATH / CMAKE_PREFIX_PATH 的条目删掉，再放入当前 kit 的条目，避免
    启动文件反复累积路径。

    # TODO: 可扩展：fish 等其他 shell 需要单独的实现（语法与 POSIX 不兼容）。
    # TODO: 可扩展：Linux/macOS 的库运行时路径（LD_LIBRARY_PATH /
    # DYLD_LIBRARY_PATH）可以在语言适配器中按 kit 追加。
    """
    variables = kit_env.variables
    path_value = ":".join(kit_env.path_entries)
    prefix_value = ":".join(kit_env.cmake_prefix_entries)

    def export(name: str, value: str) -> str:
        return f"export {name}={shlex.quote(value)}"

    lines: list[str] = [
        "# 由 jcevns global 自动生成；要切换全局 kit，请重新运行 jcevns global <kit>。",
        "# 请勿手动编辑本文件。",
        export("JCEVNS_KIT", variables["JCEVNS_KIT"]),
        export("JCEVNS_LANGUAGE", variables["JCEVNS_LANGUAGE"]),
        export("JCEVNS_HOME", variables["JCEVNS_HOME"]),
        export("JCEVNS_COMPILER", variables["JCEVNS_COMPILER"]),
        export("JCEVNS_CONSTRUCTOR", variables["JCEVNS_CONSTRUCTOR"]),
        export("JCEVNS_LIBRARIES", variables["JCEVNS_LIBRARIES"]),
        # 先记住旧注入值，下面清完 PATH 后再覆盖 JCEVNS_PATH。
        '__jcevns_old_path=":${JCEVNS_PATH-}:"',
        '__jcevns_old_prefix=":${JCEVNS_CMAKE_PREFIX_PATH-}:"',
        export("JCEVNS_PATH", path_value),
        export("JCEVNS_CMAKE_PREFIX_PATH", prefix_value),
        "",
        "# 从冒号分隔的列表中删掉旧 kit 注入的目录；结果留在 __jcevns_out。",
        "__jcevns_filter() {",
        '    __jcevns_in="$1"',
        '    __jcevns_drop="$2"',
        '    __jcevns_out=""',
        "    __jcevns_first=1",
        '    while [ -n "$__jcevns_in" ]; do',
        '        case "$__jcevns_in" in',
        '            *:*) __jcevns_item="${__jcevns_in%%:*}"; __jcevns_in="${__jcevns_in#*:}" ;;',
        '            *) __jcevns_item="$__jcevns_in"; __jcevns_in="" ;;',
        "        esac",
        "        __jcevns_keep=1",
        '        __jcevns_scan="$__jcevns_drop"',
        '        while [ -n "$__jcevns_scan" ]; do',
        '            case "$__jcevns_scan" in',
        '                *:*) __jcevns_old="${__jcevns_scan%%:*}"; __jcevns_scan="${__jcevns_scan#*:}" ;;',
        '                *) __jcevns_old="$__jcevns_scan"; __jcevns_scan="" ;;',
        "            esac",
        '            if [ -n "$__jcevns_item" ] && [ "$__jcevns_item" = "$__jcevns_old" ]; then',
        "                __jcevns_keep=0",
        "                break",
        "            fi",
        "        done",
        '        if [ "$__jcevns_keep" = 1 ]; then',
        '            if [ "$__jcevns_first" = 1 ]; then',
        '                __jcevns_out="$__jcevns_item"',
        "                __jcevns_first=0",
        "            else",
        '                __jcevns_out="$__jcevns_out:$__jcevns_item"',
        "            fi",
        "        fi",
        "    done",
        "}",
        "",
        '__jcevns_filter "${PATH-}" "$__jcevns_old_path"',
        'if [ -n "$__jcevns_out" ]; then',
        '    PATH="$JCEVNS_PATH:$__jcevns_out"',
        "else",
        '    PATH="$JCEVNS_PATH"',
        "fi",
        "export PATH",
        "",
        '__jcevns_filter "${CMAKE_PREFIX_PATH-}" "$__jcevns_old_prefix"',
        'if [ -n "$JCEVNS_CMAKE_PREFIX_PATH" ]; then',
        '    if [ -n "$__jcevns_out" ]; then',
        '        CMAKE_PREFIX_PATH="$JCEVNS_CMAKE_PREFIX_PATH:$__jcevns_out"',
        "    else",
        '        CMAKE_PREFIX_PATH="$JCEVNS_CMAKE_PREFIX_PATH"',
        "    fi",
        'elif [ -n "$__jcevns_out" ]; then',
        '    CMAKE_PREFIX_PATH="$__jcevns_out"',
        "else",
        "    unset CMAKE_PREFIX_PATH",
        "fi",
        "export CMAKE_PREFIX_PATH",
        "",
        "unset __jcevns_old_path __jcevns_old_prefix __jcevns_in __jcevns_drop __jcevns_out",
        "unset __jcevns_first __jcevns_item __jcevns_scan __jcevns_old __jcevns_keep",
        "unset -f __jcevns_filter",
    ]
    return "\n".join(lines) + "\n"
