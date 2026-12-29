#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$(mktemp -d)
trap 'rm -rf "$src"' EXIT
for arch in arm64 x86_64; do
  mkdir -p "$src/device/redroid/redroid_${arch}_only"
  touch "$src/device/redroid/redroid_${arch}_only.mk"
  echo "TARGET_ARCH := $arch" > "$src/device/redroid/redroid_${arch}_only/BoardConfig.mk"
done
bash "$here/install.sh" "$src" avm_x86_64-userdebug
if bash "$here/install.sh" "$src" 2>/dev/null; then exit 1; fi
cd "$src"
for arch in arm64 x86_64; do
make -s -f - AVM_ARCH="$arch" <<'MAKE'
LOCAL_DIR := device/avm
include device/avm/AndroidProducts.mk
inherit-product = $(eval include $(1))
include device/avm/avm_$(AVM_ARCH).mk
include device/avm/$(PRODUCT_DEVICE)/BoardConfig.mk
all:
	@test "$(filter $(PRODUCT_NAME)-userdebug,$(COMMON_LUNCH_CHOICES))" = "$(PRODUCT_NAME)-userdebug"
	@test "$(filter device/avm/$(PRODUCT_NAME).mk,$(PRODUCT_MAKEFILES))" = "device/avm/$(PRODUCT_NAME).mk"
	@test "$(PRODUCT_DEVICE)" = "avm_$(AVM_ARCH)"
	@test "$(TARGET_ARCH)" = "$(AVM_ARCH)"
	@test "$(PRODUCT_BRAND)" = AVM
	@test -f device/avm/arm64/bridge/Android.bp
	@test "$(filter avm_hw_probe,$(PRODUCT_PACKAGES_DEBUG))" = avm_hw_probe
	@test "$(filter android.hardware.sensors-service.example,$(PRODUCT_PACKAGES))" = android.hardware.sensors-service.example
MAKE
done
python3 -m py_compile "$here/adapt.py"
g++ -std=c++17 -Wall -Wextra -Werror -Idevice/avm/arm64/bridge "$here/test_adapters.cpp" -o test_adapters
./test_adapters
