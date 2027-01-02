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
    TrackedList,
    activation_overrides,
    build_child_environment,
    build_kit_environment,
    merge_path_list,
    render_posix_activation,
    render_powershell_activation,
)
from jcevns.errors import JcevnsError
from jcevns.models import Kit


def make_synthetic(
    prefix: str,
    language: str,
    kit: str,
    extras: dict[str, str],
    libraries: tuple[str, ...] = (),
) -> KitEnvironment:
    """构造不依赖真实工具链的 KitEnvironment，用来测试环境切换规则。"""
    managed = tuple(
        f"JCEVNS_{prefix}_{suffix}"
        for suffix in (
            "KIT",
            "HOME",
            "COMPILER",
            "CONSTRUCTOR",
            "LIBRARIES",
            "PATH",
            "CMAKE_PREFIX_PATH",
            "EXTRA_ENV",
        )
    )
    variables = {
        managed[0]: kit,
        managed[1]: "/opt/toolchain",
        managed[2]: "/opt/toolchain/cl.exe",
        managed[3]: "/opt/toolchain/nmake.exe",
        managed[4]: "",
        managed[5]: "/opt/toolchain",
        managed[6]: os.pathsep.join(libraries),
        managed[7]: os.pathsep.join(sorted(extras, key=str.casefold)),
    }
    return KitEnvironment(
        language=language,
        variables=variables,
        path_entries=("/opt/toolchain",),
        path_variable=managed[5],
        extra_variables=dict(extras),
        extra_env_variable=managed[7],
        tracked_lists=(
            TrackedList(
                env_name="CMAKE_PREFIX_PATH",
                tracker_name=managed[6],
                entries=tuple(libraries),
            ),
        ),
        managed_variables=managed,
    )


class EnvironmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.tc = make_toolchain(self.tmp, "a")

    def make_kit_env(self, tc, language: str = "cpp") -> KitEnvironment:
        kit = Kit(
            name=f"kit-{tc.root.name}",
            language=language,
            fields={
                "compiler": str(tc.compiler),
                "constructor": str(tc.ninja),
                "generator": "",
                "libraries": [str(tc.qt)],
            },
        )
        return build_kit_environment(kit)

    def test_kit_environment_fields(self) -> None:
        env = self.make_kit_env(self.tc)
        self.assertEqual(
            env.path_entries,
            (str(self.tc.bin_dir), str(self.tc.ninja_dir), str(self.tc.qt / "bin")),
        )
        self.assertEqual(
            env.tracked_lists,
            (
                TrackedList(
                    "CMAKE_PREFIX_PATH",
                    "JCEVNS_CPP_CMAKE_PREFIX_PATH",
                    (str(self.tc.qt),),
                ),
            ),
        )
        v = env.variables
        self.assertEqual(v["JCEVNS_CPP_KIT"], "kit-toolchain-a")
        self.assertEqual(v["JCEVNS_CPP_HOME"], str(self.tc.root))
        self.assertEqual(v["JCEVNS_CPP_COMPILER"], str(self.tc.compiler))
        self.assertEqual(v["JCEVNS_CPP_CONSTRUCTOR"], str(self.tc.ninja))
        self.assertEqual(v["JCEVNS_CPP_LIBRARIES"], str(self.tc.qt))
        self.assertEqual(v["JCEVNS_CPP_CMAKE_PREFIX_PATH"], str(self.tc.qt))
        self.assertEqual(
            v["JCEVNS_CPP_PATH"], os.pathsep.join(env.path_entries)
        )
        self.assertNotIn("JCEVNS_CPP_LANGUAGE", v)

    def test_c_uses_c_prefix_and_no_language_variable(self) -> None:
        env = self.make_kit_env(self.tc, language="c")
        self.assertIn("JCEVNS_C_KIT", env.variables)
        self.assertIn("JCEVNS_C_PATH", env.variables)
        self.assertFalse(
            any(key.endswith("_LANGUAGE") for key in env.variables)
        )

    def test_second_library_bin_is_added_to_path(self) -> None:
        lib_b = make_library(self.tmp, "lib-b")
        kit = Kit(
            name="kit",
            language="cpp",
            fields={
                "compiler": str(self.tc.compiler),
                "constructor": str(self.tc.ninja),
                "libraries": [str(self.tc.qt), str(lib_b)],
            },
        )
        env = build_kit_environment(kit)
        self.assertIn(str(lib_b / "bin"), env.path_entries)
        self.assertEqual(
            env.tracked_lists[0].entries, (str(self.tc.qt), str(lib_b))
        )

    def test_incomplete_or_unknown_kit_errors(self) -> None:
        empty = Kit(name="empty", language="cpp")
        with self.assertRaisesRegex(JcevnsError, "已被清空"):
            build_kit_environment(empty)
        partial = Kit(
            name="partial",
            language="cpp",
            fields={"compiler": str(self.tc.compiler)},
        )
        with self.assertRaisesRegex(JcevnsError, "配置不完整"):
            build_kit_environment(partial)
        unknown = Kit(
            name="unknown",
            language="brainfuck",
            fields={
                "compiler": str(self.tc.compiler),
                "constructor": str(self.tc.ninja),
            },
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
        self.assertEqual(
            after_b["JCEVNS_CPP_KIT"], env_b.variables["JCEVNS_CPP_KIT"]
        )
        self.assertEqual(after_b["JCEVNS_CPP_COMPILER"], str(tc_b.compiler))

        # 再次切回 A 不应累积重复项。
        back = build_child_environment(env_a, after_b)
        back_entries = back["PATH"].split(os.pathsep)
        self.assertEqual(len(back_entries), len(set(e.casefold() for e in back_entries)))
        self.assertNotIn(str(tc_b.bin_dir), back_entries)

    def test_c_and_cpp_coexist_and_keep_each_other(self) -> None:
        tc_cpp = make_toolchain(self.tmp, "b")
        tc_c2 = make_toolchain(self.tmp, "c")
        env_c = self.make_kit_env(self.tc, language="c")
        env_cpp = self.make_kit_env(tc_cpp, language="cpp")
        env_c2 = self.make_kit_env(tc_c2, language="c")

        base = {"PATH": "/base/bin", "CMAKE_PREFIX_PATH": "/base/prefix"}
        after_cpp = build_child_environment(env_cpp, base)
        after_c = build_child_environment(env_c, after_cpp)

        self.assertEqual(
            after_c["PATH"].split(os.pathsep),
            [*env_c.path_entries, *env_cpp.path_entries, "/base/bin"],
        )
        self.assertEqual(
            after_c["CMAKE_PREFIX_PATH"].split(os.pathsep),
            [str(self.tc.qt), str(tc_cpp.qt), "/base/prefix"],
        )
        self.assertEqual(
            after_c["JCEVNS_C_KIT"], env_c.variables["JCEVNS_C_KIT"]
        )
        self.assertEqual(
            after_c["JCEVNS_CPP_KIT"], env_cpp.variables["JCEVNS_CPP_KIT"]
        )

        # 再切换 C 的另一套 kit：只替换 C 的 PATH 条目，Cpp 的仍然保留。
        after_c2 = build_child_environment(env_c2, after_c)
        path_entries = after_c2["PATH"].split(os.pathsep)
        self.assertEqual(path_entries[: len(env_c2.path_entries)], list(env_c2.path_entries))
        for old in env_c.path_entries:
            self.assertNotIn(old, path_entries)
        for cpp_entry in env_cpp.path_entries:
            self.assertIn(cpp_entry, path_entries)
        self.assertEqual(
            after_c2["JCEVNS_CPP_KIT"], env_cpp.variables["JCEVNS_CPP_KIT"]
        )
        self.assertEqual(
            after_c2["JCEVNS_C_KIT"], env_c2.variables["JCEVNS_C_KIT"]
        )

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
        env = make_synthetic("CPP", "cpp", "new", {})
        base = {
            "PATH": "/base/bin",
            "CMAKE_PREFIX_PATH": "/old/qt",
            "JCEVNS_CPP_PATH": "/old/bin",
            "JCEVNS_CPP_CMAKE_PREFIX_PATH": "/old/qt",
        }
        overrides = activation_overrides(env, base)
        self.assertEqual(
            overrides["PATH"],
            os.pathsep.join(["/opt/toolchain", "/base/bin"]),
        )
        self.assertIsNone(overrides["CMAKE_PREFIX_PATH"])
        self.assertEqual(overrides["JCEVNS_CPP_KIT"], "new")
        self.assertEqual(overrides["JCEVNS_CPP_LIBRARIES"], "")

    def test_extra_variables_are_applied_and_cleaned_per_language(self) -> None:
        msvc_env = make_synthetic(
            "CPP",
            "cpp",
            "msvc",
            {"INCLUDE": "C:\\new\\include", "LIB": "C:\\new\\lib"},
        )
        base = {
            "PATH": "C:\\Windows",
            "JCEVNS_CPP_PATH": "",
            "JCEVNS_CPP_EXTRA_ENV": "INCLUDE;OLDVAR",
            "INCLUDE": "C:\\old\\include",
            "OLDVAR": "old-value",
            "OTHER": "keep-me",
        }
        child = build_child_environment(msvc_env, base)
        self.assertEqual(child["INCLUDE"], "C:\\new\\include")
        self.assertEqual(child["LIB"], "C:\\new\\lib")
        self.assertNotIn("OLDVAR", child)
        self.assertEqual(child["OTHER"], "keep-me")
        self.assertEqual(child["JCEVNS_CPP_EXTRA_ENV"], "INCLUDE;LIB")

        overrides = activation_overrides(msvc_env, base)
        self.assertEqual(overrides["INCLUDE"], "C:\\new\\include")
        self.assertEqual(overrides["LIB"], "C:\\new\\lib")
        self.assertIsNone(overrides["OLDVAR"])

        # 切到同一语言的普通 kit：MSVC 注入的 INCLUDE/LIB 被取消。
        plain_env = make_synthetic("CPP", "cpp", "plain", {})
        child2 = build_child_environment(plain_env, child)
        self.assertNotIn("INCLUDE", child2)
        self.assertNotIn("LIB", child2)
        self.assertEqual(child2["OTHER"], "keep-me")
        self.assertEqual(child2["JCEVNS_CPP_EXTRA_ENV"], "")
        overrides2 = activation_overrides(plain_env, child)
        self.assertIsNone(overrides2["INCLUDE"])
        self.assertIsNone(overrides2["LIB"])

        # 切到另一种语言（C）不能清掉 Cpp 自己记录的 MSVC 额外变量。
        c_env = make_synthetic("C", "c", "c-kit", {})
        child3 = build_child_environment(c_env, child)
        self.assertEqual(child3["INCLUDE"], "C:\\new\\include")
        self.assertEqual(child3["JCEVNS_CPP_EXTRA_ENV"], "INCLUDE;LIB")
        self.assertNotIn("INCLUDE", activation_overrides(c_env, child))

    def test_render_activation_quoting(self) -> None:
        path_value = "/a b/bin:/c'd/bin"
        overrides = {
            "PATH": path_value,
            "CMAKE_PREFIX_PATH": None,
            "JCEVNS_CPP_KIT": "it's",
        }
        posix = render_posix_activation(overrides)
        quoted_kit = shlex.quote("it's")
        expected = (
            "# jcevns-eval\n"
            f"export PATH={shlex.quote(path_value)}\n"
            "unset CMAKE_PREFIX_PATH\n"
            f"export JCEVNS_CPP_KIT={quoted_kit}\n"
        )
        self.assertEqual(posix, expected)
        powershell = render_powershell_activation(overrides)
        self.assertTrue(powershell.startswith("# jcevns-eval\n"))
        self.assertIn("$env:PATH = '/a b/bin:/c''d/bin'", powershell)
        self.assertIn("Remove-Item Env:CMAKE_PREFIX_PATH -ErrorAction SilentlyContinue", powershell)
        self.assertIn("$env:JCEVNS_CPP_KIT = 'it''s'", powershell)


if __name__ == "__main__":
    unittest.main()
