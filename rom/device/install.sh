#!/usr/bin/env bash
# Install into a fresh repo sync only. Never replace a developer's tree.
set -euo pipefail
src=${1:?pass the root of the synced Android 13 tree}
here=$(cd "$(dirname "$0")" && pwd)
test -f "$src/device/redroid/redroid_arm64_only.mk"
test -f "$src/device/redroid/redroid_arm64_only/BoardConfig.mk"
mkdir "$src/device/avm"
cp -R "$here/avm/." "$src/device/avm/"
