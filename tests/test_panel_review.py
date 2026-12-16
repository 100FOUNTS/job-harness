"""Panel review (roadmap phase 3.3): proposals as diffs, documents and versions, comments, pending questions as forms,
the AI picker, the guided / developer switch and the versioned contract. Temp folders only."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_panel_v3 import PanelBase, Server  # noqa: E402

import gates  # noqa: E402
import mcp_server  # noqa: E402
import panel  # noqa: E402
import panel_review  # noqa: E402
import passphrase  # noqa: E402

PASSWORD = "a passphrase for the review tests"
CV = {"name": "Ana Test", "title": "Engineer", "summary": "Old summary.",
      "skills": [["Modelling", "TUFLOW"]], "experience": [{"role": "Engineer", "org": "Co", "dates": "2020", "bullets": ["Did a thing."]}]}


class ReviewBase(PanelBase):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"JOB_DATA_DIR": str(self.tmp / "data"), "JOB_UPDATE_CHECK": "0", "JOB_HUMAN_SIGN": "go-live"})
        env.start()
        self.addCleanup(env.stop)
        intake = json.loads((self.d / "intake.json").read_text(encoding="utf-8"))
        (self.d / "intake.json").write_text(json.dumps(intake | {"name": "Ana Test"}), encoding="utf-8")
        (self.d / "docs").mkdir()
        (self.d / "docs" / "cv_main.json").write_text(json.dumps(CV), encoding="utf-8")
        secret = passphrase.hash_password(PASSWORD)
        passphrase.atomic_file(passphrase.password_file(), json.dumps(secret).encode())

    def call(self, path, body=None, token=True, lan=False, headers=None):
        """Real HTTP parsing and dispatch without a socket (as tests/test_panel_phase1.py)."""
        out = io.BytesIO()
        method = "POST" if body is not None else "GET"
        payload = json.dumps({"slug": "ana", **body}).encode() if body is not None else b""
        headers = {"Host": "127.0.0.1", "Content-Length": str(len(payload)), **(headers or {})}
        if token:
            headers["X-Panel-Token"] = panel.TOKEN
        if lan and "Cookie" not in headers:
            headers["Cookie"] = f"{panel.COOKIE}={panel.TOKEN}"
        raw = (f"{method} {path} HTTP/1.0\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n").encode() + payload
        sock = Mock()
        sock.makefile.side_effect = [io.BytesIO(raw)]
        sock.sendall.side_effect = out.write
        sock.getsockname.return_value = ("127.0.0.1", 8765)
        with patch.multiple(panel, LAN=lan, REMOTE=False):
            panel.Handler(sock, ("127.0.0.1", 8400), None)
        head, content = out.getvalue().split(b"\r\n\r\n", 1)
        return int(head.split()[1]), json.loads(content) if content.startswith((b"{", b"[")) else content

    def propose(self, kind="intake", **kw):
        if kind == "cv":
            return Path(mcp_server.proposal("ana", "cv-master", {"kind": "master", "key": None, "cv_json": kw["cv"]})["path"]).name
        changes = kw.get("changes", {"preferences": {"city": "Perth"}})
        return Path(mcp_server.propose_merge("ana", kind, changes, kw.get("note", "a note"))["path"]).name

    def comments(self):
        return json.loads((self.d / "comments.json").read_text(encoding="utf-8"))


class ContractTests(ReviewBase):
    def test_contract_names_the_schema_capabilities_and_version(self):
        code, got = self.call("/api/contract")
        self.assertEqual(code, 200)
        self.assertEqual(got["schema"], "job-harness.panel/v1")
        self.assertEqual(got["harness_version"], panel_review.HARNESS_VERSION)
        for capability in ("review-proposals", "comments", "pending-questions", "ai-picker", "agent-mode"):
            self.assertIn(capability, got["capabilities"])


class ProposalTests(ReviewBase):
    def test_proposals_are_listed_newest_first_and_diffed_field_by_field(self):
        first = self.propose("intake")
        second = self.propose("targets", changes={"max_age_days": 9, "exclude_title": ["boss"]})
        os.utime(self.d / "proposals" / first, (1, 1))
        listed = self.call("/api/review?slug=ana")[1]["proposals"]
        self.assertEqual([p["name"] for p in listed], [second, first])
        self.assertEqual([p["kind"] for p in listed], ["targets", "intake"])
        intake = self.call(f"/api/proposal?slug=ana&name={first}")[1]
        self.assertEqual([(f["path"], f["kind"], f["new"]) for f in intake["fields"]], [("preferences.city", "added", "Perth")])
        self.assertEqual(intake["approval_type"], "profile-changes")
        targets = {f["path"]: f for f in self.call(f"/api/proposal?slug=ana&name={second}")[1]["fields"]}
        self.assertEqual((targets["max_age_days"]["old"], targets["max_age_days"]["new"]), (3, 9))
        self.assertIn("boss", targets["exclude_title"]["items_added"])

    def test_cv_proposal_is_a_section_by_section_diff_against_the_master(self):
        new = json.loads(json.dumps(CV))
        new["summary"] = "New summary."
        new["experience"][0]["bullets"].append("Did another thing.")
        got = self.call(f"/api/proposal?slug=ana&name={self.propose('cv', cv=new)}")[1]
        self.assertEqual(got["file"], "docs/cv_main.json")
        self.assertEqual([s["name"] for s in got["sections"]], ["summary", "experience"])
        self.assertIn({"op": "-", "text": "Old summary."}, got["sections"][0]["diff"])
        self.assertIn({"op": "+", "text": "New summary."}, got["sections"][0]["diff"])
        self.assertIn({"op": "+", "text": "• Did another thing."}, got["sections"][1]["diff"])
        self.assertIn("name", got["unchanged"])

    def test_names_that_are_not_proposals_are_refused(self):
        for name in ("../intake.json", "intake.json", "x/y.json", ""):
            self.assertIn(self.call(f"/api/proposal?slug=ana&name={name}")[0], (400, 404))

    def test_approving_intake_writes_the_file_and_requests_an_approval_that_stays_unsigned(self):
        name = self.propose("intake")
        before = json.loads((self.d / "intake.json").read_text(encoding="utf-8"))
        code, got = self.call("/proposal-approve", {"name": name})
        self.assertEqual((code, got["status"]), (200, "applied"))
        after = json.loads((self.d / "intake.json").read_text(encoding="utf-8"))
        self.assertEqual(after, mcp_server.merge_patch(before, {"preferences": {"city": "Perth"}}))
        pending = [g for g in gates.load_all("ana") if g["type"] == "profile-changes"]
        self.assertEqual([(g["status"], g["signed_by"]) for g in pending], [("pending", None)])
        self.assertEqual(list(pending[0]["files"]), ["intake.json"])
        self.assertEqual(self.call(f"/api/proposal?slug=ana&name={name}")[1]["approval"], got["approval"])
        self.assertEqual(self.call("/api/approvals?slug=ana")[1]["pending"], 1)
        self.assertIn("Approved by the person", self.comments()[-1]["text"])
        self.assertEqual(self.call("/proposal-approve", {"name": name})[0], 409)           # not twice

    def test_approving_targets_requests_the_targets_approval(self):
        name = self.propose("targets", changes={"max_age_days": 7})
        self.assertEqual(self.call("/proposal-approve", {"name": name})[0], 200)
        self.assertEqual(json.loads((self.d / "targets.json").read_text(encoding="utf-8"))["max_age_days"], 7)
        self.assertEqual([g["status"] for g in gates.load_all("ana") if g["type"] == "targets"], ["pending"])

    def test_approving_is_for_the_computer_itself(self):
        name = self.propose("intake")
        self.assertEqual(self.call("/proposal-approve", {"name": name}, lan=True)[0], 403)
        self.assertEqual(self.call("/proposal-approve", {"name": name}, token=False)[0], 403)
        self.assertEqual(self.call("/proposal-approve", {"name": name}, headers={"X-Forwarded-For": "1.2.3.4"})[0], 403)
        self.assertFalse((self.d / "comments.json").exists())

    def test_a_change_that_breaks_go_live_needs_confirmation(self):
        gid = gates.request("ana", "go-live", ["intake.json"], "t")
        gates.sign_with_passphrase("ana", gid, PASSWORD, "panel")
        name = self.propose("intake")
        original = (self.d / "intake.json").read_bytes()
        self.assertTrue(self.call(f"/api/proposal?slug=ana&name={name}")[1]["breaks_go_live"])
        code, got = self.call("/proposal-approve", {"name": name})
        self.assertEqual((code, got["reason"]), (409, "seal"))
        self.assertEqual((self.d / "intake.json").read_bytes(), original)
        self.assertEqual(self.call("/proposal-approve", {"name": name, "confirm_seal": True})[0], 200)
        self.assertFalse(gates.valid_approval("ana", "go-live")[0])

    def test_a_change_that_would_remove_the_name_is_refused(self):
        name = self.propose("intake", changes={"name": None})
        self.assertEqual(self.call("/proposal-approve", {"name": name})[0], 400)
        self.assertEqual(gates.load_all("ana"), [])

    def test_cv_approval_only_marks_the_proposal_and_tells_the_agent(self):
        name = self.propose("cv", cv=CV | {"summary": "Better."})
        master = (self.d / "docs" / "cv_main.json").read_bytes()
        self.assertEqual(self.call("/proposal-approve", {"name": name})[1]["status"], "accepted")
        self.assertEqual((self.d / "docs" / "cv_main.json").read_bytes(), master)
        self.assertEqual(gates.load_all("ana"), [])
        self.assertEqual(json.loads((self.d / "proposals" / name).read_text(encoding="utf-8"))["status"], "accepted")
        got = mcp_server.read_comments("ana", f"proposals/{name}")
        self.assertEqual((len(got), got[0]["anchor"]), (1, "proposal"))

    def test_ask_for_changes_needs_a_comment_and_the_agent_reads_it(self):
        name = self.propose("intake")
        for body in ({"name": name}, {"name": name, "text": "   "}):
            self.assertEqual(self.call("/proposal-changes", body)[0], 400)
        self.assertFalse((self.d / "comments.json").exists())
        self.assertEqual(self.call("/proposal-changes", {"name": name, "text": "Use Fremantle, not Perth."})[0], 200)
        self.assertEqual(self.call(f"/api/proposal?slug=ana&name={name}")[1]["status"], "changes-requested")
        self.assertEqual(mcp_server.read_comments("ana", f"proposals/{name}")[0]["text"], "Use Fremantle, not Perth.")
        self.assertEqual((self.d / "intake.json").read_bytes(), (self.d / "intake.json").read_bytes())
        self.assertEqual(gates.load_all("ana"), [])
        self.assertEqual(self.call("/proposal-approve", {"name": name})[0], 200)            # changes asked, then approved anyway: allowed


class CommentTests(ReviewBase):
    def test_comment_is_written_in_the_documented_format_and_the_agent_reads_it(self):
        code, got = self.call("/comment", {"target": "docs/cv_main.json", "anchor": "summary", "text": "Use my current title.",
                                           "quote": "Old summary."})
        self.assertEqual(code, 200)
        saved = self.comments()
        self.assertEqual(len(saved), 1)
        entry = saved[0]
        self.assertEqual({"id", "target", "anchor", "text", "date", "resolved"} - set(entry), set())
        self.assertEqual((entry["id"], entry["target"], entry["anchor"], entry["resolved"]), ("comment-1", "docs/cv_main.json", "summary", False))
        self.assertRegex(entry["date"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual(mcp_server.read_comments("ana", "docs/cv_main.json"), saved)
        self.assertEqual(mcp_server.read_comments("ana", "docs/other.json"), [])
        self.call("/comment", {"target": "docs/cv_main.json", "anchor": "title", "text": "Second"})
        self.assertEqual([c["id"] for c in self.comments()], ["comment-1", "comment-2"])
        self.assertEqual(got["comment"]["id"], "comment-1")

    def test_resolve_and_reopen(self):
        self.call("/comment", {"target": "docs/cv_main.json", "anchor": "summary", "text": "x"})
        self.assertEqual(self.call("/comment-resolve", {"id": "comment-1"})[0], 200)
        self.assertTrue(self.comments()[0]["resolved"])
        self.assertEqual(self.call("/comment-resolve", {"id": "comment-1", "resolved": False})[0], 200)
        self.assertFalse(self.comments()[0]["resolved"])
        self.assertEqual(self.call("/comment-resolve", {"id": "comment-9"})[0], 409)
        self.assertEqual(self.call("/comment-resolve", {"id": "comment-1", "resolved": "yes"})[0], 400)

    def test_input_is_checked(self):
        ok = {"target": "docs/cv_main.json", "anchor": "summary", "text": "x"}
        for bad in ({"text": "  "}, {"text": "x" * 2001}, {"anchor": "a" * 201}, {"target": "docs/missing.json"},
                    {"target": "intake.json"}, {"target": "docs/../intake.json"}, {"target": "/etc/passwd"}, {"text": 5}):
            with self.subTest(bad=bad):
                self.assertIn(self.call("/comment", ok | bad)[0], (400, 409))
        self.assertFalse((self.d / "comments.json").exists())
        self.assertEqual(self.call("/comment", ok, token=False)[0], 403)

    def test_comments_are_stored_as_text_and_escaped_by_the_page(self):
        self.call("/comment", {"target": "docs/cv_main.json", "anchor": "summary", "text": "<img src=x onerror=alert(1)>"})
        self.assertEqual(self.comments()[0]["text"], "<img src=x onerror=alert(1)>")
        self.assertIn("esc(c.text)", panel.PAGE.read_text(encoding="utf-8"))

    def test_comments_work_from_the_lan_too(self):
        self.assertEqual(self.call("/comment", {"target": "docs/cv_main.json", "anchor": "x", "text": "from my phone"}, lan=True)[0], 200)
        self.assertEqual(self.call("/comment", {"target": "docs/cv_main.json", "anchor": "x", "text": "no cookie"}, lan=True,
                                   headers={"Cookie": ""})[0], 403)

    def test_a_damaged_comments_file_is_not_overwritten(self):
        (self.d / "comments.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.call("/comment", {"target": "docs/cv_main.json", "anchor": "x", "text": "y"})[0], 409)
        self.assertEqual((self.d / "comments.json").read_text(encoding="utf-8"), "{not json")

    def test_open_comments_show_in_the_lists(self):
        self.call("/comment", {"target": "docs/cv_main.json", "anchor": "summary", "text": "x"})
        self.call("/comment", {"target": "docs/cv_main.json", "anchor": "title", "text": "y"})
        self.call("/comment-resolve", {"id": "comment-2"})
        doc = next(d for d in self.call("/api/review?slug=ana")[1]["documents"] if d["target"] == "docs/cv_main.json")
        self.assertEqual(doc["open_comments"], 1)


class DocumentTests(ReviewBase):
    def make_pdf(self, text="First paragraph.\n\nSecond paragraph."):
        master = self.d / "docs" / "master"
        master.mkdir(parents=True, exist_ok=True)
        path = master / "Ana_Test_Resume.pdf"
        path.write_bytes(b"%PDF-1.4 fake")
        return path

    def test_master_and_tailored_documents_are_listed(self):
        self.make_pdf()
        pkg = self.tmp / "pkgs" / "ana" / "2026-12-01"
        (pkg / "acme").mkdir(parents=True)
        (pkg / "acme" / "Ana_Resume.pdf").write_bytes(b"%PDF-1.4")
        (pkg / "items.json").write_text(json.dumps({"items": [{"key": "k", "title": "Engineer", "company": "Acme", "dir": "acme"}]}), encoding="utf-8")
        got = self.call("/api/review?slug=ana")[1]["documents"]
        by = {d["target"]: d for d in got}
        self.assertEqual(by["docs/master/Ana_Test_Resume.pdf"]["group"], "master")
        self.assertEqual(by["docs/cv_main.json"]["group"], "master")
        self.assertEqual(by["packages/2026-12-01/acme/Ana_Resume.pdf"]["title"], "Engineer · Acme")
        doc = self.call("/api/document?slug=ana&target=packages/2026-12-01/acme/Ana_Resume.pdf")[1]
        self.assertEqual(doc["kind"], "pdf")

    def test_a_json_document_gives_paragraphs_a_comment_can_name(self):
        doc = self.call("/api/document?slug=ana&target=docs/cv_main.json")[1]
        anchors = {p["anchor"]: p["text"] for p in doc["paragraphs"]}
        self.assertEqual(anchors["summary"], "Old summary.")
        self.assertEqual(anchors["experience.0.bullets.0"], "Did a thing.")
        self.assertEqual(anchors["skills.0"], "Modelling — TUFLOW")
        self.assertFalse(doc["has_previous"])

    def test_pdf_text_is_split_into_paragraphs_and_a_missing_reader_does_not_break_the_view(self):
        self.make_pdf()
        with patch("facts.extract_text", return_value="First paragraph\nstill first.\n\nSecond paragraph."):
            doc = self.call("/api/document?slug=ana&target=docs/master/Ana_Test_Resume.pdf")[1]
        self.assertEqual([(p["anchor"], p["text"]) for p in doc["paragraphs"]],
                         [("p1", "First paragraph still first."), ("p2", "Second paragraph.")])
        with patch("facts.extract_text", side_effect=RuntimeError("no reader")):
            doc = self.call("/api/document?slug=ana&target=docs/master/Ana_Test_Resume.pdf")[1]
        self.assertEqual((doc["paragraphs"], doc["text_problem"]), ([], "RuntimeError"))

    def test_earlier_versions_are_offered_with_a_diff_against_the_one_before(self):
        cv = self.d / "docs" / "cv_main.json"
        old = self.d / "docs" / "cv_main.101500.json"          # what keep_previous leaves next to the file
        old.write_text(json.dumps(CV | {"summary": "Very old."}), encoding="utf-8")
        os.utime(old, (1, 1))
        cv.write_text(json.dumps(CV | {"summary": "Newest."}), encoding="utf-8")
        listed = next(d for d in self.call("/api/review?slug=ana")[1]["documents"] if d["target"] == "docs/cv_main.json")
        self.assertEqual(listed["versions"], 1)
        self.assertNotIn("docs/cv_main.101500.json", [d["target"] for d in self.call("/api/review?slug=ana")[1]["documents"]])
        doc = self.call("/api/document?slug=ana&target=docs/cv_main.json")[1]
        self.assertEqual([v["id"] for v in doc["versions"]], ["", "cv_main.101500.json"])
        self.assertIn({"op": "-", "text": "summary: Very old."}, doc["diff"])
        self.assertIn({"op": "+", "text": "summary: Newest."}, doc["diff"])
        earlier = self.call("/api/document?slug=ana&target=docs/cv_main.json&version=cv_main.101500.json")[1]
        self.assertEqual(next(p for p in earlier["paragraphs"] if p["anchor"] == "summary")["text"], "Very old.")
        self.assertEqual((earlier["has_previous"], earlier["diff"]), (False, []))
        self.assertEqual(self.call("/api/document?slug=ana&target=docs/cv_main.json&version=../intake.json")[0], 400)

    def test_a_dot_prev_copy_counts_as_a_version(self):
        cv = self.d / "docs" / "cv_main.json"
        (self.d / "docs" / "cv_main.json.prev").write_text(json.dumps(CV), encoding="utf-8")
        self.assertEqual([p.name for p in panel_review.versions(cv)], ["cv_main.json.prev"])
        self.assertEqual(self.call("/api/document?slug=ana&target=docs/cv_main.json")[1]["versions"][1]["id"], "cv_main.json.prev")

    def test_only_documents_are_reachable(self):
        (self.d / "answers.json").write_text("{}", encoding="utf-8")
        for target in ("answers.json", "intake.json", "docs/../intake.json", "../ana/intake.json", "/etc/passwd", "docs/nope.pdf", "",
                       "packages/../../etc/passwd", "docs"):
            with self.subTest(target=target):
                self.assertIn(self.call(f"/api/document?slug=ana&target={target}")[0], (400, 404))
                self.assertIn(self.call(f"/doc?slug=ana&target={target}")[0], (400, 404))

    def test_the_pdf_is_served_to_this_page_only_to_frame(self):
        path = self.make_pdf()
        with Server(panel, False) as server:
            code, headers, body = server.req("GET", "/doc?slug=ana&target=docs/master/Ana_Test_Resume.pdf")
            self.assertEqual((code, body), (200, path.read_bytes()))
            self.assertEqual(headers["Content-Type"], "application/pdf")
            self.assertEqual(headers["X-Frame-Options"], "SAMEORIGIN")
            self.assertEqual(len([k for k in headers if k.lower() == "x-frame-options"]), 1)
            code, headers, _ = server.req("GET", "/api/contract")
            self.assertEqual(headers["X-Frame-Options"], "DENY")


class QuestionTests(ReviewBase):
    def setUp(self):
        super().setUp()
        (self.d / "pending_questions.json").write_text(json.dumps({"questions": [
            {"date": "2026-12-01T09:00:00+08:00", "job": "seek:1", "question": "Notice period?", "options": ["Immediate", "2 weeks"],
             "answered": "Immediate", "source": "rule:safest-option", "status": "to-confirm"},
            {"date": "2026-12-01T09:00:00+08:00", "job": "", "question": "Preferred city", "why": "for ads", "options": [],
             "answered": None, "source": "agent", "status": "to-confirm"}]}), encoding="utf-8")

    def questions(self):
        return json.loads((self.d / "pending_questions.json").read_text(encoding="utf-8"))["questions"]

    def test_questions_come_as_forms_with_their_options(self):
        got = self.call("/api/review?slug=ana")[1]["questions"]
        self.assertEqual([(q["question"], q["options"], q["asked_by"]) for q in got],
                         [("Notice period?", ["Immediate", "2 weeks"], "daily-run"), ("Preferred city", [], "agent")])
        self.assertEqual(got[0]["suggested"], "Immediate")

    def test_answer_goes_through_save_answer_and_the_question_goes_away(self):
        code, got = self.call("/answer", {"question": "Notice period?", "answer": "2 weeks"})
        self.assertEqual((code, got["left"]), (200, 1))
        row = json.loads((self.d / "answers.json").read_text(encoding="utf-8"))["answers"][-1]
        self.assertEqual((row["answer"], row["source"], row["match"]), ("2 weeks", "person via panel", ["notice period?"]))
        self.assertRegex(row["date"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual([q["question"] for q in self.questions()], ["Preferred city"])
        self.assertEqual([q["question"] for q in mcp_server.pending("ana")["questions"]], ["Preferred city"])
        self.assertEqual(self.call("/answer", {"question": "Preferred city", "answer": "Fremantle"})[1]["left"], 0)
        self.assertEqual(self.questions(), [])
        self.assertEqual(self.call("/api/review?slug=ana")[1]["questions"], [])

    def test_same_result_as_the_agents_tool(self):
        mcp_server.save_answer("ana", "Preferred city", "Perth", client="Some Client")
        agent = json.loads((self.d / "answers.json").read_text(encoding="utf-8"))["answers"][-1]
        self.call("/answer", {"question": "Notice period?", "answer": "Immediate"})
        panel_row = json.loads((self.d / "answers.json").read_text(encoding="utf-8"))["answers"][-1]
        self.assertEqual(set(agent), set(panel_row))
        self.assertEqual((agent["source"], panel_row["source"]), ("person via Some Client", "person via panel"))

    def test_an_answer_must_be_one_of_the_options_and_a_gone_question_is_a_conflict(self):
        self.assertEqual(self.call("/answer", {"question": "Notice period?", "answer": "Never"})[0], 400)
        self.assertEqual(self.call("/answer", {"question": "Preferred city", "answer": "  "})[0], 400)
        self.assertEqual(self.call("/answer", {"question": "Unknown?", "answer": "x"})[0], 409)
        self.assertEqual(len(self.questions()), 2)


class AiAndModeTests(ReviewBase):
    def settings(self):
        return json.loads((self.tmp / "data" / "settings.json").read_text(encoding="utf-8"))

    def test_pick_saves_and_reports_level_command_and_registration(self):
        (self.tmp / "data").mkdir()
        (self.tmp / "data" / "settings.json").write_text('{"env": {"JOB_X": "1"}, "agent_mode": "guided"}', encoding="utf-8")
        self.assertEqual(self.call("/ai-app", {"app": "codex-cli"})[0], 200)
        self.assertEqual(self.settings(), {"env": {"JOB_X": "1"}, "agent_mode": "guided", "ai_app": "codex-cli"})
        state = {"installed": True, "registered": False, "command_exists": False, "signed_in": "yes", "known": True}
        with patch.object(panel_review, "registration", return_value=state) as reg:
            got = self.call("/api/ai?slug=ana")[1]
        reg.assert_called_once_with("codex")
        self.assertEqual((got["ai_app"], got["selected"]["level"], got["selected"]["command"]),
                         ("codex-cli", "full", "job mcp register --app codex"))
        self.assertEqual(got["registration"], state)
        levels = {a["id"]: a["level"] for a in got["apps"]}
        self.assertEqual(levels, {"claude-desktop": "full", "claude-code": "full", "codex-app": "full", "codex-cli": "full",
                                  "opencode": "compatible", "gemini": "compatible", "cursor": "compatible", "other": "unguarded"})
        self.assertEqual(self.call("/ai-app", {"app": "pi-yolo"})[0], 400)
        self.assertEqual(self.settings()["ai_app"], "codex-cli")

    def test_registration_reads_the_status_line_without_signing_in_or_changing_anything(self):
        line = "codex: installed=yes, registered=no, command exists=no, signed in=unknown"
        with patch("mcp_register.status_line", side_effect=lambda *a: print(line)):
            got = panel_review.registration("codex")
        self.assertEqual(got, {"known": True, "installed": True, "registered": False, "command_exists": False, "signed_in": "unknown"})
        with patch("mcp_register.status_line", side_effect=OSError("boom")):
            self.assertEqual(panel_review.registration("codex"), {"known": False})
        self.assertIsNone(panel_review.registration(None))

    def test_the_picker_works_without_a_choice_and_for_apps_with_no_registration(self):
        got = self.call("/api/ai?slug=ana")[1]
        self.assertEqual((got["ai_app"], got["selected"], got["registration"]), ("", None, None))
        self.call("/ai-app", {"app": "claude-desktop"})
        got = self.call("/api/ai?slug=ana")[1]
        self.assertEqual((got["selected"]["command"], got["registration"]), ("", None))

    def test_the_guide_is_the_apps_markdown_read_only(self):
        got = self.call("/api/guide?slug=ana&app=codex-cli")[1]
        self.assertIn("Support level", got["text"])
        self.assertEqual(self.call("/api/guide?slug=ana&app=other")[0], 400)
        self.assertEqual(self.call("/api/guide?slug=ana&app=../../README")[0], 400)

    def test_unset_mode_shows_as_guided(self):
        got = self.call("/api/ai?slug=ana&registration=0")[1]
        self.assertEqual((got["agent_mode"], got["effective"]), ("unset", "guided"))

    def test_developer_needs_the_passphrase_and_this_computer(self):
        (self.tmp / "data").mkdir()
        (self.tmp / "data" / "settings.json").write_text('{"env": {"JOB_X": "1"}}', encoding="utf-8")
        self.assertEqual(self.call("/agent-mode", {"mode": "developer"})[0], 403)
        self.assertEqual(self.call("/agent-mode", {"mode": "developer", "passphrase": "wrong"})[1]["reason"], "incorrect")
        self.assertNotIn("agent_mode", self.settings())
        self.assertEqual(self.call("/agent-mode", {"mode": "developer", "passphrase": PASSWORD}, lan=True)[0], 403)
        self.assertEqual(self.call("/agent-mode", {"mode": "developer", "passphrase": PASSWORD}, headers={"X-Forwarded-For": "1.1.1.1"})[0], 403)
        self.assertNotIn("agent_mode", self.settings())
        code, got = self.call("/agent-mode", {"mode": "developer", "passphrase": PASSWORD})
        self.assertEqual((code, got["agent_mode"]), (200, "developer"))
        self.assertEqual(self.settings(), {"env": {"JOB_X": "1"}, "agent_mode": "developer"})
        self.assertEqual(mcp_server.agent_mode(), "developer")

    def test_developer_without_a_passphrase_set_is_refused(self):
        passphrase.password_file().unlink()
        self.assertEqual(self.call("/agent-mode", {"mode": "developer", "passphrase": "x"})[1]["reason"], "setup")

    def test_guided_needs_no_passphrase_but_is_local_only(self):
        self.assertEqual(self.call("/agent-mode", {"mode": "guided"}, lan=True)[0], 403)
        self.assertEqual(self.call("/agent-mode", {"mode": "guided"}, token=False)[0], 403)
        code, got = self.call("/agent-mode", {"mode": "guided"})
        self.assertEqual((code, got["agent_mode"], got["effective"]), (200, "guided", "guided"))
        self.assertEqual(self.settings()["agent_mode"], "guided")
        self.assertEqual(mcp_server.agent_mode(), "guided")
        self.assertEqual(self.call("/agent-mode", {"mode": "root"})[0], 400)


class PageTests(unittest.TestCase):
    def script(self):
        return re.search(r"<script>(.*?)</script>", panel.PAGE.read_text(encoding="utf-8"), re.S)[1]

    @unittest.skipUnless(shutil.which("node"), "Node.js is unavailable")
    def test_panel_script_parses(self):
        result = subprocess.run(["node", "--check"], input=self.script(), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_review_view_is_wired_in_and_every_string_has_both_languages(self):
        html = panel.PAGE.read_text(encoding="utf-8")
        self.assertIn('data-view="review"', html)
        self.assertIn('"#revisar": "review"', html)
        for key in ("tab.review", "rv.approve", "rv.changes", "ai.title", "mode.unset", "ai.note.unguarded", "rv.c.save"):
            self.assertRegex(html, rf'"{re.escape(key)}": \["[^"]+", "[^"]+"\]')

    @unittest.skipUnless(shutil.which("node"), "Node.js is unavailable")
    def test_guide_markdown_is_escaped_and_only_https_links_become_links(self):
        src = self.script()
        fn = re.search(r"function mdLite\(src\) \{.*?\n\}\n", src, re.S)[0]
        esc = re.search(r"const esc = .*", src)[0]
        code = esc + fn + """
          const out = mdLite("# Title\\n\\n- one **bold** `code`\\n- [ok](https://example.org/x) [bad](javascript:alert(1))\\n\\n<script>alert(1)</script>");
          console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
        self.assertIn("<h4>Title</h4>", out)
        self.assertIn("<b>bold</b>", out)
        self.assertIn('<a href="https://example.org/x"', out)
        self.assertNotIn("<script>", out)
        self.assertNotIn('href="javascript', out)


if __name__ == "__main__":
    unittest.main()
