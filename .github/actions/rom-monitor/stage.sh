#!/usr/bin/env bash
set -euo pipefail
products=$1
revisions=$2
out=$3
part=$ROM_PARTITION
[[ $part == system || $part == vendor ]] || exit 1
shopt -s nullglob
images=("$products"/*/"$part.img")
[[ ${#images[@]} == 1 && -s ${images[0]} && -s $revisions ]] || exit 1
product=$(basename "$(dirname "${images[0]}")")
[[ $product == "${ROM_TARGET%-userdebug}" ]] || { echo "Partition product does not match target" >&2; exit 1; }
mkdir "$out"
{
  echo "${BUILD_NUMBER:?} ${BUILD_DATETIME:?} $(basename "$(dirname "${images[0]}")")"
  LC_ALL=C sort "$revisions" | sha256sum
} > "$out/$part.source"
mv "${images[0]}" "$out/$part.img"
(cd "$out" && sha256sum "$part.img" > "$part.sha256")
