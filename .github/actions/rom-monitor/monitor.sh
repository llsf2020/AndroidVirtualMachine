#!/usr/bin/env bash
# Keep sampling even if a disk fills up or an artifact upload times out.
set -u
node=$1
dir=$2
uploader=$3
# The original step's output and summary files expire when the launcher exits.
unset GITHUB_OUTPUT GITHUB_STEP_SUMMARY
src=${ROM_LOG_DIR:-/aosp}
build_samples=0
mkdir -p "$dir/snapshot"
sample=0
while [[ ! -e "$dir/stop" ]]; do
  interval=60
  cadence=5
  if [[ -s "$dir/container" && $build_samples -lt 80 ]]; then
    interval=15
    cadence=4
    (( build_samples += 1 ))
  fi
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
    if [[ -s "$dir/container" ]]; then
      container=$(cat "$dir/container")
      pid=$(timeout 3 docker inspect --format '{{.State.Pid}}' "$container" 2>/dev/null) || pid=0
      if [[ "$pid" =~ ^[1-9][0-9]*$ && -r /proc/$pid/cgroup ]]; then
        group=$(awk -F: '$1 == "0" {print $3}' "/proc/$pid/cgroup")
        if [[ -n "$group" ]]; then
          for file in memory.current memory.peak memory.swap.current memory.events cpu.stat; do
            echo "container $file"
            cat "/sys/fs/cgroup$group/$file"
          done
        fi
      fi
    fi
    ps -eo pid,comm,rss,pcpu --sort=-rss | head -9
  } >> "$dir/resources.log" 2>&1

  # During the first 20 minutes of the build upload every minute.
  if (( sample % cadence == 0 )) && ! kill -0 "${upload_pid:-invalid}" 2>/dev/null; then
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
  sleep "${SAMPLE_SECONDS:-$interval}"
done
wait
