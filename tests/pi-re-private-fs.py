#!/usr/bin/env python3
"""Offline checks of pi-re's shared private-file policies; temporary files only."""

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "home-manager/modules/ai/pi-re"))
import private_fs  # noqa: E402
from errors import LabError  # noqa: E402
from private_fs import PrivateFileError  # noqa: E402


def mode(path):
    return stat.S_IMODE(path.lstat().st_mode)


class PrivateFsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        os.chmod(self.root, 0o700)
        self.foreign = self.root / "foreign"
        self.foreign.write_text("unchanged")
        self.foreign.chmod(0o600)

    def assertUnchanged(self):
        self.assertEqual(self.foreign.read_text(), "unchanged")

    def test_errors_are_lab_errors_and_value_errors(self):
        with self.assertRaises(PrivateFileError) as caught:
            private_fs.safe_path("relative")
        self.assertIsInstance(caught.exception, LabError)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertFalse(caught.exception.timeout)

    def test_safe_path_requires_absolute_untraversed_unlinked_components(self):
        self.assertEqual(private_fs.safe_path(str(self.root / "a")), self.root / "a")
        for path in ("relative/file", str(self.root / "a/../b")):
            with self.subTest(path=path), self.assertRaisesRegex(PrivateFileError, "absolute"):
                private_fs.safe_path(path)
        (self.root / "alias").symlink_to(self.root, target_is_directory=True)
        (self.root / "dangling").symlink_to(self.root / "missing")
        for path in (self.root / "alias/child", self.root / "dangling"):
            with self.subTest(path=path), self.assertRaisesRegex(PrivateFileError, "symlinks"):
                private_fs.safe_path(path)

    def test_private_directory_creates_0700_and_refuses_loose_or_linked(self):
        created = private_fs.private_directory(self.root / "new/leaf")
        self.assertEqual(mode(created), 0o700)
        self.assertEqual(private_fs.private_directory(created), created)
        loose = self.root / "loose"
        loose.mkdir(mode=0o700)
        loose.chmod(0o750)
        with self.assertRaisesRegex(PrivateFileError, "private to the caller"):
            private_fs.private_directory(loose)
        self.assertEqual(mode(loose), 0o750)
        (self.root / "link").symlink_to(created, target_is_directory=True)
        with self.assertRaisesRegex(PrivateFileError, "symlinks"):
            private_fs.private_directory(self.root / "link")
        with self.assertRaises(FileExistsError):
            private_fs.private_directory(self.foreign)

    def test_claim_private_directory_tightens_only_owned_directories(self):
        shared = self.root / "shared"
        shared.mkdir(mode=0o755)
        shared.chmod(0o755)
        self.assertEqual(private_fs.claim_private_directory(shared), shared)
        self.assertEqual(mode(shared), 0o700)
        (self.root / "link").symlink_to(shared, target_is_directory=True)
        with self.assertRaisesRegex(PrivateFileError, "symlinks"):
            private_fs.claim_private_directory(self.root / "link")
        with self.assertRaises(FileExistsError):
            private_fs.claim_private_directory(self.foreign)
        self.assertEqual(mode(self.foreign), 0o600)

    def test_open_private_creates_0600_and_rejects_unsafe_entries(self):
        path = self.root / "artifact"
        with private_fs.open_private(path, exclusive=True) as stream:
            stream.write(b"data")
        self.assertEqual(mode(path), 0o600)
        with self.assertRaises(FileExistsError):
            private_fs.open_private(path, exclusive=True)
        with private_fs.open_private(path) as stream:
            self.assertEqual(stream.read(), b"data")
        os.link(self.foreign, self.root / "hardlink")
        with self.assertRaisesRegex(PrivateFileError, "hardlinks"):
            private_fs.open_private(self.root / "hardlink")
        path.chmod(0o640)
        with self.assertRaisesRegex(PrivateFileError, "private"):
            private_fs.open_private(path)
        (self.root / "link").symlink_to(self.foreign)
        with self.assertRaisesRegex(PrivateFileError, "symlinks"):
            private_fs.open_private(self.root / "link")
        self.assertUnchanged()

    def test_create_private_file_is_exclusive_and_keeps_requested_mode(self):
        path = self.root / "config.json"
        private_fs.create_private_file(path, b"{}", 0o400)
        self.assertEqual(mode(path), 0o400)
        with self.assertRaises(FileExistsError):
            private_fs.create_private_file(path, b"replacement")
        self.assertEqual(path.read_bytes(), b"{}")

    def test_private_json_round_trip_is_atomic_private_and_synced(self):
        path = self.root / "lease.json"
        with mock.patch.object(private_fs, "sync_directory") as synced:
            private_fs.write_private_json(path, {"token": "a"})
        synced.assert_called_once_with(self.root)
        self.assertEqual(mode(path), 0o600)
        self.assertEqual(private_fs.read_private_json(path), {"token": "a"})
        private_fs.write_private_json(path, ["any", "json"])
        self.assertEqual(json.loads(path.read_text()), ["any", "json"])
        with mock.patch.object(private_fs.os, "replace", side_effect=OSError("fixture")):
            with self.assertRaises(OSError):
                private_fs.write_private_json(path, {"token": "b"})
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["foreign", "lease.json"])

    def test_private_json_refuses_to_replace_unsafe_targets(self):
        loose = self.root / "loose.json"
        loose.write_text("{}")
        loose.chmod(0o644)
        os.link(self.foreign, self.root / "hardlink.json")
        (self.root / "link.json").symlink_to(self.foreign)
        for name, message in (
            ("loose.json", "private"),
            ("hardlink.json", "hardlinks"),
            ("link.json", "symlinks"),
        ):
            with self.subTest(name=name), self.assertRaisesRegex(PrivateFileError, message):
                private_fs.write_private_json(self.root / name, {"replaced": True})
        self.assertEqual(loose.read_text(), "{}")
        self.assertUnchanged()

    def test_read_private_json_is_bounded_and_object_only(self):
        path = self.root / "metadata.json"
        with self.assertRaisesRegex(PrivateFileError, "Missing"):
            private_fs.read_private_json(path)
        private_fs.create_private_file(path, b"[]")
        with self.assertRaisesRegex(PrivateFileError, "Invalid"):
            private_fs.read_private_json(path)
        path.unlink()
        private_fs.create_private_file(path, json.dumps({"x": "y" * 100}).encode())
        with self.assertRaisesRegex(PrivateFileError, "too large"):
            private_fs.read_private_json(path, limit=64)
        self.assertEqual(private_fs.read_private_json(path, limit=1024)["x"], "y" * 100)
        path.chmod(0o644)
        with self.assertRaisesRegex(PrivateFileError, "private"):
            private_fs.read_private_json(path)

    def test_config_objects_accept_pi_modes_but_not_links(self):
        settings = self.root / "settings.json"
        self.assertEqual(private_fs.read_config_object(settings), {})
        settings.write_text('{"defaultProvider": "x"}')
        settings.chmod(0o644)
        self.assertEqual(private_fs.read_config_object(settings), {"defaultProvider": "x"})
        private_fs.replace_config_object(settings, {"defaultProvider": "y"})
        self.assertEqual(mode(settings), 0o600)
        self.assertEqual(settings.read_text(), '{\n  "defaultProvider": "y"\n}\n')
        settings.write_text("[]")
        with self.assertRaisesRegex(PrivateFileError, "must be an object: settings.json"):
            private_fs.read_config_object(settings)
        settings.write_text("{")
        with self.assertRaisesRegex(PrivateFileError, "Invalid private configuration"):
            private_fs.read_config_object(settings)
        os.link(self.foreign, self.root / "auth.json")
        with self.assertRaisesRegex(PrivateFileError, "single-link"):
            private_fs.read_config_object(self.root / "auth.json")
        with self.assertRaisesRegex(PrivateFileError, "single-link"):
            private_fs.replace_config_object(self.root / "auth.json", {})
        self.assertUnchanged()

    def test_check_private_entry_distinguishes_absent_and_kinds(self):
        self.assertFalse(private_fs.check_private_entry(self.root / "absent"))
        self.assertTrue(private_fs.check_private_entry(self.foreign))
        self.assertTrue(private_fs.check_private_entry(self.root, directory=True))
        with self.assertRaises(PrivateFileError):
            private_fs.check_private_entry(self.root)


if __name__ == "__main__":
    unittest.main(verbosity=2)
