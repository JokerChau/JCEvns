"""JCEvns 命令行入口：参数解析与命令分派。"""

from __future__ import annotations

import argparse
import re
import sys

from . import __version__
from .adapters import all_field_specs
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
from .helptext import COMMAND_NAMES, render_command_help, render_general_help
from .languages import language_tokens, supported_language_names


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


def _add_field_arguments(parser: argparse.ArgumentParser, *, for_set: bool) -> None:
    """把各语言适配器声明的字段注册成命令行参数。

    当前只有 C/Cpp 共用的一套 --compiler/--constructor/--library/--generator。
    新语言只需在适配器里声明自己的 FieldSpec，这里会自动加进 add / set；
    命令执行时再按所选语言校验参数和必填项。
    """
    for spec in all_field_specs().values():
        flags = [spec.flag]
        if spec.short_flag:
            flags.append(spec.short_flag)
        kwargs: dict[str, object] = {
            "dest": spec.dest,
            "metavar": spec.metavar,
            "default": None,
            "help": spec.set_help if for_set and spec.set_help else spec.help,
        }
        if spec.kind == "path_list":
            kwargs.update(nargs="*", action="extend")
        parser.add_argument(*flags, **kwargs)


def build_parser() -> tuple[JcevnsArgumentParser, dict[str, argparse.ArgumentParser]]:
    epilog = (
        "示例：\n"
        "  jcevns add c --kitname myCEnv --compiler E:\\...\\mingw64 "
        "--constructor E:\\...\\ninja.exe\n"
        "  jcevns add cpp --kitname myCppEnv --compiler E:\\...\\mingw64 "
        "--constructor E:\\...\\ninja.exe -L E:\\CodeTool\\Qt\\6.12.0\\mingw_64\n"
        "  jcevns set cpp --kitname myCppEnv --new-name gcc16\n"
        "  jcevns use cpp myCppEnv          # 在当前终端切换（需先加载 shell 集成）\n"
        "  jcevns use cpp myCppEnv --ide    # 同时在当前目录生成 CMakeUserPresets.json\n"
        "  jcevns global cpp myCppEnv       # 写入用户级持久环境\n"
        "  jcevns global --clear --language cpp\n"
        "  jcevns del myCEnv                # 删除所有语言中叫 myCEnv 的 kit（会询问 y/n）\n"
        "  jcevns help add                  # 查看子命令帮助"
    )
    parser = JcevnsArgumentParser(
        prog="jcevns",
        description=(
            "JCEvns —— 按语言和 kit 管理开发环境（编译器、构建器、库路径）。"
            f"当前支持：{supported_language_names()}。"
        ),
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
    p = add_sub("add", "添加一套指定语言的环境配置（kit）")
    p.add_argument(
        "language", metavar="LANG",
        help=f"语言：{language_tokens()}（大小写不敏感）",
    )
    p.add_argument(
        "--kitname", "-k", required=True, metavar="NAME",
        help="kit 名称，例如 myCEnv；同一语言内不能重复，不同语言可以同名",
    )
    _add_field_arguments(p, for_set=False)
    p.set_defaults(func=cmd_add)

    # ---- set ---------------------------------------------------------------
    p = add_sub("set", "修改指定语言下已有 kit 的字段或改名字")
    p.add_argument(
        "language", metavar="LANG",
        help=f"语言：{language_tokens()}（大小写不敏感）；kit 创建后不能改语言",
    )
    p.add_argument(
        "--kitname", "-k", required=True, metavar="OLD_NAME",
        help="要修改的已有 kit 名称",
    )
    p.add_argument(
        "--new-name", "-n", metavar="NEW_NAME",
        help="给这套 kit 改一个新名字；同一语言内不能与已有名字相同",
    )
    _add_field_arguments(p, for_set=True)
    p.set_defaults(func=cmd_set)

    # ---- del ---------------------------------------------------------------
    p = add_sub("del", "从配置记录里删除 kit（支持 --language 与 --all；会询问 y/n）")
    p.add_argument("kits", nargs="*", metavar="KIT", help="要删除的 kit 名称，可多个")
    p.add_argument(
        "--all", "-a", action="store_true",
        help="删除范围内所有 kit；即使同时写了 kit 名称也会忽略它们",
    )
    p.add_argument(
        "--language", metavar="LANG",
        help=(
            f"只处理该语言（{language_tokens()}）；省略表示在所有语言中查找。"
            "与 --all 一起用时删除该语言的全部 kit"
        ),
    )
    p.set_defaults(func=cmd_del)

    # ---- clear -------------------------------------------------------------
    p = add_sub("clear", "清空 kit 的语言专属字段，但保留 kit 名称和语言（会询问 y/n）")
    p.add_argument("kits", nargs="*", metavar="KIT", help="要清空的 kit 名称，可多个")
    p.add_argument(
        "--all", "-a", action="store_true",
        help="清空范围内所有 kit 的字段；即使同时写了 kit 名称也会忽略它们",
    )
    p.add_argument(
        "--language", metavar="LANG",
        help=(
            f"只处理该语言（{language_tokens()}）；省略表示在所有语言中查找。"
            "与 --all 一起用时清空该语言的全部 kit"
        ),
    )
    p.set_defaults(func=cmd_clear)

    # ---- use ---------------------------------------------------------------
    p = add_sub(
        "use",
        "在当前终端使用某个 kit（需加载 shell 集成）；可同时生成 IDE 预设",
    )
    p.add_argument(
        "language", metavar="LANG",
        help=f"语言：{language_tokens()}（大小写不敏感）",
    )
    p.add_argument("kit", metavar="KIT", help="该语言下已有的 kit 名称")
    p.add_argument(
        "--ide", "-i", action="store_true",
        help="按所选语言生成 / 合并 IDE 预设（C/Cpp 目前生成 CMakeUserPresets.json）",
    )
    p.set_defaults(func=cmd_use)

    # ---- global ------------------------------------------------------------
    p = add_sub(
        "global",
        "把某个 kit 写入用户级持久环境（新终端 / IDE 生效），或用 --clear 清理",
    )
    p.add_argument(
        "language", nargs="?", metavar="LANG",
        help=f"语言：{language_tokens()}（大小写不敏感）；使用 --clear 时省略",
    )
    p.add_argument(
        "kit", nargs="?", metavar="KIT",
        help="该语言下已有的 kit 名称；使用 --clear 时省略",
    )
    p.add_argument(
        "--clear", action="store_true",
        help=(
            "清理 Jcevns 写入的用户级持久环境；默认清理所有语言，"
            "可用 --language 限定语言"
        ),
    )
    p.add_argument(
        "--language", dest="language_option", metavar="LANG",
        help=(
            f"配合 --clear 使用：只清理该语言（{language_tokens()}）写入的环境；"
            "省略表示清理所有语言"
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
    p.add_argument(
        "language", metavar="LANG",
        help=f"语言：{language_tokens()}（大小写不敏感）",
    )
    p.add_argument("kit", metavar="KIT", help="该语言下已有的 kit 名称")
    p.add_argument(
        "--shell", metavar="SHELL",
        help="要启动的 shell：powershell / pwsh / cmd / bash / zsh；省略则自动选择",
    )
    p.set_defaults(func=cmd_shell)

    # ---- run ---------------------------------------------------------------
    p = add_sub("run", "用某个 kit 的环境临时运行一条命令")
    p.add_argument(
        "language", metavar="LANG",
        help=f"语言：{language_tokens()}（大小写不敏感）",
    )
    p.add_argument("kit", metavar="KIT", help="该语言下已有的 kit 名称")
    p.add_argument(
        "command", nargs=argparse.REMAINDER, metavar="-- COMMAND ...",
        help=(
            "要运行的命令，建议用 -- 分隔，例如："
            "jcevns run cpp myCppEnv -- g++ --version"
        ),
    )
    p.set_defaults(func=cmd_run)

    # ---- help --------------------------------------------------------------
    p = add_sub("help", "查看总帮助或某个命令的帮助")
    p.add_argument("topic", nargs="?", metavar="COMMAND", help="要查看帮助的命令名")
    p.set_defaults(func=None)

    # ---- version -----------------------------------------------------------
    p = add_sub("version", "显示 Jcevns 版本号")
    p.set_defaults(func=None)

    return parser, subcommands


def _help_request(argv: list[str]) -> tuple[str, str | None] | None:
    """判断这次调用是不是 help 请求。

    返回 ("general", None) 表示总帮助，("command", 名称) 表示命令帮助；
    返回 None 表示走正常命令解析。支持：
      jcevns help / jcevns help add
      jcevns --help [add] / jcevns -h [add]
      jcevns add --help / jcevns add -h
    ``--`` 之后的 --help 属于子进程命令，不能拦截（例如 jcevns run ... -- tool --help）。
    """
    if argv and argv[0] == "help":
        if len(argv) == 1:
            return ("general", None)
        topic = argv[1]
        if topic in ("-h", "--help"):
            return ("command", "help")
        return ("command", topic)

    if argv and argv[0] in ("-h", "--help"):
        if len(argv) >= 2 and not argv[1].startswith("-"):
            return ("command", argv[1])
        return ("general", None)

    for index, token in enumerate(argv):
        if token == "--":
            break
        if token in ("-h", "--help"):
            for before in argv[:index]:
                if before in COMMAND_NAMES:
                    return ("command", before)
            return ("general", None)
    return None


def main(argv: list[str] | None = None) -> int:
    _ensure_console_encoding()
    raw_args = list(sys.argv[1:] if argv is None else argv)

    help_request = _help_request(raw_args)
    if help_request is not None:
        kind, topic = help_request
        if kind == "general":
            sys.stdout.write(render_general_help(__version__))
            return 0
        assert topic is not None
        text = render_command_help(topic, __version__)
        if text is None:
            print(f"未知命令：{topic}（用 jcevns help 查看全部命令）", file=sys.stderr)
            return 1
        sys.stdout.write(text)
        return 0

    parser, subcommands = build_parser()
    try:
        args = parser.parse_args(raw_args)
    except SystemExit as exc:
        # argparse 的 -h / --version / 参数错误都会走到这里。
        code = exc.code
        return code if isinstance(code, int) else (0 if code is None else 1)

    if args.command is None:
        sys.stdout.write(render_general_help(__version__))
        return 0

    if args.command == "help":
        if args.topic is None:
            sys.stdout.write(render_general_help(__version__))
            return 0
        text = render_command_help(args.topic, __version__)
        if text is None:
            print(f"未知命令：{args.topic}", file=sys.stderr)
            return 1
        sys.stdout.write(text)
        return 0

    if args.command == "version":
        print(f"jcevns {__version__}")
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
