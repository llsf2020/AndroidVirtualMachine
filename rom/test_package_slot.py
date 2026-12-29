"""Exercise the real Slot packer on small ext4 files, without an Android build."""
import argparse
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from lite import OPTIONAL, trim
from package_slot import package, verify
from package_vrom import build, sha256_of


def fixture(products):
    target = products / "fixture"
    target.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        init = root / "system/bin/init"
        init.parent.mkdir(parents=True)
        init.write_bytes(b"AVM test fixture only")
        system = target / "system.img"
        subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-d", root, system, "8M"], check=True)
        vendor = root / "vendor.raw"
        subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", vendor, "8M"], check=True)
        subprocess.run(["img2simg", vendor, target / "vendor.img"], check=True)
        (target / "vendor.sha256").write_text(sha256_of(vendor))
    (target / "ramdisk.img").write_bytes(b"must be omitted")
    return target


class SlotPackageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.products = self.top / "products"
        self.out = self.top / "out"

    def test_lite(self):
        root = self.top / "root/system"
        for name in ("bin/init", "app/keep/keep.apk", *(f"app/{n}/{n}.apk" for n in OPTIONAL)):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(name.encode() * 1000)
        image = self.top / "system.img"
        subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-d", root.parent, image, "8M"], check=True)
        before, after = trim(image)
        self.assertEqual(len(before), 4)
        self.assertEqual(set(after), {"/system/bin/init", "/system/app/keep/keep.apk"})
        self.assertNotIn(b"app/Traceur/Traceur.apk" * 2, image.read_bytes())
        with self.assertRaises(ValueError):
            trim(image)

    def test_round_trip(self):
        src = fixture(self.products)
        package(self.products, self.out, "test", "Test")
        with zipfile.ZipFile(self.out / "test.vrom") as z:
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["supportedAbis"], ["arm64-v8a"])
            self.assertEqual(manifest["apiLevel"], 33)
            self.assertEqual(manifest["sha256"], {"system.img": sha256_of(src / "system.img"),
                                                  "vendor.img": (src / "vendor.sha256").read_text()})
        subprocess.run(["sha256sum", "-c", "test.vrom.sha256"], cwd=self.out, check=True)

    def test_ramdisk_selection(self):
        for part in ("system.img", "ramdisk.img"):
            (self.top / part).write_bytes(b"x")
        for kind in ("vine", "waydroid"):
            archive = build(argparse.Namespace(images=self.top, output=self.top / "test.vrom", name="Test",
                            kind=kind, description="", android_version="13", api_level=33, abis=["arm64-v8a"]))
            with zipfile.ZipFile(archive) as z:
                self.assertEqual("ramdisk.img" in z.namelist(), kind == "vine")

    def test_invalid_inputs(self):
        with self.assertRaisesRegex(ValueError, "found 0"):
            package(self.products, self.out, "test", "Test")
        src = fixture(self.products)
        (src / "system.img").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "raw ext"):
            package(self.products, self.out, "test", "Test")
        self.assertFalse(list(self.out.iterdir()))
        (self.products / "second").mkdir()
        (self.products / "second/system.img").touch()
        with self.assertRaisesRegex(ValueError, "found 2"):
            package(self.products, self.out, "test", "Test")

    def test_bad_digest(self):
        with zipfile.ZipFile(self.top / "bad.vrom", "w") as z:
            z.writestr("manifest.json", json.dumps({"kind": "waydroid", "sha256": {"system.img": "bad"}}))
            z.writestr("system.img", b"test")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            verify(self.top / "bad.vrom", ["system.img"])


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
        fixture(Path(sys.argv[2]))
    else:
        unittest.main()
