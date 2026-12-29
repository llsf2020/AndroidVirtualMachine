"""Repack a verified, rootless AVM test image. Never modify the input."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from package_slot import MACHINES, verify
from package_vrom import build, sha256_of
from size_report import inventory

# No intent handlers, providers, fonts, codecs, drivers or ART files.
OPTIONAL = ("Traceur", "EasterEgg")
PARTS = ("system.img", "vendor.img")


def debug(image, command, write=False):
    result = subprocess.run(["debugfs", *(["-w"] if write else []), "-R", command, image],
                            capture_output=True, check=True, text=True)
    if any(line and not line.startswith("debugfs ") for line in result.stderr.splitlines()):
        raise ValueError(result.stderr[:500])
    return result.stdout


def check(image):
    subprocess.run(["e2fsck", "-fn", image], check=True)


def hashes(image, paths):
    # Export regular files only, to generated names, with no mounts or root.
    with tempfile.TemporaryDirectory() as tmp:
        commands = []
        for index, path in enumerate(paths):
            if any(c in path for c in '\n\r"\\'):
                raise ValueError("Unsupported filename")
            commands.append(f'dump "{path}" {tmp}/{index}\n')
        subprocess.run(["debugfs", image], input="".join(commands), text=True,
                       capture_output=True, check=True)
        return {path: sha256_of(Path(tmp) / str(i)) for i, path in enumerate(paths)}


def resize(*options):
    subprocess.run(["resize2fs", "-f", *options], check=True)


def trim(image):
    check(image)
    before = inventory(image)
    expected = before.copy()
    digests = hashes(image, before)
    if "/system/bin/init" not in before:
        raise ValueError("Not a system-as-root partition")
    stats = debug(image, "stats")
    if "shared_blocks" in stats:
        # ext4 cannot safely release deduplicated blocks directly.
        # The Android image has little spare space. The import engine reads
        # ext4 directly, not the original flash partition or AVB footer.
        resize(image, str(image.stat().st_size // 1024**2 + 256) + "M")
        proc = subprocess.run(["e2fsck", "-fy", "-E", "unshare_blocks", image])
        if proc.returncode not in (0, 1) or "shared_blocks" in debug(image, "stats"):
            raise ValueError("Could not unshare blocks safely")
        check(image)
    size = int(next(line.split()[-1] for line in stats.splitlines() if line.startswith("Block size:")))
    for name in OPTIONAL:
        paths = [f"/system/{prefix}/{name}/{name}.apk" for prefix in
                 ("app", "priv-app", "product/app", "product/priv-app", "system_ext/app", "system_ext/priv-app")]
        path, = [p for p in paths if p in before]
        blocks = [int(x) for x in debug(image, "blocks " + path).split()]
        if not blocks or min(blocks) <= 0 or max(blocks) >= image.stat().st_size // size:
            raise ValueError("Unexpected ext4 block list")
        debug(image, "rm " + path, True)
        # Released data is still present in a raw image. Clear only blocks
        # released by this unlink after checking allocation and link count.
        commands = "".join(f"testb {n}\n" for n in blocks)
        result = subprocess.run(["debugfs", image], input=commands, capture_output=True,
                                text=True, check=True).stdout
        if result.count("not in use") != len(blocks):
            raise ValueError("Refusing to overwrite allocated blocks")
        with image.open("r+b") as stream:
            for n in blocks:
                stream.seek(n * size)
                stream.write(bytes(size))
        print(f"Removed {path}: {expected.pop(path)} logical bytes")
        if inventory(image) != expected:
            raise ValueError("Unexpected inventory change")
        check(image)
    if "shared_blocks" in stats:
        resize("-M", image)
        check(image)
    if inventory(image) != expected or hashes(image, expected) != {k: digests[k] for k in expected}:
        raise ValueError("Retained file changed")
    return before, expected


def pack(images, dest, level, abi="arm64-v8a"):
    if abi not in MACHINES:
        raise ValueError("Unsupported guest ABI")
    arch = "arm64" if abi == "arm64-v8a" else "x86_64"
    name = "AVM Lite" if arch == "arm64" else "AVM Lite x86_64"
    result = build(argparse.Namespace(
        images=images, output=dest, kind="waydroid", name=name,
        android_version="13", api_level=33, abis=[abi],
        description=f"Experimental AVM Lite Android 13 {arch}", compress=level > 0,
        compresslevel=level))
    verify(result, PARTS, abi)
    return result


def main(abi="arm64-v8a"):
    filename = "AVM-Lite.vrom" if abi == "arm64-v8a" else "AVM-Lite-x86_64.vrom"
    src = Path("original")
    out = Path("lite")
    out.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in PARTS:
            shutil.copyfile(src / name, work / name)
        before, after = trim(work / "system.img")
        if sha256_of(src / "vendor.img") != sha256_of(work / "vendor.img"):
            raise ValueError("Vendor changed")
        result = pack(work, out / filename, 9, abi)
        print("AVM Lite bytes", result.stat().st_size)
        with zipfile.ZipFile(result) as z:
            print("Compressed sizes", [(x.filename, x.compress_size) for x in z.infolist()])
        (out / (filename + ".sha256")).write_text(f"{sha256_of(result)}  {filename}\n")
        (out / "removed.json").write_text(json.dumps(sorted(before.keys() - after.keys())))
        # Keep the import format unchanged. XZ is only an outer transport.
        pack(work, Path(filename), 0, abi)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abi", choices=MACHINES, default="arm64-v8a")
    main(**vars(parser.parse_args()))
