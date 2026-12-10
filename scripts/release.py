#!/usr/bin/env python3
"""Release helper: bump version -> test -> build -> commit + tag (-> push).

    python scripts/release.py patch            # 0.1.0 -> 0.1.1
    python scripts/release.py minor --dry-run  # show what would happen
    python scripts/release.py 1.0.0 --push     # explicit version, push tag (triggers CI release)

The single source of truth for the version is ``honux_commander/__init__.py``.
If CHANGELOG.md has a ``## [Unreleased]`` section, its entries are moved under
the new version heading.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "honux_commander" / "__init__.py"
CHANGELOG = ROOT / "CHANGELOG.md"
VERSION_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.M)
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
RELEASE_BRANCH = "main"


def die(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def run(*cmd: str, capture: bool = False) -> str:
    print("$ " + " ".join(cmd))
    res = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=capture)
    if res.returncode != 0:
        if capture:
            sys.stderr.write(res.stdout + res.stderr)
        die(f"command failed: {' '.join(cmd)}")
    return res.stdout.strip() if capture else ""


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, text=True, capture_output=True).stdout.strip()


def current_version() -> str:
    m = VERSION_RE.search(INIT.read_text())
    if not m:
        die(f"__version__ not found in {INIT}")
    return m.group(1)


def next_version(cur: str, spec: str) -> str:
    if SEMVER_RE.match(spec):
        return spec
    m = SEMVER_RE.match(cur)
    if not m:
        die(f"current version {cur!r} is not X.Y.Z; pass an explicit version")
    major, minor, patch = map(int, m.groups())
    if spec == "major":
        return f"{major + 1}.0.0"
    if spec == "minor":
        return f"{major}.{minor + 1}.0"
    if spec == "patch":
        return f"{major}.{minor}.{patch + 1}"
    die(f"invalid version spec {spec!r} (use major|minor|patch|X.Y.Z)")
    return ""  # unreachable


def as_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def preflight(new: str, cur: str, allow_branch: bool) -> None:
    if as_tuple(new) <= as_tuple(cur):
        die(f"new version {new} must be greater than {cur}")
    if git("status", "--porcelain"):
        die("working tree is not clean; commit or stash first")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != RELEASE_BRANCH and not allow_branch:
        die(f"on branch {branch!r}, releases are cut from {RELEASE_BRANCH!r} (use --allow-branch to override)")
    if git("tag", "--list", f"v{new}"):
        die(f"tag v{new} already exists")


def bump_files(new: str) -> list[Path]:
    INIT.write_text(VERSION_RE.sub(f'__version__ = "{new}"', INIT.read_text(), count=1))
    changed = [INIT]
    if CHANGELOG.exists():
        text = CHANGELOG.read_text()
        marker = "## [Unreleased]"
        if marker in text:
            today = dt.date.today().isoformat()
            text = text.replace(marker, f"{marker}\n\n## [{new}] - {today}", 1)
            CHANGELOG.write_text(text)
            changed.append(CHANGELOG)
    return changed


def build() -> None:
    shutil.rmtree(ROOT / "dist", ignore_errors=True)
    run(sys.executable, "-m", "build")
    dists = sorted(str(p) for p in (ROOT / "dist").iterdir())
    run(sys.executable, "-m", "twine", "check", "--strict", *dists)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", help="major | minor | patch | X.Y.Z")
    ap.add_argument("--dry-run", action="store_true", help="print the plan and exit without changing anything")
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--push", action="store_true", help="push commit and tag to origin (triggers the release workflow)")
    ap.add_argument("--allow-branch", action="store_true", help=f"allow releasing from a branch other than {RELEASE_BRANCH}")
    args = ap.parse_args()

    cur = current_version()
    new = next_version(cur, args.version)
    print(f"release: {cur} -> {new}  (tag v{new})")
    preflight(new, cur, args.allow_branch)

    if args.dry_run:
        print("dry run: would run tests, bump version, build, commit, tag"
              + (", push" if args.push else ""))
        return

    if not args.skip_tests:
        run(sys.executable, "-m", "pytest", "-q")

    changed = bump_files(new)
    try:
        build()
    except SystemExit:
        run("git", "checkout", "--", *map(str, changed))
        raise

    run("git", "add", *map(str, changed))
    run("git", "commit", "-m", f"Release v{new}")
    run("git", "tag", "-a", f"v{new}", "-m", f"v{new}")

    if args.push:
        run("git", "push", "origin", "HEAD", f"v{new}")
        print(f"\npushed v{new}; GitHub Actions will create the release.")
    else:
        print(f"\nready. to publish:  git push origin HEAD v{new}")
    print("artifacts: " + ", ".join(p.name for p in sorted((ROOT / 'dist').iterdir())))


if __name__ == "__main__":
    main()
