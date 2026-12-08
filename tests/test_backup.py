import io
import os
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import backup
import common
import run_daily


class TestBackup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        paths = {key: self.root / key.lower() for key in ("DATA", "PRIVATE", "BACKUP")}
        paths["CANDIDATES"] = paths["DATA"] / "candidates"
        env = patch.dict(os.environ, {f"JOB_{key}_DIR": str(path) for key, path in paths.items()})
        env.start()
        self.addCleanup(env.stop)
        self.person = paths["CANDIDATES"] / "ana"
        self.person.mkdir(parents=True)
        self.db = self.person / "jobs.db"
        self.db.write_bytes(b"fixture")
        self.folder = paths["BACKUP"]

    def snapshot(self):
        with redirect_stdout(io.StringIO()) as out:
            backup.run()
        return out.getvalue().strip()

    def test_snapshot_unchanged_and_retention(self):
        first = self.snapshot()
        self.assertTrue((self.folder / first).is_file())
        self.assertEqual(self.snapshot(), "unchanged")
        unrelated = self.folder / "unrelated.tar.gz"
        unrelated.touch()
        for size in range(8, 14):
            self.db.write_bytes(b"x" * size)
            self.assertNotEqual(self.snapshot(), "unchanged")
        self.assertEqual(len(backup.archives(self.folder)), 5)
        self.assertFalse((self.folder / first).exists())
        self.assertTrue(unrelated.exists())

    def test_restore_excludes_profiles_and_caches(self):
        for file in (".browser/Default/Cookies", "__pycache__/cached", "test.pyc"):
            path = self.person / file
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        second = common.candidates_dir() / "other"
        second.mkdir()
        name = self.snapshot()
        target = self.root / "restore"
        with redirect_stdout(io.StringIO()):
            backup.restore(name, target)
        self.assertEqual(list((target / "ana").iterdir()), [target / "ana/jobs.db"])
        self.assertEqual((target / "ana/jobs.db").read_bytes(), b"fixture")
        self.assertTrue((target / "other").is_dir())
        for bad in (target, self.person / "restore"):
            with self.assertRaises(ValueError):
                backup.restore(name, bad)

    def test_restore_rejects_unsafe_entries(self):
        name = self.snapshot()
        for member in (tarfile.TarInfo("../escape"), tarfile.TarInfo("/escape"), tarfile.TarInfo("link")):
            if member.name == "link":
                member.type = tarfile.SYMTYPE
                member.linkname = "../escape"
            with self.subTest(member=member.name):
                with tarfile.open(self.folder / name, "w:gz") as archive:
                    archive.addfile(member)
                target = self.root / "restore"
                with self.assertRaises(ValueError):
                    backup.restore(name, target)
                self.assertFalse(target.exists())

    def test_backup_directory_cannot_be_inside_data(self):
        with patch.dict(os.environ, {"JOB_BACKUP_DIR": str(common.data_dir() / "backups")}):
            with self.assertRaises(ValueError):
                self.snapshot()

    def test_browser_migration_is_idempotent(self):
        old = common.data_dir() / ".browser/ana"
        old.mkdir(parents=True)
        (old / "fixture").touch()
        new = common.private_dir() / "browser/ana"
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(common.browser_dir("ana"), new)
            self.assertEqual(common.browser_dir("ana"), new)
        self.assertEqual(len(err.getvalue().splitlines()), 1)
        self.assertFalse(old.exists())
        self.assertTrue((new / "fixture").is_file())

    def test_browser_migration_skips_each_lock(self):
        old = common.data_dir() / ".browser/ana"
        old.mkdir(parents=True)
        for lock in ("SingletonLock", "SingletonSocket", "lockfile"):
            with self.subTest(lock=lock), patch("sys.stderr", new_callable=io.StringIO) as err:
                (old / lock).touch()
                self.assertEqual(common.browser_dir("ana"), old)
                self.assertIn(lock, err.getvalue())
                (old / lock).unlink()
        self.assertFalse((common.private_dir() / "browser/ana").exists())

    def test_daily_runs_backup_first_and_continues_on_failure(self):
        calls = []

        def step(out, label, cmd, **kwargs):
            calls.append(label)
            if label == "backup":
                print("backup failed", file=out)
                return False
            return True

        with patch.object(run_daily, "step", side_effect=step), patch.object(sys, "argv", ["run_daily", "ana"]), \
                patch.dict(os.environ, {"JOB_NO_DELAY": "1"}):
            run_daily.main()
        self.assertEqual(calls[:2], ["backup", "discover"])
        log = next((self.person / "logs").glob("*.log"))
        self.assertIn("backup failed", log.read_text(encoding="utf-8"))


class TestPrepareRunBacksUpFirst(unittest.TestCase):
    def test_scripts_only_daily_run_starts_with_the_backup(self):
        import io
        import run_prepare
        calls = []
        with patch.object(run_prepare, "step", side_effect=lambda out, label, cmd, **k: calls.append(label) or True), \
                patch.object(run_prepare, "mode_of", return_value="dry-run"):
            run_prepare.prepare("ana", io.StringIO())
        self.assertEqual(calls[:2], ["backup", "discover"])

