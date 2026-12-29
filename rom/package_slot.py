#!/usr/bin/env python3
"""Stage one Android 13 native test build for the rootless Slot importer."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

from package_vrom import build, sha256_of


MACHINES = {"arm64-v8a": 183, "x86_64": 62}
PRODUCT_ABIS = {"avm_arm64": "arm64-v8a", "redroid_arm64_only": "arm64-v8a",
                "avm_x86_64": "x86_64"}


def check_elf(path, abi):
    with path.open("rb") as source:
        header = source.read(20)
    if (len(header) != 20 or header[:6] != b"\x7fELF\x02\x01"
            or int.from_bytes(header[18:20], "little") != MACHINES[abi]):
        raise ValueError(f"Guest init does not match {abi}")


def partition(image, work, abi="arm64-v8a", require_native_init=False):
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
        if require_native_init:
            # Never label a foreign-architecture image as a native guest.
            with tempfile.TemporaryDirectory() as tmp:
                init = Path(tmp) / "init"
                subprocess.run(["debugfs", "-R", f'dump /system/bin/init "{init}"', raw],
                               capture_output=True, check=True)
                check_elf(init, abi)


def verify(archive, expected, abi=None):
    with zipfile.ZipFile(archive) as z:
        if sorted(z.namelist()) != sorted(["manifest.json", *expected]):
            raise ValueError("unexpected archive entries")
        manifest = json.loads(z.read("manifest.json"))
        if manifest["kind"] != "waydroid" or set(manifest["sha256"]) != set(expected):
            raise ValueError("invalid rootless manifest")
        if abi is not None and manifest.get("supportedAbis") != [abi]:
            raise ValueError("Guest ABI metadata mismatch")
        for name in expected:
            with z.open(name) as entry:
                digest = hashlib.sha256()
                while chunk := entry.read(1 << 20):
                    digest.update(chunk)
            if digest.hexdigest() != manifest["sha256"][name]:
                raise ValueError(f"checksum mismatch for {name}")


def package(products, output, name, label, abi="arm64-v8a", require_native_init=False):
    if abi not in MACHINES:
        raise ValueError("Unsupported guest ABI")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("invalid output basename")
    systems = list(products.glob("*/system.img"))
    if len(systems) != 1:
        raise ValueError(f"expected one product with system.img, found {len(systems)}")
    if require_native_init and PRODUCT_ABIS.get(systems[0].parent.name) != abi:
        raise ValueError("Product directory does not match guest ABI")
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        work = Path(temp)
        expected = []
        for part in ("system.img", "vendor.img"):
            image = systems[0].with_name(part)
            if part == "vendor.img" and not image.exists():
                continue
            partition(image, work, abi, require_native_init)
            expected.append(part)
        archive = build(argparse.Namespace(
            images=work, output=work / (name + ".vrom"), kind="waydroid",
            name=label, android_version="13", api_level=33, abis=[abi],
            description="AVM experimental build for import testing only", compress=True))
        verify(archive, expected, abi)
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
    parser.add_argument("--abi", choices=MACHINES, default="arm64-v8a")
    parser.add_argument("--require-native-init", action="store_true")
    package(**vars(parser.parse_args()))
