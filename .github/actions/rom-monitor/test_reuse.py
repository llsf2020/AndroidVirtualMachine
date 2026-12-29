import hashlib
import io
import tarfile
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import checkpoint
import reuse


class TestReuse(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.env = dict(BUILD="true", TARGET="avm_arm64-userdebug",
                        GITHUB_RUN_ID="81", GITHUB_REPOSITORY="org/test")

    def fake_download(self, args, **kwargs):
        part = args[args.index("-n") + 1].split("-")[1]
        folder = Path(args[-1])
        (folder / f"{part}.img").write_bytes(b"image")
        digest = hashlib.sha256(b"image").hexdigest()
        (folder / f"{part}.sha256").write_text(f"{digest}  {part}.img\n")
        (folder / f"{part}.source").write_text("70 123 avm_arm64\n" + "a"*64 + "  -\n")

    def test_plan(self):
        with patch("reuse.trusted"), patch("reuse.subprocess.run", self.fake_download):
            for part, other in (("vendor", "system"), ("system", "vendor")):
                result = reuse.plan(dict(self.env, **{"REUSE_" + part.upper(): "70"}))
                self.assertEqual(result["partitions"], f'["{other}"]')
                self.assertEqual((result["number"], result["epoch"]), ("70", "123"))
            self.assertEqual(reuse.plan(dict(self.env, REUSE_SYSTEM="70",
                                             REUSE_VENDOR="70"))["partitions"], '["skip"]')
        self.assertEqual(reuse.plan(self.env)["partitions"], '["system", "vendor"]')
        x86 = dict(self.env, TARGET="avm_x86_64-userdebug")
        self.assertEqual(reuse.plan(x86)["partitions"], '["system", "vendor"]')
        with patch("reuse.trusted"), patch("reuse.subprocess.run", self.fake_download):
            with self.assertRaisesRegex(ValueError, "Wrong product"):
                reuse.plan(dict(x86, REUSE_VENDOR="70"))

        def x86_download(args, **kwargs):
            self.fake_download(args, **kwargs)
            for source in Path(args[-1]).glob("*.source"):
                source.write_text(source.read_text().replace("avm_arm64", "avm_x86_64"))

        with patch("reuse.trusted"), patch("reuse.subprocess.run", x86_download):
            result = reuse.plan(dict(x86, REUSE_VENDOR="70"))
            self.assertEqual(result["partitions"], '["system"]')
            self.assertEqual((result["number"], result["epoch"]), ("70", "123"))
            with self.assertRaisesRegex(ValueError, "Wrong product"):
                reuse.plan(dict(self.env, REUSE_VENDOR="70"))
        with self.assertRaises(ValueError):
            reuse.trusted("../other", "org/test")
        with patch("reuse.output", return_value='{"head_repository":{"full_name":"fork/test"}}'):
            with self.assertRaises(ValueError):
                reuse.trusted("70", "org/test")

    def test_wrong_partition(self):
        self.fake_download(["-n", "partition-system-70", str(self.base)])
        with self.assertRaises(ValueError):
            reuse.metadata(self.base, "system", "other")
        (self.base / "system.img").write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            reuse.metadata(self.base, "system", "avm_arm64")

    def test_early_archive(self):
        for name, kind in [("out/x.o", tarfile.REGTYPE), ("../outside", tarfile.REGTYPE),
                           ("out/link", tarfile.SYMTYPE), ("other", tarfile.REGTYPE)]:
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w") as archive:
                item = tarfile.TarInfo(name)
                item.type = kind
                item.size = 1
                item.mtime = 1234
                archive.addfile(item, io.BytesIO(b"x"))
            stream.seek(0)
            if name == "out/x.o":
                checkpoint.unpack(stream, self.base)
                self.assertEqual((self.base / name).read_bytes(), b"x")
                self.assertEqual((self.base / name).stat().st_mtime, 1234)
            else:
                with self.assertRaises(ValueError):
                    checkpoint.unpack(stream, self.base)

    def test_checkpoint(self):
        env = dict.fromkeys(checkpoint.IDENTITY, "same")
        env.update(BUILD_NUMBER="70", BUILD_DATETIME="123")
        src = self.base / "src"
        obj = src / "out/soong/.intermediates/module"
        obj.mkdir(parents=True)
        names = ["a.o", "b.o", "big.a", "unknown", "link.o"]
        for name in names[:-1]:
            (obj / name).write_bytes(b"x" * (4096 if name == "big.a" else 4))
        (obj / "link.o").symlink_to(obj / "a.o")
        (src / "out/.ninja_log").write_text("".join(
            f"1\t2\t3\tout/soong/.intermediates/module/{name}\t4\n" for name in names))
        dest = self.base / "saved"
        checkpoint.save(src, dest, env, 1024)
        target = self.base / "new"
        target.mkdir()
        for key in (*checkpoint.IDENTITY, "BUILD_NUMBER", "BUILD_DATETIME"):
            with self.assertRaises(ValueError):
                checkpoint.restore(target, dest, dict(env, **{key: "changed"}))
        checkpoint.restore(target, dest, env)
        self.assertEqual(sorted(p.name for p in (target / obj.relative_to(src)).iterdir()), ["a.o", "b.o"])


if __name__ == "__main__":
    unittest.main()
