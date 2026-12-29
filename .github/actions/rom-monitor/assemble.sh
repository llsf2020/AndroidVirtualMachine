#!/usr/bin/env bash
set -euo pipefail
case "${3:?pass the lunch target}" in
  avm_arm64-userdebug|redroid_arm64_only-userdebug|avm_x86_64-userdebug)
    product=${3%-userdebug} ;;
  *) echo "Unsupported ROM target" >&2; exit 1 ;;
esac
(
  cd "$1" || exit 1
  test -s system.source || exit 1
  cmp system.source vendor.source || exit 1
  read -r number epoch actual < system.source || exit 1
  [[ $actual == "$product" && $number =~ ^[1-9][0-9]*$ && $epoch =~ ^[1-9][0-9]*$ ]] || exit 1
  for part in system vendor; do
    test -s "$part.img" || exit 1
    sha256sum "$part.img" | cmp - "$part.sha256" || exit 1
  done
) || exit 1
mkdir "$2"
mkdir "$2/$product"
mv "$1/system.img" "$1/vendor.img" "$2/$product/"
