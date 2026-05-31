#!/usr/bin/env python3
"""
Guard script: detect CP1252→UTF-8 double-encode mojibake in source files.

These digraph sequences never appear in valid source code — they indicate
Vietnamese UTF-8 characters corrupted by a round-trip through Windows-1252.

Note: lone U+2500 runs (───) and U+2550 runs (═══) are valid comment
separators and are NOT flagged — only the specific two-char mojibake pairs.

Exit 0 = clean.
Exit 1 = mojibake found (outputs file:line: content for each match).
"""
import re
import sys
from pathlib import Path

MOJIBAKE_PATTERNS = [
    "├┤",
    "├á",
    "├¬",
    "├¼",
    "ß╗",
    "ß║",
    "─æ",
    "─ƒ",
    "╗º",
    "╗»",
    "╗ô",
]

PATTERN = re.compile("|".join(re.escape(p) for p in MOJIBAKE_PATTERNS))

EXCLUDE_DIRS = frozenset({"node_modules", "dist", "__pycache__", ".git", ".venv", "venv", ".cache"})

INCLUDE_GLOBS = [
    "frontend/src/**/*.ts",
    "frontend/src/**/*.tsx",
    "backend/**/*.py",
]


def _is_excluded(path: Path, root: Path) -> bool:
    rel_parts = path.relative_to(root).parts
    if EXCLUDE_DIRS.intersection(rel_parts):
        return True
    # Skip test files (they may contain mojibake strings as test data)
    name = path.name
    return ".test." in name or name.startswith("test_")


def scan() -> int:
    root = Path(__file__).resolve().parent.parent
    found = 0
    for glob in INCLUDE_GLOBS:
        for path in sorted(root.glob(glob)):
            if _is_excluded(path, root):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for lineno, line in enumerate(text.splitlines(), 1):
                if PATTERN.search(line):
                    rel = path.relative_to(root)
                    print(f"{rel}:{lineno}: {line.rstrip()}")
                    found += 1
    return found


if __name__ == "__main__":
    count = scan()
    if count:
        print(
            f"\n✗ {count} mojibake line(s) found — restore correct UTF-8 Vietnamese strings.",
            file=sys.stderr,
        )
        sys.exit(1)
    print("✓ No mojibake detected.")
