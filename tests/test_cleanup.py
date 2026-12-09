import io
import os
import unittest.mock
from contextlib import redirect_stdout

from test_core import Base


class TestCleanup(Base):
    def setUp(self):
        super().setUp()
        self.packages = self.tmp / "packages"
        self.day = self.packages / "ana" / "2000-01-01"
        self.day.mkdir(parents=True)
        self.env = unittest.mock.patch.dict(os.environ, {
            "JOB_PACKAGE_DIR": str(self.packages),
            "JOB_DATA_DIR": str(self.tmp / "data"),
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def write(self, relative):
        path = self.day / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("document", encoding="utf-8")
        return path

    def track(self, key, status, **fields):
        from tracker import add, set_status

        add("ana", {"key": key, "platform": "seek"})
        set_status("ana", key, status, **fields)

    def test_retains_sent_packages_summaries_and_interview_prep(self):
        from cleanup import cleanup
        from tracker import OUTCOMES, SENT

        retained = [self.write(name) for name in ("SUMMARY.md", "LISTA.md", "interview.md")]
        for status in sorted(SENT | OUTCOMES):
            cv = self.write(f"{status}/cv.pdf")
            letter = self.write(f"{status}/letter.pdf")
            retained.extend((cv, letter, self.write(f"{status}/extra/notes.md")))
            if status == "applied":
                self.track(status, status, cv=str(cv), letter=str(letter))
            else:
                relative = os.path.relpath(letter, self.tmp)     # same drive on Windows; cleanup resolves it from the cwd
                self.track(status, status, letter=relative)
        self.track("missing-paths", "applied")
        prepared = self.write("prepared/cv.pdf")
        self.track("prepared", "prepared", cv=str(prepared))
        retained.append(self.write("unsent/notes/interview.md"))
        disposable = self.write("unsent/notes/draft.md")

        output = io.StringIO()
        here = os.getcwd()
        os.chdir(self.tmp)
        try:
            with redirect_stdout(output):
                cleanup("ana", 15, False)
        finally:
            os.chdir(here)

        for path in retained:
            self.assertTrue(path.is_file(), path)
        self.assertFalse(prepared.parent.exists())
        self.assertFalse(disposable.exists())
        self.assertIn(f"{len(SENT | OUTCOMES)} sent-application folders kept", output.getvalue())

    def test_dry_run_reports_removal_and_keeps_files(self):
        from cleanup import main

        draft = self.write("draft/cv.pdf")
        interview = self.write("draft/notes/interview.md")
        sent = self.write("sent/cv.pdf")
        self.track("sent", "applied", cv=str(sent.parent / ".." / "sent" / sent.name))
        output = io.StringIO()
        with unittest.mock.patch("sys.argv", ["cleanup", "ana", "--dry"]), redirect_stdout(output):
            main()

        self.assertIn("would remove 1 items", output.getvalue())
        self.assertIn("1 sent-application folders kept", output.getvalue())
        for path in (draft, interview, sent):
            self.assertTrue(path.is_file(), path)
