#!/usr/bin/env python3
"""Build a standalone ``hc`` executable for the current OS/arch with PyInstaller.

    pip install -e '.[binary]'
    python scripts/build_binary.py             # -> dist-bin/hc/hc  (folder, starts instantly)
    python scripts/build_binary.py --onefile   # -> dist-bin/hc     (single file, unpacks on every start)

PyInstaller does not cross-compile: build on each target platform.

Only the AWS service models hc actually needs are bundled (S3 + credential
services) instead of botocore's ~450 models, which keeps the build small.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "build" / "pyinstaller"
DIST = ROOT / "dist-bin"

ENTRY = "from honux_commander.__main__ import main\n\nmain()\n"

# botocore service models to bundle: s3 for everything hc does, the rest for credential providers
# (assume-role profiles, IAM Identity Center/SSO, `aws login`).
BOTOCORE_SERVICES = ["s3", "sts", "sso", "sso-oidc", "signin"]
# pulled in by hooks but never used by hc
EXCLUDES = ["cryptography", "moto", "pytest", "_pytest", "tkinter", "PyInstaller"]


# Replaces pyinstaller-hooks-contrib's hook-botocore.py, which bundles every service model (~24 MB).
BOTOCORE_HOOK = "hiddenimports = ['html.parser']\ndatas = []  # added selectively via --add-data\n"


def botocore_data_args() -> list[str]:
    import botocore

    pkg = Path(botocore.__file__).parent
    pairs = [(pkg / "cacert.pem", "botocore")]
    pairs += [(f, "botocore/data") for f in sorted((pkg / "data").glob("*.json"))]
    for svc in BOTOCORE_SERVICES:
        src = pkg / "data" / svc
        if src.is_dir():
            pairs.append((src, f"botocore/data/{svc}"))
    args: list[str] = []
    for src, dest in pairs:
        args += ["--add-data", f"{src}{os.pathsep}{dest}"]
    return args


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--onefile", action="store_true",
                    help="build a single file (easier to copy, but ~2s slower to start)")
    args = ap.parse_args()

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        sys.exit("error: PyInstaller not installed; run: pip install -e '.[binary]'")

    from honux_commander import __version__

    shutil.rmtree(WORK, ignore_errors=True)
    shutil.rmtree(DIST / "hc", ignore_errors=True)  # file or folder from a previous build
    if (DIST / "hc").is_file():
        (DIST / "hc").unlink()
    WORK.mkdir(parents=True)
    entry = WORK / "hc_entry.py"
    entry.write_text(ENTRY)
    hooks = WORK / "hooks"
    hooks.mkdir()
    (hooks / "hook-botocore.py").write_text(BOTOCORE_HOOK)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--name", "hc",
        "--onefile" if args.onefile else "--onedir",
        "--console",
        "--distpath", str(DIST),
        "--workpath", str(WORK),
        "--specpath", str(WORK),
        "--paths", str(ROOT),
        "--additional-hooks-dir", str(hooks),
        # Textual loads widgets/styles lazily
        "--collect-submodules", "textual",
        "--collect-submodules", "textual_image",
        "--collect-data", "textual",
        "--collect-data", "boto3",
        *botocore_data_args(),
        *[a for m in EXCLUDES for a in ("--exclude-module", m)],
        str(entry),
    ]
    print("$ " + " ".join(cmd))
    if subprocess.run(cmd, cwd=ROOT).returncode != 0:
        sys.exit("error: PyInstaller failed")

    exe = DIST / ("hc" if args.onefile else "hc/hc")
    if platform.system() == "Windows":
        exe = exe.with_suffix(".exe")
    out = subprocess.run([str(exe), "--version"], capture_output=True, text=True)
    if out.returncode != 0 or out.stdout.strip() != __version__:
        sys.exit(f"error: smoke test failed: {out.stdout!r} {out.stderr!r}")

    files = [exe] if args.onefile else list(exe.parent.rglob("*"))
    size_mb = sum(p.stat().st_size for p in files if p.is_file() and not p.is_symlink()) / 1e6
    tag = f"{platform.system().lower()}-{platform.machine().lower()}"
    print(f"\nbuilt {exe.relative_to(ROOT)}  (v{__version__}, {tag}, {size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
