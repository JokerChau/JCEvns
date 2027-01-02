"""global 命令：把 kit 的环境写入用户级持久配置。

- Windows：写 HKCU\\Environment（用户环境变量），并广播设置变更。
  PATH 中只加入一次 `%JCEVNS_PATH%`，以后切 kit 只改 JCEVNS_PATH 等
  变量的值，用户 PATH 本身不需要变。
- Linux / macOS：写配置目录下的 global.sh，并在当前登录 shell 的
  启动文件里维护一段受管区块，区块只负责 source global.sh。

`global --clear` 负责撤回上述写入：Windows 删除受管变量、PATH 占位与
注入的 CMAKE_PREFIX_PATH 条目；Linux / macOS 删除 global.sh 和启动文件
里的受管区块。配置里的 kit 不受影响。
"""

from __future__ import annotations

import os
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .environment import KitEnvironment, merge_path_list, render_posix_global_script
from .errors import JcevnsError
from .paths import config_dir

_RC_START = "# >>> JCEVNS >>>"
_RC_END = "# <<< JCEVNS <<<"

# Windows 注册表值类型（避免在非 Windows 上 import winreg）。
_REG_SZ = 1
_REG_EXPAND_SZ = 2

# 由 global 写入 / 清理的用户级变量名。故意不按 JCEVNS_* 前缀匹配，
# 以免误删用户自己可能设置的 JCEVNS_CONFIG_DIR 等变量。
_MANAGED_VARIABLES = (
    "JCEVNS_KIT",
    "JCEVNS_LANGUAGE",
    "JCEVNS_HOME",
    "JCEVNS_COMPILER",
    "JCEVNS_CONSTRUCTOR",
    "JCEVNS_LIBRARIES",
    "JCEVNS_PATH",
    "JCEVNS_CMAKE_PREFIX_PATH",
    "JCEVNS_EXTRA_ENV",
)


@dataclass(frozen=True)
class GlobalResult:
    platform: str
    written: tuple[str, ...] = ()
    script_path: Path | None = None
    startup_file: Path | None = None


@dataclass(frozen=True)
class GlobalCleanupResult:
    """`global --clear` 的结果。"""

    platform: str
    removed_variables: tuple[str, ...] = ()
    path_cleaned: bool = False
    cmake_prefix_cleaned: bool = False
    script_path: Path | None = None
    script_removed: bool = False
    startup_files: tuple[Path, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(
            self.removed_variables
            or self.path_cleaned
            or self.cmake_prefix_cleaned
            or self.script_removed
            or self.startup_files
        )


def _find_value_name(values: Mapping[str, tuple[str, int]], wanted: str) -> str | None:
    key = wanted.casefold()
    for name in values:
        if name.casefold() == key:
            return name
    return None


def plan_windows_global(
    values: Mapping[str, tuple[str, int]],
    kit_env: KitEnvironment,
) -> tuple[dict[str, tuple[str, int]], set[str]]:
    """计算需要写入 / 删除的用户环境变量，不接触真实注册表。

    values 是 {变量名: (字符串值, 注册表类型)} 的当前快照。
    返回 (要写入的 {变量名: (值, 类型)}, 要删除的变量名集合)。
    """
    writes: dict[str, tuple[str, int]] = {}
    deletes: set[str] = set()

    # 1) 普通 JCEVNS_* 变量。保留原变量名大小写，值用 REG_SZ。
    for key, value in kit_env.variables.items():
        existing_name = _find_value_name(values, key)
        writes[existing_name or key] = (value, _REG_SZ)

    # 1b) MSVC 额外变量（INCLUDE/LIB/LIBPATH 等）。
    #     上一个 kit 注入、而这个 kit 不再提供的变量要在写入后删除，
    #     否则从 MSVC 切回 MinGW 时旧值会留在用户环境里。
    old_extra_name = _find_value_name(values, "JCEVNS_EXTRA_ENV")
    old_extra = (
        [name for name in values[old_extra_name][0].split(";") if name]
        if old_extra_name
        else []
    )
    new_extra_keys = {key.casefold() for key in kit_env.extra_variables}
    fixed_keys = {key.casefold() for key in kit_env.variables}
    for key, value in kit_env.extra_variables.items():
        existing_name = _find_value_name(values, key)
        if existing_name and values[existing_name][1] in (_REG_SZ, _REG_EXPAND_SZ):
            typ = values[existing_name][1]
        else:
            typ = _REG_SZ
        writes[existing_name or key] = (value, typ)
    for name in old_extra:
        if name.casefold() in new_extra_keys or name.casefold() in fixed_keys:
            continue
        existing_name = _find_value_name(values, name)
        if existing_name:
            deletes.add(existing_name)

    # 2) PATH：确保且仅确保出现一次 %JCEVNS_PATH%。
    #    类型必须是 REG_EXPAND_SZ，Windows 才会在创建新进程时展开变量。
    path_name = _find_value_name(values, "Path")
    current_path = values[path_name][0] if path_name else ""
    path_entries = current_path.split(";") if current_path else []
    placeholder = "%JCEVNS_PATH%"
    if not any(entry.casefold() == placeholder.casefold() for entry in path_entries):
        path_entries.insert(0, placeholder)
    writes[path_name or "Path"] = (";".join(path_entries), _REG_EXPAND_SZ)

    # 3) CMAKE_PREFIX_PATH：先把上一个 kit 注入的库目录去掉，再加新的。
    #    这是“官方变量”，只保留用户原本的其它条目，避免反复切换时累积。
    prefix_name = _find_value_name(values, "CMAKE_PREFIX_PATH")
    current_prefix = values[prefix_name][0] if prefix_name else ""
    old_name = _find_value_name(values, "JCEVNS_CMAKE_PREFIX_PATH")
    old_injected = values[old_name][0] if old_name else ""
    merged_prefix = merge_path_list(
        current_prefix,
        old_injected,
        kit_env.cmake_prefix_entries,
        sep=";",
        case_insensitive=True,
    )
    if merged_prefix:
        if prefix_name and values[prefix_name][1] in (_REG_SZ, _REG_EXPAND_SZ):
            prefix_type = values[prefix_name][1]
        else:
            prefix_type = _REG_SZ
        writes[prefix_name or "CMAKE_PREFIX_PATH"] = (merged_prefix, prefix_type)
    elif prefix_name:
        deletes.add(prefix_name)

    return writes, deletes


def plan_windows_global_cleanup(
    values: Mapping[str, tuple[str, int]],
) -> tuple[dict[str, tuple[str, int]], set[str]]:
    """计算 `global --clear` 要改回 / 删除的用户环境变量。

    只处理 jcevns 自己写入的内容：受管 JCEVNS_* 变量、按
    JCEVNS_EXTRA_ENV 清单记录的 MSVC 额外变量、Path 中的 %JCEVNS_PATH%
    占位，以及 CMAKE_PREFIX_PATH 中由上一个 kit 注入的目录。
    """
    writes: dict[str, tuple[str, int]] = {}
    deletes: set[str] = set()

    # 受管的 JCEVNS_* 变量：只删固定名单，不按前缀误删用户变量。
    for name in _MANAGED_VARIABLES:
        existing_name = _find_value_name(values, name)
        if existing_name:
            deletes.add(existing_name)

    # MSVC 额外变量：按上一次 global 写下的名单删除。
    extra_name = _find_value_name(values, "JCEVNS_EXTRA_ENV")
    extra_names = (
        [item for item in values[extra_name][0].split(";") if item]
        if extra_name
        else []
    )
    for name in extra_names:
        folded = name.casefold()
        if folded in ("path", "cmake_prefix_path"):
            # 防止被篡改的名单误删这两项特殊变量。
            continue
        existing_name = _find_value_name(values, name)
        if existing_name:
            deletes.add(existing_name)

    # PATH：只去掉 %JCEVNS_PATH% 占位，保留用户原有目录和顺序。
    path_name = _find_value_name(values, "Path")
    if path_name:
        current_path = values[path_name][0]
        entries = current_path.split(";") if current_path else []
        kept = [
            entry for entry in entries if entry.casefold() != "%jcevns_path%"
        ]
        if len(kept) != len(entries):
            writes[path_name] = (";".join(kept), _REG_EXPAND_SZ)

    # CMAKE_PREFIX_PATH：去掉上一个 kit 注入的目录，保留用户条目。
    prefix_name = _find_value_name(values, "CMAKE_PREFIX_PATH")
    injected_name = _find_value_name(values, "JCEVNS_CMAKE_PREFIX_PATH")
    if prefix_name and injected_name:
        injected = {
            entry.casefold()
            for entry in values[injected_name][0].split(";")
            if entry
        }
        current_prefix = values[prefix_name][0]
        kept_prefix = [
            entry
            for entry in (current_prefix.split(";") if current_prefix else [])
            if entry and entry.casefold() not in injected
        ]
        if kept_prefix:
            new_value = ";".join(kept_prefix)
            if new_value != current_prefix:
                typ = (
                    values[prefix_name][1]
                    if values[prefix_name][1] in (_REG_SZ, _REG_EXPAND_SZ)
                    else _REG_SZ
                )
                writes[prefix_name] = (new_value, typ)
        else:
            deletes.add(prefix_name)

    return writes, deletes


def _read_windows_environment() -> dict[str, tuple[str, int]]:
    import winreg

    values: dict[str, tuple[str, int]] = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ) as key:
        index = 0
        while True:
            try:
                name, value, typ = winreg.EnumValue(key, index)
            except OSError:
                break
            values[name] = (value, typ)
            index += 1
    return values


def _broadcast_environment_change() -> None:
    """通知资源管理器等：用户环境变量变了。失败不影响写入结果。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        HWND_BROADCAST = 0xFFFF
        WM_SETTINGCHANGE = 0x001A
        SMTO_ABORTIFHUNG = 0x0002
        result = ctypes.c_size_t()
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST,
            WM_SETTINGCHANGE,
            0,
            "Environment",
            SMTO_ABORTIFHUNG,
            5000,
            ctypes.byref(result),
        )
    except Exception:
        # 广播只是让已打开的程序尽快刷新；新进程始终会读取最新注册表。
        pass


def apply_windows_global(kit_env: KitEnvironment) -> GlobalResult:
    """写入当前用户的 HKCU\\Environment。"""
    if os.name != "nt":
        raise JcevnsError("当前系统不是 Windows")
    import winreg

    values = _read_windows_environment()
    writes, deletes = plan_windows_global(values, kit_env)

    access = winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, access) as key:
        try:
            for name, (value, typ) in writes.items():
                winreg.SetValueEx(key, name, 0, typ, value)
            for name in deletes:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        except OSError as exc:
            raise JcevnsError(f"写入用户环境变量失败：{exc}") from exc

    _broadcast_environment_change()
    return GlobalResult(
        platform="windows",
        written=tuple(sorted(writes.keys())),
    )


def clear_windows_global() -> GlobalCleanupResult:
    """撤回 `global` 写到 HKCU\\Environment 的受管内容。"""
    if os.name != "nt":
        raise JcevnsError("当前系统不是 Windows")
    import winreg

    values = _read_windows_environment()
    writes, deletes = plan_windows_global_cleanup(values)

    access = winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, access) as key:
        try:
            for name, (value, typ) in writes.items():
                winreg.SetValueEx(key, name, 0, typ, value)
            for name in deletes:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        except OSError as exc:
            raise JcevnsError(f"清理用户环境变量失败：{exc}") from exc

    if writes or deletes:
        _broadcast_environment_change()

    changed_prefix = any(
        name.casefold() == "cmake_prefix_path" for name in writes
    ) or any(name.casefold() == "cmake_prefix_path" for name in deletes)
    return GlobalCleanupResult(
        platform="windows",
        removed_variables=tuple(sorted(deletes, key=str.casefold)),
        path_cleaned=any(name.casefold() == "path" for name in writes),
        cmake_prefix_cleaned=changed_prefix,
    )


def update_managed_block(text: str, block: str) -> str:
    """在文本中替换或追加一段由 JCEVNS 标记包裹的区块。"""
    start_index = text.find(_RC_START)
    end_index = text.find(_RC_END)
    if start_index == -1 and end_index == -1:
        if text and not text.endswith("\n"):
            text += "\n"
        if text:
            text += "\n"
        return text + block + "\n"
    if start_index == -1 or end_index == -1 or end_index < start_index:
        raise JcevnsError("shell 启动文件中的 JCEVNS 标记不完整，请先手动修复")

    end_of_block = end_index + len(_RC_END)
    return text[:start_index] + block + text[end_of_block:]


def remove_managed_block(text: str) -> tuple[str, bool]:
    """移除启动文件里的受管区块；返回 (新内容, 是否改动)。

    只删两个标记之间的区块和写入时附带的分隔空行，不碰用户前后的内容。
    """
    start_index = text.find(_RC_START)
    end_index = text.find(_RC_END)
    if start_index == -1 and end_index == -1:
        return text, False
    if start_index == -1 or end_index == -1 or end_index < start_index:
        raise JcevnsError("shell 启动文件中的 JCEVNS 标记不完整，请先手动修复")

    end_of_block = end_index + len(_RC_END)
    before = text[:start_index]
    after = text[end_of_block:]
    # update_managed_block 在区块前加一个空行作为分隔，在区块后补一个换行。
    if before.endswith("\n\n"):
        before = before[:-1]
    if after.startswith("\r\n"):
        after = after[2:]
    elif after.startswith("\n"):
        after = after[1:]
    combined = before + after
    if combined and not combined.endswith("\n"):
        combined += "\n"
    return combined, True


def make_managed_block(script_path: Path) -> str:
    """生成启动文件里的受管区块。"""
    quoted = shlex.quote(str(script_path))
    return "\n".join(
        [
            _RC_START,
            f"if [ -f {quoted} ]; then",
            f"    . {quoted}",
            "fi",
            _RC_END,
        ]
    )


def posix_rc_path(
    home: Path,
    shell_name: str,
    platform_name: str | None = None,
) -> Path:
    """根据 shell 和平台选择要写入的启动文件。

    # TODO: 可扩展：fish 等非 POSIX shell 需要单独的启动文件与语法。
    # TODO: 可扩展：Linux/macOS 上用 PowerShell 持久化 global（需要单独的
    # profile 路径与 PowerShell 语法），目前只写 bash/zsh 启动文件。
    """
    normalized = shell_name.strip().lower()
    if normalized == "zsh":
        return home / ".zshrc"
    if normalized == "bash":
        platform = platform_name or sys.platform
        if platform == "darwin":
            # macOS 的 Terminal 默认启动 login shell，bash 读的是下面这些文件。
            for name in (".bash_profile", ".bash_login", ".profile"):
                candidate = home / name
                if candidate.exists():
                    return candidate
            return home / ".bash_profile"
        return home / ".bashrc"
    raise JcevnsError(
        f"尚未支持自动写入 {shell_name or '当前 shell'} 的启动文件；"
        "目前 Linux/macOS 的 global 支持 bash 和 zsh，仍可用 use / shell / run"
    )


def _atomic_write_text(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise JcevnsError(f"创建目录失败：{path.parent}（{exc}）") from exc
    temp_path = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    try:
        temp_path.write_text(text, encoding="utf-8")
        os.replace(temp_path, path)
    except OSError as exc:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise JcevnsError(f"写入文件失败：{path}（{exc}）") from exc


def apply_posix_global(
    kit_env: KitEnvironment,
    *,
    home: Path | None = None,
    shell_name: str | None = None,
    platform_name: str | None = None,
    rc_file: Path | None = None,
) -> GlobalResult:
    """写入 global.sh，并在 shell 启动文件里维护 source 区块。"""
    home_dir = home or Path.home()
    platform = platform_name or sys.platform
    script_path = config_dir() / "global.sh"
    script_text = render_posix_global_script(kit_env)
    _atomic_write_text(script_path, script_text)

    if rc_file is None:
        if shell_name is None:
            env_shell = os.environ.get("SHELL")
            shell_name = Path(env_shell).name if env_shell else ("zsh" if platform == "darwin" else "bash")
        rc_file = posix_rc_path(home_dir, shell_name, platform)

    try:
        existing = rc_file.read_text(encoding="utf-8") if rc_file.exists() else ""
    except OSError as exc:
        raise JcevnsError(f"读取 shell 启动文件失败：{rc_file}（{exc}）") from exc
    except UnicodeDecodeError as exc:
        raise JcevnsError(
            f"shell 启动文件不是 UTF-8 编码，未修改：{rc_file}（{exc}）"
        ) from exc

    block = make_managed_block(script_path)
    updated = update_managed_block(existing, block)
    _atomic_write_text(rc_file, updated)
    return GlobalResult(
        platform="posix",
        script_path=script_path,
        startup_file=rc_file,
    )


def clear_posix_global(home: Path | None = None) -> GlobalCleanupResult:
    """删除 global.sh，并从已写入的 bash/zsh 启动文件移除受管区块。"""
    home_dir = home or Path.home()
    script_path = config_dir() / "global.sh"
    startup_files: list[Path] = []

    # global 只会写这些标准启动文件；逐个检查，避免依赖当前 bash/zsh 环境。
    for name in (".bashrc", ".bash_profile", ".bash_login", ".profile", ".zshrc"):
        rc_file = home_dir / name
        if not rc_file.is_file():
            continue
        try:
            text = rc_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise JcevnsError(f"读取 shell 启动文件失败：{rc_file}（{exc}）") from exc
        except UnicodeDecodeError as exc:
            raise JcevnsError(
                f"shell 启动文件不是 UTF-8 编码，未修改：{rc_file}（{exc}）"
            ) from exc
        updated, changed = remove_managed_block(text)
        if changed:
            _atomic_write_text(rc_file, updated)
            startup_files.append(rc_file)

    script_removed = False
    if script_path.exists():
        try:
            script_path.unlink()
            script_removed = True
        except OSError as exc:
            raise JcevnsError(f"删除全局环境文件失败：{script_path}（{exc}）") from exc

    return GlobalCleanupResult(
        platform="posix",
        script_path=script_path,
        script_removed=script_removed,
        startup_files=tuple(startup_files),
    )


def apply_global(kit_env: KitEnvironment) -> GlobalResult:
    if os.name == "nt":
        return apply_windows_global(kit_env)
    return apply_posix_global(kit_env)


def clear_global() -> GlobalCleanupResult:
    if os.name == "nt":
        return clear_windows_global()
    return clear_posix_global()
