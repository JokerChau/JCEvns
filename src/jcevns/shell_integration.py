"""不同 shell 的 init 脚本：让 `use` 能把环境修改应用到当前终端。

普通子进程无法修改父进程的环境变量，所以 `use` 需要 shell 函数包一层：
函数把 `use` 的输出当作代码执行，其它命令照常传给 jcevns。
Windows PowerShell 5.1 / PowerShell 7、bash、zsh 使用这里的实现。
"""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from pathlib import Path


POSIX_SHELLS = ("bash", "zsh")
POWERSHELL_SHELLS = ("powershell", "pwsh")


def normalize_shell_name(shell_name: str) -> str:
    """把用户写的 shell 名称规范化。"""
    name = shell_name.strip().lower()
    if name in ("powershell", "pwsh", "powershell.exe", "pwsh.exe"):
        return "powershell"
    if name in ("bash", "zsh"):
        return name
    if name == "posix":
        return "posix"
    return name


def _powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def is_frozen() -> bool:
    """当前是否运行在 PyInstaller 等工具打出的独立可执行文件中。"""
    return bool(getattr(sys, "frozen", False))


def _render_powershell_init(executable: str, frozen: bool = False) -> str:
    exe = _powershell_quote(executable)
    # 源码 / wheel 安装：调用 python -m jcevns；独立 exe：直接调用 exe 本身。
    module_args = "" if frozen else " -m jcevns"
    return "\n".join(
        [
            "# JCEvns shell integration for PowerShell 5.1 / PowerShell 7.",
            "# 把下面这一行放进 $PROFILE（每次启动都会重新生成，不写死本机路径）：",
            "#   Invoke-Expression (& jcevns init powershell | Out-String)",
            "function jcevns {",
            "    param(",
            "        [Parameter(ValueFromRemainingArguments = $true)]",
            "        [string[]]$CliArgs",
            "    )",
            "    $exe = " + exe,
            "    $cli = @($CliArgs)",
            "    if ($cli.Count -gt 0 -and $cli[0] -eq 'use') {",
            "        $oldEval = $env:JCEVNS_SHELL_EVAL",
            "        $env:JCEVNS_SHELL_EVAL = 'powershell'",
            "        try {",
            "            $out = & $exe" + module_args + " @cli",
            "            $code = $LASTEXITCODE",
            "        } finally {",
            "            if ($null -eq $oldEval) {",
            "                Remove-Item Env:JCEVNS_SHELL_EVAL -ErrorAction SilentlyContinue",
            "            } else {",
            "                $env:JCEVNS_SHELL_EVAL = $oldEval",
            "            }",
            "        }",
            "        if ($code -ne 0) {",
            "            return",
            "        }",
            "        $lines = @($out)",
            "        if ($lines.Count -gt 0 -and $lines[0] -eq '# jcevns-eval') {",
            "            $script = ($lines | Select-Object -Skip 1) -join \"`n\"",
            "            if ($script.Trim().Length -gt 0) {",
            "                Invoke-Expression $script",
            "            }",
            "        } elseif ($lines.Count -gt 0) {",
            "            $lines",
            "        }",
            "    } else {",
            "        & $exe" + module_args + " @cli",
            "    }",
            "}",
            "",
        ]
    )


# TODO: 可扩展：Windows 上 Git Bash / MSYS 的 use 集成（POSIX 语法和
# Windows 路径转换）尚未作为支持目标，当前 POSIX 脚本以 Linux/macOS 为准。
def _render_posix_init(executable: str, frozen: bool = False) -> str:
    command = shlex.quote(executable)
    module_args = "" if frozen else " -m jcevns"
    return "\n".join(
        [
            "# JCEvns shell integration for bash / zsh.",
            "# 在 ~/.bashrc 或 ~/.zshrc 中加入（每次启动都会重新生成，不写死本机路径）：",
            "#   eval \"$(jcevns init bash)\"     # bash",
            "#   eval \"$(jcevns init zsh)\"      # zsh",
            "jcevns() {",
            "    if [ \"${1-}\" = \"use\" ]; then",
            "        __jcevns_out=\"$(env JCEVNS_SHELL_EVAL=posix " + command + module_args + " \"$@\")\"",
            "        __jcevns_status=$?",
            "        if [ \"$__jcevns_status\" -ne 0 ]; then",
            "            return \"$__jcevns_status\"",
            "        fi",
            "        case \"$__jcevns_out\" in",
            "            \"# jcevns-eval\"*)",
            "                eval \"${__jcevns_out#*$'\\n'}\"",
            "                ;;",
            "            *)",
            "                if [ -n \"$__jcevns_out\" ]; then",
            "                    printf '%s\\n' \"$__jcevns_out\"",
            "                fi",
            "                ;;",
            "        esac",
            "        unset __jcevns_out __jcevns_status",
            "    else",
            "        command " + command + module_args + " \"$@\"",
            "    fi",
            "}",
            "",
        ]
    )


def render_init_script(
    shell_name: str,
    python_executable: str | None = None,
    *,
    frozen: bool | None = None,
) -> str:
    """生成可以直接在当前 shell 中加载的初始化脚本。

    python_executable 是源码 / wheel 安装时的 Python 解释器；frozen=True
    时表示它是独立可执行文件本身，生成脚本会直接调用它而不带 -m jcevns。
    """
    normalized = normalize_shell_name(shell_name)
    if python_executable is None:
        exe = sys.executable
        if frozen is None:
            frozen = is_frozen()
    else:
        exe = python_executable
        if frozen is None:
            frozen = False
    if normalized == "powershell":
        return _render_powershell_init(exe, frozen)
    if normalized in ("bash", "zsh", "posix"):
        return _render_posix_init(exe, frozen)
    if normalized == "fish":
        # TODO: 可扩展：fish 的 function / set -gx 语法与 POSIX 不同，需要独立实现。
        raise ValueError("fish 仍在开发中")
    raise ValueError(f"不支持的 shell：{shell_name}")


def resolve_shell_command(shell_name: str | None = None) -> list[str]:
    """返回 `jcevns shell` 要启动的 shell 命令。

    不传 shell_name 时：Windows 优先 PowerShell（pwsh 再退回 powershell），
    类 Unix 优先当前用户的登录 shell（$SHELL）。
    """
    if shell_name:
        normalized = normalize_shell_name(shell_name)
        if normalized == "powershell":
            if os.name == "nt":
                exe = shutil.which("pwsh") or shutil.which("powershell")
                if exe:
                    return [exe]
                raise ValueError("找不到 PowerShell")
            exe = shutil.which("pwsh")
            if exe:
                return [exe]
            raise ValueError("找不到 pwsh")
        if normalized == "cmd":
            if os.name == "nt":
                exe = os.environ.get("COMSPEC") or shutil.which("cmd.exe")
                if exe:
                    return [exe]
            raise ValueError("cmd 只在 Windows 上可用")
        if normalized in ("bash", "zsh"):
            exe = shutil.which(normalized)
            if exe:
                return [exe]
            raise ValueError(f"找不到 {normalized}")
        raise ValueError(f"不支持的 shell：{shell_name}")

    if os.name == "nt":
        exe = shutil.which("pwsh") or shutil.which("powershell")
        if exe:
            return [exe]
        comspec = os.environ.get("COMSPEC") or shutil.which("cmd.exe")
        if comspec:
            return [comspec]
        raise ValueError("找不到可用的 shell（PowerShell 或 cmd）")

    env_shell = os.environ.get("SHELL")
    if env_shell and Path(env_shell).is_file():
        return [env_shell]
    for name in ("bash", "zsh", "sh"):
        exe = shutil.which(name)
        if exe:
            return [exe]
    raise ValueError("找不到可用的 shell")
