#!/usr/bin/env bash
# Keep sampling even if a disk fills up or an artifact upload times out.
set -u
node=$1
dir=$2
uploader=$3
# The original step's output and summary files expire when the launcher exits.
unset GITHUB_OUTPUT GITHUB_STEP_SUMMARY
src=${ROM_LOG_DIR:-/aosp}
interval=${SAMPLE_SECONDS:-60}
mkdir -p "$dir/snapshot"
sample=0
while [[ ! -e "$dir/stop" ]]; do
  {
    date -u +%FT%TZ
    cat /proc/loadavg
    free -m
    df -h / /mnt "$src"
    grep '^oom_kill ' /proc/vmstat
    for resource in cpu memory io; do
      echo "$resource pressure"
      cat "/proc/pressure/$resource"
    done
    ps -eo pid,comm,rss,pcpu --sort=-rss | head -9
  } >> "$dir/resources.log" 2>&1

  # Upload immediately, then every five samples. Never queue overlapping uploads.
  if (( sample % 5 == 0 )) && ! kill -0 "${upload_pid:-invalid}" 2>/dev/null; then
    cp "$dir/resources.log" "$dir/snapshot/"
    for f in sync patch build; do
      if [[ -f "$src/$f.log" ]]; then
        tail -c 524288 "$src/$f.log" > "$dir/snapshot/$f.log"
      fi
    done
    (
      name="rom-progress-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT-$sample"
      # Match the inputs in the pinned upload-artifact action.yml. Only record
      # the exit status, since network errors may contain signed download URLs.
      timeout 90 env INPUT_NAME="$name" INPUT_PATH="$dir/snapshot" \
        INPUT_ARCHIVE=true INPUT_OVERWRITE=false INPUT_INCLUDE-HIDDEN-FILES=false \
        INPUT_IF-NO-FILES-FOUND=error INPUT_RETENTION-DAYS=14 INPUT_COMPRESSION-LEVEL=6 \
        "$node" "$uploader" >/dev/null 2>&1
      rc=$?
      echo "$(date -u +%FT%TZ) $name exit=$rc"
    ) &
    upload_pid=$!
  fi
  (( sample += 1 ))
  sleep "$interval"
done
wait
