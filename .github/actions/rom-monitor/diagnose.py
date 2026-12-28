"""Classify observable failures only. A missing final sample is not an OOM."""
import os
import re
from pathlib import Path


def classify(log, resources, uploads):
    findings = []
    if "Build time budget reached" in log or "No time left for the build" in log:
        findings.append("build time budget exhausted")
    if "oom=true" in log or re.search(r"container memory.events\n(?:\w+ \d+\n)*oom_kill [1-9]", resources):
        findings.append("container OOM kill")
    if "No space left on device" in log:
        findings.append("disk space exhausted")
    if re.search(r"^FAILED:|^.*: (?:fatal )?error:", log, re.M):
        findings.append("build error (see build.log)")
    if re.search(r"docker result=[1-9]", log) and not findings:
        findings.append("container command failed, cause unknown")
    if re.search(r" exit=[1-9]", uploads):
        findings.append("snapshot upload failed at least once")
    return findings


if __name__ == "__main__":
    def read(name):
        p = Path("/tmp/report") / (name + ".log")
        return p.read_text(errors="replace") if p.is_file() else ""

    result = classify(read("build"), read("resources"), read("monitor"))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print("### Diagnostics", file=summary)
        for finding in result or ["No classified failure in available logs"]:
            print("-", finding, file=summary)
