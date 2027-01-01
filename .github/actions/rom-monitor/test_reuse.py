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

    def test_offline_vendor_system_only(self):
        x86 = dict(self.env, TARGET="avm_x86_64-userdebug")
        descriptor = "70 123 avm_x86_64 " + "a" * 64
        with patch("reuse.trusted") as trusted, patch("reuse.subprocess.run") as run:
            result = reuse.plan(dict(x86, OFFLINE_VENDOR_SOURCE=descriptor))
            self.assertEqual(result["partitions"], '["system"]')
            self.assertEqual((result["number"], result["epoch"], result["revisions"]), ("70", "123", "a" * 64))
            trusted.assert_called_once_with("70", x86["GITHUB_REPOSITORY"])
            run.assert_not_called()  # The expired remote Vendor archive is not downloaded.
            for extra in (dict(REUSE_VENDOR="70"), dict(REUSE_SYSTEM="70"), dict(BUILD="false")):
                with self.assertRaises(ValueError):
                    reuse.plan(dict(x86, OFFLINE_VENDOR_SOURCE=descriptor, **extra))
            for invalid in ("70 123 avm_arm64 " + "a" * 64, "70 123 avm_x86_64 invalid",
                            "0 123 avm_x86_64 " + "a" * 64, descriptor + "\nextra"):
                with self.assertRaises(ValueError):
                    reuse.plan(dict(x86, OFFLINE_VENDOR_SOURCE=invalid))

    def test_monitor_only_compatibility(self):
        # Exact workflow transformation is permitted; neither a build command
        # nor any other source path may change under a reused checkpoint.
        old_workflow = "\n".join(a for a, _ in reuse.WORKFLOW_SHA_PLUMBING)
        new_workflow = old_workflow
        for a, b in reuse.WORKFLOW_SHA_PLUMBING:
            self.assertEqual(new_workflow.count(a), 1)
            new_workflow = new_workflow.replace(a, b)
        changed = "\n".join([reuse.WORKFLOW, ".github/actions/rom-monitor/host-health.sh"])
        with patch("reuse.output", side_effect=[changed, old_workflow, new_workflow]):
            self.assertTrue(reuse.checkpoint_compatible("old", "new"))
        with patch("reuse.output", side_effect=[changed, old_workflow, new_workflow + "\nchanged build command"]):
            self.assertFalse(reuse.checkpoint_compatible("old", "new"))
        with patch("reuse.output", return_value="rom/device/changed.c"):
            self.assertFalse(reuse.checkpoint_compatible("old", "new"))
        with patch("reuse.output", return_value=".github/actions/rom-monitor/tune.py"):
            self.assertFalse(reuse.checkpoint_compatible("old", "new"))
        with patch("reuse.output") as call:
            self.assertTrue(reuse.checkpoint_compatible("same", "same"))
            call.assert_not_called()

    def test_storage_upgrade_compatibility(self):
        old_cache, new_cache = reuse.WORKFLOW_CACHE_LIMIT
        changed = "\n".join((reuse.CHECKPOINT_STORAGE, reuse.WORKFLOW))
        old_blob, new_blob = reuse.CHECKPOINT_STORAGE_UPGRADE
        # Already-updated SHA plumbing must not be applied twice.
        stable = "\n".join(b for _, b in reuse.WORKFLOW_SHA_PLUMBING) + "\n"
        for old, new, expected in (
                (stable + old_cache, stable + new_cache, True),
                (stable + old_cache, stable + new_cache + "\nchange source", False),
                (stable + old_cache, stable + "ccache -M 9000M && ccache -z", False)):
            with patch("reuse.output", side_effect=[changed, old_blob, new_blob, old, new]):
                self.assertEqual(reuse.checkpoint_compatible("old", "new"), expected)
        with patch("reuse.output", side_effect=[changed, old_blob, "unexpected"]):
            self.assertFalse(reuse.checkpoint_compatible("old", "new"))

    def test_checkpoint_prioritizes_expensive_outputs(self):
        env = dict.fromkeys(checkpoint.IDENTITY, "same")
        env.update(BUILD_NUMBER="70", BUILD_DATETIME="123")
        src = self.base / "src"
        obj = src / "out/soong/.intermediates/module"
        obj.mkdir(parents=True)
        for name in ("cheap.o", "expensive.o", "middle.o"):
            (obj / name).write_bytes(b"x" * 16)
        log = src / "out/.ninja_log"
        log.write_text("".join(
            f"0\t{duration}\t3\tout/soong/.intermediates/module/{name}\t4\n"
            for name, duration in (("cheap.o", 2), ("middle.o", 20),
                                   ("expensive.o", 100), ("middle.o", 10))))
        self.assertEqual([p.name for p in checkpoint.completed(src / "out")],
                         ["expensive.o", "middle.o", "cheap.o"])
        dest = self.base / "saved"
        checkpoint.save(src, dest, env, log.stat().st_size + 32)
        stored = dest / obj.relative_to(src)
        # The two most costly completed results survive a constrained budget.
        self.assertEqual(sorted(p.name for p in stored.iterdir()), ["expensive.o", "middle.o"])

    def test_disk_and_free_cache_pair_budget(self):
        g = checkpoint.GIB
        self.assertEqual(checkpoint.BUDGET, 8*g)
        self.assertEqual(checkpoint.EARLY_BUDGET, 4*g)
        self.assertEqual(checkpoint.disk_budget(8*g, 60*g), 8*g)
        self.assertEqual(checkpoint.disk_budget(8*g, 20*g), 4*g)
        self.assertEqual(checkpoint.disk_budget(8*g, 12*g), 0)
        self.assertEqual(checkpoint.pair_budget(8*g, 1*g), 8*g)
        self.assertEqual(checkpoint.pair_budget(8*g, 3*g), 6*g)
        self.assertEqual(checkpoint.pair_budget(8*g, 10*g), 0)
        with patch("checkpoint.shutil.disk_usage") as usage:
            usage.return_value.free = 12*g
            with self.assertRaisesRegex(ValueError, "Insufficient free disk"):
                checkpoint.budget_for(self.base, 8*g)

    def test_resume_uses_verified_source_sha(self):
        env = dict(self.env, GITHUB_SHA="new", RESUME_RUN="70",
                   OFFLINE_VENDOR_SOURCE="70 123 avm_arm64 " + "a" * 64)
        def identity_download(args, **kwargs):
            (Path(args[-1]) / "identity").write_text("70 123\n")
        with patch("reuse.trusted", return_value="old"), \
             patch("reuse.checkpoint_compatible", return_value=True) as compat, \
             patch("reuse.subprocess.run", side_effect=identity_download):
            result = reuse.plan(env)
            self.assertEqual(result["checkpoint_sha"], "old")
            self.assertEqual(result["partitions"], '["system"]')
            compat.assert_called_once_with("old", "new")
        with patch("reuse.trusted", return_value="old"), \
             patch("reuse.checkpoint_compatible", return_value=False):
            with self.assertRaisesRegex(ValueError, "identical build workflow"):
                reuse.plan(env)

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
        unknown = dest / "unexpected"
        unknown.write_text("keep")
        with self.assertRaises(ValueError):
            checkpoint.restore(target, dest, env)
        self.assertEqual(unknown.read_text(), "keep")
        self.assertTrue((dest / "out").exists())
        self.assertFalse((target / "out").exists())
        unknown.unlink()
        checkpoint.restore(target, dest, env)
        self.assertFalse(dest.exists())
        self.assertEqual(sorted(p.name for p in (target / obj.relative_to(src)).iterdir()), ["a.o", "b.o"])
        # A resumed run must be able to save another checkpoint after failure.
        # restore() consumed the old checkpoint, so the destination is reusable.
        checkpoint.save(target, dest, env, 1024)
        self.assertTrue((dest / "state.json").is_file())
        self.assertEqual((dest / "out/soong/.intermediates/module/a.o").read_bytes(), b"x" * 4)


if __name__ == "__main__":
    unittest.main()
