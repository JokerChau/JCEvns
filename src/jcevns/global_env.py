"""global 命令：把 kit 的环境写入用户级持久配置。

- Windows：写 HKCU\\Environment（用户环境变量），并广播设置变更。
  每种语言有自己的 PATH 占位符（%JCEVNS_CPP_PATH% 之类）和变量组，
  所以 C 与 Cpp 的全局环境可以同时存在。
- Linux / macOS：每种语言写配置目录下自己的 global-<lang>.sh，并在当前
  登录 shell 的启动文件里维护一段该语言专用的受管区块。
- global --clear [--language LANG] 可以清理指定语言或全部语言的持久环境。
"""

from __future__ import annotations

import os
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

from .adapters import iter_adapters, require_adapter
from .env_spec import KitEnvironment, merge_path_list
from .environment import render_posix_global_script
from .errors import JcevnsError
from .languages import get_language
from .paths import config_dir

_REG_SZ = 1
_REG_EXPAND_SZ = 2

_RC_FILES = (".bashrc", ".bash_profile", ".bash_login", ".profile", ".zshrc")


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
    languages: tuple[str, ...] = ()
    removed_variables: tuple[str, ...] = ()
    path_cleaned: bool = False
    tracked_env_cleaned: tuple[str, ...] = ()
    scripts_removed: tuple[Path, ...] = ()
    startup_files: tuple[Path, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(
            self.removed_variables
            or self.path_cleaned
            or self.tracked_env_cleaned
            or self.scripts_removed
            or self.startup_files
        )


def _find_value_name(values: Mapping[str, tuple[str, int]], wanted: str) -> str | None:
    key = wanted.casefold()
    for name in values:
        if name.casefold() == key:
            return name
    return None


def _target_adapters(language_codes: Sequence[str] | None):
    if language_codes is None:
        return list(iter_adapters())
    return [require_adapter(code) for code in language_codes]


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

    # 1) 本语言的全部受管 JCEVNS_<LANG>_* 变量。
    for key, value in kit_env.variables.items():
        existing_name = _find_value_name(values, key)
        writes[existing_name or key] = (value, _REG_SZ)

    # 1b) MSVC 额外变量（INCLUDE/LIB/LIBPATH 等）。只清理本语言上一次
    #     kit 注入、而这次不再提供的变量；其它语言的清单不动。
    old_extra_name = _find_value_name(values, kit_env.extra_env_variable)
    old_extra = (
        [name for name in values[old_extra_name][0].split(";") if name]
        if old_extra_name
        else []
    )
    new_extra_keys = {key.casefold() for key in kit_env.extra_variables}
    fixed_keys = {key.casefold() for key in kit_env.managed_variables}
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

    # 2) PATH：确保且仅确保出现一次本语言的占位符。
    path_name = _find_value_name(values, "Path")
    current_path = values[path_name][0] if path_name else ""
    path_entries = current_path.split(";") if current_path else []
    placeholder = f"%{kit_env.path_variable}%"
    if not any(entry.casefold() == placeholder.casefold() for entry in path_entries):
        path_entries.insert(0, placeholder)
    writes[path_name or "Path"] = (";".join(path_entries), _REG_EXPAND_SZ)

    # 3) 需要“删旧加新”的官方变量（目前是 CMAKE_PREFIX_PATH）。
    for tracked in kit_env.tracked_lists:
        env_name = tracked.env_name
        env_key = _find_value_name(values, env_name)
        current = values[env_key][0] if env_key else ""
        old_name = _find_value_name(values, tracked.tracker_name)
        old_injected = values[old_name][0] if old_name else ""
        merged = merge_path_list(
            current,
            old_injected,
            tracked.entries,
            sep=";",
            case_insensitive=True,
        )
        if merged:
            if env_key and values[env_key][1] in (_REG_SZ, _REG_EXPAND_SZ):
                typ = values[env_key][1]
            else:
                typ = _REG_SZ
            writes[env_key or env_name] = (merged, typ)
        elif env_key:
            deletes.add(env_key)

    return writes, deletes


def plan_windows_global_cleanup(
    values: Mapping[str, tuple[str, int]],
    language_codes: Sequence[str] | None = None,
) -> tuple[dict[str, tuple[str, int]], set[str]]:
    """计算 `global --clear` 要改回 / 删除的用户环境变量。

    language_codes 为 None 时清理所有已支持的语言；否则只清理指定语言的
    变量组、PATH 占位符和注入的官方变量条目。
    """
    adapters = _target_adapters(language_codes)
    writes: dict[str, tuple[str, int]] = {}
    deletes: set[str] = set()

    extra_names: set[str] = set()
    for adapter in adapters:
        for name in adapter.managed_variable_names():
            existing = _find_value_name(values, name)
            if existing:
                deletes.add(existing)
        extra_key = _find_value_name(values, adapter.extra_env_variable())
        if extra_key:
            for item in values[extra_key][0].split(";"):
                if item:
                    extra_names.add(item)
    for name in extra_names:
        if name.casefold() in ("path", "cmake_prefix_path"):
            # 防止被篡改的 JCEVNS_<LANG>_EXTRA_ENV 名单误删这两个特殊变量。
            continue
        existing = _find_value_name(values, name)
        if existing:
            deletes.add(existing)

    # 2) PATH：去掉本语言（或全部目标语言）的占位符。
    placeholders = {
        f"%{adapter.path_variable()}%".casefold() for adapter in adapters
    }
    path_name = _find_value_name(values, "Path")
    if path_name:
        current_path = values[path_name][0]
        entries = current_path.split(";") if current_path else []
        kept = [
            entry for entry in entries if entry.casefold() not in placeholders
        ]
        if len(kept) != len(entries):
            writes[path_name] = (";".join(kept), _REG_EXPAND_SZ)

    # 3) 官方变量：按目标语言 tracker 里记录的条目移除。
    tracked_injected: dict[str, set[str]] = {}
    for adapter in adapters:
        for env_name, tracker_name in adapter.tracked_variables():
            tracker_key = _find_value_name(values, tracker_name)
            if not tracker_key:
                continue
            injected = tracked_injected.setdefault(env_name, set())
            for entry in values[tracker_key][0].split(";"):
                if entry:
                    injected.add(entry.casefold())

    for env_name, injected in tracked_injected.items():
        env_key = _find_value_name(values, env_name)
        if not env_key:
            continue
        current = values[env_key][0]
        entries = current.split(";") if current else []
        kept = [
            entry
            for entry in entries
            if entry and entry.casefold() not in injected
        ]
        if len(kept) == len(entries):
            continue
        if kept:
            typ = (
                values[env_key][1]
                if values[env_key][1] in (_REG_SZ, _REG_EXPAND_SZ)
                else _REG_SZ
            )
            writes[env_key] = (";".join(kept), typ)
        else:
            deletes.add(env_key)

    return writes, deletes


def _read_windows_environment() -> dict[str, tuple[str, int]]:
    import winreg

    values: dict[str, tuple[str, int]] = {}
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ
    ) as key:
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


def clear_windows_global(
    language_codes: Sequence[str] | None = None,
) -> GlobalCleanupResult:
    """撤回 `global` 写到 HKCU\\Environment 的受管内容。"""
    if os.name != "nt":
        raise JcevnsError("当前系统不是 Windows")
    import winreg

    adapters = _target_adapters(language_codes)
    codes = tuple(adapter.language.code for adapter in adapters)
    values = _read_windows_environment()
    writes, deletes = plan_windows_global_cleanup(values, codes)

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

    changed_keys = {name.casefold() for name in writes} | {
        name.casefold() for name in deletes
    }
    tracked_names: list[str] = []
    for adapter in adapters:
        for env_name, _ in adapter.tracked_variables():
            if env_name not in tracked_names:
                tracked_names.append(env_name)
    tracked_cleaned = tuple(
        env_name
        for env_name in tracked_names
        if env_name.casefold() in changed_keys
    )
    return GlobalCleanupResult(
        platform="windows",
        languages=codes,
        removed_variables=tuple(sorted(deletes, key=str.casefold)),
        path_cleaned=any(name.casefold() == "path" for name in writes),
        tracked_env_cleaned=tracked_cleaned,
    )


def rc_markers(env_prefix: str) -> tuple[str, str]:
    return (
        f"# >>> JCEVNS {env_prefix} >>>",
        f"# <<< JCEVNS {env_prefix} <<<",
    )


def update_managed_block(text: str, block: str, env_prefix: str) -> str:
    """把启动文件里的本语言受管区块替换成 block，没有则追加。"""
    start_marker, end_marker = rc_markers(env_prefix)
    start_index = text.find(start_marker)
    end_index = text.find(end_marker)
    if start_index == -1 and end_index == -1:
        if text and not text.endswith("\n"):
            text += "\n"
        if text:
            text += "\n"
        return text + block + "\n"
    if start_index == -1 or end_index == -1 or end_index < start_index:
        raise JcevnsError("shell 启动文件中的 JCEVNS 标记不完整，请先手动修复")
    end_of_block = end_index + len(end_marker)
    return text[:start_index] + block + text[end_of_block:]


def remove_managed_block(text: str, env_prefix: str) -> tuple[str, bool]:
    """移除启动文件里本语言的受管区块；返回 (新内容, 是否改动)。

    只删两个标记之间的区块和写入时附带的分隔空行，不碰用户前后的内容，
    也不碰其它语言的受管区块。
    """
    start_marker, end_marker = rc_markers(env_prefix)
    start_index = text.find(start_marker)
    end_index = text.find(end_marker)
    if start_index == -1 and end_index == -1:
        return text, False
    if start_index == -1 or end_index == -1 or end_index < start_index:
        raise JcevnsError("shell 启动文件中的 JCEVNS 标记不完整，请先手动修复")

    end_of_block = end_index + len(end_marker)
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


def make_managed_block(script_path: Path, env_prefix: str) -> str:
    """生成启动文件里本语言的受管区块。"""
    start_marker, end_marker = rc_markers(env_prefix)
    quoted = shlex.quote(str(script_path))
    return "\n".join(
        [
            start_marker,
            f"if [ -f {quoted} ]; then",
            f"    . {quoted}",
            "fi",
            end_marker,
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
    """写入本语言的 global 脚本，并在 shell 启动文件里维护受管区块。"""
    home_dir = home or Path.home()
    platform = platform_name or sys.platform
    language = get_language(kit_env.language)
    if language is None:
        raise JcevnsError(f"无法识别的语言：{kit_env.language}")
    script_path = config_dir() / f"global-{language.code}.sh"
    script_text = render_posix_global_script(kit_env)
    _atomic_write_text(script_path, script_text)

    if rc_file is None:
        if shell_name is None:
            env_shell = os.environ.get("SHELL")
            shell_name = (
                Path(env_shell).name
                if env_shell
                else ("zsh" if platform == "darwin" else "bash")
            )
        rc_file = posix_rc_path(home_dir, shell_name, platform)

    try:
        existing = rc_file.read_text(encoding="utf-8") if rc_file.exists() else ""
    except OSError as exc:
        raise JcevnsError(f"读取 shell 启动文件失败：{rc_file}（{exc}）") from exc
    except UnicodeDecodeError as exc:
        raise JcevnsError(
            f"shell 启动文件不是 UTF-8 编码，未修改：{rc_file}（{exc}）"
        ) from exc

    block = make_managed_block(script_path, language.env_prefix)
    updated = update_managed_block(existing, block, language.env_prefix)
    _atomic_write_text(rc_file, updated)
    return GlobalResult(
        platform="posix",
        script_path=script_path,
        startup_file=rc_file,
    )


def clear_posix_global(
    home: Path | None = None,
    language_codes: Sequence[str] | None = None,
) -> GlobalCleanupResult:
    """删除指定语言（或全部语言）的 global 脚本和启动文件受管区块。"""
    home_dir = home or Path.home()
    adapters = _target_adapters(language_codes)
    codes = tuple(adapter.language.code for adapter in adapters)

    # 先读入标准启动文件，再逐个语言移除区块；最后才写回，遇到标记错误
    # 不会留下改到一半的文件。
    texts: dict[Path, str] = {}
    changed: set[Path] = set()
    for name in _RC_FILES:
        rc_file = home_dir / name
        if not rc_file.is_file():
            continue
        try:
            texts[rc_file] = rc_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise JcevnsError(f"读取 shell 启动文件失败：{rc_file}（{exc}）") from exc
        except UnicodeDecodeError as exc:
            raise JcevnsError(
                f"shell 启动文件不是 UTF-8 编码，未修改：{rc_file}（{exc}）"
            ) from exc

    for adapter in adapters:
        for rc_file, text in texts.items():
            updated, was_changed = remove_managed_block(
                text, adapter.language.env_prefix
            )
            if was_changed:
                texts[rc_file] = updated
                changed.add(rc_file)

    startup_files: list[Path] = []
    for rc_file in sorted(changed, key=str):
        _atomic_write_text(rc_file, texts[rc_file])
        startup_files.append(rc_file)

    scripts_removed: list[Path] = []
    for adapter in adapters:
        script_path = config_dir() / f"global-{adapter.language.code}.sh"
        if script_path.exists():
            try:
                script_path.unlink()
            except OSError as exc:
                raise JcevnsError(
                    f"删除全局环境文件失败：{script_path}（{exc}）"
                ) from exc
            scripts_removed.append(script_path)

    return GlobalCleanupResult(
        platform="posix",
        languages=codes,
        scripts_removed=tuple(scripts_removed),
        startup_files=tuple(startup_files),
    )


def apply_global(kit_env: KitEnvironment) -> GlobalResult:
    if os.name == "nt":
        return apply_windows_global(kit_env)
    return apply_posix_global(kit_env)


def clear_global(language_codes: Sequence[str] | None = None) -> GlobalCleanupResult:
    if os.name == "nt":
        return clear_windows_global(language_codes)
    return clear_posix_global(language_codes=language_codes)
