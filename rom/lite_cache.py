"""Publish or fetch byte-exact AVM Lite updates. Only a verified pair becomes active."""
import argparse
import base64
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import zipfile

from package_slot import verify
from package_vrom import sha256_of

PARTS = ("vendor.img", "system.img")
BLOCK = 256 * 1024
NAMES = {"arm64-v8a": "AVM-Lite", "x86_64": "AVM-Lite-x86_64"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def index_for(archive, abi):
    verify(archive, PARTS, abi)
    result = dict(version=1, abi=abi, block=BLOCK, sha256=sha256_of(archive), parts={})
    # Preserve the exact ZIP headers, manifest, timestamps and central directory.
    with zipfile.ZipFile(archive) as z, archive.open("rb") as raw:
        manifest = json.loads(z.read("manifest.json"))
        require(manifest["apiLevel"] == 33, "Expected Android 13")
        for part in PARTS:
            info = z.getinfo(part)
            require(info.compress_type == zipfile.ZIP_STORED, "Use the XZ transport input")
            start = raw.tell()
            raw.seek(info.header_offset + 26)
            offset = info.header_offset + 30 + sum(int.from_bytes(raw.read(2), "little") for _ in range(2))
            require(start <= offset <= start + 65536, "Unexpected ZIP layout")
            raw.seek(start)
            prefix = base64.b64encode(raw.read(offset - start)).decode()
            blocks = [hashlib.sha256(raw.read(min(BLOCK, info.file_size - pos))).hexdigest()
                      for pos in range(0, info.file_size, BLOCK)]
            result["parts"][part] = dict(prefix=prefix, offset=offset, size=info.file_size,
                                         digest=manifest["sha256"][part], blocks=blocks)
        result["tail"] = base64.b64encode(raw.read()).decode()
    return result


def compatible(index, abi):
    return (index.get("version") == 1 and index.get("abi") == abi
            and index.get("block") == BLOCK and set(index.get("parts", {})) == set(PARTS))


def publish(archive, abi, out, previous=None):
    index = index_for(archive, abi)
    if previous:
        require(compatible(previous, abi), "Wrong baseline")
    out.mkdir()
    with archive.open("rb") as raw:
        for part, meta in index["parts"].items():
            old = previous["parts"][part] if previous else None
            raw.seek(meta["offset"])
            full = out / (part + ".xz")
            with lzma.open(full, "wb", preset=6) as stream:
                for pos in range(0, meta["size"], BLOCK):
                    stream.write(raw.read(min(BLOCK, meta["size"] - pos)))
            if not old or old["digest"] == meta["digest"]:
                continue
            known = set(old["blocks"])
            delta = out / (part + ".delta.xz")
            with lzma.open(delta, "wb", preset=6) as stream:
                for i, digest in enumerate(meta["blocks"]):
                    if digest not in known:
                        raw.seek(meta["offset"] + i * BLOCK)
                        stream.write(raw.read(min(BLOCK, meta["size"] - i * BLOCK)))
            if delta.stat().st_size < full.stat().st_size:
                meta["base"] = old["digest"]
            else:
                delta.unlink()
    (out / "index.json").write_text(json.dumps(index))


def restore(part, dest, meta, source, old, fetch):
    same = old and old["digest"] == meta["digest"]
    delta = old and meta.get("base") == old["digest"]
    known = {h: i for i, h in enumerate(old["blocks"])} if same or delta else {}
    dest.write(base64.b64decode(meta["prefix"], validate=True))
    require(dest.tell() == meta["offset"], "Invalid partition offset")
    payload = None
    if not same:
        suffix = ".delta.xz" if delta else ".xz"
        payload = lzma.open(fetch(part + suffix), "rb")
    try:
        for i, digest in enumerate(meta["blocks"]):
            length = min(BLOCK, meta["size"] - i * BLOCK)
            if digest in known:
                source.seek(old["offset"] + known[digest] * BLOCK)
                data = source.read(length)
            else:
                require(payload is not None, "Missing update block")
                data = payload.read(length)
            require(len(data) == length and hashlib.sha256(data).hexdigest() == digest,
                    "Bad update block in " + part)
            dest.write(data)
        require(payload is None or not payload.read(1), "Unexpected update data")
    finally:
        if payload:
            payload.close()


def update(root, abi, run, download):
    require(re.fullmatch("[1-9][0-9]*", run), "Invalid run ID")
    root = root / abi
    root.mkdir(parents=True, exist_ok=True)
    archive = root / (NAMES[abi] + ".vrom")
    receipt = root / "current.json"
    old = None
    if receipt.exists() and archive.exists():
        saved = json.loads(receipt.read_text())
        if saved["sha256"] == sha256_of(archive):
            if saved["run"] == run:
                return archive
            old = index_for(archive, abi)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        work = Path(tmp)

        def fetch(name):
            path = work / name
            download(name, path)
            return path

        index = json.loads(fetch("index.json").read_text())
        require(compatible(index, abi), "Incompatible Lite index")
        target = work / archive.name
        if not old:
            with lzma.open(fetch(archive.name + ".xz"), "rb") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
        elif old["sha256"] != index["sha256"]:
            with archive.open("rb") as src, target.open("wb") as dst:
                for part in PARTS:
                    restore(part, dst, index["parts"][part], src, old["parts"][part], fetch)
                dst.write(base64.b64decode(index["tail"], validate=True))
        if target.exists():
            require(sha256_of(target) == index["sha256"], "Reconstructed archive differs")
            verify(target, PARTS, abi)
            target.replace(archive)
        record = work / "current.json"
        record.write_text(json.dumps(dict(run=run, sha256=index["sha256"])))
        record.replace(receipt)
    return archive


def github(args):
    prefix = NAMES[args.abi]
    artifacts = {}
    repo = args.repo
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", repo), "Invalid repository")

    def api(endpoint, dest=None):
        cmd = ["gh", "api", "repos/" + repo + "/actions/" + endpoint]
        if args.ssh:
            remote = ["env", "https_proxy=" + args.proxy, "HTTPS_PROXY=" + args.proxy] if args.proxy else []
            remote.extend(cmd)
            cmd = ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes"]
            if args.identity:
                cmd.extend(["-i", args.identity])
            cmd.extend(["--", args.ssh, shlex.join(remote)])
        for attempt in range(4):
            try:
                if dest:
                    with dest.open("wb") as stream:
                        subprocess.run(cmd, stdout=stream, stderr=subprocess.DEVNULL, check=True)
                    return
                return json.loads(subprocess.check_output(cmd, stderr=subprocess.DEVNULL))
            except subprocess.CalledProcessError:
                if attempt == 3:
                    raise RuntimeError("GitHub request failed for " + endpoint) from None
                time.sleep(2 ** attempt)

    def download(name, path):
        if not artifacts:
            run = api("runs/" + args.run)
            require(run["head_repository"]["full_name"] == repo and run["head_branch"] == "main"
                    and run["path"] in (".github/workflows/rom-lite.yml", ".github/workflows/rom-spike.yml")
                    and run["conclusion"] == "success"
                    and run["event"] == "workflow_dispatch", "Expected a successful main Lite workflow")
            for item in api("runs/" + args.run + "/artifacts?per_page=100")["artifacts"]:
                if not item["expired"] and item["name"].startswith(prefix + "-"):
                    require(item["name"] not in artifacts, "Duplicate artifact")
                    artifacts[item["name"]] = item["id"]
        key = prefix + "-" + ("XZ" if name.endswith(".vrom.xz") else name)
        if key not in artifacts:
            matches = api("runs/" + args.run + "/artifacts?name=" + key)["artifacts"]
            ids = [item["id"] for item in matches if not item["expired"] and item["name"] == key]
            require(len(ids) == 1, "Missing or ambiguous Lite artifact")
            artifacts[key] = ids[0]
        print("Fetching", key, flush=True)
        wrapped = path.parent / "artifact.zip"
        api("artifacts/" + str(artifacts[key]) + "/zip", wrapped)
        with zipfile.ZipFile(wrapped) as z, z.open(name) as src, path.open("wb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
        wrapped.unlink()
    return download


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abi", choices=NAMES, default="x86_64")
    modes = parser.add_subparsers(dest="mode", required=True)
    make = modes.add_parser("publish")
    make.add_argument("--previous", type=Path)
    get = modes.add_parser("fetch")
    get.add_argument("run")
    get.add_argument("--cache", type=Path, default=Path(".sync/lite-cache"))
    get.add_argument("--repo", default=os.getenv("GITHUB_REPOSITORY"))
    get.add_argument("--ssh")
    get.add_argument("--identity")
    get.add_argument("--proxy")
    args = parser.parse_args()
    if args.mode == "publish":
        publish(Path(NAMES[args.abi] + ".vrom"), args.abi, Path("updates"),
                json.loads(args.previous.read_text()) if args.previous else None)
    else:
        if not args.repo:
            args.repo = subprocess.check_output(["git", "remote", "get-url", "origin"], text=True).strip().split("github.com")[-1].lstrip(":/")
            if args.repo.endswith(".git"):
                args.repo = args.repo[:-4]
        print(update(args.cache, args.abi, args.run, github(args)))
