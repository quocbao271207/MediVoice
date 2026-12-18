"""Offline tests for the public installer. No credentials or external data required."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "restore.py"
spec = importlib.util.spec_from_file_location("mv_restore", SCRIPT)
restore = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restore)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class RestoreTests(unittest.TestCase):
    def test_release_catalog_is_complete(self):
        data = json.loads((restore.ROOT / "release/manifest.json").read_text("utf8"))
        packed = {name for group in data["groups"] for name in group["files"]}
        sums = dict(line.split("  ")[::-1] for line in
                    (restore.ROOT / "release/SHA256SUMS.txt").read_text("ascii").splitlines())
        files = data["files"]
        self.assertEqual(len(files), len({p.lower() for p in files}))
        self.assertEqual({part[0]: part[2] for group in data["groups"] for part in group["parts"]}, sums)
        for path, (digest, profile) in files.items():
            self.assertIn(profile, restore.PROFILES["all"])
            self.assertIn(digest, data["objects"])
            self.assertTrue(restore.local(path).is_relative_to(restore.ROOT))
        for digest, (size, method, source) in data["objects"].items():
            if method == "git":
                self.assertTrue(restore.matches(restore.local(source), size, digest), source)
            elif method == "pack":
                self.assertIn(source, packed)
                self.assertEqual(files[source][0], digest)
            else:
                self.assertEqual(method, "url")
                self.assertTrue(source.startswith("https://huggingface.co/"))
                self.assertRegex(source, r"/resolve/[0-9a-f]{40}/")
        self.assertEqual(sum(p.startswith("models/") and label in {"models", "sign"}
                             for p, (_, label) in files.items()), 141)
        self.assertEqual(sum(label == "android" for _, label in files.values()), 62)
        self.assertEqual(sum(label == "r4" for _, label in files.values()), 4)

    def test_rejects_paths_outside_checkout(self):
        for path in ["../demo", "/absolute", "C:/outside","models/../../file", ".git/config", "x\\y"]:
            with self.assertRaises(ValueError):
                restore.local(path)

    def test_install_checks_hash_and_keeps_user_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "video"
            with self.assertRaises(OSError):
                restore.install(io.BytesIO(b"bad"), path, 3, sha(b"abc"))
            self.assertFalse(path.exists())
            path.write_bytes(b"private")
            with self.assertRaises(FileExistsError):
                restore.install(io.BytesIO(b"abc"), path, 3, sha(b"abc"))
            self.assertEqual(path.read_bytes(), b"private")

    def test_restore_multivolume_and_ignore_unlisted_members(self):
        data = b"model data"
        for raw in [True, False]:
            with self.subTest(raw=raw), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                cache = root / ".download"
                cache.mkdir()
                payload = io.BytesIO()
                if raw:
                    payload.write(data)
                else:
                    with zipfile.ZipFile(payload, "w") as z:
                        z.writestr("models/sample", data)
                        z.writestr("../unlisted", b"ignored")
                parts = []
                for i, block in enumerate([payload.getvalue()[:4], payload.getvalue()[4:]]):
                    name = f"sample.bin.{i}"
                    (cache / name).write_bytes(block)
                    parts.append([name, len(block), sha(block)])
                objects = {sha(data): [len(data), "pack", "models/sample"]}
                with mock.patch.multiple(restore, ROOT=root, CACHE=cache):
                    restore.download_group({"parts": parts, "raw": raw},
                                           [(sha(data), root / "output")], objects)
                self.assertEqual((root / "output").read_bytes(), data)
                self.assertEqual(set(root.iterdir()), {cache, root / "output"})
                self.assertFalse(list(cache.iterdir()))

    def test_resume_uses_range_and_verifies_entire_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            partial = Path(tmp) / "part"
            partial.write_bytes(b"abc")
            reply = io.BytesIO(b"def")
            reply.status = 206
            reply.url = restore.BASE + "sample"
            reply.headers = {"Content-Range": "bytes 3-5/6"}
            with mock.patch.object(restore.urllib.request, "urlopen", return_value=reply) as opened:
                restore.fetch(reply.url, partial, 6, sha(b"abcdef"))
                self.assertEqual(opened.call_args.args[0].get_header("Range"), "bytes=3-")
            self.assertEqual(partial.read_bytes(), b"abcdef")


if __name__ == "__main__":
    unittest.main()
