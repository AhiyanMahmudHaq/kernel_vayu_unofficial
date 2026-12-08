#!/usr/bin/env python3
"""
Triage [-Wformat=] warnings from a kernel build log and generate a unified diff
patch for straightforward format-specifier width/signedness fixes.
"""

import argparse
import difflib
import os
import re
from collections import defaultdict


# Safe, direct specifier replacements when GCC explicitly suggests a replacement
# or when the type mismatch is a clean integer width/signedness change.
SAFE_SPEC_MAP = {
    ("%llx", "u32"): "%x",
    ("%llx", "unsigned int"): "%x",
    ("%llu", "u32"): "%u",
    ("%llu", "unsigned int"): "%u",
    ("%lu", "u64"): "%llu",
    ("%lu", "uint64_t"): "%llu",
    ("%lu", "long long unsigned int"): "%llu",
    ("%lx", "u64"): "%llx",
    ("%lx", "uint64_t"): "%llx",
    ("%ld", "s64"): "%lld",
    ("%ld", "int64_t"): "%lld",
    ("%u", "uint64_t"): "%llu",
    ("%u", "u64"): "%llu",
    ("%u", "long unsigned int"): "%lu",
    ("%d", "uint64_t"): "%llu",
    ("%d", "u64"): "%llu",
    ("%d", "s64"): "%lld",
    ("%d", "int64_t"): "%lld",
    ("%d", "long unsigned int"): "%lu",
    ("%d", "long int"): "%ld",
    ("%x", "uint64_t"): "%llx",
    ("%x", "u64"): "%llx",
    ("%x", "long unsigned int"): "%lx",
}

RISKY_TYPE_TOKENS = (
    "struct ",
    "union ",
    "void *",
    "char **",
    "const char **",
    "long unsigned int *",
    "int *",
    "u8 *",
    "unsigned char *",
    "ktime_t",
    "atomic_t",
)


def parse_warnings(log_path: str):
    with open(log_path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    items = []
    for idx, line in enumerate(lines):
        if "-Wformat" not in line:
            continue

        m = re.match(
            r"^([^:]+):(\d+):(\d+):\s+warning:\s+(.*?)\s+\[(-Wformat[^\]]*)\]",
            line.strip(),
        )
        if not m:
            continue

        warn_file, warn_line, warn_col, msg, flag = (
            m.group(1).lstrip("./"),
            int(m.group(2)),
            int(m.group(3)),
            m.group(4),
            m.group(5),
        )

        # Look ahead for callsite notes and GCC's suggested specifier (e.g. "   %x")
        next_block = [lines[j].rstrip("\n") for j in range(idx + 1, min(len(lines), idx + 12))]
        call_file, call_line = warn_file, warn_line
        suggested_spec = None

        for nl in next_block:
            mc = re.match(
                r"^\s*([a-zA-Z0-9_./-]+\.[ch]):(\d+):\d+:\s+note:\s+in expansion of macro",
                nl,
            )
            if mc:
                call_file = mc.group(1).lstrip("./")
                call_line = int(mc.group(2))

            ms = re.match(r"^\s{5,}(%[a-zA-Z0-9.*#-]+)\s*$", nl)
            if ms and suggested_spec is None:
                suggested_spec = ms.group(1).strip()

        fmt_m = re.search(r"format\s+[‘']([^’']+)[’']", msg)
        actual_t_m = re.search(r"has type\s+[‘']([^’']+)[’']", msg)
        # Strip "{aka ...}" for cleaner matching while keeping raw message
        actual_type = ""
        if actual_t_m:
            actual_type = re.sub(r"\s*\{aka\s+[^}]+\}", "", actual_t_m.group(1)).strip()

        items.append(
            {
                "log_line": idx + 1,
                "warn_file": warn_file,
                "warn_line": warn_line,
                "call_file": call_file,
                "call_line": call_line,
                "flag": flag,
                "msg": msg,
                "fmt_spec": fmt_m.group(1) if fmt_m else "",
                "actual_type": actual_type,
                "suggested_spec": suggested_spec,
            }
        )
    return items


def classify_and_patch(items, kernel_dir: str, output_patch: str | None, dry_run: bool):
    safe_candidates = []
    manual_review = []

    for item in items:
        atype = item["actual_type"].lower()
        spec = item["fmt_spec"]
        is_risky = (
            item["flag"] != "-Wformat="
            or "too many arguments" in item["msg"].lower()
            or "too few arguments" in item["msg"].lower()
            or "expects a matching" in item["msg"].lower()
            or any(tok in atype for tok in RISKY_TYPE_TOKENS)
        )

        replacement = None
        if not is_risky:
            key = (spec, item["actual_type"])
            if key in SAFE_SPEC_MAP:
                replacement = SAFE_SPEC_MAP[key]
            elif item["suggested_spec"] and len(item["suggested_spec"]) >= 2:
                replacement = item["suggested_spec"]

        if replacement and replacement != spec:
            item["replacement"] = replacement
            safe_candidates.append(item)
        else:
            manual_review.append(item)

    print(f"Total parsed -Wformat entries: {len(items)}")
    print(f"Auto-patchable specifier candidates: {len(safe_candidates)}")
    print(f"Manual-review items (pointers/structs/extra-args/sscanf): {len(manual_review)}")

    by_manual_file = defaultdict(int)
    for m in manual_review:
        by_manual_file[f"{m['call_file']}:{m['call_line']}"] += 1
    print("\nTop manual-review callsites:")
    for loc, cnt in sorted(by_manual_file.items(), key=lambda x: (-x[1], x[0]))[:20]:
        print(f"  {loc} ({cnt})")

    if dry_run or not output_patch:
        return

    # Group edits by file and line number (only touch lines that contain the exact old specifier)
    edits_by_file = defaultdict(list)
    for c in safe_candidates:
        edits_by_file[c["call_file"]].append(c)

    patch_chunks = []
    applied_count = 0

    for rel_path, file_items in sorted(edits_by_file.items()):
        abs_path = os.path.join(kernel_dir, rel_path)
        if not os.path.isfile(abs_path):
            continue

        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            orig_lines = f.readlines()

        new_lines = list(orig_lines)
        changed = False

        for entry in file_items:
            ln = entry["call_line"]
            old_s = entry["fmt_spec"]
            new_s = entry["replacement"]
            # Check a small window around call_line for multi-line format strings
            for target_idx in range(max(0, ln - 1), min(len(new_lines), ln + 3)):
                line_val = new_lines[target_idx]
                if old_s in line_val and '"' in line_val:
                    # Replace first occurrence of old_s inside string literal on this line
                    updated = re.sub(
                        r'("[^"]*' + re.escape(old_s) + r'[^"]*")',
                        lambda m: m.group(0).replace(old_s, new_s, 1),
                        line_val,
                        count=1,
                    )
                    if updated != line_val:
                        new_lines[target_idx] = updated
                        changed = True
                        applied_count += 1
                        break

        if changed:
            diff = difflib.unified_diff(
                orig_lines,
                new_lines,
                fromfile=f"a/{rel_path}",
                tofile=f"b/{rel_path}",
            )
            patch_chunks.append("".join(diff))

    with open(output_patch, "w", encoding="utf-8") as out:
        out.write("\n".join(patch_chunks))

    print(f"\nWrote {applied_count} line replacements across {len(patch_chunks)} files to {output_patch}")


def main():
    parser = argparse.ArgumentParser(description="Triage [-Wformat=] build warnings.")
    parser.add_argument("--log", required=True, help="Path to kernel build log")
    parser.add_argument("--kernel-dir", default=".", help="Path to kernel source root")
    parser.add_argument("--output", default="wformat-safe.patch", help="Output patch path")
    parser.add_argument("--dry-run", action="store_true", help="Only print summary without writing patch")
    args = parser.parse_args()

    items = parse_warnings(args.log)
    classify_and_patch(items, args.kernel_dir, args.output, args.dry_run)


if __name__ == "__main__":
    main()
