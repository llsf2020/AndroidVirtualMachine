#!/usr/bin/env python3
"""Stage one Android 13 arm64 test build for the rootless Slot importer."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

from package_vrom import build, sha256_of


def partition(image, work):
    with image.open("rb") as source:
        sparse = source.read(4) == bytes.fromhex("3aff26ed")
    raw = work / image.name
    if sparse:
        subprocess.run(["simg2img", image, raw], check=True)
    else:
        raw.symlink_to(image.resolve(strict=True))
    with raw.open("rb") as source:
        source.seek(1024 + 56)
        if source.read(2) != b"\x53\xef":
            raise ValueError(f"{image.name} requires a raw ext filesystem")
    if image.name == "system.img":
        # debugfs can return zero even for a missing file.
        result = subprocess.run(["debugfs", "-R", "stat /system/bin/init", raw],
                                capture_output=True, text=True, check=True)
        if not re.search(r"Type:\s+regular\b", result.stdout):
            raise ValueError("system.img lacks /system/bin/init (system-as-root required)")


def verify(archive, expected):
    with zipfile.ZipFile(archive) as z:
        if sorted(z.namelist()) != sorted(["manifest.json", *expected]):
            raise ValueError("unexpected archive entries")
        manifest = json.loads(z.read("manifest.json"))
        if manifest["kind"] != "waydroid" or set(manifest["sha256"]) != set(expected):
            raise ValueError("invalid rootless manifest")
        for name in expected:
            with z.open(name) as entry:
                digest = hashlib.sha256()
                while chunk := entry.read(1 << 20):
                    digest.update(chunk)
            if digest.hexdigest() != manifest["sha256"][name]:
                raise ValueError(f"checksum mismatch for {name}")


def package(products, output, name, label):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("invalid output basename")
    systems = list(products.glob("*/system.img"))
    if len(systems) != 1:
        raise ValueError(f"expected one product with system.img, found {len(systems)}")
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        work = Path(temp)
        expected = []
        for part in ("system.img", "vendor.img"):
            image = systems[0].with_name(part)
            if part == "vendor.img" and not image.exists():
                continue
            partition(image, work)
            expected.append(part)
        archive = build(argparse.Namespace(
            images=work, output=work / (name + ".vrom"), kind="waydroid",
            name=label, android_version="13", api_level=33, abis=["arm64-v8a"],
            description="AVM experimental build for import testing only", compress=True))
        verify(archive, expected)
        checksum = sha256_of(archive)
        archive.replace(output / archive.name)
        (output / (archive.name + ".sha256")).write_text(f"{checksum}  {archive.name}\n")
        print(f"Verified {archive.name} with {', '.join(expected)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("products", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("name")
    parser.add_argument("label")
    package(**vars(parser.parse_args()))
