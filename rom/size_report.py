"""Read ext4 directories without mounting the image or following symlinks."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess


def inventory(image):
    dirs = {2: ""}
    seen = set()
    files = {}
    while dirs:
        commands = "".join(f"ls -p <{inode}>\n" for inode in dirs)
        lines = subprocess.run(["debugfs", image], input=commands, capture_output=True,
                               text=True, check=True).stdout.splitlines()
        following = {}
        parent = None
        for line in lines:
            match = re.search(r"ls -p <(\d+)>", line)
            if match:
                parent = dirs[int(match[1])]
                continue
            if not line.startswith("/"):
                continue
            _, inode, mode, _, _, name, size, _ = line.split("/")
            inode = int(inode)
            if not inode or name in (".", "..") or inode in seen:
                continue
            seen.add(inode)
            path = parent + "/" + name
            if mode.startswith("04"):
                following[inode] = path
            elif mode.startswith("10"):
                files[path] = int(size)
        dirs = following
    if not files:
        raise ValueError(f"No files found in {image}")
    return files


def report(folder, output):
    output.mkdir(exist_ok=True)
    for part in ("system", "vendor"):
        files = inventory(folder / (part + ".img"))
        (output / (part + ".json")).write_text(json.dumps(files, indent=2, sort_keys=True))
        groups = Counter()
        extensions = Counter()
        for name, size in files.items():
            groups["/".join(name.split("/")[:3 if part == "system" else 2])] += size
            extensions[Path(name).suffix] += size
        print(part, len(files), "files, logical size in MiB")
        for category in (groups, extensions, Counter(files)):
            for key, size in category.most_common(30 if category == files else 15):
                print(f"{size / 2**20:8.2f} {key}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report(args.images, args.output)
