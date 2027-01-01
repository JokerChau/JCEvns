"""把 JCEvns 打成当前平台的独立可执行文件，并把压缩包放进 result/。

使用前需要安装 PyInstaller：
    python -m pip install ".[exe]"
或：
    python -m pip install pyinstaller

用法：
    py scripts\\build_exe.py
    python3 scripts/build_exe.py

输出：
    result/jcevns(.exe)                                  直接可运行的文件
    result/jcevns-<版本>-<平台>-<架构>.zip / .tar.gz      附带 README 和 LICENSE 的分发包

该脚本必须在目标平台上运行（Windows 上产 Windows exe，Linux 上产 Linux
可执行文件，macOS 上产 macOS 可执行文件）；GitHub Actions 的 release 工作流
会在各平台分别调用它。
"""

from __future__ import annotations

import platform
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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


def _platform_tag() -> str:
    """返回 windows-x64 / linux-x64 / macos-arm64 这样的平台标签。"""
    system = platform.system().lower()
    system_name = {
        "windows": "windows",
        "linux": "linux",
        "darwin": "macos",
    }.get(system, system)
    machine = platform.machine().lower()
    arch = {
        "amd64": "x64",
        "x86_64": "x64",
        "arm64": "arm64",
        "aarch64": "arm64",
    }.get(machine, machine)
    return f"{system_name}-{arch}"


def _package_version() -> str:
    src = str(ROOT / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from jcevns import __version__

    return __version__


def main() -> int:
    _ensure_console_encoding()
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print(
            "未安装 PyInstaller。请先执行：\n"
            "  python -m pip install pyinstaller\n"
            "或安装本项目的 exe 可选项：\n"
            "  python -m pip install \".[exe]\"",
            file=sys.stderr,
        )
        return 1

    version = _package_version()
    result_dir = ROOT / "result"
    result_dir.mkdir(parents=True, exist_ok=True)
    build_dir = ROOT / "build"
    build_dir.mkdir(parents=True, exist_ok=True)
    entry = ROOT / "scripts" / "entrypoint.py"

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        "jcevns",
        "--paths",
        str(ROOT / "src"),
        "--distpath",
        str(result_dir),
        "--workpath",
        str(build_dir / "pyinstaller"),
        "--specpath",
        str(build_dir),
        str(entry),
    ]
    print("运行：" + " ".join(command), flush=True)
    code = subprocess.run(command).returncode
    if code != 0:
        print("PyInstaller 构建失败。", file=sys.stderr)
        return code

    exe_name = "jcevns.exe" if platform.system().lower() == "windows" else "jcevns"
    exe_path = result_dir / exe_name
    if not exe_path.is_file():
        print(f"PyInstaller 已结束，但没有找到 {exe_path}", file=sys.stderr)
        return 1

    # 用打出来的可执行文件做一次最简单的自检，避免上传坏产物。
    smoke = subprocess.run(
        [str(exe_path), "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if smoke.returncode != 0:
        print(
            f"可执行文件自检失败（退出码 {smoke.returncode}）：\n"
            + smoke.stdout
            + "\n"
            + smoke.stderr,
            file=sys.stderr,
        )
        return 1
    print("可执行文件自检：" + smoke.stdout.strip())

    tag = _platform_tag()
    if platform.system().lower() == "windows":
        archive_path = result_dir / f"jcevns-{version}-{tag}.zip"
        if archive_path.exists():
            archive_path.unlink()
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(exe_path, arcname=exe_name)
            if (ROOT / "README.md").is_file():
                archive.write(ROOT / "README.md", arcname="README.md")
            if (ROOT / "LICENSE").is_file():
                archive.write(ROOT / "LICENSE", arcname="LICENSE")
    else:
        archive_path = result_dir / f"jcevns-{version}-{tag}.tar.gz"
        if archive_path.exists():
            archive_path.unlink()
        with tarfile.open(archive_path, "w:gz") as archive:
            archive.add(exe_path, arcname=exe_name)
            for extra in ("README.md", "LICENSE"):
                extra_path = ROOT / extra
                if extra_path.is_file():
                    archive.add(extra_path, arcname=extra)

    print(f"已生成独立可执行文件：{exe_path}")
    print(f"已生成分发包：{archive_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
