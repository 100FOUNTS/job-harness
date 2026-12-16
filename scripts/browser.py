"""Own the Playwright profile and enforce policy before forwarding form commands."""
from __future__ import annotations

import atexit
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import json
import os
from pathlib import Path
import subprocess
from threading import RLock, Timer
from urllib.parse import urlsplit

import apply
import tracker
import osutil
from common import ROOT, apply_tools_dir, browser_dir, cand_dir, node_env, setting

if os.name == "nt":
    import msvcrt
else:
    import fcntl

IDLE_SECONDS = 600
COMMAND_SECONDS = 30
READ_ONLY = "LinkedIn is read-only. Paste proposed changes yourself on LinkedIn."


def https_url(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or any(c.isspace() or c == "\\" for c in url)):
        raise ValueError("Only HTTPS page URLs without credentials are allowed.")
    return parts


def linkedin(host):
    host = host.lower().rstrip(".")
    return host == "linkedin.com" or host.endswith(".linkedin.com")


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
            folder = screenshot_folder(slug, tracked_job(slug, key)) if key is not None else None
            session = self.sessions.get(slug)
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
                if linkedin(site[1]):
                    raise ValueError(READ_ONLY)
                if command == "upload":
                    params["path"] = str(upload_path(slug, params["path"]))
                if command == "submit":
                    return self.submit(slug, session, current, site, **params)
                return self.send(slug, session, command, expected_url=current, **params)
            finally:
                if self.sessions.get(slug) is session:
                    self.touch(slug, session)

    def submit(self, slug, session, current, site, key, id):
        if session.key != key or session.site != site:
            raise ValueError("Open the application site with this job key before submitting.")
        row = tracked_job(slug, key)
        ok, why = apply.can_submit(slug)
        if not ok:
            raise ValueError(f"Submit refused: {why}")
        token = os.environ.get("JOB_SUBMIT_PERMIT", "")
        if not apply.check_permit(slug, token):
            raise ValueError("Submit refused: a valid, unused send permit is required.")
        if row.get("submitted") or row["status"] not in tracker.PENDING or row.get("browser_submission_uncertain"):
            raise ValueError("Submit refused: this job cannot be sent again. Check the tracker and employer site.")
        q = tracker.quota(slug, row.get("platform"))
        if min(q.values()) <= 0:
            raise ValueError(f"Submit refused: limit reached ({q}).")
        self.send(slug, session, "preflight", id=id, expected_url=current)
        ok, why = apply.can_submit(slug)
        if not ok:
            raise ValueError(f"Submit refused: {why}")
        q = tracker.quota(slug, row.get("platform"))
        if min(q.values()) <= 0:
            raise ValueError(f"Submit refused: limit reached ({q}).")
        if not apply.check_permit(slug, token, consume=True):
            raise ValueError("Submit refused: the send permit expired or was already used.")
        try:
            result = self.send(slug, session, "submit", id=id, expected_url=current)
            if result.get("confirmed") is True:
                tracker.set_status(slug, key, "submitted", by="script", note="Application confirmation shown.")
                return {"status": "submitted", "url": result["url"]}
            reason = "No new application confirmation appeared. Check the employer site before trying again."
        except (RuntimeError, ValueError, OSError, SystemExit) as exc:
            reason = f"Submission could not be verified: {exc}"
        tracker.set_status(slug, key, "manual-review", by="script", reason=reason, note=reason,
                           browser_submission_uncertain=True)
        raise ValueError(reason)


browser = Browser()
atexit.register(browser.close_all)
