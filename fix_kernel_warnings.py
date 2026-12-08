#!/usr/bin/env python3
"""
Kernel Build Log Analyzer & Automated Warning Fixer
Parses GCC/Clang kernel build logs, reports all fatal errors and warnings to STDOUT,
and applies safe, deterministic fixes for missing include paths and -Wformat mismatches.
"""

import argparse
import os
import re
import sys
from collections import defaultdict

# Regex matching standard GCC/Clang diagnostic lines:
# path/to/file.c:123:45: warning: message [-Wflag]
DIAG_REGEX = re.compile(
    r"^(?P<file>[^:\s]+):(?P<line>\d+):(?P<col>\d+):\s+"
    r"(?P<severity>fatal error|error|warning):\s+"
    r"(?P<message>.+?)(?:\s+\[(?P<flag>-W[^\]]+)\])?$"
)

# Regex to extract expected vs actual types from -Wformat messages
FORMAT_TYPE_REGEX = re.compile(
    r"format\s+'(?P<spec>%[^']+)'\s+expects\s+argument\s+of\s+type\s+'(?P<expected>[^']+)',\s+"
    r"but\s+argument\s+\d+\s+has\s+type\s+'(?P<actual>[^']+)'"
)


def parse_build_log(log_path):
    """Parses the build log and groups diagnostics by category and file."""
    if not os.path.isfile(log_path):
        print(f"[ERROR] Build log not found: {log_path}", file=sys.stdout)
        sys.exit(1)

    diagnostics = []
    seen = set()

    print(f"[INFO] Parsing build log: {log_path} ...", file=sys.stdout)
    with open(log_path, "r", encoding="utf-8", errors="replace") as f:
        for raw_line in f:
            line = raw_line.strip()
            match = DIAG_REGEX.match(line)
            if not match:
                continue

            entry = match.groupdict()
            entry["line"] = int(entry["line"])
            entry["col"] = int(entry["col"])
            entry["flag"] = entry["flag"] or "uncategorized"

            # Deduplicate identical diagnostics from parallel make jobs
            dedup_key = (
                entry["file"],
                entry["line"],
                entry["col"],
                entry["severity"],
                entry["message"],
            )
            if dedup_key not in seen:
                seen.add(dedup_key)
                diagnostics.append(entry)

    return diagnostics


def print_summary(diagnostics):
    """Prints a complete breakdown of all detected errors and warnings to STDOUT."""
    errors = [d for d in diagnostics if "error" in d["severity"]]
    warnings = [d for d in diagnostics if d["severity"] == "warning"]

    by_flag = defaultdict(list)
    for w in warnings:
        by_flag[w["flag"]].append(w)

    print("\n" + "=" * 72, file=sys.stdout)
    print(f"BUILD LOG DIAGNOSTIC SUMMARY", file=sys.stdout)
    print("=" * 72, file=sys.stdout)
    print(f"Total Unique Fatal Errors / Errors : {len(errors)}", file=sys.stdout)
    print(f"Total Unique Warnings              : {len(warnings)}", file=sys.stdout)
    print("-" * 72, file=sys.stdout)

    if errors:
        print("\n[FATAL ERRORS / ERRORS]", file=sys.stdout)
        for err in errors:
            print(
                f"  - {err['file']}:{err['line']}:{err['col']} -> {err['message']}",
                file=sys.stdout,
            )

    print("\n[WARNINGS BY CATEGORY]", file=sys.stdout)
    for flag, items in sorted(by_flag.items(), key=lambda x: len(x[1]), reverse=True):
        print(f"  {flag:<30} : {len(items)}", file=sys.stdout)
    print("=" * 72 + "\n", file=sys.stdout)


def fix_ipa_header_include(kernel_root, dry_run=False):
    """Fixes missing ipa_i.h include path in drivers/platform/msm/ipa/ipa_v3/dump/Makefile."""
    makefile_rel = "drivers/platform/msm/ipa/ipa_v3/dump/Makefile"
    makefile_path = os.path.join(kernel_root, makefile_rel)
    include_flag = "ccflags-y += -I$(srctree)/drivers/platform/msm/ipa"

    if not os.path.isfile(makefile_path):
        print(
            f"[SKIP] {makefile_rel} not found in tree; cannot patch IPA include path.",
            file=sys.stdout,
        )
        return False

    with open(makefile_path, "r", encoding="utf-8") as f:
        content = f.read()

    if "drivers/platform/msm/ipa" in content:
        print(
            f"[OK]   {makefile_rel} already contains IPA parent include path.",
            file=sys.stdout,
        )
        return False

    print(
        f"[FIX]  Adding '{include_flag}' to {makefile_rel}",
        file=sys.stdout,
    )
    if not dry_run:
        with open(makefile_path, "a", encoding="utf-8") as f:
            f.write(f"\n# Added automatically to resolve ipa_i.h\n{include_flag}\n")
    return True


def fix_cam_trace_include(kernel_root, diagnostics, dry_run=False):
    """Checks for cam_trace.h location and ensures its directory is added to ccflags-y."""
    cam_errors = [
        d for d in diagnostics if "cam_trace.h" in d["message"] and "error" in d["severity"]
    ]
    if not cam_errors:
        return False

    # Locate cam_trace.h inside the kernel tree
    found_dirs = set()
    for root, _, files in os.walk(kernel_root):
        if "cam_trace.h" in files:
            rel_dir = os.path.relpath(root, kernel_root)
            found_dirs.add(rel_dir)

    if not found_dirs:
        print(
            "[WARN] cam_trace.h was not found anywhere in the kernel source tree. "
            "Verify your camera driver submodule/subtree is synced.",
            file=sys.stdout,
        )
        return False

    for d in sorted(found_dirs):
        print(
            f"[INFO] Located cam_trace.h in: {d}/cam_trace.h",
            file=sys.stdout,
        )
        # Find local Makefile in camera driver directory
        cam_makefile = os.path.join(kernel_root, d, "Makefile")
        if os.path.isfile(cam_makefile):
            with open(cam_makefile, "r", encoding="utf-8") as f:
                content = f.read()
            flag_line = f"ccflags-y += -I$(srctree)/{d}"
            if flag_line not in content:
                print(
                    f"[FIX]  Appending '{flag_line}' to {d}/Makefile",
                    file=sys.stdout,
                )
                if not dry_run:
                    with open(cam_makefile, "a", encoding="utf-8") as f:
                        f.write(f"\n# Added automatically for define_trace.h\n{flag_line}\n")
    return True


def split_c_arguments(arg_str):
    """Splits C function arguments while respecting nested parentheses and quotes."""
    args = []
    current = []
    depth = 0
    in_string = False
    quote_char = ""
    escape = False

    for ch in arg_str:
        if escape:
            current.append(ch)
            escape = False
            continue
        if ch == "\\":
            current.append(ch)
            escape = True
            continue
        if in_string:
            current.append(ch)
            if ch == quote_char:
                in_string = False
            continue
        if ch in ('"', "'"):
            in_string = True
            quote_char = ch
            current.append(ch)
            continue
        if ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth -= 1
            current.append(ch)
        elif ch == "," and depth == 0:
            args.append("".join(current))
            current = []
        else:
            current.append(ch)

    if current:
        args.append("".join(current))
    return args


def get_safe_cast(expected_type, actual_type):
    """Returns a safe C type cast string for common kernel -Wformat mismatches."""
    exp = expected_type.strip()
    act = actual_type.strip()

    # Map expected printf types to safe explicit C casts
    safe_cast_map = {
        "long long unsigned int": "(unsigned long long)",
        "unsigned long long": "(unsigned long long)",
        "long long int": "(long long)",
        "long long": "(long long)",
        "long unsigned int": "(unsigned long)",
        "unsigned long": "(unsigned long)",
        "long int": "(long)",
        "long": "(long)",
        "unsigned int": "(unsigned int)",
        "int": "(int)",
        "void *": "(void *)",
    }

    # Only cast scalar integers/pointers safely; do not blindly cast structs or arrays
    if exp in safe_cast_map and "struct " not in act and "[" not in act:
        return safe_cast_map[exp]
    return None


def fix_wformat_warnings(kernel_root, diagnostics, dry_run=False):
    """Applies safe explicit type casts for single-line -Wformat argument mismatches."""
    format_diags = [
        d for d in diagnostics if d["flag"] == "-Wformat" or d["flag"] == "-Wformat="
    ]
    if not format_diags:
        print("[INFO] No -Wformat warnings found to patch.", file=sys.stdout)
        return 0

    # Group by file
    by_file = defaultdict(list)
    for d in format_diags:
        by_file[d["file"]].append(d)

    patched_count = 0
    skipped_count = 0

    for rel_file, items in sorted(by_file.items()):
        full_path = os.path.join(kernel_root, rel_file)
        if not os.path.isfile(full_path):
            print(f"[SKIP] Source file not found: {rel_file}", file=sys.stdout)
            skipped_count += len(items)
            continue

        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()

        file_modified = False

        # Process bottom-up so line numbers remain stable
        for item in sorted(items, key=lambda x: (x["line"], x["col"]), reverse=True):
            line_idx = item["line"] - 1
            if line_idx < 0 or line_idx >= len(lines):
                skipped_count += 1
                continue

            type_match = FORMAT_TYPE_REGEX.search(item["message"])
            if not type_match:
                skipped_count += 1
                continue

            expected_type = type_match.group("expected")
            actual_type = type_match.group("actual")
            cast_prefix = get_safe_cast(expected_type, actual_type)

            if not cast_prefix:
                skipped_count += 1
                continue

            # Extract argument index from diagnostic message ("but argument N has type")
            arg_num_match = re.search(r"argument\s+(\d+)\s+has\s+type", item["message"])
            if not arg_num_match:
                skipped_count += 1
                continue

            # 1-based argument index in the C call
            target_arg_idx = int(arg_num_match.group(1)) - 1

            # Collect full statement if call spans multiple lines
            stmt_lines = []
            end_idx = line_idx
            paren_balance = 0
            started = False

            while end_idx < len(lines) and end_idx < line_idx + 12:
                curr = lines[end_idx]
                stmt_lines.append(curr)
                for ch in curr:
                    if ch == "(":
                        paren_balance += 1
                        started = True
                    elif ch == ")":
                        paren_balance -= 1
                if started and paren_balance <= 0 and ";" in curr:
                    break
                end_idx += 1

            stmt_text = "".join(stmt_lines)
            open_paren = stmt_text.find("(")
            close_paren = stmt_text.rfind(")")

            if open_paren == -1 or close_paren == -1 or close_paren <= open_paren:
                skipped_count += 1
                continue

            prefix = stmt_text[: open_paren + 1]
            inner_args = stmt_text[open_paren + 1 : close_paren]
            suffix = stmt_text[close_paren:]

            args = split_c_arguments(inner_args)
            if target_arg_idx < 0 or target_arg_idx >= len(args):
                skipped_count += 1
                continue

            orig_arg = args[target_arg_idx]
            stripped_arg = orig_arg.strip()

            # Avoid double-casting if already cast to the target type
            if stripped_arg.startswith(cast_prefix):
                continue

            leading_ws = orig_arg[: len(orig_arg) - len(orig_arg.lstrip())]
            trailing_ws = orig_arg[len(orig_arg.rstrip()) :]
            args[target_arg_idx] = f"{leading_ws}{cast_prefix}({stripped_arg}){trailing_ws}"

            new_stmt = prefix + ",".join(args) + suffix
            if new_stmt != stmt_text:
                lines[line_idx : end_idx + 1] = [new_stmt]
                file_modified = True
                patched_count += 1
                print(
                    f"[FIX]  {rel_file}:{item['line']} -> Cast '{stripped_arg}' to {cast_prefix} "
                    f"(expected '{expected_type}', got '{actual_type}')",
                    file=sys.stdout,
                )

        if file_modified and not dry_run:
            with open(full_path, "w", encoding="utf-8") as f:
                f.writelines(lines)

    print(
        f"\n[SUMMARY -Wformat] Patched: {patched_count} | Skipped (multi-line/complex): {skipped_count}",
        file=sys.stdout,
    )
    return patched_count


def report_manual_review_items(diagnostics):
    """Lists high-risk warnings that require manual inspection (pointer casts, enums, unused results)."""
    manual_flags = {
        "-Wint-conversion",
        "-Wenum-int-mismatch",
        "-Wunused-result",
        "-Wpointer-to-int-cast",
        "-Wint-to-pointer-cast",
    }
    flagged = [d for d in diagnostics if d["flag"] in manual_flags]

    print("\n" + "=" * 72, file=sys.stdout)
    print("HIGH-RISK WARNINGS REQUIRING MANUAL VERIFICATION", file=sys.stdout)
    print("=" * 72, file=sys.stdout)
    if not flagged:
        print("None detected.", file=sys.stdout)
        return

    for item in flagged:
        print(
            f"[{item['flag']}] {item['file']}:{item['line']}:{item['col']}\n"
            f"    Message: {item['message']}",
            file=sys.stdout,
        )
    print("=" * 72 + "\n", file=sys.stdout)


def main():
    parser = argparse.ArgumentParser(
        description="Detect and automatically fix kernel compiler warnings from a build log."
    )
    parser.add_argument(
        "--log",
        required=True,
        help="Path to the kernel build log file (e.g., build_20261207_225632_2.log)",
    )
    parser.add_argument(
        "--kernel-dir",
        default=".",
        help="Path to the root of the kernel source tree (default: current directory)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Analyze and print proposed fixes to STDOUT without modifying files",
    )
    args = parser.parse_args()

    kernel_root = os.path.abspath(args.kernel_dir)
    if args.dry_run:
        print("[MODE] DRY-RUN ENABLED: No files will be modified on disk.\n", file=sys.stdout)

    diagnostics = parse_build_log(args.log)
    print_summary(diagnostics)

    print("[STEP 1] Resolving Fatal Header Include Path Errors...", file=sys.stdout)
    fix_ipa_header_include(kernel_root, dry_run=args.dry_run)
    fix_cam_trace_include(kernel_root, diagnostics, dry_run=args.dry_run)

    print("\n[STEP 2] Applying Safe Type Casts for -Wformat Warnings...", file=sys.stdout)
    fix_wformat_warnings(kernel_root, diagnostics, dry_run=args.dry_run)

    print("\n[STEP 3] Listing High-Risk Warnings for Manual Inspection...", file=sys.stdout)
    report_manual_review_items(diagnostics)

    print("[DONE] Processing complete.", file=sys.stdout)


if __name__ == "__main__":
    main()
