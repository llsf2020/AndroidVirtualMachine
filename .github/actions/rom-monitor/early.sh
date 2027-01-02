#!/usr/bin/env bash
# Run at bounded milestones from the monitor with the Actions runtime.
set -euo pipefail
node=$1
dir=$2
uploader=$3
milestone=$4
slot=$5
[[ "$milestone" =~ ^[1-9]0$ && "$slot" =~ ^[12]$ ]]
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
timeout -k 5 240 nice -n 15 tar --hard-dereference -C "$work/frozen" -I 'zstd -1 -T1' -cf "$work/upload/early.tar.zst" .
# The uploader replaces only this run/attempt/partition's older slot.
# The monitor changes slots only after upload succeeds.
name="early-$ROM_PARTITION-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT-slot-$slot"
if [[ ${GITHUB_JOB:-spike} != spike ]]; then name="$name-$GITHUB_JOB"; fi
timeout -k 5 450 env INPUT_NAME="$name" INPUT_PATH="$work/upload" \
  INPUT_ARCHIVE=true INPUT_OVERWRITE=true INPUT_INCLUDE-HIDDEN-FILES=false \
  INPUT_IF-NO-FILES-FOUND=error INPUT_RETENTION-DAYS=2 INPUT_COMPRESSION-LEVEL=0 \
  "$node" "$uploader" >/dev/null 2>&1
echo "Uploaded $name at $milestone%"
