"""add / set / del / clear / help / use / run 等命令的行为测试。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _support import (
    add_kit_args,
    isolated_env,
    make_library,
    make_toolchain,
    run_cli,
)

from jcevns.config import ConfigStore
from jcevns.global_env import GlobalCleanupResult
from jcevns.presets import PRESETS_FILENAME


class CommandTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.config_dir = self.tmp / "config"
        self._env = isolated_env(self.config_dir)
        self._env.__enter__()
        self.addCleanup(self._env.__exit__, None, None, None)
        self.tc = make_toolchain(self.tmp, "a")

    def add_kit(self, name: str = "kit", tc=None) -> None:
        code, out, err = run_cli(add_kit_args(tc or self.tc, name))
        self.assertEqual(code, 0, err)
        self.assertIn("已添加配置", out)

    def kits(self):
        return ConfigStore().load()


class AddAndSetTests(CommandTestBase):
    def test_add_normalizes_paths(self) -> None:
        code, out, err = run_cli(add_kit_args(self.tc, "myCEnv"))
        self.assertEqual(code, 0, err)
        self.assertIn("已添加配置：myCEnv", out)
        kit = self.kits()["myCEnv"]
        self.assertEqual(kit.language, "cpp")
        self.assertEqual(kit.compiler, str(self.tc.compiler))
        self.assertEqual(kit.constructor, str(self.tc.ninja))
        self.assertEqual(kit.libraries, [str(self.tc.qt)])
        self.assertTrue((self.config_dir / "config.json").is_file())

    def test_add_accepts_executable_and_constructor_dir(self) -> None:
        code, _, err = run_cli(
            [
                "add",
                "-l", "C++",
                "-k", "exe-form",
                "-c", str(self.tc.compiler),
                "-b", str(self.tc.ninja_dir),
                "-L",
            ]
        )
        self.assertEqual(code, 0, err)
        kit = self.kits()["exe-form"]
        self.assertEqual(kit.compiler, str(self.tc.compiler))
        self.assertEqual(kit.constructor, str(self.tc.ninja))
        self.assertEqual(kit.libraries, [])

    def test_add_set_generator_override(self) -> None:
        code, _, err = run_cli(
            add_kit_args(self.tc, "genkit") + ["--generator", "MSYS Makefiles"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kits()["genkit"].generator, "MSYS Makefiles")

        code, _, err = run_cli(
            [
                "set", "--kitname", "genkit",
                "--generator", "Visual Studio 18 2026",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            self.kits()["genkit"].generator, "Visual Studio 18 2026"
        )

        before = ConfigStore().load()
        code, _, err = run_cli(
            ["set", "--kitname", "genkit", "--generator", "Not A Generator"]
        )
        self.assertEqual(code, 1)
        self.assertIn("不支持的 CMake 生成器", err)
        self.assertEqual(ConfigStore().load(), before)

        code, _, err = run_cli(
            ["set", "--kitname", "genkit", "--generator", ""]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kits()["genkit"].generator, "")

    def test_duplicate_add(self) -> None:
        self.add_kit()
        before = ConfigStore().load()
        code, out, err = run_cli(add_kit_args(self.tc, "kit"))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "该配置已存在\n")
        self.assertEqual(ConfigStore().load(), before)

    def test_unimplemented_language_not_saved(self) -> None:
        code, out, err = run_cli(
            [
                "add", "--language", "Java", "--kitname", "jdk",
                "--compiler", str(self.tc.compiler),
                "--constructor", str(self.tc.ninja),
            ]
        )
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "仍在开发中\n")
        self.assertEqual(self.kits(), {})

    def test_add_bad_name_and_bad_paths(self) -> None:
        code, _, err = run_cli(
            [
                "add", "-l", "C", "-k", "bad name",
                "-c", str(self.tc.compiler), "-b", str(self.tc.ninja),
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("kit 名称不合法", err)
        code, _, err = run_cli(
            [
                "add", "-l", "C", "-k", "ok",
                "-c", str(self.tmp / "missing"), "-b", str(self.tc.ninja),
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("编译器路径不存在", err)
        self.assertEqual(self.kits(), {})

    def test_set_rename_and_fields(self) -> None:
        self.add_kit("old")
        tc2 = make_toolchain(self.tmp, "b")
        lib_b = make_library(self.tmp, "lib-b")
        code, out, err = run_cli(
            [
                "set",
                "--kitname", "old",
                "--new-name", "new-name",
                "--language", "C++",
                "--compiler", str(tc2.root),
                "--constructor", str(tc2.ninja),
                "--library", str(tc2.qt), str(lib_b),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("已更新配置：old → new-name", out)
        kits = self.kits()
        self.assertEqual(list(kits), ["new-name"])
        kit = kits["new-name"]
        self.assertEqual(kit.name, "new-name")
        self.assertEqual(kit.language, "cpp")
        self.assertEqual(kit.compiler, str(tc2.compiler))
        self.assertEqual(kit.constructor, str(tc2.ninja))
        self.assertEqual(kit.libraries, [str(tc2.qt), str(lib_b)])

    def test_set_library_is_full_replacement_and_can_clear(self) -> None:
        self.add_kit()
        lib_b = make_library(self.tmp, "lib-b")
        lib_c = make_library(self.tmp, "lib-c")
        code, _, err = run_cli(
            ["set", "--kitname", "kit", "--library", str(lib_b), str(lib_c)]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kits()["kit"].libraries, [str(lib_b), str(lib_c)])

        # 只写 --library 不带值：全量替换为空列表。
        code, _, err = run_cli(["set", "--kitname", "kit", "--library"])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kits()["kit"].libraries, [])
        self.assertEqual(self.kits()["kit"].compiler, str(self.tc.compiler))

    def test_set_rename_conflicts_and_noop(self) -> None:
        self.add_kit("one")
        self.add_kit("two", make_toolchain(self.tmp, "b"))
        before = ConfigStore().load()
        for new_name in ("two", "one"):
            code, _, err = run_cli(
                ["set", "--kitname", "one", "--new-name", new_name]
            )
            self.assertEqual(code, 1)
            self.assertEqual(err, "该配置已存在\n")
            self.assertEqual(ConfigStore().load(), before)

        code, _, err = run_cli(["set", "--kitname", "one"])
        self.assertEqual(code, 1)
        self.assertIn("没有指定要修改的内容", err)
        code, _, err = run_cli(["set", "--kitname", "missing", "--language", "C"])
        self.assertEqual(code, 1)
        self.assertIn("配置不存在：missing", err)
        code, _, err = run_cli(
            ["set", "--kitname", "one", "--language", "Java"]
        )
        self.assertEqual(code, 1)
        self.assertEqual(err, "仍在开发中\n")
        self.assertEqual(ConfigStore().load(), before)


class DelAndClearTests(CommandTestBase):
    def test_clear_keeps_name_then_set_restores(self) -> None:
        self.add_kit("kit")
        code, _, err = run_cli(
            ["set", "--kitname", "kit", "--generator", "MSYS Makefiles"]
        )
        self.assertEqual(code, 0, err)
        code, out, err = run_cli(["clear", "kit"])
        self.assertEqual(code, 0, err)
        self.assertIn("已清空配置：kit", out)
        kits = self.kits()
        self.assertIn("kit", kits)
        kit = kits["kit"]
        self.assertEqual(
            (kit.language, kit.compiler, kit.constructor, kit.generator, kit.libraries),
            ("", "", "", "", []),
        )
        self.assertTrue(kit.is_empty())

        # 清空后 use 会提示先补全。
        os.environ["JCEVNS_SHELL_EVAL"] = "posix"
        try:
            code, _, err = run_cli(["use", "kit"])
        finally:
            os.environ.pop("JCEVNS_SHELL_EVAL", None)
        self.assertEqual(code, 1)
        self.assertIn("已被清空", err)

        code, _, err = run_cli(
            [
                "set",
                "--kitname", "kit",
                "--language", "C++",
                "--compiler", str(self.tc.root),
                "--constructor", str(self.tc.ninja),
                "--library", str(self.tc.qt),
            ]
        )
        self.assertEqual(code, 0, err)
        kit = self.kits()["kit"]
        self.assertEqual(kit.language, "cpp")
        self.assertEqual(kit.compiler, str(self.tc.compiler))
        self.assertEqual(kit.libraries, [str(self.tc.qt)])

    def test_clear_all_keeps_all_names(self) -> None:
        self.add_kit("a")
        self.add_kit("b", make_toolchain(self.tmp, "b"))
        code, _, err = run_cli(["clear", "--all"])
        self.assertEqual(code, 0, err)
        kits = self.kits()
        self.assertEqual(list(kits), ["a", "b"])
        self.assertTrue(all(kit.is_empty() for kit in kits.values()))

    def test_clear_missing_and_no_args(self) -> None:
        self.add_kit("a")
        code, _, err = run_cli(["clear", "a", "missing"])
        self.assertEqual(code, 1)
        self.assertEqual(err, "配置不存在：missing\n")
        self.assertFalse(self.kits()["a"].is_empty())
        code, _, err = run_cli(["clear"])
        self.assertEqual(code, 1)
        self.assertIn("请指定 kit 名称，或使用 --all", err)

    def test_del_specific_and_all(self) -> None:
        self.add_kit("a")
        self.add_kit("b", make_toolchain(self.tmp, "b"))
        code, out, err = run_cli(["del", "a"])
        self.assertEqual(code, 0, err)
        self.assertIn("已删除配置：a", out)
        self.assertEqual(list(self.kits()), ["b"])

        self.add_kit("a")
        # 只要出现 --all，后面的未知名字也忽略，直接删除全部。
        code, out, err = run_cli(["del", "--all", "not-exist"])
        self.assertEqual(code, 0, err)
        self.assertIn("已删除全部配置（2 个）", out)
        self.assertEqual(self.kits(), {})

        code, out, err = run_cli(["del", "--all"])
        self.assertEqual(code, 0, err)
        self.assertIn("没有可删除的配置", out)

    def test_del_missing_and_no_args(self) -> None:
        self.add_kit("a")
        code, _, err = run_cli(["del", "a", "missing"])
        self.assertEqual(code, 1)
        self.assertEqual(err, "配置不存在：missing\n")
        self.assertIn("a", self.kits())
        code, _, err = run_cli(["del"])
        self.assertEqual(code, 1)
        self.assertIn("请指定 kit 名称，或使用 --all", err)


class UseAndRunTests(CommandTestBase):
    def test_use_without_hook_is_explained(self) -> None:
        self.add_kit()
        code, out, err = run_cli(["use", "kit"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("没有加载 Jcevns shell 集成", err)
        self.assertIn("jcevns use <kit> --ide", err)

    def test_use_eval_posix_output(self) -> None:
        self.add_kit()
        os.environ["JCEVNS_SHELL_EVAL"] = "posix"
        try:
            code, out, err = run_cli(["use", "kit"])
        finally:
            os.environ.pop("JCEVNS_SHELL_EVAL", None)
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[0], "# jcevns-eval")
        self.assertTrue(out.endswith("\n"))
        self.assertTrue(any(line.startswith("export JCEVNS_KIT=") and "kit" in line for line in lines))
        self.assertTrue(any(line.startswith("export JCEVNS_PATH=") for line in lines))
        self.assertTrue(any(line.startswith("export PATH=") for line in lines))
        self.assertIn(str(self.tc.bin_dir), out)
        self.assertIn(str(self.tc.qt), out)
        self.assertIn("已切换环境：kit", out)
        self.assertEqual(err, "")

    def test_use_eval_powershell_output(self) -> None:
        self.add_kit()
        os.environ["JCEVNS_SHELL_EVAL"] = "powershell"
        try:
            code, out, err = run_cli(["use", "kit"])
        finally:
            os.environ.pop("JCEVNS_SHELL_EVAL", None)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("# jcevns-eval\n"))
        self.assertIn("$env:JCEVNS_KIT = 'kit'", out)
        self.assertIn("$env:PATH = '", out)
        self.assertIn("Write-Output '已切换环境：kit'", out)
        self.assertEqual(err, "")

    def test_use_ide_direct_and_eval(self) -> None:
        self.add_kit()
        project = self.tmp / "project"
        project.mkdir()
        old_cwd = os.getcwd()
        os.chdir(project)
        self.addCleanup(os.chdir, old_cwd)

        code, out, err = run_cli(["use", "kit", "--ide"])
        self.assertEqual(code, 0, err)
        target = project / PRESETS_FILENAME
        self.assertTrue(target.is_file())
        self.assertIn("已写入 CMake 预设", out)
        self.assertIn("环境变量不会在这里切换", out)

        target.unlink()
        os.environ["JCEVNS_SHELL_EVAL"] = "posix"
        try:
            code, out, err = run_cli(["use", "kit", "--ide"])
        finally:
            os.environ.pop("JCEVNS_SHELL_EVAL", None)
        self.assertEqual(code, 0, err)
        self.assertTrue(target.is_file())
        self.assertTrue(out.startswith("# jcevns-eval\n"))
        self.assertIn("已写入 CMake 预设", out)
        self.assertIn("已切换环境：kit", out)
        self.assertEqual(err, "")

    def test_use_missing_kit(self) -> None:
        code, _, err = run_cli(["use", "nope"])
        self.assertEqual(code, 1)
        self.assertIn("配置不存在：nope", err)

    def test_run_sets_child_environment_and_returns_code(self) -> None:
        self.add_kit()
        marker = self.tmp / "child-env.txt"
        child_code = (
            "import os, pathlib; "
            f"pathlib.Path({str(marker)!r}).write_text("
            "os.environ.get('JCEVNS_KIT','') + '\\n' + "
            "os.environ.get('JCEVNS_HOME','') + '\\n' + "
            "os.environ.get('PATH','') + '\\n' + "
            "os.environ.get('CMAKE_PREFIX_PATH',''), encoding='utf-8')"
        )
        code, _, err = run_cli(
            ["run", "kit", "--", sys.executable, "-c", child_code]
        )
        self.assertEqual(code, 0, err)
        lines = marker.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "kit")
        self.assertEqual(lines[1], str(self.tc.root))
        path_entries = lines[2].split(os.pathsep)
        self.assertEqual(
            path_entries[:3],
            [str(self.tc.bin_dir), str(self.tc.ninja_dir), str(self.tc.qt / "bin")],
        )
        self.assertEqual(lines[3].split(os.pathsep)[0], str(self.tc.qt))

        code, _, _ = run_cli(
            ["run", "kit", "--", sys.executable, "-c", "import sys; sys.exit(7)"]
        )
        self.assertEqual(code, 7)
        code, _, err = run_cli(["run", "kit"])
        self.assertEqual(code, 1)
        self.assertIn("缺少要运行的命令", err)


class HelpAndArgparseTests(CommandTestBase):
    def test_help_commands(self) -> None:
        code, out, _ = run_cli(["help"])
        self.assertEqual(code, 0)
        for command in ("add", "set", "del", "clear", "use", "global", "init", "shell", "run"):
            self.assertIn(command, out)
        code, out, _ = run_cli(["help", "add"])
        self.assertEqual(code, 0)
        self.assertIn("--constructor", out)
        self.assertIn("--library", out)
        code, out, _ = run_cli(["help", "set"])
        self.assertEqual(code, 0)
        self.assertIn("--new-name", out)
        code, out, _ = run_cli(["help", "global"])
        self.assertEqual(code, 0)
        self.assertIn("--clear", out)
        code, _, err = run_cli(["help", "nope"])
        self.assertEqual(code, 1)
        self.assertIn("未知命令：nope", err)

    def test_missing_required_arguments_chinese(self) -> None:
        code, out, err = run_cli(["add", "--language", "C"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("参数错误", err)
        self.assertIn("缺少必填参数", err)

    def test_no_args_prints_help(self) -> None:
        code, out, _ = run_cli([])
        self.assertEqual(code, 0)
        self.assertIn("usage: jcevns", out)


class GlobalClearCommandTests(CommandTestBase):
    def test_clear_prints_windows_cleanup_summary(self) -> None:
        result = GlobalCleanupResult(
            platform="windows",
            removed_variables=("INCLUDE", "JCEVNS_KIT"),
            path_cleaned=True,
            cmake_prefix_cleaned=True,
        )
        with mock.patch("jcevns.commands.clear_global", return_value=result) as clear:
            code, out, err = run_cli(["global", "--clear"])
        self.assertEqual(code, 0, err)
        clear.assert_called_once_with()
        self.assertIn("已清理 Jcevns 写入的用户环境变量", out)
        self.assertIn("INCLUDE", out)
        self.assertIn("JCEVNS_KIT", out)
        self.assertIn("%JCEVNS_PATH%", out)
        self.assertIn("CMAKE_PREFIX_PATH", out)
        self.assertIn("kit 未改动", out)

    def test_clear_prints_posix_cleanup_summary(self) -> None:
        result = GlobalCleanupResult(
            platform="posix",
            script_path=Path("/tmp/config/global.sh"),
            script_removed=True,
            startup_files=(Path("/tmp/home/.zshrc"),),
        )
        with mock.patch("jcevns.commands.clear_global", return_value=result):
            code, out, err = run_cli(["global", "--clear"])
        self.assertEqual(code, 0, err)
        self.assertIn("已清理 Jcevns 写入的全局环境", out)
        self.assertIn(str(Path("/tmp/config/global.sh")), out)
        self.assertIn(str(Path("/tmp/home/.zshrc")), out)
        self.assertIn("kit 未改动", out)

    def test_clear_when_nothing_to_clean(self) -> None:
        result = GlobalCleanupResult(platform="windows")
        with mock.patch("jcevns.commands.clear_global", return_value=result):
            code, out, err = run_cli(["global", "--clear"])
        self.assertEqual(code, 0, err)
        self.assertIn("没有发现 Jcevns 写入的持久环境", out)

    def test_global_clear_rejects_kit_and_requires_argument(self) -> None:
        code, _, err = run_cli(["global", "kit", "--clear"])
        self.assertEqual(code, 1)
        self.assertIn("不要再指定 kit", err)
        code, _, err = run_cli(["global"])
        self.assertEqual(code, 1)
        self.assertIn("缺少 kit 名称", err)
        self.assertIn("--clear", err)


if __name__ == "__main__":
    unittest.main()
