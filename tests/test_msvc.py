"""MSVC vcvars64 环境捕获的测试（Windows）。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from jcevns.errors import JcevnsError
from jcevns.msvc import capture_msvc_environment


@unittest.skipUnless(os.name == "nt", "MSVC 只在 Windows 上可用")
class MsvcCaptureTests(unittest.TestCase):
    def test_capture_fake_vcvars_is_independent_of_caller_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vcvars = Path(tmp) / "vcvars64.bat"
            vcvars.write_text(
                "@echo off\r\n"
                'set "INCLUDE=C:\\fake\\include"\r\n'
                'set "LIB=C:\\fake\\lib"\r\n'
                'set "PATH=C:\\fake\\vs\\bin;%PATH%"\r\n',
                encoding="ascii",
            )
            old_include = os.environ.get("INCLUDE")
            os.environ["INCLUDE"] = r"C:\stale\include"
            try:
                env = capture_msvc_environment(vcvars)
            finally:
                if old_include is None:
                    os.environ.pop("INCLUDE", None)
                else:
                    os.environ["INCLUDE"] = old_include

        self.assertEqual(env.variables.get("INCLUDE"), r"C:\fake\include")
        self.assertEqual(env.variables.get("LIB"), r"C:\fake\lib")
        normalized = [
            os.path.normcase(os.path.normpath(entry)) for entry in env.path_entries
        ]
        self.assertIn(os.path.normcase(r"C:\fake\vs\bin"), normalized)
        self.assertNotIn(r"C:\stale\include", env.variables.values())

    def test_missing_vcvars_raises(self) -> None:
        with self.assertRaisesRegex(JcevnsError, "找不到 vcvars64.bat"):
            capture_msvc_environment(
                Path(tempfile.gettempdir()) / "no-such-vcvars64.bat"
            )


if __name__ == "__main__":
    unittest.main()

