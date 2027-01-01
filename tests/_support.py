"""测试共用的小工具：临时工具链、隔离环境、命令行调用。"""

from __future__ import annotations

import contextlib
import io
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from jcevns.cli import main

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"

JCEVNS_ENV_KEYS = (
    "JCEVNS_CONFIG_DIR",
    "JCEVNS_SHELL_EVAL",
    "JCEVNS_KIT",
    "JCEVNS_LANGUAGE",
    "JCEVNS_HOME",
    "JCEVNS_COMPILER",
    "JCEVNS_CONSTRUCTOR",
    "JCEVNS_LIBRARIES",
    "JCEVNS_PATH",
    "JCEVNS_CMAKE_PREFIX_PATH",
)


def make_executable(path: Path, text: str = "fake") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if os.name != "nt":
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@dataclass
class Toolchain:
    root: Path
    bin_dir: Path
    compiler: Path
    c_compiler: Path
    ninja: Path
    ninja_dir: Path
    qt: Path


def make_toolchain(base: Path, variant: str = "a") -> Toolchain:
    """创建一套假的 GCC + Ninja + Qt 目录结构（只用于路径/环境测试）。"""
    root = base / f"toolchain-{variant}"
    bin_dir = root / "bin"
    suffix = ".exe" if os.name == "nt" else ""
    compiler = make_executable(bin_dir / f"g++{suffix}")
    c_compiler = make_executable(bin_dir / f"gcc{suffix}")

    ninja_dir = base / f"ninja-{variant}"
    ninja = make_executable(ninja_dir / f"ninja{suffix}")

    qt = base / f"qt-{variant}"
    make_executable(qt / "bin" / f"qmake{suffix}")
    (qt / "lib" / "cmake" / "Qt6").mkdir(parents=True, exist_ok=True)
    return Toolchain(
        root=root,
        bin_dir=bin_dir,
        compiler=compiler,
        c_compiler=c_compiler,
        ninja=ninja,
        ninja_dir=ninja_dir,
        qt=qt,
    )


def make_library(base: Path, name: str) -> Path:
    library = base / name
    (library / "bin").mkdir(parents=True, exist_ok=True)
    return library


@contextlib.contextmanager
def isolated_env(config_dir: Path, **extra: str | None):
    """隔离 JCEVNS_* 变量并指定配置目录，退出时完整还原。"""
    old = {key: os.environ.get(key) for key in JCEVNS_ENV_KEYS}
    try:
        for key in JCEVNS_ENV_KEYS:
            os.environ.pop(key, None)
        os.environ["JCEVNS_CONFIG_DIR"] = str(config_dir)
        for key, value in extra.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run_cli(args: list[str]) -> tuple[int, str, str]:
    """在当前进程中运行命令行，捕获 stdout / stderr。"""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


def add_kit_args(toolchain: Toolchain, name: str = "kit", language: str = "C") -> list[str]:
    return [
        "add",
        "--language", language,
        "--kitname", name,
        "--compiler", str(toolchain.root),
        "--constructor", str(toolchain.ninja),
        "--library", str(toolchain.qt),
    ]

