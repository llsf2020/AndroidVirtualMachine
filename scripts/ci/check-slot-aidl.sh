#!/usr/bin/env bash
# The slot interface lives in both modules (docs/avm/SLOTS.md §4). Copies
# that drift apart compile fine and break at runtime, so fail early.
set -euo pipefail
a=slot/src/main/aidl/org/androidvirtualmachine/slot/ISlot.aidl
b=app/src/main/aidl/org/androidvirtualmachine/slot/ISlot.aidl
if ! cmp -s "$a" "$b"; then
  echo "::error::$a and $b differ; keep them identical"
  diff -u "$a" "$b" || true
  exit 1
fi
echo "ISlot.aidl copies are identical"
