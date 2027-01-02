"""`jcevns use <kit> --ide` 使用的 CMakeUserPresets.json 生成与合并。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Sequence

from .compilers import (
    CompilerInfo,
    cmake_generator_for_builder,
    classify_builder,
    resolve_compiler,
    resolve_constructor,
    sibling_compilers,
    validate_generator,
)
from .errors import JcevnsError
from .languages import get_language
from .models import Kit
from .msvc import capture_msvc_environment

PRESETS_VERSION = 3
PRESETS_FILENAME = "CMakeUserPresets.json"


def preset_names(language_code: str, kit_name: str) -> dict[str, str]:
    """返回该 kit 管理的两个预设名。

    预设名带语言 code：不同语言可以有同名 kit，放在同一个项目里时
    它们的预设不能互相覆盖。
    """
    base = f"jcevns-{language_code}-{kit_name}"
    return {
        "debug": f"{base}-debug",
        "release": f"{base}-release",
    }


def _generator_plan(
    kit: Kit,
    compiler: CompilerInfo,
    constructor: Path,
) -> tuple[str, dict[str, str], dict[str, str], bool]:
    """解析生成器、公共 cache 变量、MSVC 额外环境和是否多配置。"""
    generator_field = kit.fields.get("generator", "")
    if generator_field:
        generator = validate_generator(generator_field)
    else:
        generator = cmake_generator_for_builder(constructor)
        if generator is None:
            if classify_builder(constructor) == "msbuild":
                raise JcevnsError(
                    "无法从 MSBuild 路径推断 Visual Studio 版本；请用 --generator "
                    "显式指定生成器，例如 --generator \"Visual Studio 18 2026\""
                )
            raise JcevnsError(
                "无法识别这个构建器，无法生成 CMake 预设（支持 ninja、mingw32-make、"
                f"make、gmake、nmake、jom、msbuild）；也可用 --generator 显式指定：{constructor}"
            )

    is_visual_studio = generator.startswith("Visual Studio ")
    msvc_only = generator in ("NMake Makefiles", "NMake Makefiles JOM") or is_visual_studio
    non_msvc_only = generator in (
        "MinGW Makefiles",
        "MSYS Makefiles",
        "Unix Makefiles",
    )
    if msvc_only and compiler.kind != "msvc":
        raise JcevnsError(
            f"CMake 生成器 “{generator}” 需要 MSVC 编译器（cl.exe）；"
            f"当前 kit 的编译器是 {compiler.kind}"
        )
    if non_msvc_only and compiler.kind == "msvc":
        raise JcevnsError(
            f"CMake 生成器 “{generator}” 不能和 MSVC 编译器一起使用；"
            "MSVC 请用 Ninja、NMake Makefiles、NMake Makefiles JOM 或 Visual Studio 生成器"
        )

    cache_common: dict[str, str] = {
        "CMAKE_EXPORT_COMPILE_COMMANDS": "ON",
    }
    # Visual Studio 生成器由 CMake 自己使用 MSBuild，不写入 CMAKE_MAKE_PROGRAM。
    if not is_visual_studio:
        cache_common["CMAKE_MAKE_PROGRAM"] = str(constructor)

    if compiler.kind == "msvc":
        # MSVC 的 cl.exe 由 CMake 从环境/PATH 中探测，尤其 Visual Studio
        # 生成器会自己选择工具集，因此不写 CMAKE_C/CXX_COMPILER。
        pass
    else:
        c_compiler, cxx_compiler = sibling_compilers(compiler)
        if c_compiler is not None:
            cache_common["CMAKE_C_COMPILER"] = str(c_compiler)
        if cxx_compiler is not None:
            cache_common["CMAKE_CXX_COMPILER"] = str(cxx_compiler)
        if not c_compiler and not cxx_compiler:
            raise JcevnsError("没有找到可写入 CMake 预设的 C / C++ 编译器")
    libraries = kit.fields.get("libraries", [])
    if libraries:
        cache_common["CMAKE_PREFIX_PATH"] = ";".join(libraries)

    environment: dict[str, str] = {}
    if compiler.kind == "msvc" and not is_visual_studio:
        if compiler.vcvars is None:
            raise JcevnsError("MSVC 配置缺少 vcvars64.bat；请重新设置 --compiler")
        msvc_env = capture_msvc_environment(compiler.vcvars)
        environment.update(msvc_env.variables)
        if msvc_env.path_entries:
            environment["PATH"] = (
                ";".join(msvc_env.path_entries) + ";$penv{PATH}"
            )

    return generator, cache_common, environment, is_visual_studio


def build_configure_presets(
    kit: Kit,
    compiler: CompilerInfo,
    constructor: Path,
) -> list[dict[str, Any]]:
    """构造 Debug / Release 两个 configure preset。"""
    generator, cache_common, environment, is_visual_studio = _generator_plan(
        kit, compiler, constructor
    )
    names = preset_names(kit.language, kit.name)
    presets: list[dict[str, Any]] = []
    for build_type, key in (("Debug", "debug"), ("Release", "release")):
        cache_variables = dict(cache_common)
        if not is_visual_studio:
            cache_variables["CMAKE_BUILD_TYPE"] = build_type
        preset: dict[str, Any] = {
            "name": names[key],
            "displayName": f"{kit.name} {build_type} (JCEvns)",
            "generator": generator,
            "binaryDir": f"${{sourceDir}}/out/build/{names[key]}",
            "cacheVariables": cache_variables,
        }
        if environment:
            preset["environment"] = dict(environment)
        presets.append(preset)
    return presets


def build_build_presets(
    kit: Kit,
    compiler: CompilerInfo,
    constructor: Path,
    configure_presets: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """为 configure preset 构造对应的 build preset。

    MSVC 的 makefile 类生成器在真正编译时也需要 INCLUDE/LIB 等环境；
    configure preset 的 environment 只作用于 configure 阶段，所以 build
    preset 必须再带一份环境。Visual Studio 生成器是多配置的，用
    build preset 的 configuration 字段明确 Debug / Release。
    """
    _, _, environment, is_visual_studio = _generator_plan(
        kit, compiler, constructor
    )
    presets: list[dict[str, Any]] = []
    for configure in configure_presets:
        name = configure["name"]
        build_type = "Release" if name.endswith("-release") else "Debug"
        preset: dict[str, Any] = {
            "name": f"{name}-build",
            "displayName": f"{kit.name} {build_type} Build (JCEvns)",
            "configurePreset": name,
        }
        if is_visual_studio:
            preset["configuration"] = build_type
        if environment:
            preset["environment"] = dict(environment)
        presets.append(preset)
    return presets


def _merge_preset_array(
    existing: list[Any],
    new_presets: Sequence[dict[str, Any]],
) -> list[Any]:
    new_by_name = {preset["name"]: preset for preset in new_presets}
    added: set[str] = set()
    merged: list[Any] = []
    for preset in existing:
        if isinstance(preset, dict) and preset.get("name") in new_by_name:
            name = preset["name"]
            merged.append(new_by_name[name])
            added.add(name)
        else:
            merged.append(preset)
    for preset in new_presets:
        if preset["name"] not in added:
            merged.append(preset)
            added.add(preset["name"])
    return merged


def merge_configure_presets(
    existing: dict[str, Any] | None,
    new_presets: Sequence[dict[str, Any]],
    new_build_presets: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """把新的 configure/build 预设合并进已有的 CMakeUserPresets 数据。

    只覆盖同名（jcevns-<lang>-<kit>-...）的预设，保留其它用户的预设。
    """
    if existing is None:
        merged: dict[str, Any] = {
            "version": PRESETS_VERSION,
            "configurePresets": list(new_presets),
        }
        if new_build_presets is not None:
            merged["buildPresets"] = list(new_build_presets)
        return merged

    version = existing.get("version")
    if not isinstance(version, int) or version < PRESETS_VERSION:
        raise JcevnsError(
            f"已有的 {PRESETS_FILENAME} 版本过低（需要 version >= {PRESETS_VERSION}），"
            "请升级或在 CMake 中打开后重试"
        )

    raw_configure = existing.get("configurePresets", [])
    if not isinstance(raw_configure, list):
        raise JcevnsError(f"已有的 {PRESETS_FILENAME} 中 configurePresets 不是数组")

    merged = dict(existing)
    merged["version"] = version
    merged["configurePresets"] = _merge_preset_array(raw_configure, new_presets)
    if new_build_presets is not None:
        raw_build = existing.get("buildPresets", [])
        if not isinstance(raw_build, list):
            raise JcevnsError(
                f"已有的 {PRESETS_FILENAME} 中 buildPresets 不是数组"
            )
        merged["buildPresets"] = _merge_preset_array(raw_build, new_build_presets)
    return merged


def write_cmake_user_presets(project_dir: Path, kit: Kit) -> Path:
    """在当前项目目录生成 / 合并 CMakeUserPresets.json，返回文件路径。"""
    if kit.is_empty():
        raise JcevnsError(f"kit “{kit.name}” 已被清空，请先用 jcevns set 补全")
    compiler_value = kit.fields.get("compiler", "")
    constructor_value = kit.fields.get("constructor", "")
    if not compiler_value:
        raise JcevnsError(f"kit “{kit.name}” 缺少编译器，请先用 jcevns set 补全")
    if not constructor_value:
        raise JcevnsError(f"kit “{kit.name}” 缺少构建器，请先用 jcevns set 补全")
    language = get_language(kit.language)
    if language is None:
        raise JcevnsError(f"kit “{kit.name}” 使用了无法识别的语言：{kit.language}")
    if not language.implemented:
        raise JcevnsError(f"无法识别该语言：{kit.language}")

    compiler = resolve_compiler(compiler_value)
    constructor = resolve_constructor(constructor_value)
    new_presets = build_configure_presets(kit, compiler, constructor)
    new_build_presets = build_build_presets(
        kit, compiler, constructor, new_presets
    )

    target = project_dir / PRESETS_FILENAME
    existing: dict[str, Any] | None = None
    if target.exists():
        try:
            raw = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise JcevnsError(f"读取 {target} 失败：{exc}") from exc
        if not isinstance(raw, dict):
            raise JcevnsError(f"已有的 {target} 顶层必须是 JSON 对象")
        existing = raw

    merged = merge_configure_presets(existing, new_presets, new_build_presets)
    text = json.dumps(merged, ensure_ascii=False, indent=2) + "\n"

    temp_path = target.with_name(f"{target.name}.tmp-{os.getpid()}")
    try:
        temp_path.write_text(text, encoding="utf-8")
        os.replace(temp_path, target)
    except OSError as exc:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise JcevnsError(f"写入 {target} 失败：{exc}") from exc
    return target
