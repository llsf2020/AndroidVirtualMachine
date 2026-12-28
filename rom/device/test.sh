#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$(mktemp -d)
trap 'rm -rf "$src"' EXIT
mkdir -p "$src/device/redroid/redroid_arm64_only"
touch "$src/device/redroid/redroid_arm64_only.mk" "$src/device/redroid/redroid_arm64_only/BoardConfig.mk"
bash "$here/install.sh" "$src"
if bash "$here/install.sh" "$src" 2>/dev/null; then exit 1; fi
cd "$src"
make -s -f - <<'MAKE'
LOCAL_DIR := device/avm
include device/avm/AndroidProducts.mk
inherit-product = $(eval include $(1))
include $(PRODUCT_MAKEFILES)
include device/avm/$(PRODUCT_DEVICE)/BoardConfig.mk
all:
	@test "$(COMMON_LUNCH_CHOICES)" = "$(PRODUCT_NAME)-userdebug"
	@test "$(PRODUCT_DEVICE)" = avm_arm64
	@test "$(PRODUCT_BRAND)" = AVM
	@test -f device/avm/arm64/bridge/Android.bp
	@test "$(filter avm_hw_probe,$(PRODUCT_PACKAGES_DEBUG))" = avm_hw_probe
MAKE
python3 -m py_compile "$here/adapt.py"
g++ -std=c++17 -Wall -Wextra -Werror -Idevice/avm/arm64/bridge "$here/test_adapters.cpp" -o test_adapters
./test_adapters
