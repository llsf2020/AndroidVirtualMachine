"""Bounded Ninja checkpoints from a stopped, trusted build on the same volume."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

IDENTITY = ("GITHUB_SHA", "REVISION_HASH", "ROM_PARTITION", "ROM_TARGET",
            "LOCAL_MANIFESTS_SHA", "REDROID_PATCHES_SHA")
GIB = 1024**3
BUDGET = 8 * GIB
EARLY_BUDGET = 4 * GIB
DISK_RESERVE = 12 * GIB
# Bound the current run's two raw cache payloads below the free storage limit,
# even if compression is ineffective. Leave room for archive overhead.
CACHE_PAIR_BUDGET = 9 * GIB


def disk_budget(cap, free):
    # Leave room for the live build, ccache and a compressed archive. A
    # checkpoint may be smaller than the cap, but never fill the volume.
    return min(cap, max(0, (free - DISK_RESERVE) // 2))


def pair_budget(cap, compiler_bytes):
    return min(cap, max(0, CACHE_PAIR_BUDGET - compiler_bytes))


def budget_for(src, cap, final=False):
    free = shutil.disk_usage(src).free
    if final:
        ccache = src.parent / "ccache"
        compiler_bytes = sum(p.stat().st_size for p in ccache.rglob("*")
                             if p.is_file() and not p.is_symlink())
        cap = pair_budget(cap, compiler_bytes)
        print(f"Compiler cache {compiler_bytes} bytes; paired checkpoint cap {cap}")
    budget = disk_budget(cap, free)
    if budget < 256 * 1024**2:
        raise ValueError("Insufficient free disk for safe checkpoint")
    print(f"Checkpoint budget {budget} bytes (disk free {free})")
    return budget


def completed(out):
    # Only include logged, complete outputs. Never copy the graph, tools or
    # final images. Ninja recreates missing dependencies on the next job.
    # Retain the most recent timing for each output, then prioritize costly
    # edges rather than the first files in log order.
    durations = {}
    with (out / ".ninja_log").open(errors="replace") as log:
        for line in log:
            fields = line.rstrip("\n").split("\t")
            if len(fields) != 5:
                continue
            path = Path(fields[3])
            if (path.is_relative_to("out/soong/.intermediates") and ".." not in path.parts
                    and path.suffix in {".o", ".a", ".jar", ".class", ".h", ".hpp", ".aidl"}):
                try:
                    elapsed = max(0, int(fields[1]) - int(fields[0]))
                except ValueError:
                    continue
                durations[path.relative_to("out")] = elapsed
    yield from sorted(durations, key=lambda path: (-durations[path], str(path)))


def save(src, dest, env, budget=BUDGET):
    out = src / "out"
    if not (out / ".ninja_log").is_file():
        print("No Ninja records to checkpoint")
        return
    dest.mkdir()
    data = dest / "out"
    data.mkdir()
    total = count = 0
    for name in [Path(".ninja_log"), Path(".ninja_deps"), *completed(out)]:
        path = out / name
        target = data / name
        if target.exists() or not path.is_file() or path.resolve() != path:
            continue
        size = path.stat().st_size
        if not size or total + size > budget:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(path, target)
        total += size
        count += 1
    if not (data / ".ninja_log").exists() or count <= 2:
        raise ValueError("Insufficient completed outputs")
    meta = {key: env[key] for key in IDENTITY}
    meta.update(number=env["BUILD_NUMBER"], epoch=env["BUILD_DATETIME"], count=count, size=total)
    (dest / "state.json").write_text(json.dumps(meta))
    print(f"Saved {count} files ({total} bytes)")


def restore(src, dest, env):
    meta = json.loads((dest / "state.json").read_text())
    if any(meta[key] != env[key] for key in IDENTITY):
        raise ValueError("Checkpoint source, target or partition mismatch")
    if (meta["number"], meta["epoch"]) != (env["BUILD_NUMBER"], env["BUILD_DATETIME"]):
        raise ValueError("Checkpoint build identity mismatch")
    data = dest / "out"
    if ({p.name for p in dest.iterdir()} != {"out", "state.json"}
            or (src / "out").exists() or not (data / ".ninja_log").is_file()):
        raise ValueError("Expected a clean tree and complete checkpoint directory")
    files = [p for p in data.rglob("*") if not p.is_dir()]
    if (len(files) != meta["count"] or sum(p.stat().st_size for p in files) != meta["size"]
            or any(p.resolve() != p or not p.is_file() for p in files)):
        raise ValueError("Incomplete checkpoint")
    # A fresh repo sync gives unchanged inputs newer mtimes than the saved
    # objects. Only normalize the verified source checkout, never out/ or
    # newly generated headers. Keep restored output mtimes intact.
    subprocess.run(["find", str(src), "(", "-name", ".repo", "-o", "-name", ".git",
                    ")", "-prune", "-o", "-type", "f", "-exec", "touch", "-d",
                    "@" + env["BUILD_DATETIME"], "{}", "+"], check=True)
    shutil.move(data, src / "out")
    # Consume only the verified checkpoint. A later checkpoint from this run
    # must use the same cache path, not collide with the old state.json.
    (dest / "state.json").unlink()
    dest.rmdir()
    print(f"Restored {len(files)} Ninja files; Ninja validates command and input freshness")


def unpack(stream, dest):
    remaining = BUDGET + 65536
    with tarfile.open(fileobj=stream, mode="r|") as archive:
        for member in archive:
            path = Path(member.name)
            if path.is_absolute() or ".." in path.parts or not (member.isdir() or member.isfile()):
                raise ValueError("Unsafe checkpoint entry")
            if member.isdir():
                continue
            remaining -= member.size
            if remaining < 0 or not (path == Path("state.json") or path.is_relative_to("out")):
                raise ValueError("Unexpected checkpoint file")
            target = dest / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
            os.utime(target, (member.mtime, member.mtime))
    # Consume tar padding before the zstd producer closes the pipe.
    while stream.read(65536):
        pass


if __name__ == "__main__":
    src = Path(os.environ["SRC"]).resolve()
    if sys.argv[1] == "unpack":
        unpack(sys.stdin.buffer, Path("/aosp/checkpoint"))
    elif sys.argv[1] == "early":
        save(src, Path(sys.argv[2]), os.environ, budget_for(src, EARLY_BUDGET))
    elif sys.argv[1] == "save":
        save(src, Path("/aosp/checkpoint"), os.environ, budget_for(src, BUDGET, final=True))
    elif sys.argv[1] == "restore":
        restore(src, Path("/aosp/checkpoint"), os.environ)
    else:
        raise ValueError("Unknown checkpoint command")
