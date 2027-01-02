#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B test_reuse.py
# Rolling checkpoints: only successful uploads rotate slots, and the
# most recent verified slot survives failed replacement attempts.
(
  . ./rolling.sh
  rolling_init
  rolling_candidate 9 4096 0; [[ $milestone == 0 && $rolling_slot == 1 ]]
  rolling_candidate 10 1023 0; [[ $milestone == 0 ]]
  rolling_candidate 10 1024 0; [[ $milestone == 10 && $rolling_slot == 1 ]]
  rolling_finish 0 1; [[ $rolling_saved == 10 && $rolling_slot == 2 ]]
  rolling_candidate 19 4096 2; [[ $milestone == 0 ]]
  rolling_candidate 20 4096 3; [[ $milestone == 20 && $rolling_slot == 2 ]]
  rolling_finish 0 4; [[ $rolling_saved == 20 && $rolling_slot == 1 ]]
  rolling_candidate 30 4096 5; [[ $milestone == 30 && $rolling_slot == 1 ]]
  rolling_finish 124 6; [[ $rolling_saved == 20 && $rolling_slot == 1 ]]
  rolling_candidate 40 4096 125; [[ $milestone == 0 ]]
  rolling_candidate 40 4096 126; [[ $milestone == 40 && $rolling_slot == 1 ]]
  rolling_finish 0 127; [[ $rolling_saved == 40 && $rolling_slot == 2 ]]
  for expected in 50 60 70 80 90; do
    rolling_candidate "$expected" 4096 200
    [[ $milestone == "$expected" ]]
    slot=$rolling_slot
    rolling_finish 0 201
    [[ $rolling_saved == "$expected" && $rolling_slot == "$((3-slot))" ]]
  done
  rolling_candidate 100 4096 202; [[ $milestone == 0 ]]
  rolling_candidate invalid 4096 202; [[ $milestone == 0 ]]
  rolling_candidate 15 invalid 202; [[ $milestone == 0 ]]
)
python3 -B - <<'PY'
from diagnose import classify
from tune import CONTEXT, DECL, JAVA_POOL, POOL, JVM_RULES, limit_jvm

for filename, rules in JVM_RULES.items():
    source = CONTEXT + "\n" if filename == "builder.go" else ""
    for rule in (*rules, "zip"):
        source += f'pctx.RemoteStaticRules("{rule}",\n  blueprint.RuleParams{{\n    Command: "test",\n  }})\n'
    tuned = limit_jvm(source, rules)
    guarded = limit_jvm(source, rules, guard=True)
    assert guarded.count('Command: ". /aosp/java-guard.sh && " + "test"') == len(rules)
    assert guarded.replace('". /aosp/java-guard.sh && " + ', '') == tuned
    assert tuned.count(DECL) == int(filename == "builder.go")
    assert tuned.count(JAVA_POOL) == (0 if filename == "dex.go" else 2)
    assert tuned.count(POOL) == (2 if filename == "dex.go" else 0)
    assert tuned.endswith(source[source.index('pctx.RemoteStaticRules("zip"'):])
    for invalid in (source + source, tuned, source.replace("Command:", "Pool:")):
        try:
            limit_jvm(invalid, rules)
        except ValueError:
            continue
        raise AssertionError("unexpected rule shape accepted")

assert classify("", "oom_kill 0", "") == []
assert classify("docker result=137", "", "") == ["container command failed, cause unknown"]
assert classify("oom=true", "", "") == ["container OOM kill"]
assert classify("", "container memory.events\nlow 0\noom 1\noom_kill 1\n", "") == ["container OOM kill"]
assert classify("Build time budget reached", "", "") == ["build time budget exhausted"]
assert classify("No space left on device", "", "") == ["disk space exhausted"]
assert classify("FAILED: lib", "", "") == ["build error (see build.log)"]
assert classify("", "", "snapshot exit=124") == ["snapshot upload failed at least once"]
assert classify("", "oom_kill 1\noom_kill 2\n", "") == ["host kernel OOM counter increased (scope not established)"]
assert classify("", "oom_kill 1\noom_kill 1\n", "") == []
assert classify("", "host_oom_since_monitor_start=2\n", "") == ["host kernel OOM counter increased (scope not established)"]
assert classify("", "GitHub public API reachability: http=000 total=5s exit=28\n", "") == ["GitHub public API reachability probe failed at least once"]
PY
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
(
  export PATH="$temp:$PATH" TRACE="$temp/trace"
  printf 'a\nb\n' > "$temp/batch"
  printf '#!/bin/bash\nexit 0\n' > "$temp/sleep"
  cat > "$temp/ionice" <<'SH'
#!/bin/bash
echo "$*" >> "$TRACE"
[[ $(wc -l < "$TRACE") -ge "$PASS_ON" ]]
SH
  printf '#!/bin/bash\nshift 2\nexec "$@"\n' > "$temp/nice"
  chmod +x "$temp/nice" "$temp/ionice" "$temp/sleep"
  PASS_ON=2 bash sync-batch.sh "$temp/batch"
  grep -q 'sync -c -j2 .* a b$' "$TRACE"
  grep -q 'sync -c -j1 .* a b$' "$TRACE"
  : > "$TRACE"
  if PASS_ON=4 bash sync-batch.sh "$temp/batch" >/dev/null; then exit 1; fi
  test "$(wc -l < "$TRACE")" -eq 3
)
export BUILD_NUMBER=42 BUILD_DATETIME=100 ROM_PARTITION=system
echo project > "$temp/versions"
for product in avm_arm64 redroid_arm64_only avm_x86_64; do
  export ROM_TARGET="$product-userdebug"
  fixture="$temp/$product"
  mkdir -p "$fixture/products/$product" "$fixture/images"
  # Explicitly reject a foreign product even if a checksum would pass.
  echo wrong > "$fixture/products/$product/system.img"
  if ROM_TARGET=wrong-userdebug bash stage.sh "$fixture/products" "$temp/versions" "$fixture/wrong" 2>/dev/null; then exit 1; fi
  for part in system vendor; do
    echo "$part" > "$fixture/products/$product/$part.img"
    ROM_PARTITION=$part bash stage.sh "$fixture/products" "$temp/versions" "$fixture/$part"
    cp "$fixture/$part/"* "$fixture/images/"
  done
  expect_failure() {
    if bash assemble.sh "$fixture/images" "$fixture/out" "$ROM_TARGET" 2>/dev/null; then exit 1; fi
    test ! -e "$fixture/out"
  }
  echo wrong > "$fixture/images/vendor.source"
  expect_failure
  cp "$fixture/vendor/vendor.source" "$fixture/images/"
  echo broken > "$fixture/images/system.img"
  expect_failure
  mv "$fixture/images/system.img" "$fixture/broken"
  expect_failure
  cp "$fixture/system/system.img" "$fixture/images/"
  wrong=avm_x86_64-userdebug
  if [[ "$ROM_TARGET" == "$wrong" ]]; then wrong=avm_arm64-userdebug; fi
  if bash assemble.sh "$fixture/images" "$fixture/out" "$wrong" 2>/dev/null; then exit 1; fi
  bash assemble.sh "$fixture/images" "$fixture/out" "$ROM_TARGET"
  cmp "$fixture/vendor/vendor.img" "$fixture/out/$product/vendor.img"
  cmp "$fixture/system/system.img" "$fixture/out/$product/system.img"
done
if [[ $(uname -s) == Linux ]]; then
  /bin/sh -eu -s "$temp" <<'GUARD'
    temp=$1
    . ./java-guard.sh
    echo "$JAVA_TOOL_OPTIONS" | grep -q ActiveProcessorCount=2
    echo 1000 > "$temp/memory.max"
    echo 'anon 740' > "$temp/memory.stat"
    avm_guard_java "$temp"
    /usr/bin/flock -n -s /tmp/avm-java.lock true
    echo 'anon 750' > "$temp/memory.stat"
    avm_guard_java "$temp"
    if /usr/bin/flock -n -s /tmp/avm-java.lock true; then exit 1; fi
    echo 'anon 300' > "$temp/memory.stat"
    echo 2147483648 > "$temp/memory.swap.current"
    avm_guard_java "$temp"
    if /usr/bin/flock -n -s /tmp/avm-java.lock true; then exit 1; fi
    echo max > "$temp/memory.max"
    avm_guard_java "$temp"
    if /usr/bin/flock -n -s /tmp/avm-java.lock true; then exit 1; fi
GUARD
  mkdir "$temp/logs"
  echo '[ 25% 1/4] testing' > "$temp/build.log"
  echo 2000000000 > "$temp/logs/deadline"
  mkdir "$temp/fake-bin"
  cat > "$temp/fake-bin/curl" <<'SH'
#!/bin/bash
printf 'http=200 dns=0.01s tls=0.02s total=0.03s '
SH
  chmod +x "$temp/fake-bin/curl"
  cat > "$temp/upload" <<'SH'
set -eu
grep -Fq '[ 25% 1/4]' "$INPUT_PATH/resources.log"
grep -q budget_seconds "$INPUT_PATH/resources.log"
grep -q "host memory (KiB)" "$INPUT_PATH/resources.log"
grep -q "runner processes" "$INPUT_PATH/resources.log"
grep -q "GitHub public API reachability: http=200" "$INPUT_PATH/resources.log"
echo "$INPUT_NAME" >> "$ROM_LOG_DIR/uploads"
if [[ $INPUT_NAME == *-4 ]]; then touch "$ROM_LOG_DIR/logs/stop"; fi
SH
  PATH="$temp/fake-bin:$PATH" ROM_LOG_DIR="$temp" GITHUB_RUN_ID=123 GITHUB_RUN_ATTEMPT=1 GITHUB_JOB=spike SAMPLE_SECONDS=0.25 \
    timeout 12 bash monitor.sh bash "$temp/logs" "$temp/upload" > "$temp/logs/monitor.log"
  grep -qx rom-progress-system-123-1-4 "$temp/uploads"
fi
