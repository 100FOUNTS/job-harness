"""Access policy and migration, entirely local with the candidate template."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import call, patch

from test_core import Base, ROOT

import apply
import discover
import doctor
import gates
import methods
import panel
import passphrase
import run_prepare
import schedule
import state
import tracker

RISK = "riesgo-seek-quick-apply"
PHRASE = "correct horse battery"


class TestMethods(Base):
    def configure(self, value):
        (self.d / "methods.json").write_text(json.dumps(value))

    def seek(self):
        return next(r for r in methods.effective("ana") if r["approval"] == RISK)

    def sign(self, typ=RISK):
        if not passphrase.configured():
            passphrase.atomic_file(passphrase.password_file(), json.dumps(passphrase.hash_password(PHRASE)).encode())
        gid = gates.request("ana", typ, ["intake.json"] if typ == "go-live" else [], "test")
        gates.sign_with_passphrase("ana", gid, PHRASE, "panel")
        return gid

    def reject(self, gid, note):
        """The person's own rejection or revocation (passphrase, as when granting)."""
        if not passphrase.configured():
            passphrase.atomic_file(passphrase.password_file(), json.dumps(passphrase.hash_password(PHRASE)).encode())
        gates.reject("ana", gid, note, passphrase=PHRASE, via="terminal")

    def test_defaults_and_metadata(self):
        rows = methods.effective("ana")
        self.assertEqual({r["platform"] for r in rows if r["risk"] == "ip"},
                         {"seek", "linkedin", "wagov", "dayforce", "ethicaljobs", "gumtree"})   # account-free: on, real risk shown
        for row in rows:
            self.assertEqual(row["enabled"], (row["capability"] == "read" and not row["opt_in"]) or row["id"] == "connector")
            self.assertIn(row["capability"], methods.CAPABILITIES)
            if row["risk"] == "none":
                self.assertTrue(row["permitted"])
            if row["platform"] == "adzuna":
                self.assertTrue(row["needs_account"])
        easy = next(r for r in rows if r["id"] == "easy-apply")
        self.assertTrue(easy["implemented"] and easy["needs_account"])
        self.assertFalse(easy["permitted"])
        self.assertEqual((easy["reason"], easy["risk"]), ("unsigned", "account"))

    def test_workable_connector_methods(self):
        def workable():
            return {r["capability"]: r for r in methods.effective("ana") if r["platform"] == "workable"}

        rows = workable()
        self.assertEqual(set(rows), {"read", "profile", "applications"})
        self.assertEqual(rows["read"]["id"], "api")
        self.assertFalse(rows["read"]["needs_account"])
        for cap in ("profile", "applications"):
            row = rows[cap]
            self.assertEqual(row["id"], "connector")
            self.assertEqual(row["label"], "Jobs by Workable connector (your account)")
            self.assertEqual(row["reason"], "permitted")
            self.assertIsNone(row["approval"])
            self.assertTrue(row["enabled"] and row["permitted"] and row["needs_account"])
        self.configure({"workable": {"profile": False, "applications": "connector"}})
        self.assertFalse(workable()["profile"]["enabled"])
        self.assertTrue(workable()["applications"]["enabled"])

    def test_validation(self):
        for value, error in [({"other": {}}, "platform"), ({"seek": {"read": True}}, "method"),
                             ({"seek": {"read": "quick-apply"}}, "method"), ({"seek": {"foo": False}}, "capability"),
                             ({"seek": []}, "object"), (None, "object")]:
            self.configure(value)
            with self.assertRaisesRegex(SystemExit, error):
                methods.effective("ana")

    def test_risk_human_only_and_revocation(self):
        self.configure({"seek": {"apply": "quick-apply"}})
        with patch.dict(os.environ, JOB_HUMAN_SIGN=""):
            gid = gates.request("ana", RISK, [], "test")
            with self.assertRaisesRegex(SystemExit, "human signature"):
                gates.sign("ana", gid, True, "User approved in chat: yes")
            self.assertFalse(self.seek()["enabled"])
            self.sign()
            latest = self.sign()
            self.assertEqual(self.seek()["reason"], "signed")
            self.configure({"seek": {"apply": False}})
            self.assertFalse(self.seek()["enabled"])
            self.configure({})
            self.reject(latest, "revoke")
            self.assertFalse(self.seek()["enabled"])

    def test_signature_bound_to_person_and_method(self):
        gid = self.sign()
        g = gates.find("ana", gid)
        self.assertTrue(gates.human_signature_ok(g))
        for change in ({"candidate": "bea"}, {"type": "riesgo-linkedin-easy-apply"}):
            self.assertFalse(gates.human_signature_ok(g | change))
        def linkedin():
            return next(r for r in methods.effective("ana") if r["id"] == "easy-apply")
        self.assertFalse(linkedin()["enabled"])
        self.sign("riesgo-linkedin-easy-apply")
        self.assertTrue(linkedin()["enabled"])
        self.configure({"linkedin": {"apply": False}})
        self.assertFalse(linkedin()["enabled"])

    def test_session_defaults_and_personal_opt_in(self):
        def sessions():
            return [r for r in methods.effective("ana") if r["id"] == "session"]

        self.assertEqual({(r["platform"], r["capability"]) for r in sessions()},
                         {(p, c) for p in ("seek", "linkedin", "indeed") for c in ("profile", "alerts")})
        self.configure({"indeed": {"alerts": "session"}})
        for row in sessions():
            self.assertEqual(row["label"], "Your logged-in browser (read-only)")
            self.assertEqual((row["needs_account"], row["permitted"], row["implemented"], row["enabled"]),
                             (True, False, True, False))
            self.assertEqual((row["risk"], row["reason"], row["approval"]),
                             ("account", "unsigned", f"riesgo-{row['platform']}-session"))
        gid = gates.request("ana", "riesgo-indeed-session", [], "test")
        with self.assertRaisesRegex(SystemExit, "human signature"):
            gates.sign("ana", gid, True, "User approved in chat: yes")
        signed = self.sign("riesgo-indeed-session")
        self.assertEqual({r["capability"] for r in sessions() if r["enabled"]}, {"profile", "alerts"})
        self.configure({"indeed": {"alerts": False}})
        self.assertEqual({r["capability"] for r in sessions() if r["enabled"]}, {"profile"})
        self.reject(signed, "withdraw")
        self.assertFalse(any(r["enabled"] for r in sessions()))

    def searches(self):
        searches = [{"platform": p, "keywords": "gis"} for p in ("seek", "linkedin", "wagov")]
        (self.d / "targets.json").write_text(json.dumps({"tracks": [{"id": "gis", "searches": searches}]}))
        with patch("discover.fetch", return_value=[]) as fetch, patch("discover.time.sleep"), redirect_stderr(io.StringIO()) as log:
            discover.discover("ana", 3, dry=True)
        return searches, fetch.call_args_list, log.getvalue()

    def test_disabled_search_never_fetched(self):
        self.configure({"linkedin": {"read": False}, "seek": {"read": "search"}})
        searches, calls, log = self.searches()
        self.assertEqual(calls, [call({**searches[i], "page": 1}, 3) for i in (0, 2)])
        self.assertIn("linkedin.read guest: disabled", log)

    @patch("apply.origin", return_value="terminal")
    def test_previous_release_equivalence_and_seals(self, origin):
        searches, calls, log = self.searches()
        self.assertEqual(calls, [call({**s, "page": 1}, 3) for s in searches])
        self.assertEqual(log, "")
        state.save_state("ana", state.default_state("ana"))
        state.set_mode("ana", "easy")
        # Frozen independently of the migration allowlist, from the previous checkout.
        old_hashes = {
            "scripts/gates.py": "ffaebadd8e74414be4692536c938649a552cf76cd5b23801c86780eef3e6cc43",
            "scripts/apply.py": "e438cad8b2dc400cb607b4f9e578b89b24c8c2614440cac2eaea30f755bddbe2",
            "scripts/browser.py": "5aff7b260e8b31117a93b1eae2d044a4f6f3ce2d6369b6bb4fde4df0d15df1ba",
            "apply/apply_seek.js": "6519939b2db3ce96ad4ea200874a7ea5b2c59a4d4070d0aca8e90f465f76be6c",
            "apply/harness_browser.js": "fd19d5c95d6a190ffbd95dd7df9ebd615763cc9734f9d4c41821fe8c52078cf8",
        }
        current = gates.sha

        def previous(path):
            name = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else ""
            return old_hashes.get(name) or current(path)

        with patch.object(gates, "CODE_FILES", tuple(old_hashes)), patch.object(gates, "sha", previous):
            gid = self.sign("go-live")
            self.assertTrue(gates.valid_approval("ana", "go-live")[0])
        original = gates.find("ana", gid)
        self.assertEqual(original["code"], old_hashes)
        self.assertEqual(self.seek()["reason"], "legacy")
        self.assertEqual(self.searches()[1], calls)
        self.assertIn("seal broken", apply.can_submit("ana")[1])
        self.sign("go-live")
        for config in ({}, {"seek": {"read": False}}, {"linkedin": {"read": False}}):
            self.configure(config)
            self.assertEqual(self.seek()["reason"], "legacy")
            self.assertTrue(apply.can_submit("ana")[0])
        first = gates.request("ana", RISK, [], "first")
        second = gates.request("ana", RISK, [], "second")
        self.assertEqual(gates.find("ana", first)["status"], "superseded")
        self.assertTrue(apply.can_submit("ana")[0])
        old = gates.find("ana", first)
        old["status"] = "rejected"  # previous on-disk format
        gates.write(old)
        self.assertTrue(apply.can_submit("ana")[0])
        self.assertEqual(original, gates.find("ana", gid))
        self.reject(second, "decline")
        self.assertFalse(apply.can_submit("ana")[0])
        self.sign("go-live")
        self.assertFalse(self.seek()["enabled"])

    def test_pre_mac_first_apply_freezes_signature(self):
        gid = gates.request("ana", "go-live", ["intake.json"], "old")
        g = gates.find("ana", gid)
        g.pop("code")
        g.update(status="signed", signed_by={"by": "human", "date": "2025-01-01"})
        gates.write(g)
        self.assertFalse(gates.legacy_file().exists())
        self.assertEqual(apply.apply("ana", True), [])
        self.assertEqual(self.seek()["reason"], "legacy")
        self.assertTrue(gates.legacy_file().exists())
        self.reject(self.sign(), "withdraw")
        self.assertFalse(self.seek()["enabled"])

    def old_human_go_live(self, note):
        gid = gates.request("ana", "go-live", ["intake.json"], note)
        g = gates.find("ana", gid)
        g.pop("code")
        g.update(status="signed", signed_by={"by": "human", "date": "2025-01-01"})
        gates.write(g)
        return gid

    def test_pre_mac_signature_counts_from_the_first_read_only_look(self):
        self.old_human_go_live("old")
        self.assertFalse(gates.legacy_file().exists())
        # job methods / doctor / the panel come first: the person's consent must not show as unsigned until `job apply`.
        self.assertEqual(self.seek()["reason"], "legacy")
        self.assertTrue(gates.legacy_file().exists())
        shown = next(r for r in panel.approvals_data("ana", True)["methods"] if r["approval"] == RISK)
        self.assertEqual(shown["reason"], "legacy")

    def test_signature_forged_after_the_legacy_list_was_frozen_never_counts(self):
        gates.legacy_snapshot()                                         # the first run of this version froze an empty list
        self.old_human_go_live("forged later by an agent")
        self.assertEqual(self.seek()["reason"], "unsigned")
        self.assertFalse(gates.valid_approval("ana", "go-live")[0])

    def test_laura_keeps_seek_through_every_administrative_change(self):
        """A person with SEEK Quick Apply authorised under 0.12.1: nothing but her own decision switches it off."""
        gid = self.old_human_go_live("0.12.1 go-live")
        for step in (lambda: self.configure({}), lambda: self.configure({"linkedin": {"read": False}}),
                     lambda: self.configure({"seek": {"read": "search"}}), lambda: self.sign("go-live"),
                     lambda: gates.request("ana", RISK, [], "first request, nobody decided"),
                     lambda: gates.request("ana", RISK, [], "duplicate request"),
                     lambda: gates.request("ana", "riesgo-linkedin-easy-apply", [], "another method")):
            step()
            self.assertEqual(self.seek()["reason"], "legacy")
        self.assertEqual([g["status"] for g in gates.load_all("ana") if g["type"] == RISK], ["superseded", "pending"])
        self.assertEqual(gates.find("ana", gid)["status"], "signed")
        self.configure({"seek": {"apply": False}})                      # her own explicit setting still wins
        self.assertEqual(self.seek()["reason"], "settings")

    def test_session_signatures_preserve_laura_like_apply_states(self):
        old = self.old_human_go_live("0.12.1 go-live")
        self.sign("riesgo-linkedin-easy-apply")

        def previous_methods():
            return [r for r in methods.effective("ana") if r["id"] != "session"]

        before = previous_methods()
        consent = gates.find("ana", old)
        self.assertEqual(self.seek()["reason"], "legacy")
        self.assertIn(("easy-apply", "signed"), {(r["id"], r["reason"]) for r in before})
        for platform in ("seek", "linkedin", "indeed"):
            self.sign(f"riesgo-{platform}-session")
            self.assertEqual(previous_methods(), before)
        self.assertEqual(gates.find("ana", old), consent)

    def test_rejecting_a_risk_approval_is_human_only_like_granting_it(self):
        """An agent must not be able to switch a person's SEEK consent off by rejecting (or revoking) it."""
        self.old_human_go_live("0.12.1 go-live")
        pending = gates.request("ana", RISK, [], "pending request")
        self.assertEqual(self.seek()["reason"], "legacy")
        passphrase.atomic_file(passphrase.password_file(), json.dumps(passphrase.hash_password(PHRASE)).encode())
        for label, kwargs in {"no passphrase": {}, "wrong passphrase": {"passphrase": "nope", "via": "terminal"},
                              "passphrase but no channel": {"passphrase": PHRASE},
                              "agent channel": {"passphrase": PHRASE, "via": "agent"}}.items():
            with self.subTest(label), self.assertRaises(SystemExit):
                gates.reject("ana", pending, "agent says no", **kwargs)
            self.assertEqual(gates.find("ana", pending)["status"], "pending")
            self.assertEqual(self.seek()["reason"], "legacy")
        # The command line without an interactive terminal (an agent's shell) is refused too.
        run = subprocess.run([sys.executable, str(ROOT / "scripts/gates.py"), "ana", "reject", pending, "--note", "x"],
                             capture_output=True, encoding="utf-8", input="", timeout=60, env=os.environ.copy())   # a closed pipe is never a terminal (NUL can count as one on Windows)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("Only the person", run.stderr)
        self.assertEqual(gates.find("ana", pending)["status"], "pending")
        # A signed risk approval cannot be revoked by an agent either.
        signed = self.sign()
        with self.assertRaises(SystemExit):
            gates.reject("ana", signed, "agent revoke")
        self.assertEqual(gates.find("ana", signed)["status"], "signed")
        self.assertTrue(gates.valid_approval("ana", RISK)[0])
        # The person can: and the record says who and how.
        self.reject(signed, "withdraw consent")
        done = gates.find("ana", signed)
        self.assertEqual((done["status"], done["rejected"]["by"], done["rejected"]["via"]), ("rejected", "human", "terminal"))
        self.assertFalse(self.seek()["enabled"])

    def test_superseded_requests_and_other_approvals_do_not_need_a_passphrase(self):
        first = gates.request("ana", RISK, [], "first")
        gates.request("ana", RISK, [], "second")                       # replaces the first: not a decision by anyone
        self.assertEqual(gates.find("ana", first)["status"], "superseded")
        report = gates.request("ana", "report", ["intake.json"], "report")
        gates.reject("ana", report, "not now", pending_only=True)       # ordinary approvals keep their old behaviour
        self.assertEqual(gates.find("ana", report)["status"], "rejected")

    @patch("apply.origin", return_value="terminal")
    def test_0_12_1_script_runner_schedule_keeps_seek_without_reinstalling(self, origin):
        """launchd ProgramArguments [zsh, run_prepare.sh, slug]: no token, no --scheduled, nothing reinstalled."""
        plist = schedule.plist("ana", 9, 0, "prepare")
        self.assertIn("run_prepare.sh</string><string>ana</string>", plist)
        self.assertNotIn("--scheduled", plist)
        self.assertFalse(apply.schedule_token_path("ana").exists())     # the 0.12.1 install never had a scheduler token
        state.save_state("ana", state.default_state("ana"))
        state.set_mode("ana", "easy")
        old_hashes = {
            "scripts/gates.py": "ffaebadd8e74414be4692536c938649a552cf76cd5b23801c86780eef3e6cc43",
            "scripts/apply.py": "e438cad8b2dc400cb607b4f9e578b89b24c8c2614440cac2eaea30f755bddbe2",
            "scripts/browser.py": "5aff7b260e8b31117a93b1eae2d044a4f6f3ce2d6369b6bb4fde4df0d15df1ba",
            "apply/apply_seek.js": "6519939b2db3ce96ad4ea200874a7ea5b2c59a4d4070d0aca8e90f465f76be6c",
            "apply/harness_browser.js": "fd19d5c95d6a190ffbd95dd7df9ebd615763cc9734f9d4c41821fe8c52078cf8",
        }
        current = gates.sha
        previous = lambda path: old_hashes.get(path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else "") or current(path)
        with patch.object(gates, "CODE_FILES", tuple(old_hashes)), patch.object(gates, "sha", previous):
            self.sign("go-live")                                        # what the person signed under 0.12.1
        self.assertEqual(self.seek()["reason"], "legacy")

        folder = self.tmp / "package"
        folder.mkdir()
        for name in ("cv.pdf", "letter.pdf"):
            (folder / name).write_bytes(b"x")
        for n in (1, 2):
            tracker.add("ana", {"key": f"seek:{n}", "title": "T", "platform": "seek", "company": "C", "url": "u"})
            tracker.set_status("ana", f"seek:{n}", "prepared", cv=str(folder / "cv.pdf"), letter=str(folder / "letter.pdf"))
        seen = []

        def node(args, **kw):                                           # apply_seek.js: asks Python at the click gate
            seen.append(args[6])
            if args[6] == "submit":
                token = kw["env"]["JOB_SUBMIT_PERMIT"]
                ok, why = apply.authorise("ana", "seek", "", token, consume=True)
                outcome = "submitted" if ok else "refused"
            else:
                outcome = "needs-login"                                 # leaves the job prepared, stops the batch
            return subprocess.CompletedProcess(args, 0, json.dumps({"outcome": outcome, "note": ""}), "")

        def scheduled_prepare():
            """run_prepare.prepare() as launchd runs it: only its apply step matters here."""
            def step(out, label, cmd, quiet=False, cwd=None):
                if label == "apply":
                    apply.apply("ana", False)
                return True
            with patch.object(run_prepare, "step", step), patch("apply.apply_routes", return_value={}), \
                    patch("apply.profile_dir", return_value=self.tmp), patch("apply.subprocess.run", side_effect=node), \
                    patch("apply.time.sleep"), redirect_stdout(io.StringIO()):
                run_prepare.prepare("ana", io.StringIO())

        # Right after the update the old go-live's seal is broken: the expected pause, nothing is sent.
        self.assertIn("seal broken", apply.can_submit("ana")[1])
        scheduled_prepare()
        self.assertEqual(seen, ["dry"])
        # One go-live re-approval later, the same script-runner schedule sends again, with no token or reinstall.
        self.sign("go-live")
        scheduled_prepare()
        self.assertEqual(seen, ["dry", "submit", "submit"])
        for sent in tracker.load("ana"):
            self.assertEqual(sent["status"], "submitted")
            self.assertEqual(len(sent["dispatches"]), 1)
        self.assertFalse(apply.schedule_token_path("ana").exists())
        self.assertFalse(apply.run_proof_path("ana").exists())
        self.assertEqual(self.seek()["reason"], "legacy")

    def test_new_go_live_alone_and_dry_run_refused(self):
        state.save_state("ana", state.default_state("ana"))
        state.set_mode("ana", "easy")
        self.sign("go-live")
        self.assertIn(RISK, apply.can_submit("ana")[1])
        with patch("apply.subprocess.run") as runner, self.assertRaisesRegex(SystemExit, RISK):
            apply.apply("ana", True)
        runner.assert_not_called()
        self.sign()
        self.configure({"seek": {"apply": False}})
        self.assertIn("disabled", apply.can_submit("ana")[1])

    def test_read_only_cli_doctor_panel(self):
        self.configure({"wagov": {"read": False}})
        before = set(self.tmp.rglob("*"))
        cmd = [sys.executable, str(ROOT / "bin/job"), "methods", "ana"]
        rows = json.loads(subprocess.check_output(cmd + ["--json"]))
        self.assertIn("disabled", subprocess.check_output(cmd, text=True))
        self.assertEqual(before, set(self.tmp.rglob("*")))
        with patch.object(doctor, "gather", return_value={}), patch.object(sys, "argv", ["doctor", "ana", "--json"]), \
                redirect_stdout(io.StringIO()) as out:
            doctor.main()
        self.assertEqual(rows, json.loads(out.getvalue())["methods"]["ana"])
        self.assertEqual(rows, panel.approvals_data("ana", True)["methods"])
        with patch.object(doctor, "report", return_value=([], [])), redirect_stdout(io.StringIO()) as text:
            doctor.show({"methods": {"ana": rows}})
        self.assertIn("wagov.read search", text.getvalue())
        self.assertIn("disabled — settings", text.getvalue())
        self.configure({"unknown": {}})
        self.assertIn("unknown platform", panel.approvals_data("ana", True)["methods_error"])
        html = (ROOT / "templates/panel.html").read_text(encoding="utf-8")
        for key in ("title", "session", "profile", "alerts", "warning", "request", "enabled", "disabled", "unsigned", "legacy", "settings",
                    "signed", "public", "permitted", "unimplemented", "ip", "account", "none"):
            self.assertRegex(html, rf'"methods\.{key}": \["[^"]+", "[^"]+"\]')

    @unittest.skipUnless(shutil.which("node"), "Node is needed to render the approvals")
    def test_panel_offers_the_passphrase_to_reject_a_risk_request_with_a_broken_seal(self):
        html = (ROOT / "templates/panel.html").read_text(encoding="utf-8")
        translations = html[html.index("const TR ="):html.index("const te =")]
        code = "".join(re.search(rf"^function {name}\(A\) \{{.*?^\}}", html, re.M | re.S)[0]
                       for name in ("methodTable", "approvalSection"))
        risk = {"id": "riesgo-seek-session-1", "type": "riesgo-seek-session", "status": "pending", "seal_ok": False,
                "description": "", "checklist": [], "signed_by": {}}
        other = dict(risk, id="targets-2", type="targets")
        cases = json.dumps([{"approvals": [risk, other], "can_decide": True, "passphrase_set": True, "pending": 2},
                            {"approvals": [risk], "can_decide": True, "passphrase_set": False, "pending": 1}])
        out = json.loads(subprocess.check_output(["node", "-"], input=translations + code + f"""
LANG = 'en'; console.log(JSON.stringify({cases}.map(approvalSection)));
""", encoding="utf-8"))
        forms = [re.findall(r'<form data-approval="([^"]+)">(.*?)</form>', markup, re.S) for markup in out]
        (risk_id, risk_form), (other_id, other_form) = forms[0]
        self.assertEqual((risk_id, other_id), ("riesgo-seek-session-1", "targets-2"))
        self.assertIn('type="password"', risk_form)
        self.assertIn('value="reject"', risk_form)
        self.assertNotIn('value="sign"', risk_form)
        self.assertNotIn('type="password"', other_form)
        self.assertIn('value="reject"', other_form)
        # Without a passphrase the person cannot reject a risk request here: no button that is bound to fail.
        self.assertNotIn('value="reject"', forms[1][0][1])

    @unittest.skipUnless(shutil.which("node"), "Node is needed to render the methods table")
    def test_panel_renders_session_risk_in_both_languages(self):
        html = (ROOT / "templates/panel.html").read_text(encoding="utf-8")
        translations = html[html.index("const TR ="):html.index("const te =")]
        render = re.search(r"^function methodTable\(A\) \{.*?^\}", html, re.M | re.S)[0]
        rows = json.dumps(panel.approvals_data("ana", True))
        rendered = subprocess.check_output(["node", "-"], input=translations + render + f"""
const rows = {rows};
LANG = 'en'; const en = methodTable(rows);
LANG = 'es'; console.log(JSON.stringify([en, methodTable(rows)]));
""", encoding="utf-8")
        en, es = json.loads(rendered)
        for markup, label, capabilities, risk in [
            (en, "Your logged-in browser, read only", ("Check your profile", "Read your saved alerts"),
             "The site may restrict your account"),
            (es, "Tu navegador con tu sesión, solo lectura", ("Revisar tu perfil", "Leer tus alertas guardadas"),
             "El sitio puede restringir tu cuenta"),
        ]:
            for platform, name in (("seek", "SEEK"), ("linkedin", "LinkedIn"), ("indeed", "Indeed")):
                for capability in capabilities:
                    self.assertRegex(markup, rf"<strong>{name}</strong> · {capability}\s*<br><span[^>]*>{re.escape(label)}"
                                             rf"</span></td>\s*<td>{risk}</td>")
                self.assertEqual(markup.count(f'data-risk="riesgo-{platform}-session"'), 1)
        # Plain words only: no internal file names, approval ids or network jargon in the table.
        for markup in (en, es):
            for jargon in ("methods.json", "<code>", ">IP<", "robots.txt", "§9", "API"):
                self.assertNotIn(jargon, markup)
