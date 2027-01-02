"""各个主命令的实现。

命令行解析在 cli.py；这里只关心每个命令做什么、输出什么。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .adapters import all_field_specs, require_adapter
from .config import ConfigStore
from .environment import (
    activation_overrides,
    build_child_environment,
    build_kit_environment,
    render_posix_activation,
    render_powershell_activation,
)
from .errors import JcevnsError
from .global_env import apply_global, clear_global
from .languages import (
    LANGUAGES,
    Language,
    require_implemented_language,
)
from .models import Kit
from .paths import validate_kit_name
from .shell_integration import (
    render_init_script,
    resolve_shell_command,
)


def _require_kit(
    kits: dict[str, dict[str, Kit]],
    language: Language,
    name: str,
) -> Kit:
    kit = kits.get(language.code, {}).get(name)
    if kit is None:
        raise JcevnsError(f"配置不存在：{name}（语言 {language.display_name}）")
    return kit


def _provided_fields(args) -> set[str]:
    return {
        name
        for name in all_field_specs()
        if getattr(args, f"field_{name}", None) is not None
    }


def _check_supported_fields(adapter, provided: set[str]) -> None:
    supported = {spec.name for spec in adapter.fields}
    extra = provided - supported
    if not extra:
        return
    specs = all_field_specs()
    flags = "、".join(specs[name].flag for name in sorted(extra))
    raise JcevnsError(f"{adapter.language.display_name} 语言不支持参数：{flags}")


def _default_field_value(value):
    return list(value) if isinstance(value, list) else value


def cmd_add(args) -> int:
    language = require_implemented_language(args.language)
    adapter = require_adapter(language.code)
    provided = _provided_fields(args)
    _check_supported_fields(adapter, provided)

    name = validate_kit_name(args.kitname)
    store = ConfigStore()
    kits = store.load()
    if name in kits.get(language.code, {}):
        raise JcevnsError("该配置已存在")

    missing = [
        spec.flag
        for spec in adapter.fields
        if spec.required and getattr(args, spec.dest) is None
    ]
    if missing:
        raise JcevnsError("缺少必填参数：" + "、".join(missing))

    defaults = adapter.default_fields()
    fields = {
        key: _default_field_value(value) for key, value in defaults.items()
    }
    for spec in adapter.fields:
        raw = getattr(args, spec.dest)
        if raw is not None:
            fields[spec.name] = adapter.normalize_field(spec.name, raw)

    kits.setdefault(language.code, {})[name] = Kit(
        name=name,
        language=language.code,
        fields=fields,
    )
    store.save(kits)
    print(f"已添加配置：{name}")
    return 0


def cmd_set(args) -> int:
    language = require_implemented_language(args.language)
    adapter = require_adapter(language.code)
    provided = _provided_fields(args)
    _check_supported_fields(adapter, provided)

    store = ConfigStore()
    kits = store.load()
    target_name = args.kitname
    kit = _require_kit(kits, language, target_name)
    changed = False

    new_name = target_name
    if args.new_name is not None:
        new_name = validate_kit_name(args.new_name)
        if new_name in kits.get(language.code, {}):
            raise JcevnsError("该配置已存在")
        changed = True

    for spec in adapter.fields:
        raw = getattr(args, spec.dest)
        if raw is None:
            continue
        kit.fields[spec.name] = adapter.normalize_field(spec.name, raw)
        changed = True

    if not changed:
        flags = " / ".join(spec.flag for spec in adapter.fields)
        raise JcevnsError(
            f"没有指定要修改的内容（可用 --new-name / {flags}）"
        )

    kit.name = new_name
    if new_name == target_name:
        kits[language.code][target_name] = kit
    else:
        renamed: dict[str, Kit] = {}
        for key, value in kits[language.code].items():
            if key == target_name:
                renamed[new_name] = kit
            else:
                renamed[key] = value
        kits[language.code] = renamed
    store.save(kits)

    if new_name != target_name:
        print(f"已更新配置：{target_name} → {new_name}")
    else:
        print(f"已更新配置：{target_name}")
    return 0


def _select_targets(
    args,
    kits: dict[str, dict[str, Kit]],
    *,
    action: str,
) -> list[tuple[Language, str]]:
    """解析 del / clear 的目标；返回 [(语言, kit 名称), ...]。

    --language 省略时在所有已支持语言中查找；--all 时列出范围内全部 kit。
    指定了名字但任何范围内都找不到时，直接报“配置不存在”，不进入确认。
    """
    language = (
        require_implemented_language(args.language)
        if args.language is not None
        else None
    )
    scopes = [language] if language is not None else list(LANGUAGES)

    if args.all:
        targets: list[tuple[Language, str]] = []
        for scope in scopes:
            for name in kits.get(scope.code, {}):
                targets.append((scope, name))
        return targets

    names = list(args.kits)
    if not names:
        raise JcevnsError("请指定 kit 名称，或使用 --all")

    targets = []
    missing: list[str] = []
    for name in names:
        found = False
        for scope in scopes:
            if name in kits.get(scope.code, {}):
                targets.append((scope, name))
                found = True
        if not found and name not in missing:
            missing.append(name)
    if missing:
        raise JcevnsError("配置不存在：" + "、".join(missing))
    return targets


def _confirm_targets(verb: str, targets: list[tuple[Language, str]]) -> bool:
    """列出将操作的 kit 并询问 y/n；y/Y/回车同意，其它输入取消。"""
    print(f"将{verb}以下 kit：")
    for language, name in targets:
        print(f"  {language.display_name}: {name}")
    try:
        answer = input(f"确认{verb}？(y/n) ")
    except EOFError:
        print()
        return False
    answer = answer.strip()
    return answer == "" or answer.casefold() == "y"


def cmd_del(args) -> int:
    store = ConfigStore()
    kits = store.load()
    targets = _select_targets(args, kits, action="删除")
    if not targets:
        print("没有可删除的配置")
        return 0
    if not _confirm_targets("删除", targets):
        print("已取消")
        return 0

    for language, name in targets:
        kits.get(language.code, {}).pop(name, None)
        if not kits.get(language.code):
            kits.pop(language.code, None)
    store.save(kits)
    print(f"已删除 {len(targets)} 个 kit。")
    return 0


def cmd_clear(args) -> int:
    store = ConfigStore()
    kits = store.load()
    targets = _select_targets(args, kits, action="清空")
    if not targets:
        print("没有可清空的配置")
        return 0
    if not _confirm_targets("清空", targets):
        print("已取消")
        return 0

    for language, name in targets:
        kit = kits[language.code][name]
        adapter = require_adapter(language.code)
        kit.fields = adapter.default_fields()
    store.save(kits)
    print(f"已清空 {len(targets)} 个 kit 的配置。")
    return 0


def _eval_mode() -> str | None:
    """当前是否由 shell 函数调用：返回 powershell / posix / None。"""
    value = os.environ.get("JCEVNS_SHELL_EVAL", "")
    if value in ("powershell", "posix"):
        return value
    return None


def cmd_use(args) -> int:
    language = require_implemented_language(args.language)
    adapter = require_adapter(language.code)
    store = ConfigStore()
    kit = _require_kit(store.load(), language, args.kit)
    kit_env = build_kit_environment(kit)
    eval_mode = _eval_mode()

    ide_message: str | None = None
    if args.ide:
        ide_message = adapter.apply_ide(kit, Path.cwd())
        if not eval_mode:
            # 在 shell 集成里，这句提示稍后会作为脚本里的输出语句生成。
            print(ide_message)

    if eval_mode:
        overrides = activation_overrides(kit_env, os.environ)
        messages = []
        if ide_message:
            messages.append(ide_message)
        messages.append(f"已切换环境：{kit.name}")
        if eval_mode == "powershell":
            sys.stdout.write(render_powershell_activation(overrides, messages))
        else:
            sys.stdout.write(render_posix_activation(overrides, messages))
        # 成功提示被写成 shell 输出语句；stderr 只留给真正的错误。
        return 0

    if args.ide:
        # 没有 shell 集成时只能生成预设，不能直接改当前终端。
        print("提示：当前终端没有加载 Jcevns shell 函数，环境变量不会在这里切换。")
        print(
            "     需要立即切换请使用 jcevns shell <语言> <kit>，"
            "或先加载 shell 集成。"
        )
        return 0

    raise JcevnsError(
        "当前终端没有加载 Jcevns shell 集成，无法修改它的环境变量。\n"
        "  PowerShell：在 $PROFILE 加入  Invoke-Expression (& jcevns init powershell | Out-String)\n"
        "  bash/zsh  ：在启动文件加入  eval \"$(jcevns init bash)\"（zsh 换成 init zsh）\n"
        "  或者使用  jcevns shell <语言> <kit> 开新终端、jcevns run <语言> <kit> -- <命令> 临时运行，\n"
        "  或在当前目录生成 CMake 预设：jcevns use <语言> <kit> --ide"
    )


def cmd_global(args) -> int:
    if args.clear:
        if args.language is not None or args.kit is not None:
            raise JcevnsError(
                "使用 --clear 时不要再指定语言位置参数或 kit；"
                "要限定语言请用 --language <语言>"
            )
        language_codes: tuple[str, ...] | None = None
        if args.language_option is not None:
            language = require_implemented_language(args.language_option)
            language_codes = (language.code,)
        result = clear_global(language_codes)
        if not result.changed:
            print("没有发现 Jcevns 写入的持久环境，无需清理。")
            return 0
        if result.platform == "windows":
            print("已清理 Jcevns 写入的用户环境变量。")
            if result.removed_variables:
                print("已删除：" + "、".join(result.removed_variables))
            if result.path_cleaned:
                print("已从用户 PATH 移除 Jcevns 的语言占位符。")
            if result.tracked_env_cleaned:
                print(
                    "已清理以下变量中由 Jcevns 注入的目录："
                    + "、".join(result.tracked_env_cleaned)
                )
            print("新开的终端和 IDE 才会生效；已经打开的终端需要重新打开。")
        else:
            print("已清理 Jcevns 写入的全局环境。")
            for script in result.scripts_removed:
                print(f"已删除全局环境文件：{script}")
            if result.startup_files:
                print("已从 shell 启动文件移除受管区块：")
                for startup_file in result.startup_files:
                    print(f"  {startup_file}")
            print("新开终端后生效；当前终端需要重新打开。")
        print("配置里的 kit 未改动。")
        return 0

    if args.language_option is not None:
        raise JcevnsError("--language 只能和 global --clear 一起使用")
    if args.language is None or args.kit is None:
        raise JcevnsError(
            "缺少参数：jcevns global <语言> <kit>；"
            "或使用 jcevns global --clear [--language <语言>] 清理"
        )
    language = require_implemented_language(args.language)
    store = ConfigStore()
    kit = _require_kit(store.load(), language, args.kit)
    kit_env = build_kit_environment(kit)
    result = apply_global(kit_env)

    if result.platform == "windows":
        print(f"已写入用户环境变量：{kit.name}（{language.display_name}）")
        print("新开的终端和 IDE 才会生效；当前终端可运行 jcevns use 立即切换。")
        print(
            f"（已确保用户 PATH 中含 %{kit_env.path_variable}%；"
            f"以后切换只改 JCEVNS_{language.env_prefix}_* 的值。）"
        )
    else:
        print(f"已写入全局环境文件：{result.script_path}")
        print(f"已更新 shell 启动文件：{result.startup_file}")
        print("新开终端后生效；当前终端可运行 jcevns use 立即切换。")
    return 0


def cmd_init(args) -> int:
    try:
        # 源码 / wheel 下自动生成 python -m jcevns；PyInstaller 独立 exe 下
        # 自动识别 sys.frozen 并生成直接调用 exe 的脚本。
        script = render_init_script(args.shell)
    except ValueError as exc:
        raise JcevnsError(str(exc)) from exc
    # init 的 stdout 必须只有 shell 代码，方便 eval / Invoke-Expression。
    sys.stdout.write(script)
    return 0


def cmd_shell(args) -> int:
    language = require_implemented_language(args.language)
    store = ConfigStore()
    kit = _require_kit(store.load(), language, args.kit)
    kit_env = build_kit_environment(kit)
    env = build_child_environment(kit_env, os.environ)
    try:
        command = resolve_shell_command(args.shell)
    except ValueError as exc:
        raise JcevnsError(str(exc)) from exc

    try:
        completed = subprocess.run(command, env=env)
    except OSError as exc:
        raise JcevnsError(f"启动 shell 失败：{exc}") from exc
    return completed.returncode


def cmd_run(args) -> int:
    language = require_implemented_language(args.language)
    store = ConfigStore()
    kit = _require_kit(store.load(), language, args.kit)
    kit_env = build_kit_environment(kit)
    env = build_child_environment(kit_env, os.environ)

    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise JcevnsError(
            "缺少要运行的命令：jcevns run <语言> <kit> -- <命令 ...>"
        )

    # Windows 的 CreateProcess 会用父进程的 PATH 去找可执行文件，而不是
    # env 参数里的 PATH；因此这里先用 kit 的 PATH 解析命令名。
    resolved = shutil.which(command[0], path=env.get("PATH"))
    if resolved is not None:
        command[0] = resolved

    try:
        completed = subprocess.run(command, env=env)
    except FileNotFoundError as exc:
        raise JcevnsError(f"找不到命令：{command[0]}") from exc
    except OSError as exc:
        raise JcevnsError(f"运行命令失败：{exc}") from exc
    return completed.returncode
