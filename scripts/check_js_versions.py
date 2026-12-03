#!/usr/bin/env python3
"""Verify semantic-versioned JS filenames and template static references."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

STATIC_DIR = Path("pprxweb/scorebrowser/static")
TEMPLATES_DIR = Path("pprxweb/scorebrowser/templates")
VERSIONED_JS_RE = re.compile(r"^(?P<stem>.+)-(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)\.js$")
STATIC_JS_TAG_RE = re.compile(r"""\{%\s*static\s+['"]([^'"]+\.js)['"]\s*%\}""")


def parse_versioned_js(filename: str) -> tuple[str, tuple[int, int, int]] | None:
    match = VERSIONED_JS_RE.match(filename)
    if not match:
        return None
    version = (int(match.group("major")), int(match.group("minor")), int(match.group("patch")))
    return match.group("stem"), version


def run_git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def check_template_references() -> list[str]:
    errors: list[str] = []
    for template_path in sorted(TEMPLATES_DIR.rglob("*.html")):
        content = template_path.read_text(encoding="utf-8")
        for match in STATIC_JS_TAG_RE.finditer(content):
            rel_js = match.group(1)
            target = STATIC_DIR / rel_js
            if not target.is_file():
                errors.append(
                    f"{template_path}: references missing static JS '{rel_js}' ({target})"
                )
    return errors


def max_version_in_tree(ref: str) -> tuple[int, int, int]:
    output = run_git("ls-tree", "-r", "--name-only", ref, str(STATIC_DIR).replace("\\", "/"))
    versions: list[tuple[int, int, int]] = []
    for line in output.splitlines():
        parsed = parse_versioned_js(Path(line).name)
        if parsed is not None:
            versions.append(parsed[1])
    return max(versions, default=(0, 0, 0))


def check_version_bumps(staged: bool, base: str | None) -> list[str]:
    if staged:
        diff_args = ["diff", "--cached", "--name-status", "--no-renames", "--", str(STATIC_DIR).replace("\\", "/")]
        base_ref = "HEAD"
    elif base is not None:
        diff_args = ["diff", "--name-status", "--no-renames", f"{base}...HEAD", "--", str(STATIC_DIR).replace("\\", "/")]
        base_ref = run_git("merge-base", base, "HEAD").strip()
    else:
        return []

    output = run_git(*diff_args)
    if not output.strip():
        return []

    modified_in_place: list[str] = []
    deleted_by_stem: dict[str, tuple[str, tuple[int, int, int]]] = {}
    added_by_stem: dict[str, tuple[str, tuple[int, int, int]]] = {}

    for line in output.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        status, raw_path = parts
        name = Path(raw_path).name
        parsed = parse_versioned_js(name)
        if parsed is None:
            continue
        stem, version = parsed
        if status == "M":
            modified_in_place.append(raw_path)
        elif status == "D":
            deleted_by_stem[stem] = (raw_path, version)
        elif status == "A":
            added_by_stem[stem] = (raw_path, version)

    errors: list[str] = []
    for path in modified_in_place:
        errors.append(
            f"{path}: modified in place; bump its X.Y.Z semver filename and update template references"
        )

    max_base = max_version_in_tree(base_ref)
    for stem, (new_path, new_version) in added_by_stem.items():
        if stem in deleted_by_stem and new_version <= max_base:
            old_path, _ = deleted_by_stem[stem]
            max_str = ".".join(str(part) for part in max_base)
            new_str = ".".join(str(part) for part in new_version)
            errors.append(
                f"{old_path} -> {new_path}: new version {new_str} must be strictly newer than "
                f"the highest existing JS version ({max_str})"
            )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true", help="Check staged changes against HEAD.")
    group.add_argument("--base", help="Check commits from BASE...HEAD.")
    args = parser.parse_args()

    errors = check_template_references()
    errors.extend(check_version_bumps(staged=args.staged, base=args.base))

    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
