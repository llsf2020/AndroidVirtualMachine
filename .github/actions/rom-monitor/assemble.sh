#!/usr/bin/env bash
set -euo pipefail
(
  cd "$1"
  test -s system.source
  cmp system.source vendor.source
  for part in system vendor; do
    test -s "$part.img"
    sha256sum "$part.img" | cmp - "$part.sha256"
  done
)
mkdir "$2"
mkdir "$2/arm64"
mv "$1/system.img" "$1/vendor.img" "$2/arm64/"
