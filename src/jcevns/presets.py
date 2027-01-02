"""`jcevns use <kit> --ide` 使用的 CMakeUserPresets.json 生成与合并。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Sequence

from .compilers import (
    CompilerInfo,
    cmake_generator_for_builder,
    resolve_compiler,
    resolve_constructor,
    sibling_compilers,
)
from .errors import JcevnsError
from .languages import get_language
from .models import Kit

PRESETS_VERSION = 3
PRESETS_FILENAME = "CMakeUserPresets.json"


def preset_names(kit_name: str) -> dict[str, str]:
    """返回该 kit 管理的两个预设名。"""
    base = f"jcevns-{kit_name}"
    return {
        "debug": f"{base}-debug",
        "release": f"{base}-release",
    }


def build_configure_presets(
    kit: Kit,
    compiler: CompilerInfo,
    constructor: Path,
) -> list[dict[str, Any]]:
    """构造 Debug / Release 两个 configure preset。"""
    generator = cmake_generator_for_builder(constructor)
    if generator is None:
        # TODO: 可扩展：按构建器类型支持 NMake / JOM / Visual Studio 生成器，
        # 或允许 kit 额外保存 generator 字段。
        raise JcevnsError(
            "无法识别这个构建器，无法生成 CMake 预设（支持 ninja、"
            f"mingw32-make、make、gmake）：{constructor}"
        )

    c_compiler, cxx_compiler = sibling_compilers(compiler)
    cache_common: dict[str, str] = {
        "CMAKE_MAKE_PROGRAM": str(constructor),
        "CMAKE_EXPORT_COMPILE_COMMANDS": "ON",
    }
    if c_compiler is not None:
        cache_common["CMAKE_C_COMPILER"] = str(c_compiler)
    if cxx_compiler is not None:
        cache_common["CMAKE_CXX_COMPILER"] = str(cxx_compiler)
    if not c_compiler and not cxx_compiler:
        raise JcevnsError("没有找到可写入 CMake 预设的 C / C++ 编译器")
    if kit.libraries:
        cache_common["CMAKE_PREFIX_PATH"] = ";".join(kit.libraries)

    names = preset_names(kit.name)
    presets: list[dict[str, Any]] = []
    for build_type, key in (("Debug", "debug"), ("Release", "release")):
        cache_variables = dict(cache_common)
        cache_variables["CMAKE_BUILD_TYPE"] = build_type
        presets.append(
            {
                "name": names[key],
                "displayName": f"{kit.name} {build_type} (JCEvns)",
                "generator": generator,
                "binaryDir": f"${{sourceDir}}/out/build/{names[key]}",
                "cacheVariables": cache_variables,
            }
        )
    return presets


def merge_configure_presets(
    existing: dict[str, Any] | None,
    new_presets: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """把新预设合并进已有的 CMakeUserPresets 数据。

    只覆盖同名（jcevns-<kit>-debug/release）的预设，保留其它用户的预设。
    """
    if existing is None:
        return {
            "version": PRESETS_VERSION,
            "configurePresets": list(new_presets),
        }

    version = existing.get("version")
    if not isinstance(version, int) or version < PRESETS_VERSION:
        raise JcevnsError(
            f"已有的 {PRESETS_FILENAME} 版本过低（需要 version >= {PRESETS_VERSION}），"
            "请升级或在 CMake 中打开后重试"
        )

    raw_configure = existing.get("configurePresets", [])
    if not isinstance(raw_configure, list):
        raise JcevnsError(f"已有的 {PRESETS_FILENAME} 中 configurePresets 不是数组")

    new_by_name = {preset["name"]: preset for preset in new_presets}
    added: set[str] = set()
    merged_configure: list[Any] = []
    for preset in raw_configure:
        if isinstance(preset, dict) and preset.get("name") in new_by_name:
            name = preset["name"]
            merged_configure.append(new_by_name[name])
            added.add(name)
        else:
            merged_configure.append(preset)
    for preset in new_presets:
        if preset["name"] not in added:
            merged_configure.append(preset)
            added.add(preset["name"])

    merged = dict(existing)
    merged["version"] = version
    merged["configurePresets"] = merged_configure
    return merged


def write_cmake_user_presets(project_dir: Path, kit: Kit) -> Path:
    """在当前项目目录生成 / 合并 CMakeUserPresets.json，返回文件路径。"""
    if kit.is_empty():
        raise JcevnsError(f"kit “{kit.name}” 已被清空，请先用 jcevns set 补全")
    if not kit.compiler:
        raise JcevnsError(f"kit “{kit.name}” 缺少编译器，请先用 jcevns set 补全")
    if not kit.constructor:
        raise JcevnsError(f"kit “{kit.name}” 缺少构建器，请先用 jcevns set 补全")
    language = get_language(kit.language)
    if language is None:
        raise JcevnsError(f"kit “{kit.name}” 使用了无法识别的语言：{kit.language}")
    if not language.implemented:
        raise JcevnsError("仍在开发中")

    compiler = resolve_compiler(kit.compiler)
    constructor = resolve_constructor(kit.constructor)
    new_presets = build_configure_presets(kit, compiler, constructor)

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

    merged = merge_configure_presets(existing, new_presets)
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
