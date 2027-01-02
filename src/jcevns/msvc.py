"""MSVC 的 vcvars64.bat 环境加载。

MSVC 不能只靠把 cl.exe 所在目录加入 PATH 来工作：还需要 INCLUDE、LIB、
LIBPATH 以及 Windows SDK 路径。本模块用 cmd.exe 调用 vcvars64.bat，
把相对于调用前环境发生变化的部分解析出来，供 use / global / run /
shell 和 CMake 预设使用。
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .errors import JcevnsError


@dataclass(frozen=True)
class MsvcEnvironment:
    """vcvars64 相比当前环境新增/修改的内容。"""

    variables: dict[str, str] = field(default_factory=dict)
    path_entries: tuple[str, ...] = ()


def _parse_set_output(data: bytes) -> dict[str, str]:
    """解析 `set` 的输出；变量名大小写不敏感，值里允许包含等号。"""
    text = data.decode("utf-8", errors="replace")
    values: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line or line.startswith("="):
            continue
        name, value = line.split("=", 1)
        if name:
            values[name] = value
    return values


def _lookup(values: dict[str, str], name: str) -> str | None:
    key = name.casefold()
    for candidate, value in values.items():
        if candidate.casefold() == key:
            return value
    return None


def _clean_capture_env() -> dict[str, str]:
    """构造不包含调用者 MSVC 残留变量的干净基准环境。

    如果用调用者当前环境做差值，在“已经加载过 MSVC 的窗口里再切另一套
    MSVC kit”时，INCLUDE/LIB 和 PATH 会因为“没变化”而丢失。这里只保留
    运行 cmd/vcvars 必需的系统变量，并给一个只含系统目录的 PATH。
    """
    keep = (
        "SystemRoot",
        "SystemDrive",
        "windir",
        "OS",
        "PATHEXT",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "ProgramFiles",
        "ProgramFiles(x86)",
        "ProgramW6432",
        "CommonProgramFiles",
        "CommonProgramFiles(x86)",
        "USERNAME",
        "USERDOMAIN",
        "HOMEDRIVE",
        "HOMEPATH",
    )
    clean = {name: os.environ[name] for name in keep if name in os.environ}
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    clean.setdefault("SystemRoot", system_root)
    clean.setdefault("SystemDrive", system_root[:2])
    clean.setdefault("windir", system_root)
    clean["ComSpec"] = os.environ.get("COMSPEC") or os.path.join(
        system_root, "System32", "cmd.exe"
    )
    clean["PATH"] = ";".join(
        [
            os.path.join(system_root, "System32"),
            system_root,
            os.path.join(system_root, "System32", "Wbem"),
            os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0"),
        ]
    )
    return clean


def _run_cmd_set(vcvars: Path | None, env: dict[str, str]) -> dict[str, str]:
    """运行 cmd 并返回它执行 `set` 时的环境。

    vcvars64.bat 路径可能包含空格，因此把 call 和路径作为分开的参数交给
    cmd；不要合并成带内嵌引号的字符串（Windows 的 cmd 不认反斜杠转义）。
    chcp 65001 让 set 的输出按 UTF-8 解析，避免中文路径乱码。
    """
    comspec = env.get("ComSpec") or "cmd.exe"
    command: list[str] = [
        comspec,
        "/d",
        "/c",
        "chcp",
        "65001>nul",
        "&",
    ]
    if vcvars is not None:
        command.extend(["call", str(vcvars), ">nul", "&&"])
    command.append("set")
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=120,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise JcevnsError(f"加载 vcvars64 环境失败：{exc}") from exc
    if completed.returncode != 0:
        error = completed.stderr.decode("utf-8", errors="replace").strip()
        raise JcevnsError(
            f"加载 vcvars64 环境失败（退出码 {completed.returncode}）：{error[:300]}"
        )
    return _parse_set_output(completed.stdout)


def _path_entries(value: str | None) -> list[str]:
    if not value:
        return []
    return [entry for entry in value.split(os.pathsep) if entry]


def _entry_key(entry: str) -> str:
    return os.path.normcase(os.path.normpath(entry))


@lru_cache(maxsize=8)
def _capture_msvc_environment(vcvars_text: str) -> MsvcEnvironment:
    vcvars = Path(vcvars_text)
    if not vcvars.is_file():
        raise JcevnsError(f"找不到 vcvars64.bat：{vcvars}")

    clean_env = _clean_capture_env()
    baseline = _run_cmd_set(None, clean_env)
    loaded = _run_cmd_set(vcvars, clean_env)

    baseline_ci = {name.casefold(): value for name, value in baseline.items()}
    variables: dict[str, str] = {}
    for name, value in loaded.items():
        folded = name.casefold()
        if folded in ("path", "prompt"):
            continue
        if baseline_ci.get(folded) != value:
            variables[name] = value

    base_path = _lookup(baseline, "PATH") or ""
    loaded_path = _lookup(loaded, "PATH") or ""
    known = {_entry_key(entry) for entry in _path_entries(base_path)}
    added: list[str] = []
    seen: set[str] = set()
    for entry in _path_entries(loaded_path):
        key = _entry_key(entry)
        if key in known or key in seen:
            continue
        seen.add(key)
        added.append(entry)

    return MsvcEnvironment(variables=variables, path_entries=tuple(added))


def capture_msvc_environment(vcvars: Path) -> MsvcEnvironment:
    """返回 vcvars64.bat 相对当前进程环境新增 / 修改的环境。"""
    return _capture_msvc_environment(str(vcvars))
