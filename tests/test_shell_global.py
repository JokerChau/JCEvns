"""shell 集成、global 持久化与 POSIX 启动脚本的测试。"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _support import (
    SRC_DIR,
    add_kit_args,
    isolated_env,
    make_toolchain,
    run_cli,
)

from jcevns.environment import (
    KitEnvironment,
    TrackedList,
    render_posix_global_script,
)
from jcevns.errors import JcevnsError
from jcevns.global_env import (
    apply_windows_global,
    apply_posix_global,
    clear_posix_global,
    clear_windows_global,
    make_managed_block,
    plan_windows_global,
    plan_windows_global_cleanup,
    posix_rc_path,
    remove_managed_block,
    update_managed_block,
)
from jcevns.presets import PRESETS_FILENAME
from jcevns.shell_integration import (
    render_init_script,
    resolve_shell_command,
)


def find_bash() -> str | None:
    found = shutil.which("bash")
    if found:
        return found
    candidates = [
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ]
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    return None


def synthetic_posix_env(
    name: str,
    base: str,
    lib: str,
    language: str = "cpp",
) -> KitEnvironment:
    """构造纯 POSIX 路径的环境，避免在 Windows 上测试时混入盘符和分号。"""
    prefix = language.upper()
    path_entries = (
        f"{base}/compiler/bin",
        f"{base}/ninja",
        f"{lib}/bin",
    )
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
        managed[0]: name,
        managed[1]: f"{base}/compiler",
        managed[2]: f"{base}/compiler/bin/g++",
        managed[3]: f"{base}/ninja/ninja",
        managed[4]: lib,
        managed[5]: ":".join(path_entries),
        managed[6]: lib,
        managed[7]: "",
    }
    return KitEnvironment(
        language=language,
        variables=variables,
        path_entries=path_entries,
        path_variable=managed[5],
        extra_variables={},
        extra_env_variable=managed[7],
        tracked_lists=(
            TrackedList("CMAKE_PREFIX_PATH", managed[6], (lib,)),
        ),
        managed_variables=managed,
    )


class ShellScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_init_script_content(self) -> None:
        ps = render_init_script("powershell", r"E:\Python\python.exe")
        self.assertIn("param(", ps)
        self.assertIn("JCEVNS_SHELL_EVAL = 'powershell'", ps)
        self.assertIn("$exe = 'E:\\Python\\python.exe'", ps)
        self.assertIn("# jcevns-eval", ps)

        bash = render_init_script("bash", "/usr/bin/python3")
        self.assertIn("jcevns() {", bash)
        self.assertIn("JCEVNS_SHELL_EVAL=posix", bash)
        self.assertIn(
            "command " + shlex.quote("/usr/bin/python3") + " -m jcevns", bash
        )
        self.assertIn("eval ", bash)
        self.assertEqual(bash, render_init_script("zsh", "/usr/bin/python3"))

        with self.assertRaisesRegex(ValueError, "fish 仍在开发中"):
            render_init_script("fish")
        with self.assertRaisesRegex(ValueError, "不支持的 shell"):
            render_init_script("unknown-shell")

    def test_init_script_with_english_path_and_quotes(self) -> None:
        ps = render_init_script("powershell", "C:\\Program Files\\Py'ton\\python.exe")
        self.assertIn("$exe = 'C:\\Program Files\\Py''ton\\python.exe'", ps)
        sh = render_init_script("bash", "/opt/Py'ton/python")
        self.assertIn(shlex.quote("/opt/Py'ton/python"), sh)

    def test_init_script_frozen_exe_mode(self) -> None:
        ps = render_init_script(
            "powershell", r"C:\Tools\JCEvns\jcevns.exe", frozen=True
        )
        self.assertNotIn("-m jcevns", ps)
        self.assertIn("$out = & $exe @cli", ps)
        self.assertIn("        & $exe @cli", ps)
        self.assertIn("$env:JCEVNS_SHELL_EVAL = 'powershell'", ps)

        posix = render_init_script("bash", "/opt/jcevns/jcevns", frozen=True)
        self.assertNotIn("-m jcevns", posix)
        self.assertIn(
            "env JCEVNS_SHELL_EVAL=posix /opt/jcevns/jcevns \"$@\"", posix
        )
        self.assertIn("command /opt/jcevns/jcevns \"$@\"", posix)

    def test_bash_syntax_if_available(self) -> None:
        bash = find_bash()
        if not bash:
            self.skipTest("没有找到 bash")
        for shell in ("bash", "zsh"):
            script = self.tmp / f"init-{shell}.sh"
            script.write_text(render_init_script(shell, "/usr/bin/python3"), encoding="utf-8")
            result = subprocess.run(
                [bash, "--noprofile", "--norc", "-n", script.name],
                cwd=self.tmp,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_resolve_shell_command(self) -> None:
        command = resolve_shell_command()
        self.assertTrue(command)
        if os.name == "nt":
            self.assertIn("cmd", resolve_shell_command("cmd")[0].lower())
            self.assertTrue(resolve_shell_command("powershell"))
        else:
            self.assertTrue(resolve_shell_command("bash"))
        with self.assertRaisesRegex(ValueError, "找不到|只在 Windows|不支持"):
            resolve_shell_command("not-a-shell")

    def test_posix_global_script_switches_without_accumulating(self) -> None:
        bash = find_bash()
        if not bash:
            self.skipTest("没有找到 bash")
        env_a = synthetic_posix_env("kit-a", "/opt/kit-a", "/opt/qt-a")
        env_b = synthetic_posix_env("kit-b", "/opt/kit-b", "/opt/qt-b")
        (self.tmp / "global-a.sh").write_text(
            render_posix_global_script(env_a), encoding="utf-8"
        )
        (self.tmp / "global-b.sh").write_text(
            render_posix_global_script(env_b), encoding="utf-8"
        )
        script = "\n".join(
            [
                "set -eu",
                "PATH='/usr/bin:/bin'",
                "export PATH",
                "CMAKE_PREFIX_PATH='/user/prefix'",
                "export CMAKE_PREFIX_PATH",
                ". ./global-a.sh",
                "printf 'A_PATH=%s\\n' \"$PATH\"",
                "printf 'A_PREFIX=%s\\n' \"$CMAKE_PREFIX_PATH\"",
                "printf 'A_KIT=%s\\n' \"$JCEVNS_CPP_KIT\"",
                "printf 'A_HAS_FILTER=%s\\n' \"$(type __jcevns_filter >/dev/null 2>&1 && echo yes || echo no)\"",
                ". ./global-b.sh",
                "printf 'B_PATH=%s\\n' \"$PATH\"",
                "printf 'B_PREFIX=%s\\n' \"$CMAKE_PREFIX_PATH\"",
                "printf 'B_KIT=%s\\n' \"$JCEVNS_CPP_KIT\"",
                "printf 'B_LIBRARIES=%s\\n' \"$JCEVNS_CPP_LIBRARIES\"",
            ]
        )
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith("JCEVNS_")
            and key.upper() != "CMAKE_PREFIX_PATH"
        }
        result = subprocess.run(
            [bash, "--noprofile", "--norc", "-c", script],
            cwd=self.tmp,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr + "\n" + result.stdout)
        values = {}
        for line in result.stdout.splitlines():
            if "=" in line:
                key, _, value = line.partition("=")
                values[key] = value
        self.assertEqual(values["A_PATH"], "/opt/kit-a/compiler/bin:/opt/kit-a/ninja:/opt/qt-a/bin:/usr/bin:/bin")
        self.assertEqual(values["A_PREFIX"], "/opt/qt-a:/user/prefix")
        self.assertEqual(values["A_KIT"], "kit-a")
        self.assertEqual(values["A_HAS_FILTER"], "no")
        self.assertEqual(values["B_PATH"], "/opt/kit-b/compiler/bin:/opt/kit-b/ninja:/opt/qt-b/bin:/usr/bin:/bin")
        self.assertEqual(values["B_PREFIX"], "/opt/qt-b:/user/prefix")
        self.assertEqual(values["B_KIT"], "kit-b")
        self.assertEqual(values["B_LIBRARIES"], "/opt/qt-b")
        self.assertNotIn("/opt/kit-a", values["B_PATH"])
        self.assertNotIn("/opt/qt-a", values["B_PREFIX"])

    def test_posix_global_scripts_for_c_and_cpp_coexist(self) -> None:
        bash = find_bash()
        if not bash:
            self.skipTest("没有找到 bash")
        cpp_a = synthetic_posix_env("cpp-a", "/opt/cpp-a", "/opt/qt-cpp-a")
        cpp_b = synthetic_posix_env("cpp-b", "/opt/cpp-b", "/opt/qt-cpp-b")
        c_env = synthetic_posix_env(
            "c-kit", "/opt/c", "/opt/qt-c", language="c"
        )
        for filename, env in (
            ("cpp-a.sh", cpp_a),
            ("cpp-b.sh", cpp_b),
            ("c.sh", c_env),
        ):
            (self.tmp / filename).write_text(
                render_posix_global_script(env), encoding="utf-8"
            )
        script = "\n".join(
            [
                "set -eu",
                "PATH='/usr/bin:/bin'",
                "export PATH",
                "CMAKE_PREFIX_PATH='/user/prefix'",
                "export CMAKE_PREFIX_PATH",
                ". ./cpp-a.sh",
                ". ./c.sh",
                "printf 'C_PATH=%s\\n' \"$PATH\"",
                "printf 'C_PREFIX=%s\\n' \"$CMAKE_PREFIX_PATH\"",
                "printf 'C_CPP_KIT=%s\\n' \"$JCEVNS_CPP_KIT\"",
                "printf 'C_C_KIT=%s\\n' \"$JCEVNS_C_KIT\"",
                ". ./cpp-b.sh",
                "printf 'D_PATH=%s\\n' \"$PATH\"",
                "printf 'D_PREFIX=%s\\n' \"$CMAKE_PREFIX_PATH\"",
                "printf 'D_CPP_KIT=%s\\n' \"$JCEVNS_CPP_KIT\"",
                "printf 'D_C_KIT=%s\\n' \"$JCEVNS_C_KIT\"",
            ]
        )
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith("JCEVNS_")
            and key.upper() != "CMAKE_PREFIX_PATH"
        }
        result = subprocess.run(
            [bash, "--noprofile", "--norc", "-c", script],
            cwd=self.tmp,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr + "\n" + result.stdout)
        values = {}
        for line in result.stdout.splitlines():
            if "=" in line:
                key, _, value = line.partition("=")
                values[key] = value
        cpp_a_path = "/opt/cpp-a/compiler/bin:/opt/cpp-a/ninja:/opt/qt-cpp-a/bin"
        c_path = "/opt/c/compiler/bin:/opt/c/ninja:/opt/qt-c/bin"
        cpp_b_path = "/opt/cpp-b/compiler/bin:/opt/cpp-b/ninja:/opt/qt-cpp-b/bin"
        self.assertEqual(
            values["C_PATH"], f"{c_path}:{cpp_a_path}:/usr/bin:/bin"
        )
        self.assertEqual(
            values["C_PREFIX"], "/opt/qt-c:/opt/qt-cpp-a:/user/prefix"
        )
        self.assertEqual(values["C_CPP_KIT"], "cpp-a")
        self.assertEqual(values["C_C_KIT"], "c-kit")
        self.assertEqual(
            values["D_PATH"], f"{cpp_b_path}:{c_path}:/usr/bin:/bin"
        )
        self.assertEqual(
            values["D_PREFIX"], "/opt/qt-cpp-b:/opt/qt-c:/user/prefix"
        )
        self.assertEqual(values["D_CPP_KIT"], "cpp-b")
        self.assertEqual(values["D_C_KIT"], "c-kit")


class PosixGlobalFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.config_dir = self.tmp / "config"

    def test_rc_path_selection(self) -> None:
        self.assertEqual(posix_rc_path(self.home, "zsh", "darwin"), self.home / ".zshrc")
        self.assertEqual(posix_rc_path(self.home, "bash", "linux"), self.home / ".bashrc")
        self.assertEqual(posix_rc_path(self.home, "bash", "darwin"), self.home / ".bash_profile")
        (self.home / ".profile").write_text("# profile\n", encoding="utf-8")
        self.assertEqual(posix_rc_path(self.home, "bash", "darwin"), self.home / ".profile")
        with self.assertRaisesRegex(JcevnsError, "尚未支持"):
            posix_rc_path(self.home, "fish", "linux")

    def test_update_managed_block_is_idempotent(self) -> None:
        original = "export FOO=bar\n"
        block_a = "# >>> JCEVNS CPP >>>\n# A\n# <<< JCEVNS CPP <<<"
        block_b = "# >>> JCEVNS CPP >>>\n# B\n# <<< JCEVNS CPP <<<"
        once = update_managed_block(original, block_a, "CPP")
        self.assertTrue(once.startswith("export FOO=bar\n"))
        self.assertEqual(once.count("# >>> JCEVNS CPP >>>"), 1)
        twice = update_managed_block(once, block_b, "CPP")
        self.assertNotIn("# A", twice)
        self.assertIn("# B", twice)
        self.assertEqual(twice.count("# >>> JCEVNS CPP >>>"), 1)
        self.assertTrue(twice.startswith("export FOO=bar\n"))
        with self.assertRaisesRegex(JcevnsError, "标记不完整"):
            update_managed_block("# >>> JCEVNS CPP >>>\nbroken", block_a, "CPP")

    def test_apply_posix_global_writes_script_and_rc(self) -> None:
        env = synthetic_posix_env("kit-a", "/opt/kit-a", "/opt/qt-a")
        rc = self.home / ".zshrc"
        rc.write_text("export EXISTING=1\n", encoding="utf-8")
        with isolated_env(self.config_dir):
            result = apply_posix_global(
                env, home=self.home, shell_name="zsh", platform_name="darwin"
            )
            self.assertEqual(result.platform, "posix")
            self.assertEqual(
                result.script_path, self.config_dir / "global-cpp.sh"
            )
            self.assertEqual(result.startup_file, rc)
            self.assertTrue(result.script_path.is_file())
            script_text = result.script_path.read_text(encoding="utf-8")
            self.assertIn("export JCEVNS_CPP_KIT=kit-a", script_text)
            self.assertIn("unset -f __jcevns_filter", script_text)
            rc_text = rc.read_text(encoding="utf-8")
            self.assertIn("export EXISTING=1", rc_text)
            self.assertEqual(rc_text.count("# >>> JCEVNS CPP >>>"), 1)
            self.assertIn(str(result.script_path), rc_text)

            # 第二次运行：替换区块而不是追加，global-cpp.sh 也更新成新 kit。
            env_b = synthetic_posix_env("kit-b", "/opt/kit-b", "/opt/qt-b")
            apply_posix_global(env_b, home=self.home, shell_name="zsh", platform_name="darwin")
            rc_text = rc.read_text(encoding="utf-8")
            self.assertEqual(rc_text.count("# >>> JCEVNS CPP >>>"), 1)
            self.assertEqual(rc_text.count("# <<< JCEVNS CPP <<<"), 1)
            self.assertIn(
                "export JCEVNS_CPP_KIT=kit-b",
                result.script_path.read_text(encoding="utf-8"),
            )
            self.assertNotIn("kit-a", result.script_path.read_text(encoding="utf-8"))

    def test_apply_posix_global_creates_missing_rc(self) -> None:
        env = synthetic_posix_env("kit-a", "/opt/kit-a", "/opt/qt-a")
        with isolated_env(self.config_dir):
            result = apply_posix_global(
                env, home=self.home, shell_name="bash", platform_name="linux"
            )
        self.assertEqual(result.startup_file, self.home / ".bashrc")
        self.assertTrue(result.startup_file.is_file())

    def test_remove_managed_block_only_removes_block(self) -> None:
        original = "export A=1\n"
        block = make_managed_block(Path("/tmp/jcevns/global-cpp.sh"), "CPP")
        combined = update_managed_block(original, block, "CPP")
        self.assertEqual(remove_managed_block(combined, "CPP"), (original, True))
        self.assertEqual(remove_managed_block(original, "CPP"), (original, False))
        with self.assertRaisesRegex(JcevnsError, "标记不完整"):
            remove_managed_block("# >>> JCEVNS CPP >>>\nbroken", "CPP")

    def test_clear_posix_global_removes_script_and_blocks_but_keeps_content(self) -> None:
        env = synthetic_posix_env("kit-a", "/opt/kit-a", "/opt/qt-a")
        zshrc = self.home / ".zshrc"
        zshrc.write_text("export EXISTING=1\n", encoding="utf-8")
        bashrc = self.home / ".bashrc"
        bashrc.write_text("export USER_BASH=1\n", encoding="utf-8")
        c_env = synthetic_posix_env(
            "kit-c", "/opt/kit-c", "/opt/qt-c", language="c"
        )
        with isolated_env(self.config_dir):
            apply_posix_global(
                env, home=self.home, shell_name="zsh", platform_name="darwin"
            )
            # C 语言也有自己的脚本和区块，清理 Cpp 时不能动它。
            apply_posix_global(
                c_env, home=self.home, shell_name="zsh", platform_name="darwin"
            )
            # 在另一个启动文件里也放一份 Cpp 受管区块，确保清理扫描标准启动文件。
            block = make_managed_block(
                self.config_dir / "global-cpp.sh", "CPP"
            )
            bashrc.write_text(
                update_managed_block(
                    bashrc.read_text(encoding="utf-8"), block, "CPP"
                ),
                encoding="utf-8",
            )
            result = clear_posix_global(home=self.home, language_codes=("cpp",))
            self.assertTrue(result.changed)
            self.assertEqual(result.languages, ("cpp",))
            self.assertEqual(
                result.scripts_removed,
                (self.config_dir / "global-cpp.sh",),
            )
            self.assertEqual(set(result.startup_files), {zshrc, bashrc})
            self.assertFalse((self.config_dir / "global-cpp.sh").exists())
            self.assertTrue((self.config_dir / "global-c.sh").is_file())
            zsh_text = zshrc.read_text(encoding="utf-8")
            self.assertIn("export EXISTING=1", zsh_text)
            self.assertNotIn("# >>> JCEVNS CPP >>>", zsh_text)
            self.assertIn("# >>> JCEVNS C >>>", zsh_text)
            self.assertEqual(bashrc.read_text(encoding="utf-8"), "export USER_BASH=1\n")

            # 不带语言清理全部：剩下的 C 脚本和区块也被移除。
            again = clear_posix_global(home=self.home)
            self.assertTrue(again.changed)
            self.assertEqual(
                again.scripts_removed, (self.config_dir / "global-c.sh",)
            )
            self.assertEqual(
                zshrc.read_text(encoding="utf-8"), "export EXISTING=1\n"
            )
            third = clear_posix_global(home=self.home)
            self.assertFalse(third.changed)
            self.assertEqual(third.scripts_removed, ())
            self.assertEqual(third.startup_files, ())


def synthetic_windows_env(
    path_entries: tuple[str, ...],
    libs: tuple[str, ...],
    language: str = "cpp",
) -> KitEnvironment:
    prefix = language.upper()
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
        managed[0]: "new-kit",
        managed[1]: "C:\\New\\compiler",
        managed[2]: "C:\\New\\compiler\\bin\\g++.exe",
        managed[3]: "C:\\New\\ninja\\ninja.exe",
        managed[4]: ";".join(libs),
        managed[5]: ";".join(path_entries),
        managed[6]: ";".join(libs),
        managed[7]: "",
    }
    return KitEnvironment(
        language=language,
        variables=variables,
        path_entries=path_entries,
        path_variable=managed[5],
        extra_variables={},
        extra_env_variable=managed[7],
        tracked_lists=(
            TrackedList("CMAKE_PREFIX_PATH", managed[6], tuple(libs)),
        ),
        managed_variables=managed,
    )


def with_extra_variables(
    env: KitEnvironment, extra_variables: dict[str, str]
) -> KitEnvironment:
    variables = dict(env.variables)
    variables[env.extra_env_variable] = ";".join(
        sorted(extra_variables, key=str.casefold)
    )
    return KitEnvironment(
        language=env.language,
        variables=variables,
        path_entries=env.path_entries,
        path_variable=env.path_variable,
        extra_variables=dict(extra_variables),
        extra_env_variable=env.extra_env_variable,
        tracked_lists=env.tracked_lists,
        managed_variables=env.managed_variables,
    )


class WindowsGlobalPlanTests(unittest.TestCase):

    def test_path_placeholder_and_cmake_merge(self) -> None:
        env = synthetic_windows_env(
            ("C:\\New\\compiler\\bin", "C:\\New\\ninja"),
            ("D:\\NewQt",),
        )
        values = {
            "Path": ("C:\\Base;C:\\Tools", 2),
            "CMAKE_PREFIX_PATH": ("C:\\UserPrefix;C:\\OldQt", 1),
            "JCEVNS_CPP_PATH": ("C:\\Old\\bin", 1),
            "JCEVNS_CPP_CMAKE_PREFIX_PATH": ("C:\\OldQt", 1),
            "JCEVNS_CPP_KIT": ("old-kit", 1),
        }
        writes, deletes = plan_windows_global(values, env)
        self.assertEqual(deletes, set())
        self.assertEqual(writes["Path"], ("%JCEVNS_CPP_PATH%;C:\\Base;C:\\Tools", 2))
        self.assertEqual(writes["CMAKE_PREFIX_PATH"], ("D:\\NewQt;C:\\UserPrefix", 1))
        self.assertEqual(writes["JCEVNS_CPP_KIT"], ("new-kit", 1))
        self.assertEqual(writes["JCEVNS_CPP_CMAKE_PREFIX_PATH"], ("D:\\NewQt", 1))
        self.assertEqual(
            writes["JCEVNS_CPP_PATH"],
            ("C:\\New\\compiler\\bin;C:\\New\\ninja", 1),
        )
        self.assertNotIn("OldQt", writes["CMAKE_PREFIX_PATH"][0])

        # 模拟应用写入后再切到同样的 kit：路径占位符不应重复。
        applied = dict(values)
        for name, pair in writes.items():
            applied[name] = pair
        for name in deletes:
            applied.pop(name, None)
        writes2, deletes2 = plan_windows_global(applied, env)
        self.assertEqual(deletes2, set())
        self.assertEqual(writes2["Path"][0].count("%JCEVNS_CPP_PATH%"), 1)
        self.assertEqual(writes2["CMAKE_PREFIX_PATH"], ("D:\\NewQt;C:\\UserPrefix", 1))

    def test_path_type_is_forced_to_expand_sz(self) -> None:
        env = synthetic_windows_env(("C:\\New\\bin",), ())
        values = {"Path": ("C:\\Base", 1)}
        writes, _ = plan_windows_global(values, env)
        self.assertEqual(writes["Path"], ("%JCEVNS_CPP_PATH%;C:\\Base", 2))
        self.assertIn("JCEVNS_CPP_KIT", writes)

    def test_removing_only_library_deletes_empty_cmake_prefix(self) -> None:
        env = synthetic_windows_env(("C:\\New\\bin",), ())
        values = {
            "Path": ("C:\\Base;%JCEVNS_CPP_PATH%", 2),
            "CMAKE_PREFIX_PATH": ("C:\\OldQt", 1),
            "JCEVNS_CPP_CMAKE_PREFIX_PATH": ("C:\\OldQt", 1),
        }
        writes, deletes = plan_windows_global(values, env)
        self.assertEqual(deletes, {"CMAKE_PREFIX_PATH"})
        self.assertNotIn("CMAKE_PREFIX_PATH", writes)
        self.assertEqual(writes["JCEVNS_CPP_CMAKE_PREFIX_PATH"], ("", 1))
        self.assertEqual(writes["Path"][0].count("%JCEVNS_CPP_PATH%"), 1)

    def test_msvc_extra_variables_are_written_and_stale_ones_deleted(self) -> None:
        base_env = synthetic_windows_env(("C:\\New\\bin",), ())
        env = with_extra_variables(
            base_env,
            {"INCLUDE": "C:\\NewInc", "LIB": "C:\\NewLib"},
        )
        values = {
            "Path": ("C:\\Base", 2),
            "INCLUDE": ("C:\\OldInc", 1),
            "LIB": ("C:\\OldLib", 1),
            "OLDVAR": ("old", 1),
            "JCEVNS_CPP_EXTRA_ENV": ("INCLUDE;LIB;OLDVAR", 1),
        }
        writes, deletes = plan_windows_global(values, env)
        self.assertEqual(writes["INCLUDE"], ("C:\\NewInc", 1))
        self.assertEqual(writes["LIB"], ("C:\\NewLib", 1))
        self.assertEqual(writes["JCEVNS_CPP_EXTRA_ENV"], ("INCLUDE;LIB", 1))
        self.assertIn("OLDVAR", deletes)
        self.assertNotIn("INCLUDE", deletes)
        self.assertNotIn("LIB", deletes)

        # 模拟应用后切到一个没有额外变量的 kit：INCLUDE/LIB 应被删除。
        applied = dict(values)
        for name, pair in writes.items():
            applied[name] = pair
        for name in deletes:
            applied.pop(name, None)
        plain_env = with_extra_variables(base_env, {})
        writes2, deletes2 = plan_windows_global(applied, plain_env)
        self.assertIn("INCLUDE", deletes2)
        self.assertIn("LIB", deletes2)
        self.assertEqual(writes2["JCEVNS_CPP_EXTRA_ENV"], ("", 1))

    def test_cleanup_plan_removes_managed_entries_only(self) -> None:
        values = {
            "Path": ("%JCEVNS_CPP_PATH%;C:\\Base;%jcevns_cpp_path%;C:\\Tools", 2),
            "CMAKE_PREFIX_PATH": ("C:\\OldQt;C:\\UserPrefix", 1),
            "JCEVNS_CPP_CMAKE_PREFIX_PATH": ("C:\\OldQt", 1),
            "JCEVNS_CPP_EXTRA_ENV": ("INCLUDE;LIB;GONE;Path", 1),
            "JCEVNS_CPP_KIT": ("old-kit", 1),
            "JCEVNS_CPP_PATH": ("C:\\Old\\bin", 1),
            "INCLUDE": ("C:\\Inc", 1),
            "LIB": ("C:\\Lib", 2),
            "GONE": ("gone", 1),
            "USER_ONLY": ("keep", 1),
        }
        writes, deletes = plan_windows_global_cleanup(values)
        self.assertEqual(writes["Path"], ("C:\\Base;C:\\Tools", 2))
        self.assertEqual(writes["CMAKE_PREFIX_PATH"], ("C:\\UserPrefix", 1))
        self.assertEqual(
            deletes,
            {
                "JCEVNS_CPP_KIT",
                "JCEVNS_CPP_PATH",
                "JCEVNS_CPP_CMAKE_PREFIX_PATH",
                "JCEVNS_CPP_EXTRA_ENV",
                "INCLUDE",
                "LIB",
                "GONE",
            },
        )
        self.assertNotIn("USER_ONLY", deletes)
        self.assertNotIn("Path", deletes)

    def test_cleanup_plan_deletes_empty_cmake_prefix_and_leaves_missing_path(self) -> None:
        values = {
            "Path": ("C:\\Base", 2),
            "CMAKE_PREFIX_PATH": ("C:\\OldQt", 1),
            "JCEVNS_CPP_CMAKE_PREFIX_PATH": ("C:\\OldQt", 1),
            "JCEVNS_CPP_KIT": ("old-kit", 1),
        }
        writes, deletes = plan_windows_global_cleanup(values)
        self.assertEqual(writes, {})
        self.assertEqual(
            deletes,
            {
                "CMAKE_PREFIX_PATH",
                "JCEVNS_CPP_KIT",
                "JCEVNS_CPP_CMAKE_PREFIX_PATH",
            },
        )

    def test_cleanup_plan_can_limit_to_one_language(self) -> None:
        values = {
            "Path": ("%JCEVNS_CPP_PATH%;%JCEVNS_C_PATH%;C:\\Base", 2),
            "CMAKE_PREFIX_PATH": ("D:\\QtCpp;D:\\QtC;C:\\UserPrefix", 1),
            "JCEVNS_CPP_CMAKE_PREFIX_PATH": ("D:\\QtCpp", 1),
            "JCEVNS_C_CMAKE_PREFIX_PATH": ("D:\\QtC", 1),
            "JCEVNS_CPP_KIT": ("cpp-kit", 1),
            "JCEVNS_C_KIT": ("c-kit", 1),
            "JCEVNS_CPP_PATH": ("C:\\cpp", 1),
            "JCEVNS_C_PATH": ("C:\\c", 1),
            "JCEVNS_CPP_EXTRA_ENV": ("INCLUDE", 1),
            "INCLUDE": ("C:\\NewInc", 1),
        }
        writes, deletes = plan_windows_global_cleanup(values, ["cpp"])
        self.assertEqual(
            deletes,
            {
                "JCEVNS_CPP_KIT",
                "JCEVNS_CPP_PATH",
                "JCEVNS_CPP_CMAKE_PREFIX_PATH",
                "JCEVNS_CPP_EXTRA_ENV",
                "INCLUDE",
            },
        )
        self.assertEqual(writes["Path"], ("%JCEVNS_C_PATH%;C:\\Base", 2))
        self.assertEqual(
            writes["CMAKE_PREFIX_PATH"], ("D:\\QtC;C:\\UserPrefix", 1)
        )

        writes_all, deletes_all = plan_windows_global_cleanup(values)
        self.assertEqual(writes_all["Path"], ("C:\\Base", 2))
        self.assertEqual(
            writes_all["CMAKE_PREFIX_PATH"], ("C:\\UserPrefix", 1)
        )
        self.assertIn("JCEVNS_C_KIT", deletes_all)
        self.assertIn("JCEVNS_C_PATH", deletes_all)
        self.assertIn("JCEVNS_C_CMAKE_PREFIX_PATH", deletes_all)

    def test_cleanup_plan_nothing_to_do(self) -> None:
        self.assertEqual(
            plan_windows_global_cleanup({"USER_ONLY": ("x", 1)}),
            ({}, set()),
        )


class _FakeWinreg:
    """只实现 apply_windows_global 用到的最小 winreg 接口。"""

    HKEY_CURRENT_USER = object()
    KEY_READ = 1
    KEY_SET_VALUE = 2
    KEY_QUERY_VALUE = 4

    def __init__(self, initial: dict[str, tuple[str, int]]) -> None:
        self.store = dict(initial)

    def OpenKey(self, hive, subkey, reserved=0, access=0):
        return _FakeKey(self)

    def EnumValue(self, key, index):
        items = list(key.store.items())
        if index >= len(items):
            raise OSError("no more values")
        name, (value, typ) = items[index]
        return name, value, typ

    def SetValueEx(self, key, name, reserved, typ, value):
        key.store[name] = (value, typ)

    def DeleteValue(self, key, name):
        if name not in key.store:
            raise FileNotFoundError(name)
        del key.store[name]


class _FakeKey:
    def __init__(self, fake: _FakeWinreg) -> None:
        self.store = fake.store
        self.fake = fake

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


@unittest.skipUnless(os.name == "nt", "只在 Windows 上验证注册表写入路径")
class WindowsGlobalApplyTests(unittest.TestCase):
    """用假的 winreg 验证 apply_windows_global 的写入 / 删除流程。"""

    def test_apply_writes_registry_snapshot(self) -> None:
        fake = _FakeWinreg(
            {
                "Path": ("C:\\Base", 2),
                "CMAKE_PREFIX_PATH": ("C:\\UserPrefix;C:\\OldQt", 1),
                "JCEVNS_CPP_PATH": ("C:\\Old\\bin", 1),
                "JCEVNS_CPP_CMAKE_PREFIX_PATH": ("C:\\OldQt", 1),
            }
        )
        env = synthetic_windows_env(
            ("C:\\New\\compiler\\bin", "C:\\New\\ninja"),
            ("D:\\NewQt",),
        )
        with mock.patch.dict(sys.modules, {"winreg": fake}), mock.patch(
            "jcevns.global_env._broadcast_environment_change"
        ) as broadcast:
            result = apply_windows_global(env)

        self.assertEqual(result.platform, "windows")
        self.assertIn("Path", result.written)
        self.assertIn("JCEVNS_CPP_KIT", result.written)
        broadcast.assert_called_once()
        self.assertEqual(fake.store["Path"], ("%JCEVNS_CPP_PATH%;C:\\Base", 2))
        self.assertEqual(
            fake.store["CMAKE_PREFIX_PATH"], ("D:\\NewQt;C:\\UserPrefix", 1)
        )
        self.assertEqual(fake.store["JCEVNS_CPP_KIT"], ("new-kit", 1))
        self.assertEqual(
            fake.store["JCEVNS_CPP_PATH"][0],
            "C:\\New\\compiler\\bin;C:\\New\\ninja",
        )
        self.assertNotIn("C:\\OldQt", fake.store["CMAKE_PREFIX_PATH"][0])

    def test_apply_deletes_empty_cmake_prefix(self) -> None:
        fake = _FakeWinreg(
            {
                "Path": ("C:\\Base;%JCEVNS_CPP_PATH%", 2),
                "CMAKE_PREFIX_PATH": ("C:\\OldQt", 1),
                "JCEVNS_CPP_CMAKE_PREFIX_PATH": ("C:\\OldQt", 1),
            }
        )
        env = synthetic_windows_env(("C:\\New\\bin",), ())
        with mock.patch.dict(sys.modules, {"winreg": fake}), mock.patch(
            "jcevns.global_env._broadcast_environment_change"
        ):
            apply_windows_global(env)
        self.assertNotIn("CMAKE_PREFIX_PATH", fake.store)
        self.assertEqual(fake.store["JCEVNS_CPP_CMAKE_PREFIX_PATH"], ("", 1))

    def test_clear_removes_managed_registry_values_and_keeps_user_values(self) -> None:
        fake = _FakeWinreg(
            {
                "Path": ("%JCEVNS_CPP_PATH%;C:\\Base", 2),
                "CMAKE_PREFIX_PATH": ("D:\\NewQt;C:\\UserPrefix", 1),
                "JCEVNS_CPP_CMAKE_PREFIX_PATH": ("D:\\NewQt", 1),
                "JCEVNS_CPP_KIT": ("kit", 1),
                "JCEVNS_CPP_PATH": ("C:\\New\\bin", 1),
                "JCEVNS_CPP_EXTRA_ENV": ("INCLUDE;LIB", 1),
                "INCLUDE": ("C:\\NewInc", 1),
                "LIB": ("C:\\NewLib", 1),
                "USER_ONLY": ("keep", 1),
            }
        )
        with mock.patch.dict(sys.modules, {"winreg": fake}), mock.patch(
            "jcevns.global_env._broadcast_environment_change"
        ) as broadcast:
            result = clear_windows_global()

        self.assertTrue(result.changed)
        self.assertEqual(result.platform, "windows")
        self.assertIn("JCEVNS_CPP_KIT", result.removed_variables)
        self.assertIn("INCLUDE", result.removed_variables)
        self.assertIn("LIB", result.removed_variables)
        self.assertTrue(result.path_cleaned)
        self.assertEqual(result.tracked_env_cleaned, ("CMAKE_PREFIX_PATH",))
        self.assertEqual(fake.store["Path"], ("C:\\Base", 2))
        self.assertEqual(fake.store["CMAKE_PREFIX_PATH"], ("C:\\UserPrefix", 1))
        for name in (
            "JCEVNS_CPP_KIT",
            "JCEVNS_CPP_PATH",
            "JCEVNS_CPP_EXTRA_ENV",
            "JCEVNS_CPP_CMAKE_PREFIX_PATH",
            "INCLUDE",
            "LIB",
        ):
            self.assertNotIn(name, fake.store)
        self.assertEqual(fake.store["USER_ONLY"], ("keep", 1))
        broadcast.assert_called_once()

        # 再清一次应该无事可做，也不广播。
        with mock.patch.dict(sys.modules, {"winreg": fake}), mock.patch(
            "jcevns.global_env._broadcast_environment_change"
        ) as broadcast2:
            again = clear_windows_global()
        self.assertFalse(again.changed)
        broadcast2.assert_not_called()


class PowerShellHookIntegrationTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "只在 Windows 实跑 PowerShell 集成")
    def test_real_powershell_hook_changes_current_session(self) -> None:
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if not powershell:
            self.skipTest("没有找到 PowerShell")

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        tmp = Path(temp.name)
        config_dir = tmp / "config"
        tc = make_toolchain(tmp, "ps")
        with isolated_env(config_dir):
            code, _, err = run_cli(add_kit_args(tc, "ps-kit"))
            self.assertEqual(code, 0, err)

        def ps_quote(value: str) -> str:
            return "'" + value.replace("'", "''") + "'"

        script = "\n".join(
            [
                "$ErrorActionPreference = 'Stop'",
                f"$env:PYTHONPATH = {ps_quote(str(SRC_DIR))}",
                f"$env:JCEVNS_CONFIG_DIR = {ps_quote(str(config_dir))}",
                "$env:PYTHONDONTWRITEBYTECODE = '1'",
                "Remove-Item Env:JCEVNS_SHELL_EVAL -ErrorAction SilentlyContinue",
                "$env:PATH = 'C:\\Windows\\System32'",
                f"Invoke-Expression (& {ps_quote(sys.executable)} -m jcevns init powershell | Out-String)",
                f"jcevns use cpp {ps_quote('ps-kit')}",
                "Write-Output ('KIT=' + $env:JCEVNS_CPP_KIT)",
                "Write-Output ('HOME=' + $env:JCEVNS_CPP_HOME)",
                "Write-Output ('CMAKE=' + $env:CMAKE_PREFIX_PATH)",
                "$entries = $env:PATH -split ';'",
                f"Write-Output ('HAS_BIN=' + [string]($entries -contains {ps_quote(str(tc.bin_dir))}))",
                "Write-Output ('PATH0=' + $entries[0])",
            ]
        )
        script_path = tmp / "hook.ps1"
        # Windows PowerShell 5.1 需要 UTF-8 BOM 才能正确读取含中文路径的脚本。
        script_path.write_text(script, encoding="utf-8-sig")
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith("JCEVNS_")
        }
        result = subprocess.run(
            [
                powershell,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script_path),
            ],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        combined = result.stdout + "\n" + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        values = {}
        for line in result.stdout.splitlines():
            if "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
        self.assertEqual(values.get("KIT"), "ps-kit", combined)
        self.assertEqual(values.get("HOME"), str(tc.root), combined)
        self.assertEqual(values.get("CMAKE"), str(tc.qt), combined)
        self.assertEqual(values.get("HAS_BIN"), "True", combined)
        self.assertEqual(values.get("PATH0"), str(tc.bin_dir), combined)


if __name__ == "__main__":
    unittest.main()
