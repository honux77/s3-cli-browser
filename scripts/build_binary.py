#!/usr/bin/env python3
"""Build a standalone ``hc`` executable for the current OS/arch with PyInstaller.

    pip install -e '.[binary]'
    python scripts/build_binary.py            # -> dist-bin/hc (single file)
    python scripts/build_binary.py --onedir   # -> dist-bin/hc/hc (folder, faster startup)

PyInstaller does not cross-compile: build on each target platform.
"""
from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "build" / "pyinstaller"
DIST = ROOT / "dist-bin"

ENTRY = "from honux_commander.__main__ import main\n\nmain()\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--onedir", action="store_true", help="build a folder instead of a single file")
    args = ap.parse_args()

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        sys.exit("error: PyInstaller not installed; run: pip install -e '.[binary]'")

    from honux_commander import __version__

    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    entry = WORK / "hc_entry.py"
    entry.write_text(ENTRY)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--name", "hc",
        "--onedir" if args.onedir else "--onefile",
        "--console",
        "--distpath", str(DIST),
        "--workpath", str(WORK),
        "--specpath", str(WORK),
        "--paths", str(ROOT),
        # Textual loads widgets/styles lazily; boto3/botocore need their JSON service models.
        "--collect-submodules", "textual",
        "--collect-data", "textual",
        "--collect-data", "botocore",
        "--collect-data", "boto3",
        str(entry),
    ]
    print("$ " + " ".join(cmd))
    if subprocess.run(cmd, cwd=ROOT).returncode != 0:
        sys.exit("error: PyInstaller failed")

    exe = DIST / ("hc" if not args.onedir else "hc/hc")
    if platform.system() == "Windows":
        exe = exe.with_suffix(".exe")
    out = subprocess.run([str(exe), "--version"], capture_output=True, text=True)
    if out.returncode != 0 or out.stdout.strip() != __version__:
        sys.exit(f"error: smoke test failed: {out.stdout!r} {out.stderr!r}")

    size_mb = sum(p.stat().st_size for p in ([exe] if exe.is_file() else exe.parent.rglob("*")) if p.is_file()) / 1e6
    tag = f"{platform.system().lower()}-{platform.machine().lower()}"
    print(f"\nbuilt {exe.relative_to(ROOT)}  (v{__version__}, {tag}, {size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
