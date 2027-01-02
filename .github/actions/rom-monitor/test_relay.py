import os
import json
import sys
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import relay


class RelayTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.dst = root / "new"
        self.src = root / "old"
        self.folder = root / "transfer"
        for src in (self.src, self.dst):
            src.mkdir()
            (src / "build.ninja").write_text(
                "builddir = out\nrule generate\n  command = echo $out >> events && touch $out\n"
                "build out/first: generate\nbuild out/last: generate out/first\n")
        subprocess.run(["ninja", "out/first"], cwd=self.src, check=True)
        (root / "build.log").write_text("[ 99% 396/397] bootstrap\n[ 90% 67676/74415] javac\n")
        self.env = dict.fromkeys(relay.IDENTITY, "fixture")
        self.env["GITHUB_RUN_ID"] = "42"
        out = self.src / "out"
        (out / "large").write_bytes(os.urandom(2300000))
        (out / "large").chmod(0o755)
        (out / "link").symlink_to("large")
        with patch.object(relay, "PART", 1024**2):
            self.sha = relay.save(self.src, self.folder, self.env, 4 * 1024**2)

    def test_real_ninja(self):
        self.assertEqual(len(list(self.folder.glob("part-*"))), 3)
        relay.restore(self.dst, self.folder, self.env, self.sha, 0)
        self.assertTrue((self.dst / "out/link").is_symlink())
        self.assertTrue(os.access(self.dst / "out/large", os.X_OK))
        self.assertEqual((self.dst / "out/link").read_bytes(), (self.src / "out/link").read_bytes())
        subprocess.run(["ninja", "out/last"], cwd=self.dst, check=True)
        self.assertEqual((self.dst / "events").read_text(), "out/last\n")
        self.assertEqual(relay.metrics(self.dst.parent / "build.log")["remaining"], 6739)

    def test_detect_cold_rebuild(self):
        (self.dst / "prior.json").write_text(json.dumps(dict(remaining=6739, total=74415)))
        for total, abort in ((7000, False), (74529, True)):
            log = f"ninja explain: x is dirty\n[ 99% 396/397] bootstrap\n[  0% 1/{total}] compile\n"
            subprocess.run([sys.executable, Path(__file__).with_name("build-log.py"), self.dst],
                           input=log, text=True, check=True, env=dict(os.environ, RELAY="false"))
            self.assertEqual((self.dst / "ineffective").exists(), abort)
            self.assertIn("is dirty", (self.dst / "explain.log").read_text())

    def test_fail_closed(self):
        for key in relay.IDENTITY:
            with self.assertRaises(ValueError):
                relay.restore(self.dst, self.folder, dict(self.env, **{key: "wrong"}), self.sha, 0)
        with self.assertRaises(ValueError):
            relay.restore(self.dst, self.folder, self.env, "invalid", 0)
        (self.folder / "part-0001").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            relay.restore(self.dst, self.folder, self.env, self.sha, 0)
        (self.folder / "part-0001").unlink()
        with self.assertRaises(ValueError):
            relay.restore(self.dst, self.folder, self.env, self.sha, 0)
        self.assertFalse((self.dst / "out").exists())


if __name__ == "__main__":
    unittest.main()
