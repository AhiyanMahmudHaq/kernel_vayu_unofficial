#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 1 ]; then
    echo "Usage: $0 <build_log_path> [output_file_path]" >&2
    exit 1
fi

LOG_FILE="$1"
if [ ! -f "$LOG_FILE" ]; then
    echo "Error: Log file not found: $LOG_FILE" >&2
    exit 1
fi

if [ "$#" -ge 2 ]; then
    OUT_FILE="$2"
else
    base_name="$(basename "$LOG_FILE")"
    base_no_ext="${base_name%.*}"
    OUT_FILE="$HOME/build_logs/${base_no_ext}_errors_warnings.log"
fi

mkdir -p "$(dirname "$OUT_FILE")"

# Extract lines containing compiler/linker/make warnings or errors,
# plus make failure lines and undefined references.
grep -E '(^|[^[:alnum:]_])(warning:|error:|fatal error:|undefined reference to)([^[:alnum:]_]|$)|make(\[[0-9]+\])?: \*\*\* .*(Error|Stop)' "$LOG_FILE" > "$OUT_FILE" || true

echo "Saved filtered errors and warnings to: $OUT_FILE"
echo "Total matching lines: $(wc -l < "$OUT_FILE")"
