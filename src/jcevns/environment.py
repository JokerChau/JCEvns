"""把 kit 配置换算成环境变量，并生成不同 shell 的生效代码。"""

from __future__ import annotations

import os
import shlex
from typing import Mapping, Sequence

from .adapters import get_adapter
from .env_spec import (
    KitEnvironment,
    TrackedList,
    dedupe_entries,
    is_case_insensitive,
    merge_path_list,
    split_path_list,
)
from .errors import JcevnsError
from .models import Kit

__all__ = [
    "KitEnvironment",
    "TrackedList",
    "activation_overrides",
    "build_child_environment",
    "build_kit_environment",
    "dedupe_entries",
    "is_case_insensitive",
    "merge_path_list",
    "render_posix_activation",
    "render_posix_global_script",
    "render_powershell_activation",
    "split_path_list",
]


def build_kit_environment(kit: Kit) -> KitEnvironment:
    """交给 kit 所属语言的适配器校验并算出环境描述。"""
    adapter = get_adapter(kit.language)
    if adapter is None:
        raise JcevnsError(f"kit “{kit.name}” 使用了无法识别的语言：{kit.language}")
    return adapter.build_environment(kit)


def build_child_environment(
    kit_env: KitEnvironment,
    base: Mapping[str, str],
) -> dict[str, str]:
    """生成给子进程（shell / run）使用的完整环境。

    只清理和替换当前语言自己的 tracker；其它语言注入的变量、PATH 和
    CMAKE_PREFIX_PATH 条目都保留，因此多种语言可以同时在子进程环境里生效。
    """
    result = dict(base)

    result["PATH"] = merge_path_list(
        base.get("PATH"),
        base.get(kit_env.path_variable),
        kit_env.path_entries,
    )
    for tracked in kit_env.tracked_lists:
        merged = merge_path_list(
            base.get(tracked.env_name),
            base.get(tracked.tracker_name),
            tracked.entries,
        )
        if merged:
            result[tracked.env_name] = merged
        else:
            for existing in [
                key for key in result if key.casefold() == tracked.env_name.casefold()
            ]:
                result.pop(existing, None)

    # MSVC 的额外变量（INCLUDE/LIB/LIBPATH 等）需要根据当前语言上一次 kit 的
    # 清单清理，否则从 MSVC 切回 MinGW 时旧值会残留。其它语言的清单不动。
    old_extra = split_path_list(base.get(kit_env.extra_env_variable))
    new_extra_keys = {key.casefold() for key in kit_env.extra_variables}
    fixed_keys = {key.casefold() for key in kit_env.managed_variables}
    for name in old_extra:
        if name.casefold() in new_extra_keys or name.casefold() in fixed_keys:
            continue
        for existing in [
            key for key in result if key.casefold() == name.casefold()
        ]:
            result.pop(existing, None)

    for name, value in kit_env.extra_variables.items():
        for existing in [
            key for key in result if key.casefold() == name.casefold()
        ]:
            result.pop(existing, None)
        result[name] = value

    for name in kit_env.managed_variables:
        if name in kit_env.variables:
            continue
        for existing in [
            key for key in result if key.casefold() == name.casefold()
        ]:
            result.pop(existing, None)

    result.update(kit_env.variables)
    return result


def activation_overrides(
    kit_env: KitEnvironment,
    base: Mapping[str, str],
) -> dict[str, str | None]:
    """只取出 use 需要改动的变量；None 表示需要取消该变量。"""
    full = build_child_environment(kit_env, base)
    old_extra = split_path_list(base.get(kit_env.extra_env_variable))
    new_extra_keys = {key.casefold() for key in kit_env.extra_variables}
    fixed_keys = {key.casefold() for key in kit_env.managed_variables}
    removed = [
        name
        for name in old_extra
        if name.casefold() not in new_extra_keys
        and name.casefold() not in fixed_keys
    ]
    keys = [
        "PATH",
        *[tracked.env_name for tracked in kit_env.tracked_lists],
        *kit_env.managed_variables,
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

    每种语言有自己的脚本和 tracker：每次新开 shell 时，先把本语言上一个
    kit 注入的条目从 PATH / CMAKE_PREFIX_PATH 删掉，再放入当前 kit 的条目；
    其它语言注入的条目保持不变。

    # TODO: 可扩展：fish 等其他 shell 需要单独的实现（语法与 POSIX 不兼容）。
    # TODO: 可扩展：Linux/macOS 的库运行时路径（LD_LIBRARY_PATH /
    # DYLD_LIBRARY_PATH）可以在语言适配器中按 kit 追加。
    """
    lines: list[str] = [
        "# 由 jcevns global 自动生成；要切换全局 kit，请重新运行 jcevns global <语言> <kit>。",
        "# 请勿手动编辑本文件。",
    ]
    old_names = ["__jcevns_old_path"]
    lines.append(
        f'__jcevns_old_path=":${{{kit_env.path_variable}-}}:"'
    )
    for index, tracked in enumerate(kit_env.tracked_lists):
        old_name = f"__jcevns_old_tracked_{index}"
        old_names.append(old_name)
        lines.append(f'{old_name}=":${{{tracked.tracker_name}-}}:"')

    for key, value in kit_env.variables.items():
        lines.append(f"export {key}={shlex.quote(value)}")

    lines += [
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
        f'    PATH="${kit_env.path_variable}:$__jcevns_out"',
        "else",
        f'    PATH="${kit_env.path_variable}"',
        "fi",
        "export PATH",
        "",
    ]

    for index, tracked in enumerate(kit_env.tracked_lists):
        old_name = f"__jcevns_old_tracked_{index}"
        env_name = tracked.env_name
        tracker = tracked.tracker_name
        lines += [
            f'__jcevns_filter "${{{env_name}-}}" "${old_name}"',
            f'if [ -n "${tracker}" ]; then',
            '    if [ -n "$__jcevns_out" ]; then',
            f'        {env_name}="${tracker}:$__jcevns_out"',
            "    else",
            f'        {env_name}="${tracker}"',
            "    fi",
            f"    export {env_name}",
            'elif [ -n "$__jcevns_out" ]; then',
            f'    {env_name}="$__jcevns_out"',
            f"    export {env_name}",
            "else",
            f"    unset {env_name}",
            "fi",
            "",
        ]

    lines.append(
        "unset " + " ".join(
            [
                *old_names,
                "__jcevns_in",
                "__jcevns_drop",
                "__jcevns_out",
                "__jcevns_first",
                "__jcevns_item",
                "__jcevns_scan",
                "__jcevns_old",
                "__jcevns_keep",
            ]
        )
    )
    lines.append("unset -f __jcevns_filter")
    return "\n".join(lines) + "\n"
