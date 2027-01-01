"""构建 JCEvns 的分发产物（纯 Python wheel）到项目根目录的 result/。

用法（在任意目录执行都可以）：
    py scripts\\build.py
    python3 scripts/build.py

脚本优先使用当前解释器里已安装的 setuptools（--no-build-isolation）；
如果当前解释器没有 setuptools，会改用 pip 的隔离构建，此时 pip 可能
需要联网下载构建依赖。若只想在另一台机器上离线使用，直接安装
result/ 中已经打好的 wheel 即可。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def _ensure_console_encoding() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        encoding = getattr(stream, "encoding", None) or "utf-8"
        try:
            "中文".encode(encoding)
        except (UnicodeEncodeError, LookupError):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
        else:
            try:
                stream.reconfigure(errors="replace")
            except (ValueError, OSError):
                pass


def _run(command: list[str]) -> int:
    print("运行：" + " ".join(command), flush=True)
    return subprocess.run(command).returncode


def main() -> int:
    _ensure_console_encoding()
    root = Path(__file__).resolve().parents[1]
    result_dir = root / "result"
    result_dir.mkdir(parents=True, exist_ok=True)

    common = [
        sys.executable,
        "-m",
        "pip",
        "wheel",
        "--no-deps",
        "--wheel-dir",
        str(result_dir),
        str(root),
    ]
    # 优先使用当前环境已有的 setuptools，避免构建时联网。
    without_isolation = [
        sys.executable,
        "-m",
        "pip",
        "wheel",
        "--no-deps",
        "--no-build-isolation",
        "--wheel-dir",
        str(result_dir),
        str(root),
    ]
    code = _run(without_isolation)
    if code != 0:
        print(
            "当前解释器无法直接构建（可能缺少 setuptools），"
            "改用 pip 隔离构建（可能需要网络）……",
            file=sys.stderr,
        )
        code = _run(common)
    if code != 0:
        print(
            "构建失败。请先运行 `python -m pip install setuptools`，"
            "或直接使用 result 中已有的 wheel。",
            file=sys.stderr,
        )
        return code

    wheels = sorted(
        result_dir.glob("jcevns-*.whl"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not wheels:
        print("构建命令成功，但 result 中没有找到 jcevns-*.whl", file=sys.stderr)
        return 1
    print(f"已生成：{wheels[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
