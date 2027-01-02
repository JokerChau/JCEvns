"""命令行的中文帮助文本渲染。

帮助不直接依赖 argparse 的 usage 字符串：那样只能看出方括号，不能清楚
说明哪些必填、哪些可选，也看不到不同语言各自有哪些字段。这里统一生成
分节文本；add / set 的语言字段从适配器声明里动态读取。
"""

from __future__ import annotations

import textwrap
from typing import Sequence

from .adapters import iter_adapters
from .languages import FieldSpec, language_tokens

COMMAND_NAMES: tuple[str, ...] = (
    "add",
    "set",
    "del",
    "clear",
    "use",
    "global",
    "init",
    "shell",
    "run",
    "help",
    "version",
)


def _option(label: str, description: str, indent: int = 2) -> list[str]:
    lines = [" " * indent + label]
    for part in textwrap.wrap(description, width=68, break_long_words=False):
        lines.append(" " * (indent + 4) + part)
    return lines


def _field_groups() -> list[tuple[list[str], tuple[FieldSpec, ...]]]:
    """把字段定义相同的语言合成一组，避免 C 和 Cpp 重复显示两遍。"""
    groups: list[tuple[list[str], tuple[FieldSpec, ...]]] = []
    for adapter in iter_adapters():
        for names, specs in groups:
            if specs == adapter.fields:
                names.append(adapter.language.display_name)
                break
        else:
            groups.append(([adapter.language.display_name], tuple(adapter.fields)))
    return groups


def _metavar(spec: FieldSpec) -> str:
    if spec.kind == "path_list":
        return f"[{spec.metavar} ...]"
    return spec.metavar


def _field_usage(for_set: bool) -> str:
    parts: list[str] = []
    seen: set[str] = set()
    for adapter in iter_adapters():
        for spec in adapter.fields:
            if spec.name in seen:
                continue
            seen.add(spec.name)
            token = f"{spec.flag} {_metavar(spec)}"
            optional = for_set or not spec.required
            parts.append(f"[{token}]" if optional else token)
    return " ".join(parts)


def _field_block(
    names: Sequence[str],
    specs: Sequence[FieldSpec],
    *,
    for_set: bool,
) -> list[str]:
    lines = ["  " + " / ".join(names) + "："]
    if for_set:
        lines.append("    以下字段全部可选：")
        for spec in specs:
            label = f"{spec.flag}, {spec.short_flag} {_metavar(spec)}" if spec.short_flag else f"{spec.flag} {_metavar(spec)}"
            text = spec.set_help or spec.help
            lines.extend(_option(label, text, indent=6))
        return lines

    required = [spec for spec in specs if spec.required]
    optional = [spec for spec in specs if not spec.required]
    if required:
        lines.append("    必填字段：")
        for spec in required:
            label = f"{spec.flag}, {spec.short_flag} {_metavar(spec)}" if spec.short_flag else f"{spec.flag} {_metavar(spec)}"
            lines.extend(_option(label, spec.help, indent=6))
    if optional:
        lines.append("    可选字段：")
        for spec in optional:
            label = f"{spec.flag}, {spec.short_flag} {_metavar(spec)}" if spec.short_flag else f"{spec.flag} {_metavar(spec)}"
            lines.extend(_option(label, spec.help, indent=6))
    return lines


def render_general_help(version: str) -> str:
    return "\n".join(
        [
            f"JCEvns {version} —— 按语言和 kit 管理开发环境",
            "",
            "用法：",
            "  jcevns <命令> [参数...]",
            "",
            "可用命令：",
            "  add      在指定语言下添加一套 kit",
            "  set      修改指定语言下已有的 kit",
            "  del      删除 kit（先列出名单，再询问 y/n）",
            "  clear    清空 kit 的语言专属字段（保留名字和语言，再询问 y/n）",
            "  use      在当前终端加载某个 kit（可加 --ide 生成 IDE 预设）",
            "  global   写入某语言的用户级持久环境，或清理持久环境",
            "  shell    打开一个加载了 kit 环境的新终端",
            "  run      用 kit 环境临时运行一条命令",
            "  init     输出 shell 集成脚本",
            "  help     显示总帮助或某个命令的详细帮助",
            "  version  显示版本号",
            "",
            "help 和 version 怎么用：",
            "  jcevns help                   显示这份总帮助",
            "  jcevns help <命令>            显示该命令的完整说明（必填 / 可选参数、语言字段、规则、示例）",
            "  jcevns --help <命令>          同上",
            "  jcevns <命令> --help          同上（也可以写 -h）",
            "  jcevns --version              只显示版本号",
            "  jcevns version                只显示版本号（等同 --version）",
            "",
            f"当前支持的语言：{language_tokens()}（大小写不敏感；Cpp 也可写 c++、cxx、cplusplus）",
            "提示：直接运行 jcevns 或 jcevns --help 也会显示本页。",
        ]
    ) + "\n"


def _help_add() -> list[str]:
    lines = [
        "用法：",
        f"  jcevns add LANG --kitname NAME {_field_usage(False)}",
        "",
        "说明：",
        "  在指定语言下添加一套 kit，并写入配置文件。",
        f"  LANG 是第一个位置参数，必须是已支持的语言：{language_tokens()}（大小写不敏感）。",
        "",
        "必选参数：",
    ]
    lines += _option("LANG", f"语言：{language_tokens()}（大小写不敏感）。")
    lines += _option(
        "--kitname, -k NAME",
        "kit 名称；同一语言内不能重复，不同语言可以使用同一个名字。",
    )
    lines += ["", "语言字段（由 LANG 决定；当前支持的语言如下）："]
    for names, specs in _field_groups():
        lines += _field_block(names, specs, for_set=False)
    lines += [
        "",
        "规则：",
        "  - 同一语言下名字已存在时输出“该配置已存在”，不会覆盖。",
        "  - 同名 kit 可以跨语言共存。",
        "  - 当前只接受 C、Cpp；其它语言名会报“无法识别该语言”，不写配置。",
        "",
        "示例：",
        r'  jcevns add c --kitname myEnv --compiler "C:\toolchains\mingw64" --constructor "C:\tools\ninja.exe"',
        r'  jcevns add cpp --kitname myEnv --compiler "C:\toolchains\mingw64\bin\g++.exe" --constructor "C:\tools\ninja.exe" --library "C:\Qt\6.12.0\mingw_64"',
    ]
    return lines


def _help_set() -> list[str]:
    lines = [
        "用法：",
        f"  jcevns set LANG --kitname OLD_NAME [--new-name NEW_NAME] {_field_usage(True)}",
        "",
        "说明：",
        "  修改指定语言下已有 kit 的字段或改名字；kit 创建后不能改语言。",
        f"  LANG 必须是已支持的语言：{language_tokens()}（大小写不敏感）。",
        "",
        "必选参数：",
    ]
    lines += _option("LANG", f"语言：{language_tokens()}（大小写不敏感）；决定下面可用的字段。")
    lines += _option("--kitname, -k OLD_NAME", "要修改的已有 kit 名称；必须是该语言下的 kit。")
    lines += ["", "可选参数："]
    lines += _option(
        "--new-name, -n NEW_NAME",
        "给这套 kit 改一个新名字；不能与该语言里已有的名字相同（可以与其它语言同名）。",
    )
    lines += ["", "语言字段（由 LANG 决定；当前支持的语言如下）："]
    for names, specs in _field_groups():
        lines += _field_block(names, specs, for_set=True)
    lines += [
        "",
        "规则：",
        "  - 至少要指定一个要修改的内容：--new-name 或任一语言字段。",
        "  - --library 一旦出现就是全量替换：原来的库全部删掉，以这次给的为准。",
        "  - 只写 -L / --library 不带值表示清空库。",
        "  - --generator 传空字符串恢复按构建器自动判断。",
        "  - 语言不能在创建后修改；如果要在另一种语言下使用同名 kit，请用 add 重新创建。",
        "",
        "示例：",
        '  jcevns set cpp --kitname myEnv --new-name gcc16',
        '  jcevns set cpp --kitname gcc16 --compiler "C:\\toolchains\\mingw64\\bin\\g++.exe"',
        "  jcevns set cpp --kitname gcc16 --library",
        '  jcevns set cpp --kitname gcc16 --generator ""',
    ]
    return lines


def _scope_lines() -> list[str]:
    return [
        "作用范围：",
        "  --language 省略、--all 省略：所有语言中名字匹配的 kit",
        "  --language 省略、--all 有：所有语言的全部 kit",
        "  --language 有、--all 省略：指定语言中名字匹配的 kit",
        "  --language 有、--all 有：指定语言的全部 kit",
        "  （--language 的值：C、Cpp，大小写不敏感）",
    ]


def _confirm_lines(verb: str) -> list[str]:
    return [
        "确认规则：",
        f"  执行前会列出“语言: 名字”名单并询问 y/n：",
        f"  - y、Y 或直接回车：执行{verb}",
        "  - n、N 或任何其它输入：取消",
        "  - 不提供 --yes 等跳过询问的参数",
        "  - 指定名字在作用范围内不存在时直接报“配置不存在”，不进入询问，也不修改配置",
    ]


def _help_del() -> list[str]:
    lines = [
        "用法：",
        "  jcevns del [--language LANG] KIT [KIT ...]",
        "  jcevns del [--language LANG] --all",
        "",
        "说明：",
        "  从配置中删除整套 kit。执行前会列出名单并询问 y/n。",
        "",
        "必选条件：",
        "  - 不写 --all 时，KIT 至少写一个（可写多个）；",
        "  - 写 --all 时，KIT 可以省略；即使写了名字也会被忽略。",
        "",
        "参数：",
    ]
    lines += _option("KIT [KIT ...]", "要删除的 kit 名称，可多个；不写 --all 时必选。")
    lines += _option("--all, -a", "删除作用范围内的全部 kit；可选。")
    lines += _option(
        "--language LANG",
        f"只处理指定语言（{language_tokens()}，大小写不敏感）；可选，省略表示在所有语言中查找。",
    )
    lines += [""] + _scope_lines() + [""] + _confirm_lines("删除")
    lines += [
        "",
        "示例：",
        "  jcevns del foo",
        "  jcevns del --language cpp foo",
        "  jcevns del --all",
        "  jcevns del --language c --all",
    ]
    return lines


def _help_clear() -> list[str]:
    lines = [
        "用法：",
        "  jcevns clear [--language LANG] KIT [KIT ...]",
        "  jcevns clear [--language LANG] --all",
        "",
        "说明：",
        "  清空 kit 的全部语言专属字段，但保留 kit 名字和原语言。",
        "  C/Cpp 的字段会变为：compiler/constructor/generator 为空字符串，libraries 为空数组。",
        "  执行前会列出名单并询问 y/n。",
        "",
        "必选条件：",
        "  - 不写 --all 时，KIT 至少写一个（可写多个）；",
        "  - 写 --all 时，KIT 可以省略；即使写了名字也会被忽略。",
        "",
        "参数：",
    ]
    lines += _option("KIT [KIT ...]", "要清空的 kit 名称，可多个；不写 --all 时必选。")
    lines += _option("--all, -a", "清空作用范围内全部 kit 的字段；可选。")
    lines += _option(
        "--language LANG",
        f"只处理指定语言（{language_tokens()}，大小写不敏感）；可选，省略表示在所有语言中查找。",
    )
    lines += [""] + _scope_lines() + [""] + _confirm_lines("清空")
    lines += [
        "",
        "注意：",
        "  clear 后的 kit 不能直接 use；需要在同一语言下用 jcevns set LANG --kitname NAME ... 补全字段。",
        "  kit 的语言不会变；如果要在另一种语言下使用同名 kit，请用 add 重新创建。",
        "",
        "示例：",
        "  jcevns clear foo",
        "  jcevns clear --language cpp foo",
        "  jcevns clear --all",
        "  jcevns clear --language c --all",
    ]
    return lines


def _help_use() -> list[str]:
    lines = [
        "用法：",
        "  jcevns use LANG KIT [--ide]",
        "",
        "说明：",
        "  在当前终端加载指定语言的一套 kit 环境；只影响执行它的 shell 窗口，不改配置文件。",
        "  需要先在当前 shell 加载 jcevns init 生成的函数（见 jcevns help init）。",
        "  没有加载 shell 集成时不能切换当前终端；如果同时写 --ide，仍会生成预设并提示环境未切换。",
        "",
        "必选参数：",
    ]
    lines += _option("LANG", f"语言：{language_tokens()}（大小写不敏感）。")
    lines += _option("KIT", "该语言下已有的 kit 名称。")
    lines += ["", "可选参数："]
    lines += _option(
        "--ide, -i",
        "按 LANG 生成或合并 IDE 预设；C/Cpp 会写/合并当前目录的 CMakeUserPresets.json。",
    )
    lines += [
        "",
        "示例：",
        "  jcevns use cpp myEnv",
        "  jcevns use cpp myEnv --ide",
    ]
    return lines


def _help_global() -> list[str]:
    lines = [
        "用法：",
        "  jcevns global LANG KIT",
        "  jcevns global --clear [--language LANG]",
        "",
        "说明：",
        "  global LANG KIT：把该语言的 kit 写入用户级持久环境（新终端 / IDE 生效）。",
        "  global --clear：清理 Jcevns 写入的持久环境；不删除 kit 配置，重复执行安全。",
        "  两种模式只能二选一。",
        "",
        "写入模式（jcevns global LANG KIT）：",
        "  必选：LANG、KIT（位置参数）。",
        "  不能使用：--clear、--language。",
        "  LANG 是语言（C、Cpp，大小写不敏感）；KIT 是该语言下已有的 kit 名称。",
        "",
        "清理模式（jcevns global --clear [--language LANG]）：",
        "  必选：--clear。",
        "  不能写：LANG、KIT；要限定语言只能用 --language。",
        "  --language 可选；省略表示清理所有语言的持久环境，写了只清理该语言。",
        "",
        "参数：",
    ]
    lines += _option(
        "--clear",
        "清理模式开关：清理模式必须写；写入模式不能写。",
    )
    lines += _option(
        "--language LANG",
        f"只配合 --clear 使用：只清理该语言（{language_tokens()}，大小写不敏感）写入的环境；省略清理所有语言。",
    )
    lines += [
        "",
        "注意：",
        "  - 当前终端不会自动刷新；写入后要新开终端，或对同语言 kit 运行 jcevns use LANG KIT 立即切换。",
        "  - 已经开始的终端 / IDE 不会自动读取新环境；新开的才会读取。",
        "  - --clear 只清理 Jcevns 管理的变量和占位符；被 MSVC global 覆盖过的用户原有 INCLUDE / LIB 不会恢复。",
        "",
        "示例：",
        "  jcevns global cpp myEnv",
        "  jcevns global --clear",
        "  jcevns global --clear --language cpp",
    ]
    return lines


def _help_shell() -> list[str]:
    lines = [
        "用法：",
        "  jcevns shell LANG KIT [--shell SHELL]",
        "",
        "说明：",
        "  打开一个已经加载好 kit 环境的新终端；不要求先 init，也不修改当前终端。",
        "",
        "必选参数：",
    ]
    lines += _option("LANG", f"语言：{language_tokens()}（大小写不敏感）。")
    lines += _option("KIT", "该语言下已有的 kit 名称。")
    lines += ["", "可选参数："]
    lines += _option(
        "--shell SHELL",
        "要启动的 shell：powershell、pwsh、cmd、bash、zsh；省略时自动选择（Windows 优先 PowerShell，类 Unix 用当前用户 shell）。",
    )
    lines += [
        "",
        "示例：",
        "  jcevns shell cpp myEnv",
        "  jcevns shell cpp myEnv --shell cmd",
    ]
    return lines


def _help_run() -> list[str]:
    lines = [
        "用法：",
        "  jcevns run LANG KIT -- COMMAND [ARGS...]",
        "",
        "说明：",
        "  只让这一条命令使用 kit 环境，命令结束后当前终端不变；不要求先 init。",
        "",
        "必选参数：",
    ]
    lines += _option("LANG", f"语言：{language_tokens()}（大小写不敏感）。")
    lines += _option("KIT", "该语言下已有的 kit 名称。")
    lines += _option(
        "COMMAND [ARGS...]",
        "要运行的命令和参数；写在 -- 之后的内容都会原样传给子进程。建议总是用 -- 分隔，避免命令自己的选项被当成 Jcevns 的参数。",
    )
    lines += [
        "",
        "示例：",
        "  jcevns run cpp myEnv -- g++ --version",
        r"  jcevns run cpp myEnv -- cmake --build out\build",
    ]
    return lines


def _help_init() -> list[str]:
    lines = [
        "用法：",
        "  jcevns init SHELL",
        "",
        "说明：",
        "  只往标准输出打印一段 shell 集成脚本，然后退出。",
        "  它本身不安装、不加载、不写启动文件、不修改当前环境。",
        "  需要把输出加载到当前 shell 或写进启动文件后，才有 jcevns 函数来让 use 修改当前窗口。",
        "",
        "必选参数：",
    ]
    lines += _option(
        "SHELL",
        "目标 shell：powershell（或 pwsh）、bash、zsh。",
    )
    lines += [
        "",
        "加载方式：",
        r'  PowerShell: Invoke-Expression (& jcevns init powershell | Out-String)',
        r'  bash:       eval "$(jcevns init bash)"',
        r'  zsh:        eval "$(jcevns init zsh)"',
    ]
    return lines


def _help_help() -> list[str]:
    lines = [
        "用法：",
        "  jcevns help",
        "  jcevns help COMMAND",
        "  jcevns --help [COMMAND]",
        "  jcevns COMMAND --help",
        "",
        "说明：",
        "  不带命令名时显示总帮助和全部命令；带命令名时显示该命令的完整说明。",
        "",
        "可选参数：",
    ]
    lines += _option(
        "COMMAND",
        f"要查看的命令名：{'、'.join(COMMAND_NAMES)}。省略时显示总帮助。",
    )
    lines += [
        "",
        "等价写法：",
        "  jcevns add --help 与 jcevns help add、jcevns --help add 的详细内容相同。",
    ]
    return lines


def _help_version() -> list[str]:
    return [
        "用法：",
        "  jcevns version",
        "",
        "说明：",
        "  显示 Jcevns 版本号；等同于 jcevns --version。",
        "  这个命令不接受其它参数。",
    ]


_RENDERERS = {
    "add": _help_add,
    "set": _help_set,
    "del": _help_del,
    "clear": _help_clear,
    "use": _help_use,
    "global": _help_global,
    "shell": _help_shell,
    "run": _help_run,
    "init": _help_init,
    "help": _help_help,
    "version": _help_version,
}


def render_command_help(command: str, version: str) -> str | None:
    renderer = _RENDERERS.get(command)
    if renderer is None:
        return None
    return "\n".join(renderer()) + "\n"
