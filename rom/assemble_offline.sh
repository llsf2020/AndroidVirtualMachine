#!/usr/bin/env bash
# Build Full and Lite XZ from matching local System and Vendor artifacts on Linux.
set -euo pipefail
system=${1:?System artifact directory}
vendor=${2:?Vendor artifact directory}
dest=${3:?new output directory}
root=$(cd "$(dirname "$0")/.." && pwd)
[[ ! -e "$dest" ]]
work=$(mktemp -d "$(dirname "$dest")/.avm.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
mkdir "$work/images" "$work/result"
cp "$system"/system.{img,source,sha256} "$vendor"/vendor.{img,source,sha256} "$work/images/"
(
  cd "$work"
  bash "$root/.github/actions/rom-monitor/assemble.sh" images products avm_x86_64-userdebug
  python3 "$root/rom/package_slot.py" products result/full AVM-Full-x86_64 'AVM Full x86_64' --abi x86_64 --require-native-init
  unzip -q result/full/AVM-Full-x86_64.vrom system.img vendor.img -d original
  python3 "$root/rom/lite.py" --abi x86_64
  mv lite result/lite
  name=AVM-Lite-x86_64.vrom
  sha256sum "$name" > "result/$name.sha256"
  xz -T2 -9 -c "$name" > "result/$name.xz"
  xz -dc "result/$name.xz" | cmp - "$name"
  python3 "$root/rom/lite_cache.py" --abi x86_64 publish
  mv updates result/
)
mv "$work/result" "$dest"
