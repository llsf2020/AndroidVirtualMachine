"""Bound Ninja explain diagnostics without hiding the live build log."""
from collections import Counter
from pathlib import Path
import json
import os
import subprocess
import sys

from relay import PROGRESS

root = Path(sys.argv[1])
previous = root / "prior.json"
prior = json.loads(previous.read_text()) if previous.exists() else None

causes = Counter()
with (root / "explain.log").open("w") as samples:
    for line in sys.stdin:
        match = PROGRESS.search(line) if prior else None
        if match and int(match[2]) >= 1000:
            total = int(match[2])
            print(f"Previous remaining {prior['remaining']}, now scheduled {total}", flush=True)
            # Catch near-complete checkpoints turning into near-cold builds.
            if total >= 0.9 * prior["total"] and total > max(5000, 2 * prior["remaining"]):
                (root / "ineffective").touch()
                if os.getenv("RELAY") == "true":
                    container = "rom-build-" + os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"]
                    subprocess.Popen(["docker", "stop", "-t", "30", container], stdout=subprocess.DEVNULL)
            prior = None
        if "ninja explain:" not in line:
            print(line, end="", flush=True)
            continue
        cause = next((key for key in ("command line changed", "older than", "doesn't exist",
                                      "deps for", "is dirty", "missing") if key in line), "other")
        causes[cause] += 1
        if causes[cause] <= 100:
            samples.write(line[:2048])
    print("Ninja explain counts", dict(causes), file=samples)
