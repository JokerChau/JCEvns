"""C/C++ 共用的语言适配器实现。

C 和 Cpp 在 Jcevns 里是两个独立语言（各自有 kit、环境变量前缀），但底层
工具链识别、MSVC 环境和 CMake 预设逻辑相同，所以共用这一个适配器实现。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .compilers import (
    normalize_libraries,
    resolve_compiler,
    resolve_constructor,
    validate_generator,
)
from .env_spec import (
    KitEnvironment,
    TrackedList,
    dedupe_entries,
    is_case_insensitive,
)
from .errors import JcevnsError
from .languages import FieldSpec, Language
from .models import Kit
from .msvc import capture_msvc_environment


class CppAdapter:
    """C 与 C++ 共用的语言适配器。"""

    def __init__(self, language: Language) -> None:
        self.language = language
        self.fields: tuple[FieldSpec, ...] = (
            FieldSpec(
                name="compiler",
                flag="--compiler",
                short_flag="-c",
                metavar="PATH",
                help=(
                    "编译器可执行文件（g++.exe / clang++.exe / cl.exe 等），"
                    "或包含它的根目录 / bin 目录"
                ),
                set_help="修改编译器路径",
                required=True,
            ),
            FieldSpec(
                name="constructor",
                flag="--constructor",
                short_flag="-b",
                metavar="PATH",
                help=(
                    "构建器可执行文件（ninja.exe、nmake.exe、jom.exe、"
                    "make.exe、MSBuild.exe 等）或包含它的目录"
                ),
                set_help="修改构建器路径",
                required=True,
            ),
            FieldSpec(
                name="libraries",
                flag="--library",
                short_flag="-L",
                metavar="PATH",
                help="库目录，可写多个或多次；省略表示没有库",
                set_help="全量替换库目录（原有库会被删除）；只写 -L 不带值表示清空库",
                kind="path_list",
            ),
            FieldSpec(
                name="generator",
                flag="--generator",
                short_flag="-g",
                metavar="NAME",
                help=(
                    "可选：显式指定 CMake 生成器（如 'Visual Studio 18 2026'、"
                    "'MSYS Makefiles'）；省略时按构建器自动判断"
                ),
                set_help="显式指定 CMake 生成器；传空字符串表示恢复按构建器自动判断",
            ),
        )

    # ---- 环境变量命名 -----------------------------------------------------
    def _var(self, suffix: str) -> str:
        return f"JCEVNS_{self.language.env_prefix}_{suffix}"

    def path_variable(self) -> str:
        return self._var("PATH")

    def extra_env_variable(self) -> str:
        return self._var("EXTRA_ENV")

    def tracked_variables(self) -> tuple[tuple[str, str], ...]:
        return (("CMAKE_PREFIX_PATH", self._var("CMAKE_PREFIX_PATH")),)

    def managed_variable_names(self) -> tuple[str, ...]:
        return (
            self._var("KIT"),
            self._var("HOME"),
            self._var("COMPILER"),
            self._var("CONSTRUCTOR"),
            self._var("LIBRARIES"),
            self._var("PATH"),
            self._var("CMAKE_PREFIX_PATH"),
            self._var("EXTRA_ENV"),
        )

    # ---- 字段 -------------------------------------------------------------
    def default_fields(self) -> dict[str, Any]:
        return {"compiler": "", "constructor": "", "generator": "", "libraries": []}

    def normalize_field(self, name: str, value: Any) -> Any:
        if name == "compiler":
            return str(resolve_compiler(str(value)).executable)
        if name == "constructor":
            return str(resolve_constructor(str(value)))
        if name == "generator":
            return validate_generator("" if value is None else str(value))
        if name == "libraries":
            if isinstance(value, str):
                return normalize_libraries([value])
            return normalize_libraries(value or [])
        raise JcevnsError(f"{self.language.display_name} 不支持字段：{name}")

    def _values(self, kit: Kit) -> dict[str, Any]:
        defaults = self.default_fields()
        values: dict[str, Any] = {}
        for name, default in defaults.items():
            if name not in kit.fields:
                values[name] = default
                continue
            value = kit.fields[name]
            if name == "libraries":
                if not isinstance(value, list) or not all(
                    isinstance(item, str) for item in value
                ):
                    raise JcevnsError(
                        f"kit “{kit.name}” 的 libraries 字段必须是字符串数组"
                    )
                values[name] = list(value)
            elif isinstance(value, str):
                values[name] = value
            else:
                raise JcevnsError(f"kit “{kit.name}” 的 {name} 字段必须是字符串")
        return values

    # ---- 环境 -------------------------------------------------------------
    def build_environment(self, kit: Kit) -> KitEnvironment:
        if kit.language != self.language.code:
            raise JcevnsError(
                f"kit “{kit.name}” 的语言是 {kit.language}，"
                f"与适配器 {self.language.code} 不一致"
            )
        values = self._values(kit)
        if not any(values.values()):
            raise JcevnsError(f"kit “{kit.name}” 已被清空，请先用 jcevns set 补全")
        if not values["compiler"] or not values["constructor"]:
            raise JcevnsError(
                f"kit “{kit.name}” 配置不完整（缺少 compiler / constructor），"
                "请先用 jcevns set 补全"
            )

        compiler = resolve_compiler(values["compiler"])
        constructor = resolve_constructor(values["constructor"])
        libraries = dedupe_entries(values["libraries"], is_case_insensitive())

        extra_variables: dict[str, str] = {}
        extra_path_entries: list[str] = []
        if compiler.kind == "msvc":
            if compiler.vcvars is None:
                raise JcevnsError("MSVC 配置缺少 vcvars64.bat；请重新设置 --compiler")
            msvc_env = capture_msvc_environment(compiler.vcvars)
            extra_variables = dict(msvc_env.variables)
            extra_path_entries = list(msvc_env.path_entries)

        path_entries = [
            str(compiler.bin_dir),
            *extra_path_entries,
            str(constructor.parent),
        ]
        # 可扩展：不同语言 / 库可能需要额外运行目录。当前约定是库根目录下
        # 的 bin/ 存在就加入 PATH（Qt 套件就是这种布局）。
        # TODO: 可扩展：Linux/macOS 动态库运行时路径（LD_LIBRARY_PATH /
        # DYLD_LIBRARY_PATH）可在各语言适配器中补充。
        for library in libraries:
            bin_dir = os.path.join(library, "bin")
            if os.path.isdir(bin_dir):
                path_entries.append(bin_dir)
        path_entries = dedupe_entries(path_entries, is_case_insensitive())

        path_value = os.pathsep.join(path_entries)
        libraries_value = os.pathsep.join(libraries)
        cmake_prefix_value = os.pathsep.join(libraries)
        variables = {
            self._var("KIT"): kit.name,
            self._var("HOME"): str(compiler.root),
            self._var("COMPILER"): str(compiler.executable),
            self._var("CONSTRUCTOR"): str(constructor),
            self._var("LIBRARIES"): libraries_value,
            self._var("PATH"): path_value,
            self._var("CMAKE_PREFIX_PATH"): cmake_prefix_value,
            self._var("EXTRA_ENV"): os.pathsep.join(
                sorted(extra_variables, key=str.casefold)
            ),
        }
        return KitEnvironment(
            language=kit.language,
            variables=variables,
            path_entries=tuple(path_entries),
            path_variable=self.path_variable(),
            extra_variables=extra_variables,
            extra_env_variable=self.extra_env_variable(),
            tracked_lists=(
                TrackedList(
                    env_name="CMAKE_PREFIX_PATH",
                    tracker_name=self._var("CMAKE_PREFIX_PATH"),
                    entries=tuple(libraries),
                ),
            ),
            managed_variables=self.managed_variable_names(),
        )

    # ---- IDE 预设 ---------------------------------------------------------
    def apply_ide(self, kit: Kit, project_dir: Path) -> str:
        # TODO: 可扩展：不同语言可以在这里生成各自的 IDE / 项目配置；
        # C/C++ 目前走 CMakeUserPresets.json。
        from .presets import preset_names, write_cmake_user_presets

        target = write_cmake_user_presets(project_dir, kit)
        names = preset_names(self.language.code, kit.name)
        return (
            f"已写入 CMake 预设：{target}"
            f"（{names['debug']}、{names['release']}）"
        )
