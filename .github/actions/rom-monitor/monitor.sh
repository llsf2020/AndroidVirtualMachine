#!/usr/bin/env bash
# Keep sampling even if a disk fills up or an artifact upload times out.
set -u
node=$1
dir=$2
uploader=$3
# The original step's output and summary files expire when the launcher exits.
unset GITHUB_OUTPUT GITHUB_STEP_SUMMARY
src=${ROM_LOG_DIR:-/aosp}
mkdir -p "$dir/snapshot"
sample=0
host_oom_baseline=$(awk '/^oom_kill / {print $2}' /proc/vmstat)
. "$(dirname "$0")/host-health.sh"
. "$(dirname "$0")/rolling.sh"
rolling_init
while [[ ! -e "$dir/stop" ]]; do
  started=$SECONDS
  interval=15
  cadence=4
  {
    date -u +%FT%TZ
    echo "heartbeat sample=$sample"
    if [[ -f "$dir/deadline" ]]; then
      echo "budget_seconds=$(( $(cat "$dir/deadline") - $(date +%s) ))"
    fi
    if [[ -s "$src/build.log" ]]; then
      tail -c 65536 "$src/build.log" | grep -aoE '\[ *[0-9]+% [0-9]+/[0-9]+\]' | tail -1
    fi
    cat /proc/loadavg
    free -m
    df -h / /mnt "$src"
    grep '^oom_kill ' /proc/vmstat
    now_oom=$(awk '/^oom_kill / {print $2}' /proc/vmstat)
    if [[ "$host_oom_baseline" =~ ^[0-9]+$ && "$now_oom" =~ ^[0-9]+$ ]]; then
      echo "host_oom_since_monitor_start=$((now_oom - host_oom_baseline))"
    fi
    if (( sample % cadence == 0 )); then host_health probe; else host_health; fi
    for resource in cpu memory io; do
      echo "$resource pressure"
      cat "/proc/pressure/$resource"
    done
    if [[ -s "$dir/container" ]]; then
      container=$(cat "$dir/container")
      timeout 3 docker inspect --format 'state={{.State.Status}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}}' "$container" 2>/dev/null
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

  # Track only verified uploads. Reuse the older of two named slots; a
  # failed replacement must not overwrite the newest successful checkpoint.
  if [[ -n "${early_pid:-}" ]] && ! kill -0 "$early_pid" 2>/dev/null; then
    wait "$early_pid"
    rolling_finish "$?" "$SECONDS"
    unset early_pid
  fi
  # Ignore the short Soong bootstrap graph. Never overlap checkpoint jobs or
  # pause a memory-starved host.
  if [[ -f "$dir/revision" && -s "$src/src/out/.ninja_log" && -z "${early_pid:-}" ]]; then
    progress=$(tail -c 65536 "$src/build.log" 2>/dev/null |
      grep -aoE '\[ *[0-9]+% [0-9]+/[0-9]{5,}\]' | tail -1 |
      sed -E 's/^\[ *([0-9]+)%.*/\1/')
    available=$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)
    rolling_candidate "$progress" "$available" "$SECONDS"
    if (( milestone )); then
      (
        bash early.sh "$node" "$dir" "$uploader" "$milestone" "$rolling_slot"
        rc=$?
        echo "early checkpoint milestone=$milestone slot=$rolling_slot exit=$rc"
        exit "$rc"
      ) &
      early_pid=$!
    fi
  fi

  # Keep each upload bounded even late in the build. Retain the full local log.
  if (( sample % cadence == 0 )) && ! kill -0 "${upload_pid:-invalid}" 2>/dev/null; then
    tail -n 1200 "$dir/resources.log" > "$dir/snapshot/resources.log"
    tail -n 20 "$dir/monitor.log" > "$dir/snapshot/monitor.log"
    for f in sync patch build; do
      if [[ -f "$src/$f.log" ]]; then
        tail -c 524288 "$src/$f.log" > "$dir/snapshot/$f.log"
      fi
    done
    (
      name="rom-progress-${ROM_PARTITION:-all}-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT-$sample"
      if [[ ${GITHUB_JOB:-spike} != spike ]]; then name="$name-$GITHUB_JOB"; fi
      # Match the inputs in the pinned upload-artifact action.yml. Only record
      # the exit status, since network errors may contain signed download URLs.
      timeout -k 5 50 env INPUT_NAME="$name" INPUT_PATH="$dir/snapshot" \
        INPUT_ARCHIVE=true INPUT_OVERWRITE=false INPUT_INCLUDE-HIDDEN-FILES=false \
        INPUT_IF-NO-FILES-FOUND=error INPUT_RETENTION-DAYS=14 INPUT_COMPRESSION-LEVEL=6 \
        "$node" "$uploader" >/dev/null 2>&1
      rc=$?
      echo "$(date -u +%FT%TZ) $name exit=$rc"
    ) &
    upload_pid=$!
  fi
  (( sample += 1 ))
  delay=$((interval - (SECONDS - started)))
  (( delay > 0 )) || delay=1
  sleep "${SAMPLE_SECONDS:-$delay}"
done
wait
