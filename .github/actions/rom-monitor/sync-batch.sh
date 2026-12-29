#!/usr/bin/env bash
# Run from the AOSP checkout. Keep the runner responsive during large fetches.
set -euo pipefail
batch=${1:?missing project list}
projects=()
while IFS= read -r path; do projects+=("$path"); done < "$batch"
(( ${#projects[@]} > 0 )) || exit 2
jobs=2
for attempt in 1 2 3; do
  echo "$(date -u +%FT%TZ) ${batch##*/} attempt=$attempt jobs=$jobs first=${projects[0]} last=${projects[${#projects[@]}-1]}"
  if GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=pack.threads GIT_CONFIG_VALUE_0=1 \
      GIT_CONFIG_KEY_1=index.threads GIT_CONFIG_VALUE_1=1 \
      nice -n 10 ionice -c 2 -n 7 repo sync -c -j"$jobs" --no-tags \
        --no-clone-bundle --optimized-fetch --force-sync --fail-fast "${projects[@]}"; then
    exit 0
  fi
  if (( attempt < 3 )); then
    jobs=1
    sleep "$((15 * attempt))"
  fi
done
echo "::error::Sync failed after three attempts in ${batch##*/}"
exit 1
