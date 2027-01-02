"""语言适配器产出的环境描述，以及 PATH / 列表合并的公共工具。

这里不包含任何具体语言的知识；C/C++ 的适配器负责生成 KitEnvironment。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Iterable, Sequence


@dataclass(frozen=True)
class TrackedList:
    """一个需要“删旧加新”的官方环境变量。

    tracker_name 是 Jcevns 自己保存“本语言注入过哪些条目”的变量；不同语言
    各有自己的 tracker，所以切换一种语言不会删除另一种语言的条目。
    """

    env_name: str
    tracker_name: str
    entries: tuple[str, ...]


@dataclass(frozen=True)
class KitEnvironment:
    """一套 kit 对应的环境描述。"""

    language: str
    variables: dict[str, str]
    path_entries: tuple[str, ...]
    path_variable: str
    extra_variables: dict[str, str] = field(default_factory=dict)
    extra_env_variable: str = ""
    tracked_lists: tuple[TrackedList, ...] = ()
    managed_variables: tuple[str, ...] = ()


def is_case_insensitive() -> bool:
    return os.name == "nt"


def dedupe_entries(entries: Iterable[str], case_insensitive: bool) -> list[str]:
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

    每次切换都先删掉同一种语言上一个 kit 注入的目录，避免来回切换后
    PATH 越堆越长；其它语言的条目不在 old_injected 里，因此会被保留。
    """
    separator = sep or os.pathsep
    ci = is_case_insensitive() if case_insensitive is None else case_insensitive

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

    merged = dedupe_entries([*new_entries, *kept], ci)
    return separator.join(merged)
