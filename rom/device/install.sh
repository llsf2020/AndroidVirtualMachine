#!/usr/bin/env bash
# Install into a fresh repo sync only. Never replace a developer's tree.
set -euo pipefail
src=${1:?pass the root of the synced Android 13 tree}
here=$(cd "$(dirname "$0")" && pwd)
case "${2:-avm_arm64-userdebug}" in
  avm_arm64-userdebug) base=redroid_arm64_only ;;
  avm_x86_64-userdebug) base=redroid_x86_64_only ;;
  *) echo "Unsupported AVM target" >&2; exit 1 ;;
esac
test -f "$src/device/redroid/$base.mk"
test -f "$src/device/redroid/$base/BoardConfig.mk"
mkdir "$src/device/avm"
cp -R "$here/avm/." "$src/device/avm/"
