"""Own the Playwright profile and enforce policy before forwarding form commands."""
from __future__ import annotations

import atexit
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import json
import os
import re
from pathlib import Path
import subprocess
import sys
from threading import RLock, Timer
from urllib.parse import parse_qs, urlsplit

import apply
import indeed_apply
from applyroute import indeed_host, indeed_search, record
import tracker
import osutil
from common import ROOT, apply_tools_dir, browser_dir, cand_dir, node_env, setting

if os.name == "nt":
    import msvcrt
else:
    import fcntl

IDLE_SECONDS = 600
COMMAND_SECONDS = 30
READ_ONLY = "Only tracked LinkedIn Easy Apply forms can be edited. Paste proposed changes yourself on LinkedIn."


def https_url(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or any(c.isspace() or c == "\\" for c in url)):
        raise ValueError("Only HTTPS page URLs without credentials are allowed.")
    return parts


def linkedin(host):
    host = host.lower().rstrip(".")
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def linkedin_job(url, key):
    parts = https_url(url)
    match = re.fullmatch(r"/jobs/view/(?:[\w-]+-)?([0-9]+)/?", parts.path)
    return (parts.hostname in ("www.linkedin.com", "linkedin.com") and parts.port in (None, 443)
            and match and key == "linkedin:" + match[1]
            and parse_qs(parts.query, keep_blank_values=True).get("currentJobId", [match[1]]) == [match[1]])


def package_root(slug):
    root = Path(setting("JOB_PACKAGE_DIR", str(Path.home() / "job-packages"))).expanduser().resolve()
    folder = (root / slug).resolve()
    if folder.parent != root or folder.name != slug:
        raise ValueError("The candidate package folder must stay inside the configured package directory.")
    return folder


def upload_path(slug, path):
    base = cand_dir(slug).resolve()
    file = (base / Path(path).expanduser()).resolve()
    if not any(root in file.parents for root in (base, package_root(slug))) or not file.is_file():
        raise ValueError("Upload must be a regular file inside the candidate or their package folder.")
    return file


def candidate_slug(slug):
    return (slug and slug not in (".", "..") and Path(slug).name == slug and "\\" not in slug
            and cand_dir(slug).is_dir() and not cand_dir(slug).is_symlink())


def tracked_job(slug, key):
    for row in tracker.load(slug):
        if row["key"] == key:
            return row
    raise ValueError(f"Job is not tracked: {key}")


def screenshot_folder(slug, row):
    for field in ("cv", "letter"):
        if row.get(field):
            file = Path(row[field]).expanduser().resolve()
            if package_root(slug) in file.parents:
                return str(file.parent)
    raise ValueError("The tracked job has no document path inside its package folder.")


class Refused(ValueError):
    """The final Python check said no before any click: nothing was sent, so nothing is uncertain."""


class TransportError(RuntimeError):
    """The helper's outcome could not be read."""


class Session:
    def __init__(self, slug, *, fixture_url=None):
        profile = browser_dir(slug)
        profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = profile.resolve().with_name(profile.name + ".harness.lock")
        self.lock = lock.open("a")
        try:
            if os.name == "nt":
                self.lock.seek(0)
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock.close()
            raise ValueError("Could not lock the profile. Another browser session may already own it.") from None
        env = (node_env(apply_tools_dir()) or dict(os.environ))
        env.pop("JOB_SUBMIT_PERMIT", None)
        env.pop("HARNESS_LINKEDIN_PERMITS", None)
        env.pop("HARNESS_LINKEDIN_RUN", None)
        try:
            self.child = subprocess.Popen(
                [osutil.node(), str(ROOT / "apply/harness_browser.js"), str(profile), fixture_url or ""],
                cwd=ROOT / "apply", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                env=env,
            )
        except BaseException:
            self.lock.close()
            raise
        self.io = ThreadPoolExecutor(max_workers=1)
        self.timer = None
        self.key = None
        self.site = None
        self.indeed_key = None
        self.indeed_cv = None

    def exchange(self, data):
        self.child.stdin.write(data)
        self.child.stdin.flush()
        line = self.child.stdout.readline(4 * 1024 * 1024)
        if not line.endswith(b"\n"):
            raise TransportError("Browser helper exited or returned an incomplete response.")
        reply = json.loads(line)
        if not isinstance(reply, dict):
            raise TransportError("Browser helper returned an invalid response.")
        if "error" in reply:
            raise ValueError(reply["error"])
        result = reply.get("result")
        if not isinstance(result, dict):
            raise TransportError("Browser helper returned an invalid result.")
        return result

    def request(self, command, *, timeout=COMMAND_SECONDS, **args):
        packet = json.dumps({"command": command, **args}).encode() + b"\n"
        try:
            return self.io.submit(self.exchange, packet).result(timeout=timeout)
        except TimeoutError:
            raise TransportError("Browser helper timed out. Open a new session.") from None
        except (OSError, KeyError, json.JSONDecodeError, UnicodeError):
            raise TransportError("Browser helper connection failed. Open a new session.") from None

    def stop(self, graceful=True):
        if self.timer:
            self.timer.cancel()
        try:
            if graceful:
                try:
                    self.request("close", timeout=3)
                    self.child.wait(timeout=2)
                except (TransportError, ValueError, subprocess.TimeoutExpired):
                    pass
            if self.child.poll() is None:
                self.child.terminate()
                try:
                    self.child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.child.kill()
                    self.child.wait()
        finally:
            self.io.shutdown(wait=True)
            self.child.stdin.close()
            self.child.stdout.close()
            self.lock.close()


class Browser:
    def __init__(self, *, fixture_url=None, idle_seconds=IDLE_SECONDS):
        self.sessions = {}
        self.lock = RLock()
        self.idle_seconds = idle_seconds
        # Tests may allow one local fixture URL. There is no MCP argument or environment setting for this.
        self.fixture_url = fixture_url

    def site(self, url):
        if self.fixture_url and url == self.fixture_url:
            return ("fixture", "", None)
        parts = https_url(url)
        return (parts.scheme, parts.hostname.lower().rstrip("."), parts.port or 443)

    def expire(self, slug, session, timer):
        with self.lock:
            if self.sessions.get(slug) is session and session.timer is timer:
                self.stop(slug)

    def touch(self, slug, session):
        if session.timer:
            session.timer.cancel()
        timer = Timer(self.idle_seconds, lambda: self.expire(slug, session, timer))
        timer.daemon = True
        session.timer = timer
        timer.start()

    def stop(self, slug, graceful=True):
        session = self.sessions.pop(slug, None)
        if session:
            session.stop(graceful)
        return {"closed": session is not None}

    def close_all(self):
        with self.lock:
            for slug in list(self.sessions):
                self.stop(slug)

    def send(self, slug, session, command, **params):
        try:
            return session.request(command, **params)
        except TransportError:
            self.stop(slug, graceful=False)
            raise

    def open(self, slug, url, key=None):
        with self.lock:
            if slug not in self.sessions and not candidate_slug(slug):
                raise ValueError("Unknown candidate.")
            requested = self.site(url)
            if requested[1] == "smartapply.indeed.com":
                raise ValueError("Use browser_prepare_indeed for tracked Indeed Apply jobs.")
            if indeed_host(requested[1]) and re.fullmatch(r"/viewjob/?", https_url(url).path):
                raise ValueError("Open the Indeed job from a search result.")
            folder = screenshot_folder(slug, tracked_job(slug, key)) if key is not None else None
            session = self.sessions.get(slug)
            if session and isinstance(getattr(session, "indeed_key", None), str):
                raise ValueError("Finish or close the current Indeed application in Chrome first.")
            if session is None:
                session = self.sessions[slug] = Session(slug, fixture_url=self.fixture_url)
            session.key = session.site = None
            try:
                result = self.send(slug, session, "open", url=url, folder=folder)
                actual = self.site(result["url"])
                session.key = key
                session.site = actual if actual == requested else None
                self.touch(slug, session)
                return result
            except Exception:
                self.stop(slug)
                raise

    def action(self, slug, command, **params):
        with self.lock:
            if command == "close":
                return self.stop(slug)
            session = self.sessions.get(slug)
            if session is None:
                raise ValueError("Open a browser session first.")
            try:
                if command == "snapshot":
                    return self.send(slug, session, command)
                current = self.send(slug, session, "location")["url"]
                site = self.site(current)
                if indeed_host(site[1]) or isinstance(getattr(session, "indeed_key", None), str):
                    raise ValueError("Indeed Apply is review-only. Use browser_prepare_indeed.")
                if linkedin(site[1]):
                    if re.search(r"/(?:login|checkpoint|challenge|authwall)\b", https_url(current).path, re.I):
                        raise ValueError("LinkedIn login or verification required. Hand back to the person.")
                    if (session.site != site or not linkedin_job(current, session.key)
                            or tracked_job(slug, session.key).get("platform") != "linkedin"):
                        raise ValueError(READ_ONLY)
                    if command != "submit":
                        params["linkedin_key"] = session.key
                if command == "upload":
                    params["path"] = str(upload_path(slug, params["path"]))
                if command == "submit":
                    return self.submit(slug, session, current, site, **params)
                return self.send(slug, session, command, expected_url=current, **params)
            finally:
                if self.sessions.get(slug) is session and not isinstance(getattr(session, "indeed_key", None), str):
                    self.touch(slug, session)

    def prepare_indeed(self, slug, key):
        with self.lock:
            if not candidate_slug(slug):
                raise ValueError("Unknown candidate.")
            row = tracked_job(slug, key)
            indeed_apply.check(slug, row)
            cv = upload_path(slug, row["cv"]) if row.get("cv") else None
            if not cv or cv.suffix.lower() != ".pdf":
                raise ValueError("Build the tracked job's tailored CV PDF first.")
            session = self.sessions.get(slug)
            if session is not None and session.indeed_key != key:
                raise ValueError("Finish and close the open browser session before preparing another job.")
            try:
                if not session:
                    url = self.fixture_url or indeed_search(key.split(":", 1)[1], row["title"], row.get("url", ""))
                    session = self.sessions[slug] = Session(slug, fixture_url=self.fixture_url)
                    session.indeed_key = key
                    session.indeed_cv = cv
                    screen = self.send(slug, session, "indeed_open", url=url, job=key.split(":", 1)[1], title=row["title"])
                else:
                    if cv != session.indeed_cv:
                        raise ValueError("The tracked CV changed. Review it in Chrome before continuing.")
                    screen = self.send(slug, session, "indeed_state")
                phase = screen["phase"]
                pending = []
                if phase == "entry":
                    phase = self.send(slug, session, "indeed_entry")["phase"]
                    if phase in ("resume", "questions"):
                        return {"status": "in-progress", "step": phase}
                elif phase == "resume":
                    phase = self.send(slug, session, "indeed_resume", path=str(cv))["phase"]
                elif phase == "questions":
                    changes, pending = indeed_apply.plan_answers(slug, screen["elements"])
                    if not pending and not screen["truncated"]:
                        phase = self.send(slug, session, "indeed_continue", expected_url=screen["url"], changes=changes)["phase"]
                        if phase == "questions":
                            return {"status": "in-progress", "step": phase}
                if phase == "advanced":
                    return {"status": "in-progress", "step": "advanced"}
                if phase == "review":
                    row = tracked_job(slug, key)
                    if row.get("submitted") or row["status"] not in tracker.PENDING:
                        return {"status": row["status"], "note": "The tracker changed during Indeed preparation."}
                    if row["status"] != "dry-run" or row.get("method") != indeed_apply.METHOD:
                        tracker.set_status(slug, key, "dry-run", by="script", method=indeed_apply.METHOD, note=indeed_apply.READY)
                    return {"status": "ready", "note": indeed_apply.READY}
                reason = {
                    "challenge": "Indeed requires login or verification. Continue yourself in Chrome.",
                    "external": "Indeed shows an employer-site application. Open it yourself.",
                    "closed": "The Indeed tab is closed. Close the browser session before starting another job.",
                    "stalled": "Indeed did not advance. Check the current step yourself in Chrome.",
                }.get(phase, "Indeed's current step needs your review in Chrome.")
                if phase == "external":
                    record(slug, key, "external")
                if pending:
                    reason = "Indeed has required or prefilled fields that need your approval."
                    for question, options in pending:
                        indeed_apply.answer.ask_person(slug, question, reason, options, job=key)
            except (ValueError, TransportError) as exc:
                reason = f"Indeed preparation stopped. Review in Chrome. {exc}"
                pending = []
            row = tracked_job(slug, key)
            if row.get("submitted") or row["status"] not in tracker.PENDING:
                return {"status": row["status"], "note": "The tracker changed during Indeed preparation."}
            if row["status"] != "manual-review" or row.get("reason") != reason:
                tracker.set_status(slug, key, "manual-review", by="script", reason=reason, note=reason)
            return {"status": "manual-review", "note": reason, "questions": [q for q, _ in pending]}

    def submit(self, slug, session, current, site, key, id):
        if indeed_host(site[1]) or key.startswith("indeed:"):
            raise ValueError("Indeed Apply is review-only. Submit yourself in Chrome.")
        if session.key != key or session.site != site:
            raise ValueError("Open the application site with this job key before submitting.")
        row = tracked_job(slug, key)
        if row.get("platform") == "indeed":
            raise ValueError("Indeed Apply is review-only. Submit yourself in Chrome.")
        easy = linkedin(site[1])
        if easy != (row.get("platform") == "linkedin"):
            raise ValueError("LinkedIn submissions require the tracked Easy Apply page.")
        platform = "linkedin" if easy else "seek"
        scope = {"key": key} if easy else {}
        control = {"id": id, "expected_url": current}
        if easy:
            control["linkedin_key"] = key
        ok, why = apply.can_submit(slug, platform, key)
        if not ok:
            raise ValueError(f"Submit refused: {why}")
        token = os.environ.get("JOB_SUBMIT_PERMIT", "")
        if easy:
            token = json.loads(os.environ.get("HARNESS_LINKEDIN_PERMITS", "{}")).get(key, "")
        if not apply.check_permit(slug, token, **scope):
            raise ValueError("Submit refused: a valid, unused send permit is required.")
        if row.get("submitted") or row["status"] not in tracker.PENDING or row.get("browser_submission_uncertain"):
            raise ValueError("Submit refused: this job cannot be sent again. Check the tracker and employer site.")
        q = tracker.quota(slug, row.get("platform"))
        if min(q.values()) <= 0:
            raise ValueError(f"Submit refused: limit reached ({q}).")
        if easy and row["status"] != "prepared":
            raise ValueError("LinkedIn requires a prepared job.")
        review = self.send(slug, session, "preflight", **control)
        if easy and (review.get("ok") is not True or review.get("challenge") or review.get("captcha")):
            raise ValueError("Easy Apply review blocked. Hand back to the person.")
        if easy and tracked_job(slug, key) != row:
            raise ValueError("The tracked job changed during review.")
        ok, why = apply.can_submit(slug, platform, key)
        if not ok:
            raise ValueError(f"Submit refused: {why}")
        q = tracker.quota(slug, row.get("platform"))
        if min(q.values()) <= 0:
            raise ValueError(f"Submit refused: limit reached ({q}).")
        if easy:
            # The helper spends the permit itself through the same Python check, right before the click.
            if not apply.check_permit(slug, token, **scope):
                raise ValueError("Submit refused: the send permit expired or was already used.")
            control["verify"] = {"python": sys.executable, "slug": slug, "key": key, "permit": token,
                                 "run": os.environ.get("HARNESS_LINKEDIN_RUN", "")}
        elif not apply.check_permit(slug, token, consume=True, **scope):
            raise ValueError("Submit refused: the send permit expired or was already used.")
        try:
            result = self.send(slug, session, "submit", **control)
            if result.get("refused"):
                raise Refused(f"Submit refused: {str(result.get('why') or 'the harness check failed')[:300]}")
            if result.get("confirmed") is True:
                fields = {"note": "Application confirmation shown."}
                if easy:
                    fields.update(method="linkedin-easy-apply", note=result.get("confirmation") or fields["note"])
                tracker.set_status(slug, key, "submitted", by="script", **fields)
                return {"status": "submitted", "url": result["url"]}
            reason = "No new application confirmation appeared. Check the employer site before trying again."
        except Refused:
            raise
        except (RuntimeError, ValueError, OSError, SystemExit) as exc:
            reason = f"Submission could not be verified: {exc}"
        tracker.set_status(slug, key, "manual-review", by="script", reason=reason, note=reason,
                           browser_submission_uncertain=True)
        raise ValueError(reason)


browser = Browser()
atexit.register(browser.close_all)
