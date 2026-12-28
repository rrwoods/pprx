#!/usr/bin/env python3
"""Verify pprxweb/VERSION semver, template static references, and static asset version bumps."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

VERSION_FILE = Path("pprxweb/VERSION")
STATIC_DIR = Path("pprxweb/scorebrowser/static")
TEMPLATES_DIR = Path("pprxweb/scorebrowser/templates")
VERSIONED_SUFFIXES = {".js", ".css", ".json"}
SEMVER_RE = re.compile(r"^(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)$")
STATIC_TAG_RE = re.compile(r"""\{%\s*static\s+(?P<quote>['"])(?P<path>[^'"]+)(?P=quote)\s*%\}""")


def parse_semver(text: str) -> tuple[int, int, int] | None:
    match = SEMVER_RE.match(text.strip())
    if not match:
        return None
    return (int(match.group("major")), int(match.group("minor")), int(match.group("patch")))


def format_semver(version: tuple[int, int, int]) -> str:
    return ".".join(str(part) for part in version)


def run_git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        check=check,
        capture_output=True,
        text=True,
    )


def read_git_semver(spec: str) -> tuple[int, int, int] | None:
    result = run_git("show", spec, check=False)
    if result.returncode != 0:
        return None
    return parse_semver(result.stdout)


def check_version_file() -> list[str]:
    if not VERSION_FILE.is_file():
        return [f"{VERSION_FILE}: missing version file"]
    raw = VERSION_FILE.read_text(encoding="utf-8")
    if parse_semver(raw) is None:
        return [f"{VERSION_FILE}: invalid semver {raw.strip()!r} (expected X.Y.Z)"]
    return []


def check_template_references() -> list[str]:
    errors: list[str] = []
    if not TEMPLATES_DIR.is_dir():
        return errors
    for template_path in sorted(TEMPLATES_DIR.rglob("*.html")):
        content = template_path.read_text(encoding="utf-8")
        for match in STATIC_TAG_RE.finditer(content):
            rel_path = match.group("path")
            target = STATIC_DIR / rel_path
            if not target.is_file():
                errors.append(
                    f"{template_path}: references missing static asset '{rel_path}' ({target})"
                )
    return errors


def check_version_bump(staged: bool, base: str | None) -> list[str]:
    version_git_path = VERSION_FILE.as_posix()
    static_git_path = STATIC_DIR.as_posix()
    if staged:
        diff_args = ["diff", "--cached", "--name-status", "--no-renames", "--", static_git_path]
        base_spec = f"HEAD:{version_git_path}"
        new_spec = f":{version_git_path}"
    elif base is not None:
        diff_args = ["diff", "--name-status", "--no-renames", f"{base}...HEAD", "--", static_git_path]
        base_ref = run_git("merge-base", base, "HEAD").stdout.strip()
        base_spec = f"{base_ref}:{version_git_path}"
        new_spec = f"HEAD:{version_git_path}"
    else:
        return []

    output = run_git(*diff_args).stdout
    changed_assets: list[str] = []
    for line in output.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        _, raw_path = parts
        if Path(raw_path).suffix.lower() in VERSIONED_SUFFIXES:
            changed_assets.append(raw_path)

    if not changed_assets:
        return []

    base_version = read_git_semver(base_spec)
    if base_version is None:
        # Initial introduction of pprxweb/VERSION; check_version_file() validates it.
        return []

    new_version = read_git_semver(new_spec)
    if new_version is None:
        return [
            f"{VERSION_FILE}: missing or invalid semver in target revision "
            f"(changed static assets: {', '.join(changed_assets)})"
        ]

    if new_version <= base_version:
        return [
            f"{VERSION_FILE}: must be bumped strictly above {format_semver(base_version)} "
            f"(currently {format_semver(new_version)}) when changing static assets: "
            f"{', '.join(changed_assets)}"
        ]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true", help="Check staged changes against HEAD.")
    group.add_argument("--base", help="Check commits from BASE...HEAD.")
    args = parser.parse_args()

    errors = check_version_file()
    errors.extend(check_template_references())
    errors.extend(check_version_bump(staged=args.staged, base=args.base))
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
