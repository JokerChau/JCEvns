"""环境变量计算、PATH / CMAKE_PREFIX_PATH 合并和 shell 赋值脚本的测试。"""

from __future__ import annotations

import os
import shlex
import tempfile
import unittest
from pathlib import Path

from _support import make_library, make_toolchain

from jcevns.environment import (
    KitEnvironment,
    activation_overrides,
    build_child_environment,
    build_kit_environment,
    merge_path_list,
    render_posix_activation,
    render_powershell_activation,
)
from jcevns.errors import JcevnsError
from jcevns.models import Kit


class EnvironmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.tc = make_toolchain(self.tmp, "a")

    def make_kit_env(self, tc) -> KitEnvironment:
        kit = Kit(
            name=f"kit-{tc.root.name}",
            language="cpp",
            compiler=str(tc.compiler),
            constructor=str(tc.ninja),
            libraries=[str(tc.qt)],
        )
        return build_kit_environment(kit)

    def test_kit_environment_fields(self) -> None:
        env = self.make_kit_env(self.tc)
        self.assertEqual(
            env.path_entries,
            (str(self.tc.bin_dir), str(self.tc.ninja_dir), str(self.tc.qt / "bin")),
        )
        self.assertEqual(env.cmake_prefix_entries, (str(self.tc.qt),))
        v = env.variables
        self.assertEqual(v["JCEVNS_KIT"], "kit-toolchain-a")
        self.assertEqual(v["JCEVNS_LANGUAGE"], "cpp")
        self.assertEqual(v["JCEVNS_HOME"], str(self.tc.root))
        self.assertEqual(v["JCEVNS_COMPILER"], str(self.tc.compiler))
        self.assertEqual(v["JCEVNS_CONSTRUCTOR"], str(self.tc.ninja))
        self.assertEqual(v["JCEVNS_LIBRARIES"], str(self.tc.qt))
        self.assertEqual(v["JCEVNS_CMAKE_PREFIX_PATH"], str(self.tc.qt))
        self.assertEqual(v["JCEVNS_PATH"], os.pathsep.join(env.path_entries))

    def test_second_library_bin_is_added_to_path(self) -> None:
        lib_b = make_library(self.tmp, "lib-b")
        kit = Kit(
            name="kit",
            language="cpp",
            compiler=str(self.tc.compiler),
            constructor=str(self.tc.ninja),
            libraries=[str(self.tc.qt), str(lib_b)],
        )
        env = build_kit_environment(kit)
        self.assertIn(str(lib_b / "bin"), env.path_entries)
        self.assertEqual(env.cmake_prefix_entries, (str(self.tc.qt), str(lib_b)))

    def test_incomplete_or_unknown_kit_errors(self) -> None:
        empty = Kit(name="empty")
        with self.assertRaisesRegex(JcevnsError, "已被清空"):
            build_kit_environment(empty)
        partial = Kit(name="partial", language="cpp", compiler=str(self.tc.compiler))
        with self.assertRaisesRegex(JcevnsError, "配置不完整"):
            build_kit_environment(partial)
        unknown = Kit(
            name="unknown", language="brainfuck",
            compiler=str(self.tc.compiler), constructor=str(self.tc.ninja),
        )
        with self.assertRaisesRegex(JcevnsError, "无法识别的语言"):
            build_kit_environment(unknown)

    def test_switch_removes_old_kit_entries(self) -> None:
        tc_b = make_toolchain(self.tmp, "b")
        env_a = self.make_kit_env(self.tc)
        env_b = self.make_kit_env(tc_b)
        base = {
            "PATH": os.pathsep.join(["/base/bin", "/other"]),
            "CMAKE_PREFIX_PATH": "/base/prefix",
        }
        after_a = build_child_environment(env_a, base)
        self.assertEqual(
            after_a["PATH"].split(os.pathsep),
            [*env_a.path_entries, "/base/bin", "/other"],
        )
        self.assertEqual(
            after_a["CMAKE_PREFIX_PATH"].split(os.pathsep),
            [str(self.tc.qt), "/base/prefix"],
        )

        after_b = build_child_environment(env_b, after_a)
        path_entries = after_b["PATH"].split(os.pathsep)
        self.assertEqual(path_entries[: len(env_b.path_entries)], list(env_b.path_entries))
        self.assertIn("/base/bin", path_entries)
        self.assertIn("/other", path_entries)
        for old in env_a.path_entries:
            self.assertNotIn(old, path_entries)
        self.assertEqual(
            after_b["CMAKE_PREFIX_PATH"].split(os.pathsep),
            [str(tc_b.qt), "/base/prefix"],
        )
        self.assertEqual(after_b["JCEVNS_KIT"], env_b.variables["JCEVNS_KIT"])
        self.assertEqual(after_b["JCEVNS_COMPILER"], str(tc_b.compiler))

        # 再次切回 A 不应累积重复项。
        back = build_child_environment(env_a, after_b)
        back_entries = back["PATH"].split(os.pathsep)
        self.assertEqual(len(back_entries), len(set(e.casefold() for e in back_entries)))
        self.assertNotIn(str(tc_b.bin_dir), back_entries)

    def test_merge_path_list_case_and_duplicates(self) -> None:
        merged = merge_path_list(
            "C:\\Base;C:\\Old\\bin;c:\\base",
            "c:\\old\\BIN",
            ["C:\\New\\bin", "C:\\New\\bin"],
            sep=";",
            case_insensitive=True,
        )
        self.assertEqual(merged, "C:\\New\\bin;C:\\Base")

    def test_activation_overrides_unsets_empty_cmake(self) -> None:
        env = KitEnvironment(
            variables={
                "JCEVNS_KIT": "new",
                "JCEVNS_LANGUAGE": "cpp",
                "JCEVNS_HOME": "/opt/new",
                "JCEVNS_COMPILER": "/opt/new/bin/g++",
                "JCEVNS_CONSTRUCTOR": "/opt/new/bin/ninja",
                "JCEVNS_LIBRARIES": "",
                "JCEVNS_PATH": "/opt/new/bin",
                "JCEVNS_CMAKE_PREFIX_PATH": "",
            },
            path_entries=("/opt/new/bin",),
            cmake_prefix_entries=(),
        )
        base = {
            "PATH": "/base/bin",
            "CMAKE_PREFIX_PATH": "/old/qt",
            "JCEVNS_PATH": "/old/bin",
            "JCEVNS_CMAKE_PREFIX_PATH": "/old/qt",
        }
        overrides = activation_overrides(env, base)
        self.assertEqual(
            overrides["PATH"],
            os.pathsep.join(["/opt/new/bin", "/base/bin"]),
        )
        self.assertIsNone(overrides["CMAKE_PREFIX_PATH"])
        self.assertEqual(overrides["JCEVNS_KIT"], "new")
        self.assertEqual(overrides["JCEVNS_LIBRARIES"], "")

    def test_extra_variables_are_applied_and_cleaned_on_switch(self) -> None:
        def make_env(kit: str, extras: dict[str, str]) -> KitEnvironment:
            names = os.pathsep.join(sorted(extras, key=str.casefold))
            return KitEnvironment(
                variables={
                    "JCEVNS_KIT": kit,
                    "JCEVNS_LANGUAGE": "cpp",
                    "JCEVNS_HOME": "/opt/toolchain",
                    "JCEVNS_COMPILER": "/opt/toolchain/cl.exe",
                    "JCEVNS_CONSTRUCTOR": "/opt/toolchain/nmake.exe",
                    "JCEVNS_LIBRARIES": "",
                    "JCEVNS_PATH": "/opt/toolchain",
                    "JCEVNS_CMAKE_PREFIX_PATH": "",
                    "JCEVNS_EXTRA_ENV": names,
                },
                path_entries=("/opt/toolchain",),
                cmake_prefix_entries=(),
                extra_variables=extras,
            )

        msvc_env = make_env(
            "msvc",
            {"INCLUDE": "C:\\new\\include", "LIB": "C:\\new\\lib"},
        )
        base = {
            "PATH": "C:\\Windows",
            "JCEVNS_PATH": "",
            "JCEVNS_EXTRA_ENV": "INCLUDE;OLDVAR",
            "INCLUDE": "C:\\old\\include",
            "OLDVAR": "old-value",
            "OTHER": "keep-me",
        }
        child = build_child_environment(msvc_env, base)
        self.assertEqual(child["INCLUDE"], "C:\\new\\include")
        self.assertEqual(child["LIB"], "C:\\new\\lib")
        self.assertNotIn("OLDVAR", child)
        self.assertEqual(child["OTHER"], "keep-me")
        self.assertEqual(child["JCEVNS_EXTRA_ENV"], "INCLUDE;LIB")

        overrides = activation_overrides(msvc_env, base)
        self.assertEqual(overrides["INCLUDE"], "C:\\new\\include")
        self.assertEqual(overrides["LIB"], "C:\\new\\lib")
        self.assertIsNone(overrides["OLDVAR"])

        # 切回没有额外变量的 kit：MSVC 注入的 INCLUDE/LIB 要被取消，其它变量保留。
        plain_env = make_env("plain", {})
        child2 = build_child_environment(plain_env, child)
        self.assertNotIn("INCLUDE", child2)
        self.assertNotIn("LIB", child2)
        self.assertEqual(child2["OTHER"], "keep-me")
        self.assertEqual(child2["JCEVNS_EXTRA_ENV"], "")
        overrides2 = activation_overrides(plain_env, child)
        self.assertIsNone(overrides2["INCLUDE"])
        self.assertIsNone(overrides2["LIB"])

    def test_render_activation_quoting(self) -> None:
        path_value = "/a b/bin:/c'd/bin"
        overrides = {
            "PATH": path_value,
            "CMAKE_PREFIX_PATH": None,
            "JCEVNS_KIT": "it's",
        }
        posix = render_posix_activation(overrides)
        quoted_kit = shlex.quote("it's")
        expected = (
            "# jcevns-eval\n"
            f"export PATH={shlex.quote(path_value)}\n"
            "unset CMAKE_PREFIX_PATH\n"
            f"export JCEVNS_KIT={quoted_kit}\n"
        )
        self.assertEqual(posix, expected)
        powershell = render_powershell_activation(overrides)
        self.assertTrue(powershell.startswith("# jcevns-eval\n"))
        self.assertIn("$env:PATH = '/a b/bin:/c''d/bin'", powershell)
        self.assertIn("Remove-Item Env:CMAKE_PREFIX_PATH -ErrorAction SilentlyContinue", powershell)
        self.assertIn("$env:JCEVNS_KIT = 'it''s'", powershell)


if __name__ == "__main__":
    unittest.main()
