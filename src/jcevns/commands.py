"""各个主命令的实现。

命令行解析在 cli.py；这里只关心每个命令做什么、输出什么。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .compilers import (
    normalize_libraries,
    resolve_compiler,
    resolve_constructor,
    validate_generator,
)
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
from .languages import require_implemented_language
from .models import Kit
from .paths import validate_kit_name
from .presets import preset_names, write_cmake_user_presets
from .shell_integration import (
    render_init_script,
    resolve_shell_command,
)


def _require_kit(kits: dict[str, Kit], name: str) -> Kit:
    kit = kits.get(name)
    if kit is None:
        raise JcevnsError(f"配置不存在：{name}")
    return kit


def cmd_add(args) -> int:
    name = validate_kit_name(args.kitname)
    store = ConfigStore()
    kits = store.load()
    if name in kits:
        raise JcevnsError("该配置已存在")

    language = require_implemented_language(args.language)
    compiler = resolve_compiler(args.compiler)
    constructor = resolve_constructor(args.constructor)
    libraries = normalize_libraries(args.library or [])
    generator = validate_generator(args.generator or "")

    kits[name] = Kit(
        name=name,
        language=language.code,
        # 配置里统一保存可执行文件路径；根目录 / bin 目录输入都会被规范化到这里。
        compiler=str(compiler.executable),
        constructor=str(constructor),
        generator=generator,
        libraries=libraries,
    )
    store.save(kits)
    print(f"已添加配置：{name}")
    return 0


def cmd_set(args) -> int:
    store = ConfigStore()
    kits = store.load()
    target_name = args.kitname
    kit = _require_kit(kits, target_name)
    changed = False

    # 改名要最先校验，避免改到一半才发现重名。
    new_name = target_name
    if args.new_name is not None:
        new_name = validate_kit_name(args.new_name)
        if new_name in kits:
            raise JcevnsError("该配置已存在")
        changed = True

    if args.language is not None:
        kit.language = require_implemented_language(args.language).code
        changed = True
    if args.compiler is not None:
        kit.compiler = str(resolve_compiler(args.compiler).executable)
        changed = True
    if args.constructor is not None:
        kit.constructor = str(resolve_constructor(args.constructor))
        changed = True
    if args.generator is not None:
        kit.generator = validate_generator(args.generator)
        changed = True
    if args.library is not None:
        # 只要出现 --library 就是全量替换；不带值表示清空库列表。
        kit.libraries = normalize_libraries(args.library)
        changed = True

    if not changed:
        raise JcevnsError(
            "没有指定要修改的内容（可用 --new-name / --language / --compiler / "
            "--constructor / --library）"
        )

    kit.name = new_name
    if new_name == target_name:
        kits[target_name] = kit
    else:
        # 保留其它 kit 的原有顺序，只替换这一个键。
        renamed: dict[str, Kit] = {}
        for key, value in kits.items():
            if key == target_name:
                renamed[new_name] = kit
            else:
                renamed[key] = value
        kits = renamed
    store.save(kits)

    if new_name != target_name:
        print(f"已更新配置：{target_name} → {new_name}")
    else:
        print(f"已更新配置：{target_name}")
    return 0


def _select_targets(args, kits: dict[str, Kit]) -> tuple[bool, list[str]]:
    """解析 del / clear 的目标；返回 (是否 --all, kit 名称列表)。"""
    if args.all:
        return True, list(kits.keys())
    names = list(args.kits)
    if not names:
        raise JcevnsError("请指定 kit 名称，或使用 --all")
    missing = [name for name in names if name not in kits]
    if missing:
        raise JcevnsError("配置不存在：" + "、".join(missing))
    # 去重但保留顺序，避免同一个名字删/清两次。
    unique: list[str] = []
    for name in names:
        if name not in unique:
            unique.append(name)
    return False, unique


def cmd_del(args) -> int:
    store = ConfigStore()
    kits = store.load()
    is_all, names = _select_targets(args, kits)

    if is_all:
        if not kits:
            print("没有可删除的配置")
            return 0
        count = len(kits)
        store.save({})
        print(f"已删除全部配置（{count} 个）")
        return 0

    for name in names:
        kits.pop(name, None)
    store.save(kits)
    for name in names:
        print(f"已删除配置：{name}")
    return 0


def cmd_clear(args) -> int:
    store = ConfigStore()
    kits = store.load()
    is_all, names = _select_targets(args, kits)

    if is_all:
        if not kits:
            print("没有配置可清空")
            return 0
        for kit in kits.values():
            # 全清空：语言、编译器、构造器、库全部清除，但名字保留。
            kit.language = ""
            kit.compiler = ""
            kit.constructor = ""
            kit.generator = ""
            kit.libraries = []
        store.save(kits)
        print(f"已清空全部配置的字段（保留 {len(kits)} 个 kit 名称）")
        return 0

    for name in names:
        kit = kits[name]
        kit.language = ""
        kit.compiler = ""
        kit.constructor = ""
        kit.generator = ""
        kit.libraries = []
    store.save(kits)
    for name in names:
        print(f"已清空配置：{name}")
    return 0


def _eval_mode() -> str | None:
    mode = os.environ.get("JCEVNS_SHELL_EVAL")
    return mode if mode in ("powershell", "posix") else None


def cmd_use(args) -> int:
    store = ConfigStore()
    kit = _require_kit(store.load(), args.kit)
    kit_env = build_kit_environment(kit)
    eval_mode = _eval_mode()

    # --ide 直接写当前工作目录的 CMakeUserPresets.json。
    if args.ide:
        target = write_cmake_user_presets(Path.cwd(), kit)
        names = preset_names(kit.name)
        message = (
            f"已写入 CMake 预设：{target}"
            f"（{names['debug']}、{names['release']}）"
        )
        if not eval_mode:
            # 在 shell 集成里，这句提示稍后会作为脚本里的输出语句生成。
            print(message)

    if eval_mode:
        overrides = activation_overrides(kit_env, os.environ)
        messages = []
        if args.ide:
            names = preset_names(kit.name)
            messages.append(
                f"已写入 CMake 预设：{Path.cwd() / 'CMakeUserPresets.json'}"
                f"（{names['debug']}、{names['release']}）"
            )
        messages.append(f"已切换环境：{kit.name}")
        if eval_mode == "powershell":
            sys.stdout.write(render_powershell_activation(overrides, messages))
        else:
            sys.stdout.write(render_posix_activation(overrides, messages))
        # 成功提示被写成 shell 输出语句；stderr 只留给真正的错误。
        return 0

    if args.ide:
        # 没有 shell 集成时只能生成预设，不能直接改当前终端。
        print("提示：当前终端没有加载 JCEvns shell 函数，环境变量不会在这里切换。")
        print("     需要立即切换请使用 jcevns shell <kit>，或先加载 shell 集成。")
        return 0

    raise JcevnsError(
        "当前终端没有加载 Jcevns shell 集成，无法修改它的环境变量。\n"
        "  PowerShell：在 $PROFILE 加入  Invoke-Expression (& jcevns init powershell | Out-String)\n"
        "  bash/zsh  ：在启动文件加入  eval \"$(jcevns init bash)\"（zsh 换成 init zsh）\n"
        "  或者使用  jcevns shell <kit> 开新终端、jcevns run <kit> -- <命令> 临时运行，\n"
        "  或在当前目录生成 CMake 预设：jcevns use <kit> --ide"
    )


def cmd_global(args) -> int:
    if args.clear:
        if args.kit:
            raise JcevnsError("使用 --clear 时不要再指定 kit 名称")
        result = clear_global()
        if not result.changed:
            print("没有发现 Jcevns 写入的持久环境，无需清理。")
            return 0
        if result.platform == "windows":
            print("已清理 Jcevns 写入的用户环境变量。")
            if result.removed_variables:
                print("已删除：" + "、".join(result.removed_variables))
            if result.path_cleaned:
                print("已从用户 PATH 移除 %JCEVNS_PATH%。")
            if result.cmake_prefix_cleaned:
                print("已清理 CMAKE_PREFIX_PATH 中由 Jcevns 注入的目录。")
            print("新开的终端和 IDE 才会生效；已经打开的终端需要重新打开。")
        else:
            print("已清理 Jcevns 写入的全局环境。")
            if result.script_removed:
                print(f"已删除全局环境文件：{result.script_path}")
            if result.startup_files:
                print("已从 shell 启动文件移除受管区块：")
                for startup_file in result.startup_files:
                    print(f"  {startup_file}")
            print("新开终端后生效；当前终端需要重新打开。")
        print("配置里的 kit 未改动。")
        return 0
    if not args.kit:
        raise JcevnsError(
            "缺少 kit 名称：jcevns global <kit>；或使用 jcevns global --clear 清理"
        )
    store = ConfigStore()
    kit = _require_kit(store.load(), args.kit)
    kit_env = build_kit_environment(kit)
    result = apply_global(kit_env)

    if result.platform == "windows":
        print(f"已写入用户环境变量：{kit.name}")
        print("新开的终端和 IDE 才会生效；当前终端可运行 jcevns use 立即切换。")
        print("（已确保用户 PATH 中含 %JCEVNS_PATH%；以后切换只改 JCEVNS_* 的值。）")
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
    store = ConfigStore()
    kit = _require_kit(store.load(), args.kit)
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
    store = ConfigStore()
    kit = _require_kit(store.load(), args.kit)
    kit_env = build_kit_environment(kit)
    env = build_child_environment(kit_env, os.environ)

    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise JcevnsError("缺少要运行的命令：jcevns run <kit> -- <命令 ...>")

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
