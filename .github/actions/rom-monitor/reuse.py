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
    if resume:
        if not build or not missing or trusted(resume, env["GITHUB_REPOSITORY"]) != env["GITHUB_SHA"]:
            raise ValueError("Checkpoint requires the same workflow commit and an unfinished partition")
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
                partitions=json.dumps(missing or ["skip"]) if build else '["sync"]')


if __name__ == "__main__":
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        for key, value in plan(os.environ).items():
            print(f"{key}={value}", file=out)
