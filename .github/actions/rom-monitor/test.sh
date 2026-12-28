#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B test_reuse.py
python3 -B - <<'PY'
from diagnose import classify
from tune import CONTEXT, DECL, JAVA_POOL, POOL, JVM_RULES, limit_jvm

for filename, rules in JVM_RULES.items():
    source = CONTEXT + "\n" if filename == "builder.go" else ""
    for rule in (*rules, "zip"):
        source += f'pctx.RemoteStaticRules("{rule}",\n  blueprint.RuleParams{{\n    Command: "test",\n  }})\n'
    tuned = limit_jvm(source, rules)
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
PY
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
export BUILD_NUMBER=42 BUILD_DATETIME=100 ROM_PARTITION=system
mkdir -p "$temp/products/device" "$temp/images"
echo project > "$temp/versions"
for part in system vendor; do
  echo "$part" > "$temp/products/device/$part.img"
  ROM_PARTITION=$part bash stage.sh "$temp/products" "$temp/versions" "$temp/$part"
  cp "$temp/$part/"* "$temp/images/"
done
expect_failure() {
  if bash assemble.sh "$temp/images" "$temp/out" 2>/dev/null; then exit 1; fi
  test ! -e "$temp/out"
}
echo wrong > "$temp/images/vendor.source"
expect_failure
cp "$temp/vendor/vendor.source" "$temp/images/"
echo broken > "$temp/images/system.img"
expect_failure
mv "$temp/images/system.img" "$temp/broken"
expect_failure
cp "$temp/system/system.img" "$temp/images/"
bash assemble.sh "$temp/images" "$temp/out"
cmp "$temp/vendor/vendor.img" "$temp/out/arm64/vendor.img"
cmp "$temp/system/system.img" "$temp/out/arm64/system.img"
if [[ $(uname -s) == Linux ]]; then
  mkdir "$temp/logs"
  echo '[ 25% 1/4] testing' > "$temp/build.log"
  echo 2000000000 > "$temp/logs/deadline"
  cat > "$temp/upload" <<'SH'
set -eu
grep -Fq '[ 25% 1/4]' "$INPUT_PATH/resources.log"
grep -q budget_seconds "$INPUT_PATH/resources.log"
echo "$INPUT_NAME" >> "$ROM_LOG_DIR/uploads"
if [[ $INPUT_NAME == *-4 ]]; then touch "$ROM_LOG_DIR/logs/stop"; fi
SH
  ROM_LOG_DIR="$temp" GITHUB_RUN_ID=123 GITHUB_RUN_ATTEMPT=1 SAMPLE_SECONDS=0.25 \
    timeout 12 bash monitor.sh bash "$temp/logs" "$temp/upload" > "$temp/logs/monitor.log"
  grep -qx rom-progress-system-123-1-4 "$temp/uploads"
fi
