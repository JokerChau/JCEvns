"""JCEvns 命令行入口：参数解析与命令分派。"""

from __future__ import annotations

import argparse
import re
import sys

from . import __version__
from .commands import (
    cmd_add,
    cmd_clear,
    cmd_del,
    cmd_global,
    cmd_init,
    cmd_run,
    cmd_set,
    cmd_shell,
    cmd_use,
)
from .errors import JcevnsError


def _translate_argparse_error(message: str) -> str:
    """把 argparse 最常见的英文报错换成中文，其余原样保留。"""
    patterns: list[tuple[str, str]] = [
        (r"^the following arguments are required: (.+)$", r"缺少必填参数：\1"),
        (r"^unrecognized arguments: (.+)$", r"无法识别的参数：\1"),
        (r"^argument ([^:]+): expected one argument$", r"参数 \1 后面缺少值"),
        (r"^argument ([^:]+): invalid choice: (.+)$", r"参数 \1 的值无效：\2"),
        (r"^invalid choice: (.+)$", r"无效的选项：\1"),
    ]
    for pattern, replacement in patterns:
        match = re.match(pattern, message)
        if match:
            return match.expand(replacement)
    return message


class JcevnsArgumentParser(argparse.ArgumentParser):
    """参数错误使用中文提示的 ArgumentParser。"""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, f"参数错误：{_translate_argparse_error(message)}\n")


def _ensure_console_encoding() -> None:
    """避免非中文 Windows 用 cp1252 等编码输出中文时抛 UnicodeEncodeError。

    GitHub Actions 的英文 Windows runner、以及被重定向的输出都会遇到这个
    问题；编码不足以表示中文时切换到 UTF-8，其它情况只把错误改为替换。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        encoding = getattr(stream, "encoding", None) or "utf-8"
        try:
            "中文".encode(encoding)
        except (UnicodeEncodeError, LookupError):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
        else:
            try:
                stream.reconfigure(errors="replace")
            except (ValueError, OSError):
                pass


def build_parser() -> tuple[JcevnsArgumentParser, dict[str, argparse.ArgumentParser]]:
    epilog = (
        "示例：\n"
        "  jcevns add --language C --kitname myCEnv --compiler E:\\...\\mingw64 "
        "--constructor E:\\...\\ninja.exe\n"
        "  jcevns add -l C++ -k qt-mingw -c E:\\...\\mingw64 -b E:\\...\\ninja.exe "
        "-L E:\\CodeTool\\Qt\\6.12.0\\mingw_64\n"
        "  jcevns set --kitname myCEnv --new-name gcc16 --language C++\n"
        "  jcevns use myCEnv                # 在当前终端切换（需先加载 shell 集成）\n"
        "  jcevns use myCEnv --ide          # 同时在当前目录生成 CMakeUserPresets.json\n"
        "  jcevns global myCEnv             # 写入用户级持久环境\n"
        "  jcevns help add                  # 查看子命令帮助"
    )
    parser = JcevnsArgumentParser(
        prog="jcevns",
        description="JCEvns —— 按 kit 管理 C/C++ 开发环境（编译器、构建器、库路径）。",
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"jcevns {__version__}",
    )
    sub = parser.add_subparsers(
        dest="command",
        metavar="<命令>",
        parser_class=JcevnsArgumentParser,
    )
    subcommands: dict[str, argparse.ArgumentParser] = {}

    def add_sub(name: str, help_text: str, **kwargs) -> argparse.ArgumentParser:
        item = sub.add_parser(name, help=help_text, **kwargs)
        subcommands[name] = item
        return item

    # ---- add ---------------------------------------------------------------
    p = add_sub("add", "添加一套环境配置（kit）")
    p.add_argument(
        "--language", "-l", required=True, metavar="LANG",
        help="语言，例如 C、C++（两者等价）；目前只实现 C/C++，其它语言输出“仍在开发中”",
    )
    p.add_argument(
        "--kitname", "-k", required=True, metavar="NAME",
        help="kit 名称，例如 myCEnv；不能与已有名称重复",
    )
    p.add_argument(
        "--compiler", "-c", required=True, metavar="PATH",
        help="编译器可执行文件（g++.exe / clang++.exe），或含 bin/ 的根目录",
    )
    p.add_argument(
        "--constructor", "-b", required=True, metavar="PATH",
        help="构建器可执行文件（ninja.exe、mingw32-make.exe、make.exe 等）或包含它的目录",
    )
    p.add_argument(
        "--library", "-L", nargs="*", action="extend", default=None, metavar="PATH",
        help="库目录，可写多个或多次；省略表示没有库",
    )
    p.add_argument(
        "--generator", "-g", default=None, metavar="NAME",
        help="可选：显式指定 CMake 生成器（如 'Visual Studio 18 2026'、'MSYS Makefiles'）；省略时按构建器自动判断",
    )
    p.set_defaults(func=cmd_add)

    # ---- set ---------------------------------------------------------------
    p = add_sub("set", "修改已有 kit 的字段或改名字")
    p.add_argument(
        "--kitname", "-k", required=True, metavar="OLD_NAME",
        help="要修改的已有 kit 名称",
    )
    p.add_argument(
        "--new-name", "-n", metavar="NEW_NAME",
        help="给这套 kit 改一个新名字；不能与配置里已有的名字相同",
    )
    p.add_argument(
        "--language", "-l", metavar="LANG",
        help="修改语言（清空后重新配置时也要用它补回语言）",
    )
    p.add_argument("--compiler", "-c", metavar="PATH", help="修改编译器路径")
    p.add_argument("--constructor", "-b", metavar="PATH", help="修改构建器路径")
    p.add_argument(
        "--library", "-L", nargs="*", action="extend", default=None, metavar="PATH",
        help="全量替换库目录（原有库会被删除）；只写 -L 不带值表示清空库",
    )
    p.add_argument(
        "--generator", "-g", default=None, metavar="NAME",
        help="显式指定 CMake 生成器；传空字符串表示恢复按构建器自动判断",
    )
    p.set_defaults(func=cmd_set)

    # ---- del ---------------------------------------------------------------
    p = add_sub("del", "从配置记录里删除 kit（--all 删除全部）")
    p.add_argument("kits", nargs="*", metavar="KIT", help="要删除的 kit 名称，可多个")
    p.add_argument(
        "--all", "-a", action="store_true",
        help="删除所有配置；即使同时写了 kit 名称也会忽略它们",
    )
    p.set_defaults(func=cmd_del)

    # ---- clear -------------------------------------------------------------
    p = add_sub("clear", "清空 kit 的所有字段，但保留 kit 名称（--all 清空全部 kit 的字段）")
    p.add_argument("kits", nargs="*", metavar="KIT", help="要清空的 kit 名称，可多个")
    p.add_argument(
        "--all", "-a", action="store_true",
        help="清空所有 kit 的字段；即使同时写了 kit 名称也会忽略它们",
    )
    p.set_defaults(func=cmd_clear)

    # ---- use ---------------------------------------------------------------
    p = add_sub(
        "use",
        "在当前终端使用某个 kit（需加载 shell 集成）；可同时生成 CMake 预设",
    )
    p.add_argument("kit", metavar="KIT", help="已有的 kit 名称")
    p.add_argument(
        "--ide", "-i", action="store_true",
        help="在当前目录生成 / 合并 CMakeUserPresets.json",
    )
    p.set_defaults(func=cmd_use)

    # ---- global ------------------------------------------------------------
    p = add_sub(
        "global",
        "把某个 kit 写入用户级持久环境（新终端 / IDE 生效），或用 --clear 清理",
    )
    p.add_argument(
        "kit", nargs="?", metavar="KIT",
        help="已有的 kit 名称；使用 --clear 时省略",
    )
    p.add_argument(
        "--clear", action="store_true",
        help=(
            "清理 Jcevns 写入的用户级持久环境：JCEVNS_*、PATH 中的占位、"
            "注入的 CMAKE_PREFIX_PATH、MSVC 额外变量，以及 global.sh 和启动文件受管区块"
        ),
    )
    p.set_defaults(func=cmd_global)

    # ---- init --------------------------------------------------------------
    p = add_sub(
        "init",
        "输出 shell 集成脚本，供 PowerShell / bash / zsh 加载",
        description=(
            "输出 shell 集成脚本。加载方式：\n"
            "  PowerShell: Invoke-Expression (& jcevns init powershell | Out-String)\n"
            "  bash:       eval \"$(jcevns init bash)\"\n"
            "  zsh:        eval \"$(jcevns init zsh)\"\n"
            "Windows PowerShell 5.1、PowerShell 7、bash、zsh 都可使用。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "shell", metavar="SHELL",
        help="目标 shell：powershell（或 pwsh）、bash、zsh",
    )
    p.set_defaults(func=cmd_init)

    # ---- shell -------------------------------------------------------------
    p = add_sub("shell", "打开一个已加载 kit 环境的新终端")
    p.add_argument("kit", metavar="KIT", help="已有的 kit 名称")
    p.add_argument(
        "--shell", metavar="SHELL",
        help="要启动的 shell：powershell / pwsh / cmd / bash / zsh；省略则自动选择",
    )
    p.set_defaults(func=cmd_shell)

    # ---- run ---------------------------------------------------------------
    p = add_sub("run", "用某个 kit 的环境临时运行一条命令")
    p.add_argument("kit", metavar="KIT", help="已有的 kit 名称")
    p.add_argument(
        "command", nargs=argparse.REMAINDER, metavar="-- COMMAND ...",
        help="要运行的命令，建议用 -- 分隔，例如：jcevns run myCEnv -- g++ --version",
    )
    p.set_defaults(func=cmd_run)

    # ---- help --------------------------------------------------------------
    p = add_sub("help", "查看总帮助或某个命令的帮助")
    p.add_argument("topic", nargs="?", metavar="COMMAND", help="要查看帮助的命令名")
    p.set_defaults(func=None)

    return parser, subcommands


def main(argv: list[str] | None = None) -> int:
    _ensure_console_encoding()
    parser, subcommands = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # argparse 的 -h / --version / 参数错误都会走到这里。
        code = exc.code
        return code if isinstance(code, int) else (0 if code is None else 1)

    if args.command is None:
        parser.print_help()
        return 0

    if args.command == "help":
        if args.topic is None:
            parser.print_help()
            return 0
        target = subcommands.get(args.topic)
        if target is None:
            print(f"未知命令：{args.topic}", file=sys.stderr)
            return 1
        target.print_help()
        return 0

    try:
        return int(args.func(args) or 0)
    except JcevnsError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
