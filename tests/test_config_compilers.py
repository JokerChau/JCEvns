"""配置读写、路径规范化、语言注册表的测试。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from _support import make_executable, make_library, make_toolchain

from jcevns.compilers import (
    classify_builder,
    cmake_generator_for_builder,
    is_ninja_constructor,
    normalize_libraries,
    resolve_compiler,
    resolve_constructor,
    sibling_compilers,
)
from jcevns.config import ConfigStore
from jcevns.errors import JcevnsError
from jcevns.languages import (
    require_implemented_language,
    resolve_language,
)
from jcevns.models import Kit
from jcevns.paths import validate_kit_name


class TempDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)


class ConfigStoreTests(TempDirTest):
    def test_roundtrip(self) -> None:
        store = ConfigStore(self.tmp / "config.json")
        kits = {
            "myCEnv": Kit(
                name="myCEnv",
                language="cpp",
                compiler="E:/x/bin/g++.exe",
                constructor="E:/x/ninja.exe",
                libraries=["E:/qt"],
            ),
            "empty": Kit(name="empty"),
        }
        store.save(kits)
        loaded = store.load()
        self.assertEqual(list(loaded), ["myCEnv", "empty"])
        self.assertEqual(loaded["myCEnv"], kits["myCEnv"])
        self.assertTrue(loaded["empty"].is_empty())

        data = json.loads(store.path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertIn("myCEnv", data["kits"])
        self.assertEqual(list(self.tmp.glob("config.json.tmp-*")), [])

    def test_missing_file_is_empty(self) -> None:
        store = ConfigStore(self.tmp / "missing.json")
        self.assertEqual(store.load(), {})

    def test_bad_json_and_version(self) -> None:
        path = self.tmp / "config.json"
        path.write_text("{bad", encoding="utf-8")
        with self.assertRaisesRegex(JcevnsError, "不是合法的 JSON"):
            ConfigStore(path).load()
        path.write_text('{"version": 99, "kits": {}}', encoding="utf-8")
        with self.assertRaisesRegex(JcevnsError, "不支持的配置文件版本"):
            ConfigStore(path).load()
        path.write_text("[]", encoding="utf-8")
        with self.assertRaisesRegex(JcevnsError, "格式不正确"):
            ConfigStore(path).load()

    def test_bad_kit_payload(self) -> None:
        path = self.tmp / "config.json"
        path.write_text(
            json.dumps({"version": 1, "kits": {"x": {"libraries": "not-a-list"}}}),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(JcevnsError, "libraries"):
            ConfigStore(path).load()


class PathAndNameTests(TempDirTest):
    def test_kit_name_validation(self) -> None:
        for name in ("myCEnv", "qt612-mingw", "gcc16", "我的环境", "a.b+c"):
            self.assertEqual(validate_kit_name(name), name)
        for name in ("", "a b", "a/b", "a:b", "-bad", ".", "../evil", "a\\b"):
            with self.assertRaises(JcevnsError, msg=name):
                validate_kit_name(name)

    def test_config_dir_override(self) -> None:
        from jcevns.paths import config_dir

        old = os.environ.get("JCEVNS_CONFIG_DIR")
        try:
            os.environ["JCEVNS_CONFIG_DIR"] = str(self.tmp / "c")
            self.assertEqual(config_dir(), self.tmp / "c")
        finally:
            if old is None:
                os.environ.pop("JCEVNS_CONFIG_DIR", None)
            else:
                os.environ["JCEVNS_CONFIG_DIR"] = old


class CompilerTests(TempDirTest):
    def test_resolve_from_root_exe_and_bin_dir(self) -> None:
        tc = make_toolchain(self.tmp)
        for value in (tc.root, tc.compiler, tc.bin_dir):
            info = resolve_compiler(str(value))
            self.assertEqual(info.executable, tc.compiler)
            self.assertEqual(info.bin_dir, tc.bin_dir)
            self.assertEqual(info.root, tc.root)
            self.assertEqual(info.kind, "gcc")
            c_compiler, cxx_compiler = sibling_compilers(info)
            self.assertEqual(c_compiler, tc.c_compiler)
            self.assertEqual(cxx_compiler, tc.compiler)

    def test_resolve_clang_and_siblings(self) -> None:
        suffix = ".exe" if os.name == "nt" else ""
        root = self.tmp / "llvm-mingw"
        bin_dir = root / "bin"
        clang = make_executable(bin_dir / f"clang{suffix}")
        clangxx = make_executable(bin_dir / f"clang++{suffix}")
        info = resolve_compiler(str(root))
        self.assertEqual(info.executable, clangxx)
        self.assertEqual(info.kind, "clang")
        self.assertEqual(sibling_compilers(info), (clang, clangxx))

    def test_msvc_is_todo(self) -> None:
        suffix = ".exe" if os.name == "nt" else ""
        root = self.tmp / "msvc"
        make_executable(root / "bin" / f"cl{suffix}")
        with self.assertRaisesRegex(JcevnsError, "MSVC 仍在开发中"):
            resolve_compiler(str(root))
        with self.assertRaisesRegex(JcevnsError, "MSVC 仍在开发中"):
            resolve_compiler(str(root / "bin" / f"cl{suffix}"))

    def test_unknown_and_missing_paths(self) -> None:
        with self.assertRaisesRegex(JcevnsError, "编译器路径不存在"):
            resolve_compiler(str(self.tmp / "nope"))
        make_executable(self.tmp / "random.exe")
        with self.assertRaisesRegex(JcevnsError, "无法识别编译器"):
            resolve_compiler(str(self.tmp / "random.exe"))
        empty_dir = self.tmp / "empty"
        empty_dir.mkdir()
        with self.assertRaisesRegex(JcevnsError, "无法识别编译器"):
            resolve_compiler(str(empty_dir))

    def test_constructor_file_and_dir(self) -> None:
        tc = make_toolchain(self.tmp)
        self.assertEqual(resolve_constructor(str(tc.ninja)), tc.ninja)
        self.assertEqual(resolve_constructor(str(tc.ninja_dir)), tc.ninja)
        self.assertTrue(is_ninja_constructor(tc.ninja))
        make = make_executable(self.tmp / "make.exe")
        self.assertEqual(resolve_constructor(str(make)), make)
        self.assertFalse(is_ninja_constructor(make))
        empty_dir = self.tmp / "no-builder-dir"
        empty_dir.mkdir()
        with self.assertRaisesRegex(JcevnsError, "找不到受支持的构建器"):
            resolve_constructor(str(empty_dir))
        with self.assertRaisesRegex(JcevnsError, "构建器路径不存在"):
            resolve_constructor(str(self.tmp / "missing-ninja"))

    def test_constructor_directory_supports_mingw_make(self) -> None:
        suffix = ".exe" if os.name == "nt" else ""
        make_dir = self.tmp / "make-bin"
        make_dir.mkdir()
        mingw_make = make_executable(make_dir / f"mingw32-make{suffix}")
        make = make_executable(make_dir / f"make{suffix}")
        # 同目录同时存在时，Windows 优先 mingw32-make；类 Unix 优先 make。
        expected = make if os.name != "nt" else mingw_make
        self.assertEqual(resolve_constructor(str(make_dir)), expected)

    def test_builder_classification_and_generators(self) -> None:
        suffix = ".exe" if os.name == "nt" else ""
        cases = [
            ("ninja", "ninja", "Ninja"),
            ("ninja-build", "ninja", "Ninja"),
            ("mingw32-make", "mingw-make", "MinGW Makefiles"),
            ("make", "make", "MinGW Makefiles" if os.name == "nt" else "Unix Makefiles"),
            ("gmake", "make", "MinGW Makefiles" if os.name == "nt" else "Unix Makefiles"),
        ]
        for name, kind, generator in cases:
            path = make_executable(self.tmp / f"{name}{suffix}")
            self.assertEqual(classify_builder(path), kind, name)
            self.assertEqual(cmake_generator_for_builder(path), generator, name)
        unknown = make_executable(self.tmp / f"custom-builder{suffix}")
        self.assertIsNone(classify_builder(unknown))
        self.assertIsNone(cmake_generator_for_builder(unknown))

    def test_libraries_normalize(self) -> None:
        lib_a = make_library(self.tmp, "lib-a")
        lib_b = make_library(self.tmp, "lib-b")
        got = normalize_libraries([str(lib_a), str(lib_b), str(lib_a)])
        self.assertEqual(got, [str(lib_a), str(lib_b)])
        with self.assertRaisesRegex(JcevnsError, "库路径不存在"):
            normalize_libraries([str(self.tmp / "missing")])
        file_path = make_executable(self.tmp / "file.txt")
        with self.assertRaisesRegex(JcevnsError, "库路径必须是目录"):
            normalize_libraries([str(file_path)])


class LanguageTests(unittest.TestCase):
    def test_aliases_and_todo(self) -> None:
        for token in ("C", "c++", "CPP", "cxx"):
            self.assertEqual(require_implemented_language(token).code, "cpp")
        self.assertEqual(resolve_language("java").display_name, "Java")
        with self.assertRaisesRegex(JcevnsError, "^仍在开发中$"):
            require_implemented_language("Java")
        with self.assertRaisesRegex(JcevnsError, "未知语言"):
            require_implemented_language("brainfuck")


if __name__ == "__main__":
    unittest.main()
