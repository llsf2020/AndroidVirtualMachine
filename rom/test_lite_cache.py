import json
import lzma
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import zipfile

from lite import pack
from lite_cache import BLOCK, github, publish, update

ABI = "x86_64"


class CacheTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.images = self.root / "images"
        self.images.mkdir()
        self.system = self.images / "system.img"
        self.vendor = self.images / "vendor.img"
        self.a, self.b = os.urandom(BLOCK), os.urandom(BLOCK)
        self.system.write_bytes(self.a + self.b + b"tail")
        self.vendor.write_bytes(b"vendor")
        self.target = self.root / "AVM-Lite-x86_64.vrom"
        self.make("1")
        self.cached = self.get("1")
        self.assertEqual(self.calls, ["index.json", self.target.name + ".xz"])

    def make(self, run, previous=None):
        self.files = self.root / run
        pack(self.images, self.target, 0, ABI)
        publish(self.target, ABI, self.files, previous)
        self.index = json.loads((self.files / "index.json").read_text())
        (self.files / (self.target.name + ".xz")).write_bytes(lzma.compress(self.target.read_bytes()))

    def get(self, run):
        self.calls = []

        def fetch(name, path):
            self.calls.append(name)
            shutil.copyfile(self.files / name, path)

        cached = update(self.root, ABI, run, fetch)
        self.assertEqual(self.target.read_bytes(), cached.read_bytes())
        return cached

    def test_offline_and_repair(self):
        self.get("1")
        self.assertEqual(self.calls, [])
        self.cached.write_bytes(b"bad")
        self.get("1")
        self.assertIn(self.target.name + ".xz", self.calls)

    def test_independent(self):
        self.vendor.write_bytes(b"new")
        self.make("2")
        self.get("2")
        self.assertEqual(self.calls, ["index.json", "vendor.img.xz"])
        self.system.write_bytes(b"replacement")
        self.make("3")
        self.get("3")
        self.assertEqual(self.calls, ["index.json", "system.img.xz"])

    def test_delta_and_rollback(self):
        old = self.cached.read_bytes()
        self.system.write_bytes(self.b + self.a + b"changed")
        self.make("2", self.index)
        delta = self.files / "system.img.delta.xz"
        self.assertEqual(lzma.decompress(delta.read_bytes()), b"changed")
        good = delta.read_bytes()
        delta.write_bytes(lzma.compress(b"broken!"))
        with self.assertRaises(ValueError):
            self.get("2")
        self.assertEqual(self.cached.read_bytes(), old)
        delta.write_bytes(good)
        self.get("2")
        self.assertEqual(self.calls, ["index.json", "system.img.delta.xz"])

    def test_client_and_wrong_base(self):
        self.vendor.write_bytes(b"update")
        self.make("2", self.index)
        args = SimpleNamespace(abi=ABI, run="2", repo="owner/project", ssh=None)
        names = ["index.json", "vendor.img.xz"]
        run = dict(head_repository=dict(full_name=args.repo), head_branch="main",
                   path=".github/workflows/rom-lite.yml", conclusion="success", event="workflow_dispatch")
        artifacts = [dict(name="AVM-Lite-x86_64-" + name, id=i, expired=False)
                     for i, name in enumerate(names)]

        def serve(cmd, stdout, **kwargs):
            i = int(cmd[-1].split("/")[-2])
            with zipfile.ZipFile(stdout, "w") as z:
                z.write(self.files / names[i], names[i])

        replies = [json.dumps(run), json.dumps(dict(artifacts=artifacts))]
        with patch("subprocess.check_output", side_effect=replies), patch("subprocess.run", serve):
            self.index["parts"]["vendor.img"]["base"] = "unrelated"
            (self.files / "index.json").write_text(json.dumps(self.index))
            result = update(self.root, ABI, args.run, github(args))
        self.assertEqual(result.read_bytes(), self.target.read_bytes())

    def test_foreign_index(self):
        self.index["abi"] = "arm64-v8a"
        (self.files / "index.json").write_text(json.dumps(self.index))
        with self.assertRaises(ValueError):
            self.get("2")
        self.assertEqual(self.calls, ["index.json"])


if __name__ == "__main__":
    unittest.main()
