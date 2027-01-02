"""Plan trusted cross-run imports before starting expensive runners."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

PARTS = ("system", "vendor")


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def trusted(run, repo):
    if not re.fullmatch("[1-9][0-9]{0,19}", run):
        raise ValueError("Invalid source run")
    data = json.loads(output("gh", "api", f"repos/{repo}/actions/runs/{run}"))
    if (data["head_repository"]["full_name"] != repo or data["head_branch"] != "main"
            or data["event"] != "workflow_dispatch" or data["path"] != ".github/workflows/rom-spike.yml"):
        raise ValueError("Only this repository's main ROM workflow can supply build inputs")
    sha = data["head_sha"]
    subprocess.run(["git", "merge-base", "--is-ancestor", sha, "HEAD"], check=True)
    if output("git", "rev-parse", sha + ":rom/device") != output("git", "rev-parse", "HEAD:rom/device"):
        raise ValueError("Device tree or HAL sources changed")
    return sha


# A monitor-only revision must not invalidate a verified build checkpoint.
# Every non-monitor path is forbidden except the exact reviewed checkpoint
# storage revision and workflow substitutions below. ROM build commands and
# all source identities remain unchanged.
MONITOR_ONLY = frozenset(
    ".github/actions/rom-monitor/" + name for name in (
        "monitor.sh", "early.sh", "diagnose.py", "reuse.py", "test_reuse.py",
        "test.sh", "host-health.sh", "rolling.sh",
    )
)
WORKFLOW = ".github/workflows/rom-spike.yml"
CHECKPOINT_STORAGE = ".github/actions/rom-monitor/checkpoint.py"
# Exact Git blobs for the reviewed storage-only upgrade; never permit arbitrary
# changes to the restore implementation or to the build input.
CHECKPOINT_STORAGE_UPGRADE = (
    "a4e85c83880970951eac17f60df5e04090e6e0e0",
    "aa558d02856f0e46825172b5fdcff88ccd16a29a",
)
WORKFLOW_CACHE_LIMIT = ("ccache -M 1500M && ccache -z", "ccache -M 3000M && ccache -z")
WORKFLOW_SHA_PLUMBING = (
    ('      revisions: ${{ steps.clock.outputs.revisions }}', '      revisions: ${{ steps.clock.outputs.revisions }}\n      checkpoint_sha: ${{ steps.clock.outputs.checkpoint_sha }}'),
    ('key: ninja-v1-${{ github.sha }}-${{ matrix.partition }}-${{ inputs.resume_run }}-latest', 'key: ninja-v1-${{ needs.prepare.outputs.checkpoint_sha }}-${{ matrix.partition }}-${{ inputs.resume_run }}-latest'),
    ('ninja-v1-${{ github.sha }}-${{ matrix.partition }}-${{ inputs.resume_run }}-\n', 'ninja-v1-${{ needs.prepare.outputs.checkpoint_sha }}-${{ matrix.partition }}-${{ inputs.resume_run }}-\n'),
    ('run: python3 .github/actions/rom-monitor/checkpoint.py restore', 'run: GITHUB_SHA="${{ needs.prepare.outputs.checkpoint_sha }}" python3 .github/actions/rom-monitor/checkpoint.py restore'),
)


# The pre-relay checkpoints carry only selected intermediates. Allow exactly
# this scheduling/transport upgrade after validating the original transition.
RELAY_BASE = "8d72ad97cc4d08a8e3988917ebc27babd97a7fba"
RELAY_FILES = {
    ".github/actions/rom-monitor/build-log.py": "236e3d4fa5f952fd90013bfe2469c83a5e6126cd",
    ".github/actions/rom-monitor/early.sh": "58b08c7b05eceb39ee85ed2ccd532aaba565775e",
    ".github/actions/rom-monitor/java-guard.sh": "1bec0c9b9589e0c4b26dcf7e48151e36224bcaec",
    ".github/actions/rom-monitor/monitor.sh": "c5e968b4c4de338379440f09d0b5a7852239b15e",
    ".github/actions/rom-monitor/relay.py": "51d0f45b343fbfad7a319dfaa7aefad16cf4340c",
    ".github/actions/rom-monitor/test_relay.py": "f210954b41bb91ed561c5473d5bf9ba040caf18b",
    ".github/workflows/build.yml": "2414ee760608ed0902a0d5aead2656a4862ad87c",
    ".github/workflows/rom-lite.yml": "b7b7c82f5388c88b356d3ceea32c5d3455481c55",
    ".github/workflows/rom-spike.yml": "13f70a1cfd5dd479706f9c5a55818d45cb12cc7c",
    "rom/README.md": "94df25b2f0c9ffecec83b9de0e3cca7b6023de6a",
    "rom/assemble_offline.sh": "9a11d31f481f2a136b1417f6c54acdf1984be999",
    "rom/lite_cache.py": "9f1f4d9f23d97a420b4952b4692c3e1d91db0985",
}


def checkpoint_compatible(old, current):
    if old == current:
        return True
    if old in (RELAY_BASE, "2cb7446befc1cfc6ee8a3734641e503f2e9e4468") and current != RELAY_BASE:
        changed = set(output("git", "diff", "--name-only", RELAY_BASE, current, "--").splitlines())
        if changed - (RELAY_FILES.keys() | MONITOR_ONLY):
            return False
        if WORKFLOW in changed:
            return checkpoint_compatible(old, RELAY_BASE) and all(
                output("git", "rev-parse", current + ":" + path) == blob
                for path, blob in RELAY_FILES.items()
            )
    changed = set(output("git", "diff", "--name-only", old, current, "--").splitlines())
    if changed - (MONITOR_ONLY | {WORKFLOW, CHECKPOINT_STORAGE}):
        return False
    if CHECKPOINT_STORAGE in changed:
        blobs = tuple(output("git", "rev-parse", commit + ":" + CHECKPOINT_STORAGE)
                      for commit in (old, current))
        if blobs != CHECKPOINT_STORAGE_UPGRADE:
            return False
    if WORKFLOW in changed:
        before = output("git", "show", old + ":" + WORKFLOW)
        after = output("git", "show", current + ":" + WORKFLOW)
        for original, replacement in (*WORKFLOW_SHA_PLUMBING, WORKFLOW_CACHE_LIMIT):
            # A source run may already have the reviewed SHA plumbing. Apply
            # only exact forward substitutions, never arbitrary normalization.
            if before.count(replacement) == 1:
                continue
            if before.count(original) == 1 and after.count(replacement) == 1:
                before = before.replace(original, replacement, 1)
        if before != after:
            return False
    return True


def metadata(folder, part, product):
    source = (folder / f"{part}.source").read_text()
    match = re.fullmatch(r"([1-9]\d*) ([1-9]\d*) " + re.escape(product) + r"\n[a-f0-9]{64}  -\n", source)
    if not match:
        raise ValueError("Wrong product or invalid partition metadata")
    image = folder / f"{part}.img"
    if not image.stat().st_size:
        raise ValueError("Empty partition")
    with image.open("rb") as stream:
        hasher = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(block)
        digest = hasher.hexdigest()
    if (folder / f"{part}.sha256").read_text() != f"{digest}  {part}.img\n":
        raise ValueError("Partition digest mismatch")
    return source


def plan(env):
    build = env["BUILD"] == "true"
    product = env["TARGET"].split("-")[0]
    missing, identities = [], set()
    resume = env.get("RESUME_RUN")
    offline = env.get("OFFLINE_VENDOR_SOURCE", "")
    if offline:
        # Opt-in System-only mode: the operator keeps the digest-verified
        # Vendor image offline. Never package/publish a ROM in this mode.
        # Match the actual synced AOSP revisions before compiling.
        if not build or any(env.get("REUSE_" + part.upper()) for part in PARTS):
            raise ValueError("Offline Vendor identity requires a System-only build without remote partition reuse")
        match = re.fullmatch(
            r"([1-9][0-9]{0,19}) ([1-9][0-9]{0,19}) " + re.escape(product) + r" ([a-f0-9]{64})",
            offline,
        )
        if not match:
            raise ValueError("Invalid offline Vendor identity or product")
        number, epoch, revisions = match.groups()
        trusted(number, env["GITHUB_REPOSITORY"])
        identities.add(f"{number} {epoch} {product}\n{revisions}  -\n")
        missing.append("system")
    for part in (() if offline else PARTS):
        run = env.get("REUSE_" + part.upper())
        if not run:
            missing.append(part)
            continue
        if not build:
            raise ValueError("Cannot reuse images in sync-only mode")
        trusted(run, env["GITHUB_REPOSITORY"])
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["gh", "run", "download", run, "-n", f"partition-{part}-{run}",
                            "-D", tmp], check=True)
            identities.add(metadata(Path(tmp), part, product))
    checkpoint_sha = env.get("GITHUB_SHA", "")
    if resume:
        if not build or not missing:
            raise ValueError("Checkpoint requires an unfinished partition")
        checkpoint_sha = trusted(resume, env["GITHUB_REPOSITORY"])
        if not checkpoint_compatible(checkpoint_sha, env["GITHUB_SHA"]):
            raise ValueError("Checkpoint requires an identical build workflow and inputs")
    if len(identities) > 1:
        raise ValueError("Images were built with different build identities or sources")
    source = next(iter(identities), "")
    number, epoch = source.split()[:2] if source else (env["GITHUB_RUN_ID"], str(int(time.time())))
    if resume:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["gh", "run", "download", resume, "-n", f"identity-{resume}",
                            "-D", tmp], check=True)
            original = (Path(tmp) / "identity").read_text().split()
            if len(original) != 2 or not all(re.fullmatch("[1-9][0-9]*", v) for v in original):
                raise ValueError("Invalid resume identity")
            if source and original != [number, epoch]:
                raise ValueError("Reused partition does not match the checkpoint")
            number, epoch = original
    return dict(number=number, epoch=epoch, revisions=source.split()[3] if source else "",
                partitions=json.dumps(missing or ["skip"]) if build else '["sync"]',
                checkpoint_sha=checkpoint_sha)


if __name__ == "__main__":
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        for key, value in plan(os.environ).items():
            print(f"{key}={value}", file=out)
