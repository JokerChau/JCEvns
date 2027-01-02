"""CMakeUserPresets.json 生成、合并与校验的测试。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from _support import make_executable, make_toolchain

from jcevns.compilers import resolve_compiler
from jcevns.errors import JcevnsError
from jcevns.models import Kit
from jcevns.presets import (
    PRESETS_FILENAME,
    build_configure_presets,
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
            compiler=str(self.tc.compiler),
            constructor=str(self.tc.ninja),
            libraries=[str(self.tc.qt)],
        )

    def test_build_configure_presets(self) -> None:
        info = resolve_compiler(self.kit.compiler)
        presets = build_configure_presets(self.kit, info, self.tc.ninja)
        self.assertEqual(
            [preset["name"] for preset in presets],
            ["jcevns-kit-debug", "jcevns-kit-release"],
        )
        self.assertEqual(preset_names("kit"), {
            "debug": "jcevns-kit-debug",
            "release": "jcevns-kit-release",
        })
        debug, release = presets
        self.assertEqual(debug["generator"], "Ninja")
        self.assertEqual(debug["binaryDir"], "${sourceDir}/out/build/jcevns-kit-debug")
        self.assertEqual(debug["cacheVariables"]["CMAKE_BUILD_TYPE"], "Debug")
        self.assertEqual(release["cacheVariables"]["CMAKE_BUILD_TYPE"], "Release")
        for preset in presets:
            cache = preset["cacheVariables"]
            self.assertEqual(cache["CMAKE_CXX_COMPILER"], str(self.tc.compiler))
            self.assertEqual(cache["CMAKE_C_COMPILER"], str(self.tc.c_compiler))
            self.assertEqual(cache["CMAKE_MAKE_PROGRAM"], str(self.tc.ninja))
            self.assertEqual(cache["CMAKE_PREFIX_PATH"], str(self.tc.qt))
            self.assertEqual(cache["CMAKE_EXPORT_COMPILE_COMMANDS"], "ON")

    def test_no_libraries_omits_cmake_prefix(self) -> None:
        self.kit.libraries = []
        info = resolve_compiler(self.kit.compiler)
        presets = build_configure_presets(self.kit, info, self.tc.ninja)
        for preset in presets:
            self.assertNotIn("CMAKE_PREFIX_PATH", preset["cacheVariables"])

    def test_make_constructors_are_supported(self) -> None:
        info = resolve_compiler(self.kit.compiler)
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
        info = resolve_compiler(self.kit.compiler)
        with self.assertRaisesRegex(JcevnsError, "无法识别这个构建器"):
            build_configure_presets(self.kit, info, unknown)

    def test_merge_preserves_other_presets_and_replaces_same_name(self) -> None:
        info = resolve_compiler(self.kit.compiler)
        new_presets = build_configure_presets(self.kit, info, self.tc.ninja)
        existing = {
            "version": 3,
            "configurePresets": [
                {"name": "user-preset"},
                {"name": "jcevns-kit-debug", "generator": "Old", "stale": True},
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
                "jcevns-kit-debug",
                "jcevns-other-debug",
                "jcevns-kit-release",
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
            ["user-preset", "jcevns-kit-debug", "jcevns-kit-release"],
        )
        self.assertEqual(data["version"], 3)

        # 另一套 kit 的预设保留，追加新 kit。
        tc_b = make_toolchain(self.tmp, "b")
        kit_b = Kit(
            name="kit-b",
            language="cpp",
            compiler=str(tc_b.compiler),
            constructor=str(tc_b.ninja),
            libraries=[],
        )
        write_cmake_user_presets(self.project, kit_b)
        write_cmake_user_presets(self.project, self.kit)
        data = json.loads(target.read_text(encoding="utf-8"))
        names = [item["name"] for item in data["configurePresets"]]
        self.assertEqual(
            names,
            [
                "user-preset",
                "jcevns-kit-debug",
                "jcevns-kit-release",
                "jcevns-kit-b-debug",
                "jcevns-kit-b-release",
            ],
        )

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
        empty = Kit(name="empty")
        with self.assertRaisesRegex(JcevnsError, "已被清空"):
            write_cmake_user_presets(self.project, empty)
        no_constructor = Kit(
            name="x", language="cpp", compiler=str(self.tc.compiler),
        )
        with self.assertRaisesRegex(JcevnsError, "缺少构建器"):
            write_cmake_user_presets(self.project, no_constructor)
        unknown_language = Kit(
            name="x", language="brainfuck",
            compiler=str(self.tc.compiler), constructor=str(self.tc.ninja),
        )
        with self.assertRaisesRegex(JcevnsError, "无法识别的语言"):
            write_cmake_user_presets(self.project, unknown_language)

    def test_no_temp_file_left(self) -> None:
        write_cmake_user_presets(self.project, self.kit)
        self.assertEqual(list(self.project.glob("CMakeUserPresets.json.tmp-*")), [])


if __name__ == "__main__":
    unittest.main()
