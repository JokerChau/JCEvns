"""CMakeUserPresets.json 生成、合并与校验的测试。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _support import make_executable, make_toolchain

from jcevns.compilers import CompilerInfo, resolve_compiler
from jcevns.errors import JcevnsError
from jcevns.models import Kit
from jcevns.msvc import MsvcEnvironment
from jcevns.presets import (
    PRESETS_FILENAME,
    build_configure_presets,
    build_build_presets,
    merge_configure_presets,
    preset_names,
    write_cmake_user_presets,
)


class PresetTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.tc = make_toolchain(self.tmp, "a")
        self.project = self.tmp / "project"
        self.project.mkdir()
        self.kit = Kit(
            name="kit",
            language="cpp",
            fields={
                "compiler": str(self.tc.compiler),
                "constructor": str(self.tc.ninja),
                "generator": "",
                "libraries": [str(self.tc.qt)],
            },
        )

    def test_build_configure_presets(self) -> None:
        info = resolve_compiler(self.kit.fields["compiler"])
        presets = build_configure_presets(self.kit, info, self.tc.ninja)
        self.assertEqual(
            [preset["name"] for preset in presets],
            ["jcevns-cpp-kit-debug", "jcevns-cpp-kit-release"],
        )
        self.assertEqual(preset_names("cpp", "kit"), {
            "debug": "jcevns-cpp-kit-debug",
            "release": "jcevns-cpp-kit-release",
        })
        debug, release = presets
        self.assertEqual(debug["generator"], "Ninja")
        self.assertEqual(debug["binaryDir"], "${sourceDir}/out/build/jcevns-cpp-kit-debug")
        self.assertEqual(debug["cacheVariables"]["CMAKE_BUILD_TYPE"], "Debug")
        self.assertEqual(release["cacheVariables"]["CMAKE_BUILD_TYPE"], "Release")
        for preset in presets:
            cache = preset["cacheVariables"]
            self.assertEqual(cache["CMAKE_CXX_COMPILER"], str(self.tc.compiler))
            self.assertEqual(cache["CMAKE_C_COMPILER"], str(self.tc.c_compiler))
            self.assertEqual(cache["CMAKE_MAKE_PROGRAM"], str(self.tc.ninja))
            self.assertEqual(cache["CMAKE_PREFIX_PATH"], str(self.tc.qt))
            self.assertEqual(cache["CMAKE_EXPORT_COMPILE_COMMANDS"], "ON")

        build_presets = build_build_presets(
            self.kit, info, self.tc.ninja, presets
        )
        self.assertEqual(
            [preset["name"] for preset in build_presets],
            ["jcevns-cpp-kit-debug-build", "jcevns-cpp-kit-release-build"],
        )
        for build_preset, configure_preset in zip(build_presets, presets):
            self.assertEqual(
                build_preset["configurePreset"], configure_preset["name"]
            )
            self.assertNotIn("environment", build_preset)
            self.assertNotIn("configuration", build_preset)

    def test_no_libraries_omits_cmake_prefix(self) -> None:
        self.kit.fields["libraries"] = []
        info = resolve_compiler(self.kit.fields["compiler"])
        presets = build_configure_presets(self.kit, info, self.tc.ninja)
        for preset in presets:
            self.assertNotIn("CMAKE_PREFIX_PATH", preset["cacheVariables"])

    def test_make_constructors_are_supported(self) -> None:
        info = resolve_compiler(self.kit.fields["compiler"])
        suffix = ".exe" if os.name == "nt" else ""
        cases = [
            (f"mingw32-make{suffix}", "MinGW Makefiles"),
            (f"make{suffix}", "MinGW Makefiles" if os.name == "nt" else "Unix Makefiles"),
            (f"gmake{suffix}", "MinGW Makefiles" if os.name == "nt" else "Unix Makefiles"),
        ]
        for name, expected_generator in cases:
            constructor = make_executable(self.tmp / name)
            presets = build_configure_presets(self.kit, info, constructor)
            for preset in presets:
                self.assertEqual(preset["generator"], expected_generator)
                self.assertEqual(
                    preset["cacheVariables"]["CMAKE_MAKE_PROGRAM"], str(constructor)
                )

    def test_unknown_constructor_is_rejected(self) -> None:
        unknown = make_executable(self.tmp / "custom-builder.exe")
        info = resolve_compiler(self.kit.fields["compiler"])
        with self.assertRaisesRegex(JcevnsError, "无法识别这个构建器"):
            build_configure_presets(self.kit, info, unknown)

    def test_generator_override_and_compatibility(self) -> None:
        info = resolve_compiler(self.kit.fields["compiler"])
        make = make_executable(self.tmp / "make.exe")
        self.kit.fields["generator"] = "MSYS Makefiles"
        presets = build_configure_presets(self.kit, info, make)
        for preset in presets:
            self.assertEqual(preset["generator"], "MSYS Makefiles")
            self.assertEqual(preset["cacheVariables"]["CMAKE_MAKE_PROGRAM"], str(make))

        # MSVC 专用生成器不能配 GCC 编译器。
        for generator in ("NMake Makefiles", "NMake Makefiles JOM", "Visual Studio 18 2026"):
            self.kit.fields["generator"] = generator
            with self.assertRaisesRegex(JcevnsError, "需要 MSVC"):
                build_configure_presets(self.kit, info, make)

        # 显式生成器覆盖会压过按构建器名称的自动判断：gmake 走 MSYS 也允许。
        self.kit.fields["generator"] = "MinGW Makefiles"
        presets = build_configure_presets(self.kit, info, make)
        self.assertTrue(all(p["generator"] == "MinGW Makefiles" for p in presets))

    def test_msvc_presets_and_visual_studio_generator(self) -> None:
        info = CompilerInfo(
            executable=Path("C:/VS/cl.exe"),
            bin_dir=Path("C:/VS"),
            root=Path("C:/VS"),
            kind="msvc",
            vcvars=Path("C:/VS/vcvars64.bat"),
        )
        kit = Kit(
            name="msvckit",
            language="cpp",
            fields={
                "compiler": str(info.executable),
                "constructor": "",
                "generator": "",
                "libraries": [r"C:\Qt\6.12.0\msvc2026_64"],
            },
        )
        fake_env = MsvcEnvironment(
            variables={"INCLUDE": r"C:\VS\include", "LIB": r"C:\VS\lib"},
            path_entries=(r"C:\VS\bin",),
        )
        with mock.patch(
            "jcevns.presets.capture_msvc_environment", return_value=fake_env
        ) as capture:
            nmake = Path("C:/VS/nmake.exe")
            presets = build_configure_presets(kit, info, nmake)
            for preset in presets:
                cache = preset["cacheVariables"]
                self.assertEqual(preset["generator"], "NMake Makefiles")
                self.assertEqual(cache["CMAKE_MAKE_PROGRAM"], str(nmake))
                self.assertNotIn("CMAKE_CXX_COMPILER", cache)
                self.assertNotIn("CMAKE_C_COMPILER", cache)
                self.assertEqual(cache["CMAKE_BUILD_TYPE"] in ("Debug", "Release"), True)
                self.assertEqual(preset["environment"]["INCLUDE"], r"C:\VS\include")
                self.assertEqual(preset["environment"]["LIB"], r"C:\VS\lib")
                self.assertEqual(preset["environment"]["PATH"], r"C:\VS\bin;$penv{PATH}")
            build_presets = build_build_presets(kit, info, nmake, presets)
            for build_preset, configure_preset in zip(build_presets, presets):
                self.assertEqual(
                    build_preset["name"], configure_preset["name"] + "-build"
                )
                self.assertEqual(build_preset["configurePreset"], configure_preset["name"])
                self.assertEqual(
                    build_preset["environment"], configure_preset["environment"]
                )
                self.assertNotIn("configuration", build_preset)
            self.assertGreaterEqual(capture.call_count, 1)

            jom = Path("C:/VS/jom.exe")
            presets = build_configure_presets(kit, info, jom)
            self.assertTrue(all(p["generator"] == "NMake Makefiles JOM" for p in presets))
            self.assertTrue(all(p["cacheVariables"]["CMAKE_MAKE_PROGRAM"] == str(jom) for p in presets))

            msbuild = Path(
                "C:/Microsoft Visual Studio/18/Community/MSBuild/Current/Bin/MSBuild.exe"
            )
            presets = build_configure_presets(kit, info, msbuild)
            for preset in presets:
                cache = preset["cacheVariables"]
                self.assertEqual(preset["generator"], "Visual Studio 18 2026")
                self.assertNotIn("CMAKE_MAKE_PROGRAM", cache)
                self.assertNotIn("CMAKE_CXX_COMPILER", cache)
                self.assertNotIn("CMAKE_C_COMPILER", cache)
                self.assertNotIn("CMAKE_BUILD_TYPE", cache)
                self.assertNotIn("environment", preset)
            build_presets = build_build_presets(kit, info, msbuild, presets)
            self.assertEqual(
                [preset.get("configuration") for preset in build_presets],
                ["Debug", "Release"],
            )
            self.assertTrue(all("environment" not in preset for preset in build_presets))

            # 显式覆盖：即使 constructor 是 nmake，也可以强制用 VS 生成器。
            kit.fields["generator"] = "Visual Studio 18 2026"
            presets = build_configure_presets(kit, info, nmake)
            self.assertTrue(all(p["generator"] == "Visual Studio 18 2026" for p in presets))
            self.assertTrue(all("CMAKE_MAKE_PROGRAM" not in p["cacheVariables"] for p in presets))

    def test_merge_preserves_other_presets_and_replaces_same_name(self) -> None:
        info = resolve_compiler(self.kit.fields["compiler"])
        new_presets = build_configure_presets(self.kit, info, self.tc.ninja)
        existing = {
            "version": 3,
            "configurePresets": [
                {"name": "user-preset"},
                {"name": "jcevns-cpp-kit-debug", "generator": "Old", "stale": True},
                {"name": "jcevns-other-debug"},
            ],
            "buildPresets": [{"name": "user-build", "configurePreset": "user-preset"}],
            "include": ["extra.json"],
        }
        merged = merge_configure_presets(existing, new_presets)
        names = [item["name"] for item in merged["configurePresets"]]
        self.assertEqual(
            names,
            [
                "user-preset",
                "jcevns-cpp-kit-debug",
                "jcevns-other-debug",
                "jcevns-cpp-kit-release",
            ],
        )
        debug = merged["configurePresets"][1]
        self.assertEqual(debug["generator"], "Ninja")
        self.assertNotIn("stale", debug)
        self.assertEqual(merged["buildPresets"], existing["buildPresets"])
        self.assertEqual(merged["include"], ["extra.json"])
        self.assertEqual(merged["version"], 3)
        # 原数据不能被就地修改。
        self.assertEqual(existing["configurePresets"][1]["generator"], "Old")

    def test_merge_build_presets_preserves_user_and_replaces_managed(self) -> None:
        info = resolve_compiler(self.kit.fields["compiler"])
        new_configure = build_configure_presets(self.kit, info, self.tc.ninja)
        new_build = build_build_presets(
            self.kit, info, self.tc.ninja, new_configure
        )
        existing = {
            "version": 3,
            "configurePresets": [],
            "buildPresets": [
                {"name": "user-build", "configurePreset": "user-preset"},
                {
                    "name": "jcevns-cpp-kit-debug-build",
                    "configurePreset": "old",
                    "stale": True,
                },
            ],
        }
        merged = merge_configure_presets(existing, new_configure, new_build)
        names = [preset["name"] for preset in merged["buildPresets"]]
        self.assertEqual(
            names,
            [
                "user-build",
                "jcevns-cpp-kit-debug-build",
                "jcevns-cpp-kit-release-build",
            ],
        )
        self.assertNotIn("stale", merged["buildPresets"][1])
        self.assertEqual(existing["buildPresets"][1]["configurePreset"], "old")

    def test_write_merges_and_is_idempotent(self) -> None:
        target = self.project / PRESETS_FILENAME
        target.write_text(
            json.dumps(
                {
                    "version": 3,
                    "configurePresets": [{"name": "user-preset"}],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        returned = write_cmake_user_presets(self.project, self.kit)
        self.assertEqual(returned, target)
        write_cmake_user_presets(self.project, self.kit)
        data = json.loads(target.read_text(encoding="utf-8"))
        names = [item["name"] for item in data["configurePresets"]]
        self.assertEqual(
            names,
            [
                "user-preset",
                "jcevns-cpp-kit-debug",
                "jcevns-cpp-kit-release",
            ],
        )
        self.assertEqual(data["version"], 3)
        build_names = [item["name"] for item in data["buildPresets"]]
        self.assertEqual(
            build_names,
            ["jcevns-cpp-kit-debug-build", "jcevns-cpp-kit-release-build"],
        )

        # 另一套 kit 的预设保留，追加新 kit。
        tc_b = make_toolchain(self.tmp, "b")
        kit_b = Kit(
            name="kit-b",
            language="cpp",
            fields={
                "compiler": str(tc_b.compiler),
                "constructor": str(tc_b.ninja),
                "generator": "",
                "libraries": [],
            },
        )
        write_cmake_user_presets(self.project, kit_b)
        write_cmake_user_presets(self.project, self.kit)
        data = json.loads(target.read_text(encoding="utf-8"))
        names = [item["name"] for item in data["configurePresets"]]
        self.assertEqual(
            names,
            [
                "user-preset",
                "jcevns-cpp-kit-debug",
                "jcevns-cpp-kit-release",
                "jcevns-cpp-kit-b-debug",
                "jcevns-cpp-kit-b-release",
            ],
        )
        build_names = [item["name"] for item in data["buildPresets"]]
        self.assertIn("jcevns-cpp-kit-debug-build", build_names)
        self.assertIn("jcevns-cpp-kit-b-debug-build", build_names)

    def test_existing_invalid_files(self) -> None:
        target = self.project / PRESETS_FILENAME
        target.write_text("{not json", encoding="utf-8")
        with self.assertRaisesRegex(JcevnsError, "读取"):
            write_cmake_user_presets(self.project, self.kit)

        target.write_text('[{"name": "x"}]', encoding="utf-8")
        with self.assertRaisesRegex(JcevnsError, "顶层必须是 JSON 对象"):
            write_cmake_user_presets(self.project, self.kit)

        target.write_text('{"version": 2, "configurePresets": []}', encoding="utf-8")
        with self.assertRaisesRegex(JcevnsError, "版本过低"):
            write_cmake_user_presets(self.project, self.kit)

        target.write_text('{"version": 3, "configurePresets": "bad"}', encoding="utf-8")
        with self.assertRaisesRegex(JcevnsError, "configurePresets 不是数组"):
            write_cmake_user_presets(self.project, self.kit)

    def test_empty_or_missing_fields(self) -> None:
        empty = Kit(name="empty", language="cpp")
        with self.assertRaisesRegex(JcevnsError, "已被清空"):
            write_cmake_user_presets(self.project, empty)
        no_constructor = Kit(
            name="x",
            language="cpp",
            fields={"compiler": str(self.tc.compiler)},
        )
        with self.assertRaisesRegex(JcevnsError, "缺少构建器"):
            write_cmake_user_presets(self.project, no_constructor)
        unknown_language = Kit(
            name="x",
            language="brainfuck",
            fields={
                "compiler": str(self.tc.compiler),
                "constructor": str(self.tc.ninja),
            },
        )
        with self.assertRaisesRegex(JcevnsError, "无法识别的语言"):
            write_cmake_user_presets(self.project, unknown_language)

    def test_no_temp_file_left(self) -> None:
        write_cmake_user_presets(self.project, self.kit)
        self.assertEqual(list(self.project.glob("CMakeUserPresets.json.tmp-*")), [])


if __name__ == "__main__":
    unittest.main()
