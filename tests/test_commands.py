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
from jcevns.global_env import GlobalCleanupResult, GlobalResult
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

    def add_kit(
        self,
        name: str = "kit",
        tc=None,
        language: str = "Cpp",
    ) -> None:
        code, out, err = run_cli(
            add_kit_args(tc or self.tc, name, language=language)
        )
        self.assertEqual(code, 0, err)
        self.assertIn("已添加配置", out)

    def kits(self):
        return ConfigStore().load()

    def run_with_input(self, args, answer):
        with mock.patch("builtins.input", return_value=answer) as ask:
            code, out, err = run_cli(args)
        return code, out, err, ask


class AddAndSetTests(CommandTestBase):
    def test_add_normalizes_paths(self) -> None:
        code, out, err = run_cli(add_kit_args(self.tc, "myCEnv"))
        self.assertEqual(code, 0, err)
        self.assertIn("已添加配置：myCEnv", out)
        kit = self.kits()["cpp"]["myCEnv"]
        self.assertEqual(kit.language, "cpp")
        self.assertEqual(kit.fields["compiler"], str(self.tc.compiler))
        self.assertEqual(kit.fields["constructor"], str(self.tc.ninja))
        self.assertEqual(kit.fields["libraries"], [str(self.tc.qt)])
        self.assertTrue((self.config_dir / "config.json").is_file())

    def test_add_accepts_executable_and_constructor_dir(self) -> None:
        code, _, err = run_cli(
            [
                "add",
                "C++",
                "-k", "exe-form",
                "-c", str(self.tc.compiler),
                "-b", str(self.tc.ninja_dir),
                "-L",
            ]
        )
        self.assertEqual(code, 0, err)
        kit = self.kits()["cpp"]["exe-form"]
        self.assertEqual(kit.fields["compiler"], str(self.tc.compiler))
        self.assertEqual(kit.fields["constructor"], str(self.tc.ninja))
        self.assertEqual(kit.fields["libraries"], [])

    def test_c_and_cpp_can_share_a_name(self) -> None:
        self.add_kit("shared", language="C")
        self.add_kit("shared", language="Cpp")
        kits = self.kits()
        self.assertIn("shared", kits["c"])
        self.assertIn("shared", kits["cpp"])
        self.assertEqual(kits["c"]["shared"].language, "c")
        self.assertEqual(kits["cpp"]["shared"].language, "cpp")

        code, out, err = run_cli(add_kit_args(self.tc, "shared", language="C"))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "该配置已存在\n")

    def test_language_name_is_case_insensitive(self) -> None:
        code, _, err = run_cli(add_kit_args(self.tc, "lower-c", language="c"))
        self.assertEqual(code, 0, err)
        code, _, err = run_cli(add_kit_args(self.tc, "upper-cpp", language="CPP"))
        self.assertEqual(code, 0, err)
        kits = self.kits()
        self.assertIn("lower-c", kits["c"])
        self.assertIn("upper-cpp", kits["cpp"])

    def test_add_set_generator_override(self) -> None:
        code, _, err = run_cli(
            add_kit_args(self.tc, "genkit", language="Cpp")
            + ["--generator", "MSYS Makefiles"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            self.kits()["cpp"]["genkit"].fields["generator"],
            "MSYS Makefiles",
        )

        code, _, err = run_cli(
            [
                "set", "Cpp", "--kitname", "genkit",
                "--generator", "Visual Studio 18 2026",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            self.kits()["cpp"]["genkit"].fields["generator"],
            "Visual Studio 18 2026",
        )

        before = ConfigStore().load()
        code, _, err = run_cli(
            ["set", "Cpp", "--kitname", "genkit", "--generator", "Not A Generator"]
        )
        self.assertEqual(code, 1)
        self.assertIn("不支持的 CMake 生成器", err)
        self.assertEqual(ConfigStore().load(), before)

        code, _, err = run_cli(
            ["set", "Cpp", "--kitname", "genkit", "--generator", ""]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kits()["cpp"]["genkit"].fields["generator"], "")

    def test_unimplemented_language_not_saved(self) -> None:
        code, out, err = run_cli(
            [
                "add", "Java", "--kitname", "jdk",
                "--compiler", str(self.tc.compiler),
                "--constructor", str(self.tc.ninja),
            ]
        )
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("无法识别该语言", err)
        self.assertIn("C、Cpp", err)
        self.assertEqual(self.kits(), {})

    def test_add_bad_name_and_bad_paths(self) -> None:
        code, _, err = run_cli(
            [
                "add", "C", "-k", "bad name",
                "-c", str(self.tc.compiler), "-b", str(self.tc.ninja),
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("kit 名称不合法", err)
        code, _, err = run_cli(
            [
                "add", "C", "-k", "ok",
                "-c", str(self.tmp / "missing"), "-b", str(self.tc.ninja),
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("编译器路径不存在", err)
        self.assertEqual(self.kits(), {})

    def test_add_missing_required_field(self) -> None:
        code, _, err = run_cli(
            [
                "add", "Cpp", "--kitname", "incomplete",
                "--compiler", str(self.tc.compiler),
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("缺少必填参数", err)
        self.assertIn("--constructor", err)
        self.assertEqual(self.kits(), {})

    def test_set_rename_and_fields(self) -> None:
        self.add_kit("old")
        tc2 = make_toolchain(self.tmp, "b")
        lib_b = make_library(self.tmp, "lib-b")
        code, out, err = run_cli(
            [
                "set", "cpp",
                "--kitname", "old",
                "--new-name", "new-name",
                "--compiler", str(tc2.root),
                "--constructor", str(tc2.ninja),
                "--library", str(tc2.qt), str(lib_b),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("已更新配置：old → new-name", out)
        kits = self.kits()
        self.assertEqual(list(kits["cpp"]), ["new-name"])
        kit = kits["cpp"]["new-name"]
        self.assertEqual(kit.name, "new-name")
        self.assertEqual(kit.language, "cpp")
        self.assertEqual(kit.fields["compiler"], str(tc2.compiler))
        self.assertEqual(kit.fields["constructor"], str(tc2.ninja))
        self.assertEqual(
            kit.fields["libraries"], [str(tc2.qt), str(lib_b)]
        )

    def test_set_library_is_full_replacement_and_can_clear(self) -> None:
        self.add_kit()
        lib_b = make_library(self.tmp, "lib-b")
        lib_c = make_library(self.tmp, "lib-c")
        code, _, err = run_cli(
            ["set", "Cpp", "--kitname", "kit", "--library", str(lib_b), str(lib_c)]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            self.kits()["cpp"]["kit"].fields["libraries"],
            [str(lib_b), str(lib_c)],
        )

        # 只写 --library 不带值：全量替换为空列表。
        code, _, err = run_cli(["set", "Cpp", "--kitname", "kit", "--library"])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kits()["cpp"]["kit"].fields["libraries"], [])
        self.assertEqual(
            self.kits()["cpp"]["kit"].fields["compiler"], str(self.tc.compiler)
        )

    def test_set_rename_conflicts_and_noop(self) -> None:
        self.add_kit("one")
        self.add_kit("two", make_toolchain(self.tmp, "b"))
        before = ConfigStore().load()
        for new_name in ("two", "one"):
            code, _, err = run_cli(
                ["set", "Cpp", "--kitname", "one", "--new-name", new_name]
            )
            self.assertEqual(code, 1)
            self.assertEqual(err, "该配置已存在\n")
            self.assertEqual(ConfigStore().load(), before)

        code, _, err = run_cli(["set", "Cpp", "--kitname", "one"])
        self.assertEqual(code, 1)
        self.assertIn("没有指定要修改的内容", err)
        code, _, err = run_cli(
            ["set", "Cpp", "--kitname", "missing", "--compiler", str(self.tc.compiler)]
        )
        self.assertEqual(code, 1)
        self.assertIn("配置不存在：missing", err)
        code, _, err = run_cli(
            ["set", "Java", "--kitname", "one", "--compiler", str(self.tc.compiler)]
        )
        self.assertEqual(code, 1)
        self.assertIn("无法识别该语言", err)
        self.assertEqual(ConfigStore().load(), before)

    def test_set_cannot_change_language(self) -> None:
        self.add_kit("c-kit", language="C")
        self.add_kit("c-kit", language="Cpp")
        self.add_kit("only-c", language="C")
        code, _, err = run_cli(
            ["set", "Cpp", "--kitname", "only-c", "--compiler", str(self.tc.compiler)]
        )
        self.assertEqual(code, 1)
        self.assertIn("配置不存在：only-c", err)
        kits = self.kits()
        self.assertEqual(kits["c"]["only-c"].language, "c")
        self.assertNotIn("only-c", kits.get("cpp", {}))


class DelAndClearTests(CommandTestBase):
    def test_clear_keeps_name_and_language_then_set_restores(self) -> None:
        self.add_kit("kit")
        code, _, err = run_cli(
            ["set", "Cpp", "--kitname", "kit", "--generator", "MSYS Makefiles"]
        )
        self.assertEqual(code, 0, err)

        code, out, err, ask = self.run_with_input(["clear", "kit"], "y")
        self.assertEqual(code, 0, err)
        self.assertIn("将清空以下 kit", out)
        self.assertIn("Cpp: kit", out)
        self.assertIn("已清空 1 个 kit 的配置", out)
        ask.assert_called_once_with("确认清空？(y/n) ")
        kit = self.kits()["cpp"]["kit"]
        self.assertEqual(kit.language, "cpp")
        self.assertTrue(kit.is_empty())
        self.assertEqual(
            kit.fields,
            {"compiler": "", "constructor": "", "generator": "", "libraries": []},
        )

        # 清空后 use 会提示先补全。
        os.environ["JCEVNS_SHELL_EVAL"] = "posix"
        try:
            code, _, err = run_cli(["use", "cpp", "kit"])
        finally:
            os.environ.pop("JCEVNS_SHELL_EVAL", None)
        self.assertEqual(code, 1)
        self.assertIn("已被清空", err)

        code, _, err = run_cli(
            [
                "set", "cpp",
                "--kitname", "kit",
                "--compiler", str(self.tc.root),
                "--constructor", str(self.tc.ninja),
                "--library", str(self.tc.qt),
            ]
        )
        self.assertEqual(code, 0, err)
        kit = self.kits()["cpp"]["kit"]
        self.assertEqual(kit.language, "cpp")
        self.assertEqual(kit.fields["compiler"], str(self.tc.compiler))
        self.assertEqual(kit.fields["libraries"], [str(self.tc.qt)])

    def test_del_language_and_all_combinations(self) -> None:
        self.add_kit("foo", language="C")
        self.add_kit("bar", language="C")
        self.add_kit("foo", language="Cpp")
        self.add_kit("bar", language="Cpp")

        # 指定语言 + --all：只删该语言的全部 kit。
        code, out, err, ask = self.run_with_input(
            ["del", "--language", "cpp", "--all"], "y"
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Cpp: foo", out)
        self.assertIn("Cpp: bar", out)
        self.assertNotIn("C: foo", out)
        self.assertEqual(list(self.kits()), ["c"])
        self.assertEqual(list(self.kits()["c"]), ["foo", "bar"])

        # 不带语言 + --all：删除剩下所有语言的 kit，后面的名字被忽略。
        code, out, err, ask = self.run_with_input(
            ["del", "--all", "not-exist"], "Y"
        )
        self.assertEqual(code, 0, err)
        self.assertIn("C: foo", out)
        self.assertIn("C: bar", out)
        self.assertEqual(self.kits(), {})

    def test_del_by_name_across_languages_and_with_language(self) -> None:
        self.add_kit("foo", language="C")
        self.add_kit("foo", language="Cpp")
        self.add_kit("baz", language="Cpp")

        # 指定语言只删该语言里的同名 kit。
        code, out, err, _ = self.run_with_input(
            ["del", "--language", "c", "foo"], "y"
        )
        self.assertEqual(code, 0, err)
        self.assertIn("C: foo", out)
        self.assertNotIn("Cpp: foo", out)
        kits = self.kits()
        self.assertNotIn("foo", kits.get("c", {}))
        self.assertIn("foo", kits["cpp"])

        # 不带语言：删除所有语言中匹配名字的 kit。
        self.add_kit("foo", language="C")
        code, out, err, _ = self.run_with_input(["del", "foo"], "y")
        self.assertEqual(code, 0, err)
        self.assertIn("C: foo", out)
        self.assertIn("Cpp: foo", out)
        kits = self.kits()
        self.assertEqual(kits, {"cpp": {"baz": kits["cpp"]["baz"]}})

    def test_clear_all_keeps_names_and_languages(self) -> None:
        self.add_kit("a", language="C")
        self.add_kit("a", language="Cpp")
        self.add_kit("b", language="Cpp")
        code, out, err, _ = self.run_with_input(["clear", "--all"], "y")
        self.assertEqual(code, 0, err)
        self.assertIn("C: a", out)
        self.assertIn("Cpp: a", out)
        kits = self.kits()
        self.assertEqual(set(kits), {"c", "cpp"})
        self.assertEqual(set(kits["c"]), {"a"})
        self.assertEqual(set(kits["cpp"]), {"a", "b"})
        for inner in kits.values():
            for kit in inner.values():
                self.assertTrue(kit.is_empty())

    def test_clear_with_language_filter(self) -> None:
        self.add_kit("foo", language="C")
        self.add_kit("foo", language="Cpp")
        code, out, err, _ = self.run_with_input(
            ["clear", "--language", "Cpp", "foo"], "y"
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Cpp: foo", out)
        self.assertNotIn("C: foo", out)
        kits = self.kits()
        self.assertTrue(kits["cpp"]["foo"].is_empty())
        self.assertFalse(kits["c"]["foo"].is_empty())

    def test_clear_missing_and_no_args(self) -> None:
        self.add_kit("a")
        with mock.patch("builtins.input") as ask:
            code, _, err = run_cli(["clear", "a", "missing"])
        self.assertEqual(code, 1)
        self.assertEqual(err, "配置不存在：missing\n")
        ask.assert_not_called()
        self.assertFalse(self.kits()["cpp"]["a"].is_empty())
        code, _, err = run_cli(["clear"])
        self.assertEqual(code, 1)
        self.assertIn("请指定 kit 名称，或使用 --all", err)

    def test_del_missing_and_no_args(self) -> None:
        self.add_kit("a")
        with mock.patch("builtins.input") as ask:
            code, _, err = run_cli(["del", "a", "missing"])
        self.assertEqual(code, 1)
        self.assertEqual(err, "配置不存在：missing\n")
        ask.assert_not_called()
        self.assertIn("a", self.kits()["cpp"])
        code, _, err = run_cli(["del"])
        self.assertEqual(code, 1)
        self.assertIn("请指定 kit 名称，或使用 --all", err)

        # 指定语言时，名字只存在于另一种语言也算配置不存在，并且不问 y/n。
        self.add_kit("only-c", language="C")
        with mock.patch("builtins.input") as ask:
            code, _, err = run_cli(["del", "--language", "Cpp", "only-c"])
        self.assertEqual(code, 1)
        self.assertIn("配置不存在：only-c", err)
        ask.assert_not_called()

    def test_del_all_when_empty(self) -> None:
        with mock.patch("builtins.input") as ask:
            code, out, err = run_cli(["del", "--all"])
        self.assertEqual(code, 0, err)
        self.assertIn("没有可删除的配置", out)
        ask.assert_not_called()

    def test_confirmation_accepts_only_y_y_and_enter(self) -> None:
        self.add_kit("keep")
        for answer in ("n", "N", "yes", "anything"):
            code, out, err, _ = self.run_with_input(["del", "keep"], answer)
            self.assertEqual(code, 0, err)
            self.assertIn("已取消", out)
            self.assertIn("keep", self.kits()["cpp"])
        for answer in ("Y", "y", ""):
            code, out, err, _ = self.run_with_input(["del", "keep"], answer)
            self.assertEqual(code, 0, err)
            self.assertNotIn("keep", self.kits().get("cpp", {}))
            self.add_kit("keep")

        # clear 也遵守同样的确认规则。
        code, out, err, _ = self.run_with_input(["clear", "keep"], "n")
        self.assertEqual(code, 0, err)
        self.assertIn("已取消", out)
        self.assertFalse(self.kits()["cpp"]["keep"].is_empty())
        code, out, err, _ = self.run_with_input(["clear", "keep"], "")
        self.assertEqual(code, 0, err)
        self.assertTrue(self.kits()["cpp"]["keep"].is_empty())


class UseAndRunTests(CommandTestBase):
    def test_use_without_hook_is_explained(self) -> None:
        self.add_kit()
        code, out, err = run_cli(["use", "Cpp", "kit"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("没有加载 Jcevns shell 集成", err)
        self.assertIn("jcevns use <语言> <kit> --ide", err)

    def test_use_eval_posix_output(self) -> None:
        self.add_kit()
        os.environ["JCEVNS_SHELL_EVAL"] = "posix"
        try:
            code, out, err = run_cli(["use", "cpp", "kit"])
        finally:
            os.environ.pop("JCEVNS_SHELL_EVAL", None)
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[0], "# jcevns-eval")
        self.assertTrue(out.endswith("\n"))
        self.assertTrue(
            any(
                line.startswith("export JCEVNS_CPP_KIT=") and line.endswith("kit")
                for line in lines
            )
        )
        self.assertTrue(
            any(line.startswith("export JCEVNS_CPP_PATH=") for line in lines)
        )
        self.assertTrue(any(line.startswith("export PATH=") for line in lines))
        self.assertNotIn("JCEVNS_CPP_LANGUAGE", out)
        self.assertIn(str(self.tc.bin_dir), out)
        self.assertIn(str(self.tc.qt), out)
        self.assertIn("已切换环境：kit", out)
        self.assertEqual(err, "")

    def test_use_eval_powershell_output(self) -> None:
        self.add_kit()
        os.environ["JCEVNS_SHELL_EVAL"] = "powershell"
        try:
            code, out, err = run_cli(["use", "cpp", "kit"])
        finally:
            os.environ.pop("JCEVNS_SHELL_EVAL", None)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("# jcevns-eval\n"))
        self.assertIn("$env:JCEVNS_CPP_KIT = 'kit'", out)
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

        code, out, err = run_cli(["use", "cpp", "kit", "--ide"])
        self.assertEqual(code, 0, err)
        target = project / PRESETS_FILENAME
        self.assertTrue(target.is_file())
        self.assertIn("已写入 CMake 预设", out)
        self.assertIn("jcevns-cpp-kit-debug", out)
        self.assertIn("环境变量不会在这里切换", out)

        target.unlink()
        os.environ["JCEVNS_SHELL_EVAL"] = "posix"
        try:
            code, out, err = run_cli(["use", "cpp", "kit", "--ide"])
        finally:
            os.environ.pop("JCEVNS_SHELL_EVAL", None)
        self.assertEqual(code, 0, err)
        self.assertTrue(target.is_file())
        self.assertTrue(out.startswith("# jcevns-eval\n"))
        self.assertIn("已写入 CMake 预设", out)
        self.assertIn("已切换环境：kit", out)
        self.assertEqual(err, "")

    def test_use_missing_kit(self) -> None:
        code, _, err = run_cli(["use", "cpp", "nope"])
        self.assertEqual(code, 1)
        self.assertIn("配置不存在：nope", err)

    def test_run_sets_child_environment_and_returns_code(self) -> None:
        self.add_kit()
        marker = self.tmp / "child-env.txt"
        child_code = (
            "import os, pathlib; "
            f"pathlib.Path({str(marker)!r}).write_text("
            "os.environ.get('JCEVNS_CPP_KIT','') + '\\n' + "
            "os.environ.get('JCEVNS_CPP_HOME','') + '\\n' + "
            "os.environ.get('PATH','') + '\\n' + "
            "os.environ.get('CMAKE_PREFIX_PATH','') + '\\n' + "
            "os.environ.get('JCEVNS_C_KIT',''), encoding='utf-8')"
        )
        code, _, err = run_cli(
            ["run", "cpp", "kit", "--", sys.executable, "-c", child_code]
        )
        self.assertEqual(code, 0, err)
        lines = marker.read_text(encoding="utf-8").split("\n")
        self.assertEqual(lines[0], "kit")
        self.assertEqual(lines[1], str(self.tc.root))
        path_entries = lines[2].split(os.pathsep)
        self.assertEqual(
            path_entries[:3],
            [str(self.tc.bin_dir), str(self.tc.ninja_dir), str(self.tc.qt / "bin")],
        )
        self.assertEqual(lines[3].split(os.pathsep)[0], str(self.tc.qt))
        self.assertEqual(lines[4], "")

        code, _, _ = run_cli(
            ["run", "cpp", "kit", "--", sys.executable, "-c", "import sys; sys.exit(7)"]
        )
        self.assertEqual(code, 7)
        code, _, err = run_cli(["run", "cpp", "kit"])
        self.assertEqual(code, 1)
        self.assertIn("缺少要运行的命令", err)


class HelpAndArgparseTests(CommandTestBase):
    def test_help_commands(self) -> None:
        code, out, _ = run_cli(["help"])
        self.assertEqual(code, 0)
        for command in (
            "add", "set", "del", "clear", "use", "global",
            "init", "shell", "run", "help", "version",
        ):
            self.assertIn(command, out)
        self.assertIn("help 和 version 怎么用", out)
        self.assertIn("jcevns --version", out)
        self.assertIn("jcevns help <命令>", out)
        code2, out2, _ = run_cli(["--help"])
        self.assertEqual(code2, 0)
        self.assertEqual(out2, out)
        code3, out3, _ = run_cli(["-h"])
        self.assertEqual(code3, 0)
        self.assertEqual(out3, out)
        code4, out4, _ = run_cli([])
        self.assertEqual(code4, 0)
        self.assertEqual(out4, out)

        code, out, _ = run_cli(["help", "add"])
        self.assertEqual(code, 0)
        self.assertIn("LANG", out)
        self.assertIn("--constructor", out)
        self.assertIn("--library", out)
        self.assertNotIn("--language", out)
        self.assertIn("必选参数", out)
        self.assertIn("必填字段", out)
        self.assertIn("可选字段", out)
        self.assertIn("同一语言内不能重复", out)
        code, out, _ = run_cli(["help", "set"])
        self.assertEqual(code, 0)
        self.assertIn("--new-name", out)
        self.assertIn("以下字段全部可选", out)
        self.assertIn("不能改语言", out)
        code, out, _ = run_cli(["help", "global"])
        self.assertEqual(code, 0)
        self.assertIn("--clear", out)
        self.assertIn("--language", out)
        self.assertIn("写入模式", out)
        self.assertIn("清理模式", out)
        code, out, _ = run_cli(["help", "del"])
        self.assertEqual(code, 0)
        self.assertIn("--language", out)
        self.assertIn("作用范围", out)
        self.assertIn("确认规则", out)
        self.assertIn("不提供 --yes", out)
        code, out, _ = run_cli(["help", "clear"])
        self.assertEqual(code, 0)
        self.assertIn("保留 kit 名字和原语言", out)
        self.assertIn("作用范围", out)
        code, out, _ = run_cli(["help", "use"])
        self.assertEqual(code, 0)
        self.assertIn("--ide", out)
        self.assertIn("必选参数", out)
        self.assertIn("可选参数", out)
        code, _, err = run_cli(["help", "nope"])
        self.assertEqual(code, 1)
        self.assertIn("未知命令：nope", err)
        code, _, err = run_cli(["--help", "nope"])
        self.assertEqual(code, 1)
        self.assertIn("未知命令：nope", err)

    def test_all_help_entry_forms_are_equivalent(self) -> None:
        for command in (
            "add", "set", "del", "clear", "use", "global",
            "init", "shell", "run", "help", "version",
        ):
            code_a, out_a, err_a = run_cli(["help", command])
            code_b, out_b, err_b = run_cli(["--help", command])
            code_c, out_c, err_c = run_cli([command, "--help"])
            code_d, out_d, err_d = run_cli([command, "-h"])
            self.assertEqual((code_a, code_b, code_c, code_d), (0, 0, 0, 0), command)
            self.assertEqual(err_a + err_b + err_c + err_d, "", command)
            self.assertEqual(out_a, out_b, command)
            self.assertEqual(out_b, out_c, command)
            self.assertEqual(out_c, out_d, command)

    def test_version_command_equals_version_flag(self) -> None:
        code_a, out_a, err_a = run_cli(["version"])
        code_b, out_b, err_b = run_cli(["--version"])
        self.assertEqual(code_a, 0, err_a)
        self.assertEqual(code_b, 0, err_b)
        self.assertEqual(out_a, out_b)
        self.assertRegex(out_a, r"^jcevns \d+\.\d+\.\d+\n$")

    def test_help_after_separator_goes_to_child_command(self) -> None:
        self.add_kit()
        marker = self.tmp / "child-help.txt"
        child_code = (
            "import pathlib; "
            f"pathlib.Path({str(marker)!r}).write_text('child-ok', encoding='utf-8')"
        )
        code, out, err = run_cli(
            [
                "run", "cpp", "kit", "--",
                sys.executable, "-c", child_code, "--help",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(marker.read_text(encoding="utf-8"), "child-ok")
        self.assertNotIn("用法：", out)

    def test_missing_required_arguments_chinese(self) -> None:
        code, out, err = run_cli(["add", "C"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("参数错误", err)
        self.assertIn("缺少必填参数", err)
        code, out, err = run_cli(["use"])
        self.assertEqual(code, 2)
        self.assertIn("缺少必填参数", err)

    def test_no_args_prints_help(self) -> None:
        code, out, _ = run_cli([])
        self.assertEqual(code, 0)
        self.assertIn("用法：", out)
        self.assertIn("可用命令：", out)


class GlobalCommandTests(CommandTestBase):
    def test_clear_prints_windows_cleanup_summary(self) -> None:
        result = GlobalCleanupResult(
            platform="windows",
            languages=("cpp",),
            removed_variables=("INCLUDE", "JCEVNS_CPP_KIT"),
            path_cleaned=True,
            tracked_env_cleaned=("CMAKE_PREFIX_PATH",),
        )
        with mock.patch("jcevns.commands.clear_global", return_value=result) as clear:
            code, out, err = run_cli(["global", "--clear"])
        self.assertEqual(code, 0, err)
        clear.assert_called_once_with(None)
        self.assertIn("已清理 Jcevns 写入的用户环境变量", out)
        self.assertIn("INCLUDE", out)
        self.assertIn("JCEVNS_CPP_KIT", out)
        self.assertIn("PATH", out)
        self.assertIn("CMAKE_PREFIX_PATH", out)
        self.assertIn("kit 未改动", out)

    def test_clear_prints_posix_cleanup_summary(self) -> None:
        result = GlobalCleanupResult(
            platform="posix",
            languages=("cpp",),
            scripts_removed=(Path("/tmp/config/global-cpp.sh"),),
            startup_files=(Path("/tmp/home/.zshrc"),),
        )
        with mock.patch("jcevns.commands.clear_global", return_value=result) as clear:
            code, out, err = run_cli(["global", "--clear"])
        self.assertEqual(code, 0, err)
        clear.assert_called_once_with(None)
        self.assertIn("已清理 Jcevns 写入的全局环境", out)
        self.assertIn(str(Path("/tmp/config/global-cpp.sh")), out)
        self.assertIn(str(Path("/tmp/home/.zshrc")), out)
        self.assertIn("kit 未改动", out)

    def test_clear_with_language_option(self) -> None:
        result = GlobalCleanupResult(
            platform="windows", languages=("c",), removed_variables=("JCEVNS_C_KIT",)
        )
        with mock.patch("jcevns.commands.clear_global", return_value=result) as clear:
            code, out, err = run_cli(["global", "--clear", "--language", "C"])
        self.assertEqual(code, 0, err)
        clear.assert_called_once_with(("c",))
        self.assertIn("JCEVNS_C_KIT", out)

        with mock.patch("jcevns.commands.clear_global") as clear:
            code, _, err = run_cli(["global", "--clear", "--language", "Java"])
        self.assertEqual(code, 1)
        self.assertIn("无法识别该语言", err)
        clear.assert_not_called()

    def test_clear_when_nothing_to_clean(self) -> None:
        result = GlobalCleanupResult(platform="windows")
        with mock.patch("jcevns.commands.clear_global", return_value=result):
            code, out, err = run_cli(["global", "--clear"])
        self.assertEqual(code, 0, err)
        self.assertIn("没有发现 Jcevns 写入的持久环境", out)

    def test_global_clear_argument_conflicts(self) -> None:
        code, _, err = run_cli(["global", "cpp", "kit", "--clear"])
        self.assertEqual(code, 1)
        self.assertIn("使用 --clear 时不要再指定语言位置参数或 kit", err)
        code, _, err = run_cli(["global"])
        self.assertEqual(code, 1)
        self.assertIn("缺少参数：jcevns global <语言> <kit>", err)
        self.assertIn("--clear", err)
        code, _, err = run_cli(["global", "cpp"])
        self.assertEqual(code, 1)
        self.assertIn("缺少参数", err)
        code, _, err = run_cli(["global", "--language", "c"])
        self.assertEqual(code, 1)
        self.assertIn("--language 只能和 global --clear 一起使用", err)

    def test_global_selects_language_and_kit(self) -> None:
        self.add_kit("same", language="C")
        self.add_kit("same", language="Cpp")
        with mock.patch(
            "jcevns.commands.apply_global",
            return_value=GlobalResult(platform="windows", written=("Path",)),
        ) as apply:
            code, out, err = run_cli(["global", "C", "same"])
        self.assertEqual(code, 0, err)
        env = apply.call_args.args[0]
        self.assertEqual(env.language, "c")
        self.assertIn("JCEVNS_C_KIT", env.variables)
        self.assertNotIn("JCEVNS_CPP_KIT", env.variables)
        self.assertIn("same（C）", out)
        self.assertIn("%JCEVNS_C_PATH%", out)

        with mock.patch("jcevns.commands.apply_global") as apply:
            code, _, err = run_cli(["global", "Java", "same"])
        self.assertEqual(code, 1)
        self.assertIn("无法识别该语言", err)
        apply.assert_not_called()

        with mock.patch("jcevns.commands.apply_global") as apply:
            code, _, err = run_cli(["global", "cpp", "missing"])
        self.assertEqual(code, 1)
        self.assertIn("配置不存在：missing", err)
        apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()
