#!/usr/bin/env python3
"""Detect and safely patch recurring long/ulong [-Wformat=] warnings from a build log."""

import argparse
import re
import shutil
from pathlib import Path

SAFE_REWRITES = {
    ("%d", "int", "long unsigned int"): "%lu",
    ("%d", "int", "long int"): "%ld",
    ("%u", "unsigned int", "long unsigned int"): "%lu",
    ("%x", "unsigned int", "long unsigned int"): "%lx",
    ("%X", "unsigned int", "long unsigned int"): "%lX",
}

FMT_WARN_RE = re.compile(
    r"warning: format ‘([^’]+)’ expects argument of type ‘([^’]+)’,\s*"
    r".*has type ‘([^’]+)’\s*\[-Wformat=\]"
)
MACRO_EXP_RE = re.compile(
    r"^\s*([a-zA-Z0-9_./-]+\.c):(\d+):\d+:\s*note: in expansion of macro"
)


def find_call_sites(log_lines: list[str]) -> list[tuple[str, int, str, str]]:
    """Return (rel_c_path, line_no, old_spec, new_spec) for safe format mismatches."""
    findings = []
    for idx, line in enumerate(log_lines):
        m = FMT_WARN_RE.search(line)
        if not m:
            continue
        old_spec, expected_type, actual_type = m.groups()
        new_spec = SAFE_REWRITES.get((old_spec, expected_type, actual_type))
        if not new_spec:
            continue

        # Look ahead a few lines for the .c call site expanding the macro
        for j in range(idx, min(len(log_lines), idx + 12)):
            loc = MACRO_EXP_RE.match(log_lines[j])
            if loc:
                rel_path = loc.group(1)
                line_no = int(loc.group(2))
                findings.append((rel_path, line_no, old_spec, new_spec))
                break
    return findings


def patch_file(target: Path, line_edits: list[tuple[int, str, str]], apply: bool) -> int:
    """Replace old_spec with new_spec on target lines (searches a small window around line_no)."""
    if not target.exists():
        return 0

    lines = target.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    changed = 0

    for line_no, old_spec, new_spec in sorted(set(line_edits)):
        # Check target line and up to 3 following lines in case the format string wraps
        for offset in range(0, 4):
            pos = (line_no - 1) + offset
            if pos < 0 or pos >= len(lines):
                break
            cur = lines[pos]
            if '"' in cur and old_spec in cur:
                # Replace standalone format specifier inside double-quoted strings
                updated = re.sub(
                    r'(?<!%)' + re.escape(old_spec),
                    new_spec,
                    cur,
                    count=1,
                )
                if updated != cur:
                    print(f"  {target}:{pos + 1}: {old_spec} -> {new_spec}")
                    print(f"    - {cur.rstrip()}")
                    print(f"    + {updated.rstrip()}")
                    lines[pos] = updated
                    changed += 1
                    break

    if changed and apply:
        backup = target.with_suffix(target.suffix + ".bak")
        if not backup.exists():
            shutil.copy2(target, backup)
        target.write_text("".join(lines), encoding="utf-8")

    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description="Patch recurring long format warnings.")
    parser.add_argument("log_file", type=Path, help="Path to kernel build log")
    parser.add_argument(
        "--kernel-root",
        type=Path,
        default=Path("."),
        help="Path to kernel source root (default: current directory)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write changes to source files (creates .bak backups). Default is dry-run.",
    )
    args = parser.parse_args()

    log_lines = args.log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    sites = find_call_sites(log_lines)

    by_file: dict[str, list[tuple[int, str, str]]] = {}
    for rel_path, line_no, old_spec, new_spec in sites:
        by_file.setdefault(rel_path, []).append((line_no, old_spec, new_spec))

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"[{mode}] Found {len(sites)} candidate call sites across {len(by_file)} .c files.")

    total_patched = 0
    for rel_path, edits in sorted(by_file.items()):
        total_patched += patch_file(args.kernel_root / rel_path, edits, apply=args.apply)

    print(f"[{mode}] {'Patched' if args.apply else 'Would patch'} {total_patched} lines.")
    if not args.apply and total_patched:
        print("Re-run with --apply to write changes (with .bak backups).")


if __name__ == "__main__":
    main()
