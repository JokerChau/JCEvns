"""编译器与构建器路径识别。

第一版只处理自带 bin/include/lib、可以靠 PATH 切换的 GCC / Clang
（包括 MinGW、llvm-mingw 和类 Unix 系统上的 gcc/clang）。
MSVC 的 cl.exe 需要 vcvars 设置 INCLUDE/LIB，留到后续版本。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .errors import JcevnsError
from .paths import to_absolute_path


@dataclass(frozen=True)
class CompilerInfo:
    """规范化后的编译器位置。

    executable: 编译器可执行文件（如 .../bin/g++.exe）
    bin_dir:    可执行文件所在目录，会被加入 PATH
    root:       编译器根目录（bin 的上一级，如 .../mingw64）
    kind:       gcc / clang / msvc
    """

    executable: Path
    bin_dir: Path
    root: Path
    kind: str


def _exe_suffix() -> str:
    return ".exe" if os.name == "nt" else ""


def _preferred_names() -> tuple[str, ...]:
    suffix = _exe_suffix()
    return (
        f"g++{suffix}",
        f"clang++{suffix}",
        f"gcc{suffix}",
        f"clang{suffix}",
        f"cl{suffix}",
    )


def _classify_name(name: str) -> str | None:
    """根据文件名判断编译器类型；无法判断返回 None。"""
    lower = name.lower()
    stem = lower[:-4] if lower.endswith(".exe") else lower

    if stem == "cl":
        return "msvc"
    if "clang" in stem:
        # clang-cl 走 MSVC 兼容环境，不支持靠 PATH 直接切换。
        return "msvc" if stem.endswith("clang-cl") else "clang"
    if stem.endswith("g++") or stem.endswith("gcc"):
        return "gcc"
    return None


def _classify_path(path: Path) -> str | None:
    """先看文件名，再看符号链接解析后的真实文件名。"""
    kind = _classify_name(path.name)
    if kind is not None:
        return kind
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return None
    return _classify_name(resolved.name)


def _is_executable(path: Path) -> bool:
    if not path.is_file():
        return False
    if os.name == "nt":
        return True
    return os.access(path, os.X_OK)


def _find_in_directory(directory: Path) -> Path | None:
    """先按常见名字找，再退回到扫描目录。"""
    for name in _preferred_names():
        candidate = directory / name
        if _is_executable(candidate):
            return candidate

    # 交叉编译器的名字带前缀，如 x86_64-w64-mingw32-g++.exe。
    # TODO: 可扩展：为交叉编译器提供按目标三元组选择的规则。
    candidates: list[Path] = []
    try:
        children = list(directory.iterdir())
    except OSError:
        children = []
    for child in children:
        if not _is_executable(child):
            continue
        kind = _classify_path(child)
        if kind is not None:
            candidates.append(child)
    if not candidates:
        return None

    def rank(path: Path) -> tuple[int, str]:
        stem = path.name.lower()
        if "++" in stem:
            priority = 0
        elif "clang" in stem:
            priority = 1
        elif "gcc" in stem:
            priority = 2
        else:
            priority = 3
        return (priority, stem)

    return sorted(candidates, key=rank)[0]


def resolve_compiler(path_value: str) -> CompilerInfo:
    """识别用户给的编译器路径。

    参数既可以是编译器可执行文件，也可以是包含 bin/ 的根目录，
    还可以直接是 bin 目录。配置里最终保存可执行文件路径。
    """
    path = to_absolute_path(path_value)
    if not path.exists():
        raise JcevnsError(f"编译器路径不存在：{path}")

    if path.is_dir():
        bin_dir = path / "bin" if (path / "bin").is_dir() else path
        executable = _find_in_directory(bin_dir)
        if executable is None:
            raise JcevnsError(
                f"无法识别编译器：{path} 里找不到 g++、clang++、gcc、clang 或 cl.exe"
            )
    elif path.is_file():
        executable = path
    else:
        raise JcevnsError(f"编译器路径不是普通文件或目录：{path}")

    kind = _classify_path(executable)
    if kind is None:
        raise JcevnsError(
            f"无法识别编译器（需要 g++、clang++、gcc、clang 或 cl.exe）：{executable}"
        )
    if not _is_executable(executable):
        raise JcevnsError(f"编译器不是可执行文件：{executable}")
    if kind == "msvc":
        # TODO: 可扩展：MSVC 需要定位 vcvars64.bat（或 Visual Studio 生成器），
        # 并生成 INCLUDE / LIB / Windows SDK 环境；目前尚未实现。
        raise JcevnsError("MSVC 仍在开发中；目前支持 MinGW / Clang")

    bin_dir = executable.parent
    root = bin_dir.parent if bin_dir.name.lower() == "bin" else bin_dir
    return CompilerInfo(executable=executable, bin_dir=bin_dir, root=root, kind=kind)


def resolve_constructor(path_value: str) -> Path:
    """识别构建器路径（可执行文件，或包含受支持构建器的目录）。"""
    path = to_absolute_path(path_value)
    if not path.exists():
        raise JcevnsError(f"构建器路径不存在：{path}")

    if path.is_dir():
        # 同一目录里有多个构建器时，按这里的顺序选第一个（优先 Ninja）。
        for name in builder_discovery_names():
            candidate = path / name
            if _is_executable(candidate):
                return candidate
        raise JcevnsError(
            "构建器目录里找不到受支持的构建器"
            "（ninja / ninja-build / mingw32-make / make / gmake）："
            f"{path}"
        )

    if not path.is_file():
        raise JcevnsError(f"构建器路径不是普通文件或目录：{path}")
    if not _is_executable(path):
        raise JcevnsError(f"构建器不是可执行文件：{path}")
    return path


_BUILDER_KINDS: dict[str, str] = {
    "ninja": "ninja",
    "ninja-build": "ninja",
    "mingw32-make": "mingw-make",
    "make": "make",
    "gmake": "make",
}


def _builder_stem(path: Path) -> str:
    name = path.name.lower()
    return name[:-4] if name.endswith(".exe") else name


def classify_builder(constructor: Path) -> str | None:
    """按文件名识别构建器类型；无法识别返回 None。

    # TODO: 可扩展：接入 NMake / JOM 等 MSVC 侧构建器时，在这里登记名称，
    # 并在 cmake_generator_for_builder() 中映射到对应的 CMake 生成器。
    """
    return _BUILDER_KINDS.get(_builder_stem(constructor))


def builder_discovery_names() -> tuple[str, ...]:
    """在目录中查找构建器时依次尝试的文件名。"""
    suffix = _exe_suffix()
    if os.name == "nt":
        names = ("ninja", "ninja-build", "mingw32-make", "make", "gmake")
    else:
        # TODO: 可扩展：这里默认 make 是 Unix Makefiles 的构建器；
        # 如要支持 NMake / JOM / MSYS Makefiles，需要增加它们的查找和生成器规则。
        names = ("ninja", "ninja-build", "make", "gmake", "mingw32-make")
    return tuple(f"{name}{suffix}" for name in names)


def cmake_generator_for_builder(constructor: Path) -> str | None:
    """把构建器映射为 CMake 的生成器名称；无法识别时返回 None。

    - ninja / ninja-build -> Ninja
    - mingw32-make -> MinGW Makefiles
    - make / gmake -> Windows 下按 MinGW Makefiles，类 Unix 下按 Unix Makefiles

    TODO: 可扩展：NMake Makefiles、NMake Makefiles JOM、MSYS Makefiles 等。
    """
    kind = classify_builder(constructor)
    if kind == "ninja":
        return "Ninja"
    if kind == "mingw-make":
        return "MinGW Makefiles"
    if kind == "make":
        return "MinGW Makefiles" if os.name == "nt" else "Unix Makefiles"
    return None


def is_ninja_constructor(constructor: Path) -> bool:
    """判断构建器是不是 Ninja（保留给旧测试/调用方使用）。"""
    return classify_builder(constructor) == "ninja"


def normalize_libraries(libraries: Iterable[str]) -> list[str]:
    """校验库目录并去重，保留用户给出的顺序。"""
    result: list[str] = []
    seen: set[str] = set()
    for raw in libraries:
        path = to_absolute_path(raw)
        if not path.exists():
            raise JcevnsError(f"库路径不存在：{path}")
        if not path.is_dir():
            raise JcevnsError(f"库路径必须是目录：{path}")
        key = os.path.normcase(str(path))
        if key in seen:
            continue
        seen.add(key)
        result.append(str(path))
    return result


def sibling_compilers(info: CompilerInfo) -> tuple[Path | None, Path | None]:
    """尽力找出同目录的 C 与 C++ 编译器，用于生成 CMake 预设。

    返回 (C 编译器, C++ 编译器)，找不到的那个为 None。
    """
    executable = info.executable
    suffix = executable.suffix if os.name == "nt" else ""
    stem = executable.name[: -len(suffix)] if suffix else executable.name
    lower = stem.lower()
    c_executable: Path | None = None
    cxx_executable: Path | None = None

    def existing(name: str) -> Path | None:
        candidate = info.bin_dir / name
        return candidate if _is_executable(candidate) else None

    if kind := _classify_path(executable):
        if kind == "msvc":
            return (None, None)

    # 注意：clang++ 也以 g++ 结尾，必须先判断 clang++。
    if lower.endswith("clang++"):
        cxx_executable = executable
        c_name = stem[:-2] + suffix  # clang++ → clang
        c_executable = existing(c_name)
    elif lower.endswith("g++"):
        cxx_executable = executable
        c_name = stem[:-3] + "gcc" + suffix
        c_executable = existing(c_name)
    elif lower.endswith("gcc"):
        c_executable = executable
        cxx_name = stem[:-3] + "g++" + suffix
        cxx_executable = existing(cxx_name)
    elif lower.endswith("clang"):
        c_executable = executable
        cxx_name = stem + "++" + suffix
        cxx_executable = existing(cxx_name)
    else:
        # TODO: 可扩展：其他编译器家族（如 icx）在此提供 C/C++ 配对规则。
        cxx_executable = executable

    return (c_executable, cxx_executable)
