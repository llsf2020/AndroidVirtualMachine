#!/usr/bin/env bash
# Early checkpoint scheduling. A successful upload, not an attempted upload,
# advances the saved milestone and selects the other slot.
rolling_init() {
  rolling_saved=0
  rolling_slot=1
  rolling_retry_at=0
  milestone=0
}

rolling_candidate() {
  local progress=$1 available=$2 now=$3 target
  milestone=0
  [[ "$progress" =~ ^(0|[1-9][0-9]?)$ && "$available" =~ ^[0-9]+$ ]] || return 0
  (( available >= 1024 && now >= rolling_retry_at )) || return 0
  target=$(( progress / 10 * 10 ))
  if (( target > rolling_saved )); then milestone=$target; fi
}

rolling_finish() {
  local rc=$1 now=$2
  if (( rc == 0 )); then
    rolling_saved=$milestone
    rolling_slot=$(( 3 - rolling_slot ))
    rolling_retry_at=0
  else
    # A failed upload can have removed its old slot. Keep using that same slot
    # so the other, newer valid checkpoint is untouched. Retry at most once
    # every two minutes, taking the newest reached milestone.
    rolling_retry_at=$(( now + 120 ))
  fi
  milestone=0
}
