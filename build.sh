#!/bin/bash
set -e

# ==========================================
# 1. Environment & Path Setup
# ==========================================
export ARCH=arm64
export SUBARCH=arm64
export CROSS_COMPILE=aarch64-linux-gnu-

# Optional: Set your cross-compiler toolchain path here if not already in PATH
# export CROSS_COMPILE=aarch64-linux-android-
# export PATH="/path/to/toolchain/bin:$PATH"

# ==========================================
# 2. Logging Setup (Saves to $HOME/build_logs)
# ==========================================
LOG_DIR="$HOME/build_logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/build_$(date +%Y%m%d_%H%M%S).log"

# Redirect all stdout and stderr to tee
exec > >(tee -a "$LOG_FILE") 2>&1

echo "=== Kernel Build Started: $(date) ==="

# ==========================================
# 3. Clean & Configure Kernel
# ==========================================
echo "Cleaning out build artifacts from previous compilation..."
make clean

echo "Generating default configuration..."
make vayu_defconfig

echo "Applying configuration patches..."
sed -i 's/CONFIG_CC_STACKPROTECTOR_STRONG=y/# CONFIG_CC_STACKPROTECTOR_STRONG is not set/' .config
sed -i 's/CONFIG_CC_STACKPROTECTOR=y/# CONFIG_CC_STACKPROTECTOR is not set/' .config
grep -q "CONFIG_CC_STACKPROTECTOR_NONE=y" .config || echo "CONFIG_CC_STACKPROTECTOR_NONE=y" >> .config

# Set CPU masks automatically so Kconfig doesn't prompt for them
grep -q "CONFIG_LITTLE_CPU_MASK" .config && sed -i 's/CONFIG_LITTLE_CPU_MASK=.*/CONFIG_LITTLE_CPU_MASK=4/' .config || echo 'CONFIG_LITTLE_CPU_MASK=4' >> .config
grep -q "CONFIG_BIG_CPU_MASK" .config && sed -i 's/CONFIG_BIG_CPU_MASK=.*/CONFIG_BIG_CPU_MASK=3/' .config || echo 'CONFIG_BIG_CPU_MASK=3' >> .config
grep -q "CONFIG_PRIME_CPU_MASK" .config && sed -i 's/CONFIG_PRIME_CPU_MASK=.*/CONFIG_PRIME_CPU_MASK=1/' .config || echo 'CONFIG_PRIME_CPU_MASK=1' >> .config

# Resolve old configuration symbols non-interactively
make olddefconfig

# ==========================================
# 4. Compile Kernel
# ==========================================
echo "Configuration finalized. Starting compilation..."
make -j"$(nproc)"
BUILD_STATUS=$?

echo "=== Build Finished: $(date) ==="
echo "Build log saved to $LOG_FILE"

if [ "$BUILD_STATUS" -ne 0 ]; then
    echo "Build failed with exit code $BUILD_STATUS." >&2
    exit "$BUILD_STATUS"
fi

echo "Build finished successfully!"

# ==========================================
# 5. AnyKernel3 Packaging
# ==========================================
echo "Preparing AnyKernel3 flashable zip..."

# Automatically download AnyKernel3 if not present
if [ ! -d "AnyKernel3" ]; then
    echo "AnyKernel3 directory not found. Cloning repository..."
    git clone https://github.com/osm0sis/AnyKernel3.git
fi

# Generate a date-formatted zip name
DATE_SUFFIX=$(date +%Y-%m-%d)
ZIP_NAME="Kernel_Flashable_${DATE_SUFFIX}.zip"

# Copy the compiled kernel image into the AnyKernel3 directory
if [ -f "arch/arm64/boot/Image.gz-dtb" ]; then
    cp arch/arm64/boot/Image.gz-dtb AnyKernel3/
elif [ -f "arch/arm64/boot/Image" ]; then
    cp arch/arm64/boot/Image AnyKernel3/
else
    echo "Error: Compiled kernel image not found!"
    exit 1
fi

# Pack the contents into a flashable zip
cd AnyKernel3
zip -r -- "../${ZIP_NAME}" ./*
cd ..

echo "Successfully generated flashable zip: ${ZIP_NAME}"
