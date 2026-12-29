#!/usr/bin/env bash
# Run once from the monitor, which has the Actions runtime used by the pinned uploader.
set -euo pipefail
node=$1
dir=$2
uploader=$3
container="rom-build-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
[[ $(cat "$dir/container") == "$container" ]]
export REVISION_HASH
REVISION_HASH=$(cat "$dir/revision")
[[ "$REVISION_HASH" =~ ^[0-9a-f]{64}$ ]]
work=$(mktemp -d /aosp/early.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
# A brief pause prevents writes while we select logged outputs and clone their
# extents. Neither compression nor upload runs while Ninja is paused.
(
  trap 'timeout 10 docker unpause "$container" >/dev/null || docker unpause "$container"' EXIT
  timeout 10 docker pause "$container" >/dev/null
  timeout 75 python3 checkpoint.py early "$work/stage"
  timeout 60 cp -a --reflink=always "$work/stage" "$work/frozen"
)
mkdir "$work/upload"
nice -n 15 tar -C "$work/frozen" -I 'zstd -1 -T1' -cf "$work/upload/early.tar.zst" .
name="early-$ROM_PARTITION-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
timeout -k 5 450 env INPUT_NAME="$name" INPUT_PATH="$work/upload" \
  INPUT_ARCHIVE=true INPUT_OVERWRITE=false INPUT_INCLUDE-HIDDEN-FILES=false \
  INPUT_IF-NO-FILES-FOUND=error INPUT_RETENTION-DAYS=2 INPUT_COMPRESSION-LEVEL=0 \
  "$node" "$uploader" >/dev/null 2>&1
echo "Uploaded $name"
