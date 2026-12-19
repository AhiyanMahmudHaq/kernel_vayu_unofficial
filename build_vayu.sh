#!/bin/bash
set -euo pipefail

# ==========================================
# 1. Environment & Path Setup
# ==========================================
KERNEL_DIR="/home/ahiyanmh/Projects/kernel_vayu"
export ARCH="arm64"
export SUBARCH="arm64"
export CROSS_COMPILE="${CROSS_COMPILE:-aarch64-linux-gnu-}"

cd "$KERNEL_DIR"

# ==========================================
# 2. Logging Setup
# ==========================================
LOG_DIR="$HOME/build_logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/build_$(date +%Y%m%d_%H%M%S).log"

exec > >(tee -a "$LOG_FILE") 2>&1

on_error() {
    local exit_code=$?
    echo "=== Build Failed (exit code $exit_code) at $(date) ===" >&2
    echo "Build log saved to $LOG_FILE" >&2
    exit "$exit_code"
}
trap on_error ERR

echo "=== Kernel Build Started: $(date) ==="
echo "Working directory: $KERNEL_DIR"
echo "CROSS_COMPILE: $CROSS_COMPILE"

# ==========================================
# 3. Clean & Configure Kernel
# ==========================================
echo "Cleaning out build artifacts from previous compilation..."
make ARCH="$ARCH" CROSS_COMPILE="$CROSS_COMPILE" clean

echo "Generating default configuration from vayu_defconfig..."
make ARCH="$ARCH" CROSS_COMPILE="$CROSS_COMPILE" vayu_defconfig

echo "Setting CPU masks for vayu (int bitmasks for 8 cores)..."
python3 - << 'PYEOF'
path = ".config"
with open(path, "r", encoding="utf-8", errors="replace") as f:
    lines = f.readlines()

targets = {
    "CONFIG_LITTLE_CPU_MASK": "CONFIG_LITTLE_CPU_MASK=15\n",
    "CONFIG_BIG_CPU_MASK": "CONFIG_BIG_CPU_MASK=112\n",
    "CONFIG_PRIME_CPU_MASK": "CONFIG_PRIME_CPU_MASK=128\n",
}

found = set()
out = []
for line in lines:
    replaced = False
    for sym, val in targets.items():
        if line.startswith(f"{sym}=") or line.startswith(f"# {sym} "):
            out.append(val)
            found.add(sym)
            replaced = True
            break
    if not replaced:
        out.append(line)

for sym, val in targets.items():
    if sym not in found:
        out.append(val)

with open(path, "w", encoding="utf-8") as f:
    f.writelines(out)
PYEOF

echo "Resolving configuration dependencies non-interactively..."
make ARCH="$ARCH" CROSS_COMPILE="$CROSS_COMPILE" olddefconfig

grep -E "CONFIG_CC_STACKPROTECTOR|CONFIG_KSU|CPU_MASK" .config || true

# ==========================================
# 4. Compile Kernel
# ==========================================
echo "Configuration finalized. Starting compilation with -j$(nproc)..."
make ARCH="$ARCH" CROSS_COMPILE="$CROSS_COMPILE" -j"$(nproc)"

echo "=== Build Finished Successfully: $(date) ==="
echo "Build log saved to $LOG_FILE"

# ==========================================
# 5. AnyKernel3 Packaging
# ==========================================
command -v zip >/dev/null 2>&1 || { echo "Error: 'zip' is not installed." >&2; exit 1; }

echo "Preparing AnyKernel3 flashable zip..."
if [ ! -d "AnyKernel3" ]; then
    echo "AnyKernel3 directory not found. Cloning repository..."
    git clone https://github.com/osm0sis/AnyKernel3.git
fi

DATE_SUFFIX=$(date +%Y-%m-%d)
ZIP_NAME="Kernel_Flashable_${DATE_SUFFIX}.zip"

if [ -f "arch/arm64/boot/Image.gz-dtb" ]; then
    cp "arch/arm64/boot/Image.gz-dtb" AnyKernel3/
    echo "Copied arch/arm64/boot/Image.gz-dtb -> AnyKernel3/"
elif [ -f "arch/arm64/boot/Image" ]; then
    cp "arch/arm64/boot/Image" AnyKernel3/
    echo "Copied arch/arm64/boot/Image -> AnyKernel3/"
else
    echo "Error: Compiled kernel image (Image.gz-dtb or Image) not found in arch/arm64/boot/!" >&2
    ls -la arch/arm64/boot/ >&2 || true
    exit 1
fi

(
    cd AnyKernel3
    zip -r9 "../${ZIP_NAME}" ./* -x ".git/*"
)

ls -lh "${KERNEL_DIR}/${ZIP_NAME}"
echo "Successfully generated flashable zip: ${KERNEL_DIR}/${ZIP_NAME}"
