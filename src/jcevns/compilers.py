"""编译器与构建器路径识别。

支持自带 bin/include/lib 的 GCC / Clang（MinGW、llvm-mingw、类 Unix 的
gcc/clang），以及需要 vcvars64 环境的 MSVC cl.exe。
"""

from __future__ import annotations

import os
import re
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
    vcvars:     MSVC 的 vcvars64.bat 路径；非 MSVC 为 None
    """

    executable: Path
    bin_dir: Path
    root: Path
    kind: str
    vcvars: Path | None = None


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
        # clang-cl 需要另一套 MSVC 兼容参数支持，目前单独留 TODO。
        return "clang-cl" if stem.endswith("clang-cl") else "clang"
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


def _version_key(text: str) -> tuple[int, ...]:
    numbers = tuple(int(part) for part in re.findall(r"\d+", text))
    return numbers or (0,)


def _find_msvc_in_layout(directory: Path) -> Path | None:
    """在常见的 MSVC 目录形态中查找 cl.exe。

    支持：cl.exe 所在目录、VS 安装根目录（VC/Tools/MSVC/<版本>）、
    MSVC 版本目录（bin/Hostx64/x64/cl.exe）、版本下的 bin 目录
    （Hostx64/x64/cl.exe）。只支持 x64 工具链。
    """
    # TODO: 可扩展：支持 x86 / ARM64 工具链（Hostx86/x64、Hostx64/arm64 等），
    # 并配套选择对应的 vcvars 脚本；目前只用 Hostx64\x64 与 vcvars64.bat。
    direct = directory / "cl.exe"
    if _is_executable(direct):
        return direct

    candidates: list[tuple[tuple[int, ...], Path]] = []
    msvc_root = directory / "VC" / "Tools" / "MSVC"
    if msvc_root.is_dir():
        for version_dir in msvc_root.iterdir():
            candidate = version_dir / "bin" / "Hostx64" / "x64" / "cl.exe"
            if _is_executable(candidate):
                candidates.append((_version_key(version_dir.name), candidate))
    for candidate in (
        directory / "bin" / "Hostx64" / "x64" / "cl.exe",
        directory / "Hostx64" / "x64" / "cl.exe",
    ):
        if _is_executable(candidate):
            candidates.append(((0,), candidate))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def _find_vcvars64(executable: Path) -> Path | None:
    """从 cl.exe 向上查找 Visual Studio 的 vcvars64.bat。"""
    for ancestor in (executable.parent, *executable.parents):
        candidate = ancestor / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
        if candidate.is_file():
            return candidate
    return None


def resolve_compiler(path_value: str) -> CompilerInfo:
    """识别用户给的编译器路径。

    参数既可以是编译器可执行文件，也可以是包含 bin/ 的根目录，
    还可以直接是 bin 目录。配置里最终保存可执行文件路径。
    """
    path = to_absolute_path(path_value)
    if not path.exists():
        raise JcevnsError(f"编译器路径不存在：{path}")

    if path.is_dir():
        executable = _find_msvc_in_layout(path)
        if executable is None:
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
    if kind == "clang-cl":
        # TODO: 可扩展：clang-cl 走 MSVC 兼容环境，需要专门的编译器/参数识别。
        raise JcevnsError("clang-cl 仍在开发中；目前支持 MSVC cl.exe、MinGW/GCC、Clang")

    bin_dir = executable.parent
    if kind == "msvc":
        if os.name != "nt":
            raise JcevnsError("MSVC 只在 Windows 上受支持")
        vcvars = _find_vcvars64(executable)
        if vcvars is None:
            raise JcevnsError(
                "找不到 vcvars64.bat：请让 --compiler 指向 Visual Studio 的 cl.exe、"
                f"其所在目录或 Visual Studio 安装目录：{executable}"
            )
        root = vcvars.parents[3] if len(vcvars.parents) > 3 else bin_dir
        return CompilerInfo(
            executable=executable,
            bin_dir=bin_dir,
            root=root,
            kind="msvc",
            vcvars=vcvars,
        )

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
            "（ninja / ninja-build / nmake / jom / msbuild / mingw32-make / make / gmake）："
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
    "nmake": "nmake",
    "jom": "jom",
    "msbuild": "msbuild",
    "mingw32-make": "mingw-make",
    "make": "make",
    "gmake": "make",
}


def _builder_stem(path: Path) -> str:
    name = path.name.lower()
    return name[:-4] if name.endswith(".exe") else name


def classify_builder(constructor: Path) -> str | None:
    """按文件名识别构建器类型；无法识别返回 None。

    # TODO: 可扩展：接入新的 CMake 生成器/构建器时，在这里登记名称，
    # 并在 cmake_generator_for_builder() 中映射到对应的 CMake 生成器。
    """
    return _BUILDER_KINDS.get(_builder_stem(constructor))


def builder_discovery_names() -> tuple[str, ...]:
    """在目录中查找构建器时依次尝试的文件名。"""
    suffix = _exe_suffix()
    if os.name == "nt":
        names = (
            "ninja",
            "ninja-build",
            "nmake",
            "jom",
            "msbuild",
            "mingw32-make",
            "make",
            "gmake",
        )
    else:
        names = ("ninja", "ninja-build", "make", "gmake", "mingw32-make")
    return tuple(f"{name}{suffix}" for name in names)


_VS_VERSION_GENERATORS: dict[str, str] = {
    "2015": "Visual Studio 14 2015",
    "2017": "Visual Studio 15 2017",
    "2019": "Visual Studio 16 2019",
    "2022": "Visual Studio 17 2022",
    "2026": "Visual Studio 18 2026",
    "14": "Visual Studio 14 2015",
    "15": "Visual Studio 15 2017",
    "16": "Visual Studio 16 2019",
    "17": "Visual Studio 17 2022",
    "18": "Visual Studio 18 2026",
}


def visual_studio_generator_for_msbuild(msbuild: Path) -> str | None:
    """从 ...\\Microsoft Visual Studio\\<版本>\\...\\MSBuild.exe 推断生成器。"""
    parts = list(msbuild.parts)
    for index, part in enumerate(parts[:-1]):
        if part.casefold() == "microsoft visual studio":
            return _VS_VERSION_GENERATORS.get(parts[index + 1].casefold())
    return None


def _looks_like_msys_make(constructor: Path) -> bool:
    """判断 Windows 上的 make/gmake 是否来自 MSYS 环境。"""
    parts = [part.casefold() for part in constructor.parts]
    if any("msys" in part for part in parts):
        return True
    return (
        constructor.parent.name.casefold() == "bin"
        and constructor.parent.parent.name.casefold() == "usr"
    )


def cmake_generator_for_builder(constructor: Path) -> str | None:
    """把构建器映射为 CMake 的生成器名称；无法识别时返回 None。

    - ninja / ninja-build -> Ninja
    - mingw32-make -> MinGW Makefiles
    - make / gmake -> Windows 下 MSYS 路径用 MSYS Makefiles，否则 MinGW Makefiles；
      类 Unix 下用 Unix Makefiles
    - nmake -> NMake Makefiles
    - jom -> NMake Makefiles JOM
    - msbuild -> 按所在 Visual Studio 版本推断 Visual Studio 生成器

    TODO: 可扩展：其它 CMake 生成器 / 其它构建器。
    """
    kind = classify_builder(constructor)
    if kind == "ninja":
        return "Ninja"
    if kind == "mingw-make":
        return "MinGW Makefiles"
    if kind == "make":
        if os.name == "nt":
            return "MSYS Makefiles" if _looks_like_msys_make(constructor) else "MinGW Makefiles"
        return "Unix Makefiles"
    if kind == "nmake":
        return "NMake Makefiles"
    if kind == "jom":
        return "NMake Makefiles JOM"
    if kind == "msbuild":
        return visual_studio_generator_for_msbuild(constructor)
    return None


_GENERATOR_NAMES = {
    "Ninja",
    "MinGW Makefiles",
    "NMake Makefiles",
    "NMake Makefiles JOM",
    "MSYS Makefiles",
    "Unix Makefiles",
}
_VISUAL_STUDIO_GENERATOR_RE = re.compile(r"^Visual Studio \d{1,2} \d{4}$")


def validate_generator(value: str) -> str:
    """校验显式 --generator 覆盖值；空字符串表示自动判断。"""
    text = value.strip()
    if not text:
        return ""
    if text in _GENERATOR_NAMES or _VISUAL_STUDIO_GENERATOR_RE.match(text):
        return text
    raise JcevnsError(
        f"不支持的 CMake 生成器：{value}。支持 Ninja、MinGW Makefiles、"
        "NMake Makefiles、NMake Makefiles JOM、MSYS Makefiles、Unix Makefiles，"
        "以及 Visual Studio <版本> <年份>（例如 Visual Studio 18 2026）"
    )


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
