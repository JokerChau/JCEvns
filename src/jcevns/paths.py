"""项目内通用的路径、名称与配置目录约定。"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .errors import JcevnsError

# kit 名称要同时用作 JSON 键和 CMake 预设名的一部分，因此只接受
# 字母（含中文等 Unicode 字母）、数字、下划线、点、连字符和加号。
# 不允许空格、路径分隔符和以符号开头，避免不同平台/工具解析出歧义。
_KIT_NAME_RE = re.compile(r"^[\w][\w.+-]*$", re.UNICODE)
_MAX_KIT_NAME_LENGTH = 64


def validate_kit_name(name: str) -> str:
    """校验并返回 kit 名称；不合法时抛出 JcevnsError。"""
    if not isinstance(name, str) or not name:
        raise JcevnsError("kit 名称不能为空")
    if len(name) > _MAX_KIT_NAME_LENGTH:
        raise JcevnsError(f"kit 名称过长（最多 {_MAX_KIT_NAME_LENGTH} 个字符）")
    if not _KIT_NAME_RE.match(name):
        raise JcevnsError(
            "kit 名称不合法：只能由字母、数字、下划线、点、连字符和加号组成，"
            "不能以符号开头，不能包含空格或路径分隔符"
        )
    return name


def to_absolute_path(value: str) -> Path:
    """把用户输入的路径规范成绝对路径。

    只展开 `~`（跨平台）；是否跟随符号链接、如何识别工具链由调用方决定。
    相对路径按当前工作目录解析。
    """
    if not isinstance(value, str) or not value:
        raise JcevnsError("路径不能为空")
    expanded = Path(os.path.expanduser(value))
    if not expanded.is_absolute():
        expanded = Path.cwd() / expanded
    return Path(os.path.normpath(os.fspath(expanded)))


def config_dir() -> Path:
    """返回 Jcevns 的用户配置目录，可用 JCEVNS_CONFIG_DIR 覆盖。

    - Windows: %APPDATA%\\JCEvns
    - macOS:   ~/Library/Application Support/JCEvns
    - 其他类 Unix: $XDG_CONFIG_HOME/jcevns 或 ~/.config/jcevns
    """
    override = os.environ.get("JCEVNS_CONFIG_DIR")
    if override:
        return Path(os.path.expanduser(override))

    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "JCEvns"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "JCEvns"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "jcevns"


def config_file() -> Path:
    """配置文件路径：配置目录下的 config.json。"""
    return config_dir() / "config.json"

