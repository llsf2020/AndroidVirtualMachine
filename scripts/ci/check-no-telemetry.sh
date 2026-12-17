#!/usr/bin/env bash
# Goal G4 (docs/avm/DESIGN.md §6): fail the build if the app's runtime
# dependency graph pulls in an analytics, crash-reporting, ads, push or
# attribution SDK. Run from the repository root after Gradle is set up.
set -euo pipefail

# project:configuration pairs: the app and the slot APKs (docs/avm/SLOTS.md).
configs=(
  app:releaseRuntimeClasspath
  app:debugRuntimeClasspath
  slot:slot1ReleaseRuntimeClasspath
  slot:slot1DebugRuntimeClasspath
)

# group:artifact prefixes, matched against "group:artifact" in the resolved graph.
denylist=(
  # Google / Firebase
  com.google.firebase:
  com.google.android.gms:play-services-ads
  com.google.android.gms:play-services-analytics
  com.google.android.gms:play-services-measurement
  com.google.android.gms:play-services-tagmanager
  com.google.android.datatransport:
  com.google.android.play:integrity
  # Crash reporting / APM
  io.sentry:
  com.bugsnag:
  com.microsoft.appcenter:
  com.instabug.library:
  com.newrelic.agent.android:
  com.datadoghq:
  com.tencent.bugly:
  com.huawei.agconnect:
  # Product analytics / attribution
  com.mixpanel.android:
  com.amplitude:
  com.segment.analytics.android:
  com.flurry.android:
  com.adjust.sdk:
  com.appsflyer:
  io.branch.sdk.android:
  com.umeng.
  com.baidu.mobstat:
  com.tencent.mta:
  # Ads / mediation
  com.facebook.android:
  com.applovin:
  com.ironsource.sdk:
  com.unity3d.ads:
  com.vungle:
  com.bytedance.sdk:
  com.pangle.
  # Push
  cn.jiguang.sdk:
  cn.jpush.android:
  com.getui:
  com.xiaomi.mipush:
  com.huawei.hms:push
  com.onesignal:
)

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
for pc in "${configs[@]}"; do
  ./gradlew -q ":${pc%%:*}:dependencies" --configuration "${pc#*:}" >>"$tmp"
done

# Lines look like "+--- group:artifact:version" or "\--- group:artifact -> version".
coords="$(grep -oE '[a-zA-Z0-9_.-]+:[a-zA-Z0-9_.-]+(:[^ ]+)?' "$tmp" | cut -d: -f1,2 | sort -u)"
echo "resolved $(wc -l <<<"$coords") distinct runtime artifacts"

found=0
for bad in "${denylist[@]}"; do
  hits="$(grep -F -- "$bad" <<<"$coords" || true)"
  if [ -n "$hits" ]; then
    echo "::error::telemetry/ads dependency matched '$bad':"
    echo "$hits" | sed 's/^/    /'
    found=1
  fi
done

if [ "$found" -ne 0 ]; then
  echo "Remove the dependency, or justify it in docs/avm/DECISIONS.md and update this list."
  exit 1
fi
echo "no telemetry / analytics / ads / push SDKs in the runtime classpath"
