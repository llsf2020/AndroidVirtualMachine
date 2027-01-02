"""Transfer a stopped x86_64 System out tree between trusted jobs of one run."""
import collections
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

GIB = 1024 ** 3
PART = 1024 ** 3
RESERVE = 12 * GIB
IDENTITY = ("GITHUB_REPOSITORY", "GITHUB_RUN_ID", "GITHUB_SHA", "ROM_TARGET",
            "ROM_PARTITION", "BUILD_NUMBER", "BUILD_DATETIME", "REVISION_HASH",
            "LOCAL_MANIFESTS_SHA", "REDROID_PATCHES_SHA")
PROGRESS = re.compile(r"\[ *\d+% (\d+)/(\d+)\]")


def metrics(log):
    first = last = None
    with log.open(errors="replace") as stream:
        for line in stream:
            match = PROGRESS.search(line)
            if match:
                done, total = map(int, match.groups())
                # Ignore Soong bootstrap. A resumed final pass can be quite small.
                if total >= 1000 and done <= total:
                    first = first or total
                    last = (done, total)
    if not last:
        return {}
    return dict(initial=first, done=last[0], total=last[1], remaining=last[1] - last[0])


def report(message):
    print(message, flush=True)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            print("- " + message, file=f)


def filehash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 ** 2):
            digest.update(block)
    return digest.hexdigest()


def save(src, folder, env, limit=None):
    start = time.monotonic()
    if not (src / "out/.ninja_log").is_file():
        raise ValueError("No Ninja log to hand off")
    progress = metrics(src.parent / "build.log")
    if not progress:
        raise ValueError("No System progress to hand off")
    folder.mkdir()
    raw = int(subprocess.check_output(["du", "-sk", src / "out"]).split()[0]) * 1024
    available = shutil.disk_usage(folder).free - RESERVE if limit is None else limit
    if available <= 0:
        raise ValueError("Insufficient disk for relay")
    parts = []
    # Preserve mtimes, modes, symlinks, tool binaries, depfiles and generated inputs.
    with subprocess.Popen(["bash", "-o", "pipefail", "-c",
                           "tar --format=pax -cf - out | zstd -q -1 -T2 -c"], cwd=src,
                          stdout=subprocess.PIPE) as proc:
        try:
            while block := proc.stdout.read(1024 ** 2):
                available -= len(block)
                if available < 0:
                    raise ValueError("Relay would exhaust reserved disk")
                if not parts or parts[-1]["bytes"] >= PART:
                    path = folder / ("part-%04d" % len(parts))
                    parts.append(dict(bytes=0))
                    digest = hashlib.sha256()
                with path.open("ab") as part:
                    part.write(block)
                digest.update(block)
                parts[-1].update(bytes=parts[-1]["bytes"] + len(block), sha=digest.hexdigest())
        finally:
            proc.stdout.close()
        if proc.wait() or not parts:
            raise ValueError("Archive failed")
    meta = dict(identity={k: env[k] for k in IDENTITY}, progress=progress, parts=parts, raw=raw)
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps(meta))
    report(f"out disk bytes {raw}, compressed bytes {sum(p['bytes'] for p in parts)}, "
           f"pack seconds {time.monotonic() - start:.1f}, Ninja {progress}")
    return filehash(manifest)


def restore(src, folder, env, expected, reserve=RESERVE):
    start = time.monotonic()
    manifest = folder / "manifest.json"
    if (src / "out").exists() or filehash(manifest) != expected:
        raise ValueError("Dirty output or untrusted relay manifest")
    meta = json.loads(manifest.read_text())
    if meta["identity"] != {k: env[k] for k in IDENTITY}:
        raise ValueError("Relay identity mismatch")
    files = sorted(folder.glob("part-*"))
    if not files or len(files) != len(meta["parts"]):
        raise ValueError("Missing relay volumes")
    for i, (path, info) in enumerate(zip(files, meta["parts"])):
        if (path.name != "part-%04d" % i or path.stat().st_size != info["bytes"]
                or filehash(path) != info["sha"]):
            raise ValueError("Corrupt relay volume")
    if shutil.disk_usage(src).free < reserve + meta["raw"] - sum(p.stat().st_size for p in files):
        raise ValueError("Insufficient restore space")
    # The manifest digest comes from the upstream job output, never from an
    # arbitrary uploaded archive. Extract only after checking every volume.
    with subprocess.Popen(["bash", "-o", "pipefail", "-c", "zstd -qdc | tar -xf -"], cwd=src,
                          stdin=subprocess.PIPE) as proc:
        for path in files:
            if shutil.disk_usage(src).free < reserve:
                proc.stdin.close()
                raise ValueError("Restore disk reserve reached")
            with path.open("rb") as part:
                shutil.copyfileobj(part, proc.stdin, 1024 ** 2)
            path.unlink()
        proc.stdin.close()
        if proc.wait() or not (src / "out/.ninja_log").is_file():
            raise ValueError("Restore failed")
    (src.parent / "prior.json").write_text(json.dumps(meta["progress"]))
    report(f"Verified and restored {len(files)} volumes in {time.monotonic() - start:.1f}s, "
           f"previous Ninja {meta['progress']}")


def overlap(src, record):
    # Ninja appends new edges and can also compact the log. Count outputs
    # whose logged timing or command changed, not just files on disk.
    entries = {}
    with (src / "out/.ninja_log").open(errors="replace") as stream:
        for line in stream:
            fields = line.rstrip("\n").split("\t")
            if len(fields) == 5:
                entries[fields[3]] = hashlib.sha256(line.encode()).hexdigest()
    path = src.parent / "before.json"
    if record:
        path.write_text(json.dumps(entries))
        report(f"Pre-build Ninja log contains {len(entries)} distinct outputs")
    elif path.exists():
        previous = json.loads(path.read_text())
        changed = collections.Counter()
        for name, digest in entries.items():
            if name in previous and previous[name] != digest:
                changed[Path(name).suffix or "(no suffix)"] += 1
        report(f"Repeated logged outputs {sum(changed.values())}, most common types {changed.most_common(10)}")


def diagnose(root):
    current = metrics(root / "build.log")
    prior = root / "prior.json"
    if prior.exists() and current:
        old = json.loads(prior.read_text())
        report(f"Previous remaining {old['remaining']}, new scheduled {current['initial']}, "
               f"estimated extra tasks {max(0, current['initial'] - old['remaining'])}")
    report(f"System Ninja progress {current or 'no large Ninja graph observed'}")


if __name__ == "__main__":
    src = Path(os.environ["SRC"])
    folder = src.parent / "handoff"
    if sys.argv[1] == "save":
        sha = save(src, folder, os.environ)
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            print("digest=" + sha, file=f)
    elif sys.argv[1] == "restore":
        restore(src, folder, os.environ, os.environ["EXPECTED_DIGEST"])
        shutil.rmtree(folder)
    elif sys.argv[1] == "before":
        overlap(src, True)
    elif sys.argv[1] == "report":
        diagnose(src.parent)
        if (src / "out/.ninja_log").exists():
            overlap(src, False)
