#!/usr/bin/env bash
# Read-only, bounded diagnostics. Never collect full command lines, environment
# variables, network addresses, HTTP headers, credentials or raw response bodies.
host_health() {
  echo "host memory (KiB)"
  grep -E '^(MemTotal|MemAvailable|SwapTotal|SwapFree|Dirty|Writeback|Slab|SReclaimable|SUnreclaim):' /proc/meminfo
  echo "host VM counters"
  grep -E '^(oom_kill|pswpin|pswpout|pgmajfault|allocstall[^ ]*) ' /proc/vmstat
  echo "runner processes (pid ppid state age rss cpu threads name)"
  ps -C Runner.Listener,Runner.Worker -o pid,ppid,stat,etimes,rss,pcpu,nlwp,comm 2>/dev/null || true
  echo "host kernel OOM messages (bounded)"
  timeout 3 sudo -n dmesg --color=never 2>/dev/null |
    grep -Ei 'out of memory:|oom-kill:|killed process [0-9]+|oom_reaper:' | tail -12 || true
  # This is a reachability probe, not the private runner control connection.
  # No auth, no redirect, no body, no network endpoint addresses in output.
  if [[ "${1:-}" == probe ]]; then
    printf 'GitHub public API reachability: '
    timeout 7 curl -s -o /dev/null --connect-timeout 3 --max-time 5 \
      -w 'http=%{http_code} dns=%{time_namelookup}s tls=%{time_appconnect}s total=%{time_total}s ' \
      https://api.github.com/ 2>/dev/null
    echo "exit=$?"
  fi
}
