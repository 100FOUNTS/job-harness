"""Read public Indeed and Jora pages through one isolated Chrome helper per board and run."""
from __future__ import annotations

import atexit
import json
import queue
import random
import re
import sqlite3
import subprocess
import threading
import time
from contextlib import contextmanager, ExitStack, suppress
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode, urlsplit

import board_budget
from seek_browser import available  # noqa: F401  (same local Chrome and Playwright requirements)

PAUSE_SECONDS = (6.0, 10.0)
REQUEST_SECONDS = 90
WINDOWS = {"indeed": {1: 1, 3: 3, 7: 7, 14: 14}, "jora": {1: "24h", 7: "7d", 14: "14d", 30: "30d"}}
INDEED_ID = re.compile(r"[A-Za-z0-9_-]+")
JORA_PATH = re.compile(r"/job/[^/]+-([a-fA-F0-9]{8,64})/?")


class BrowserError(Exception):
    pass


class Blocked(BrowserError):
    pass


class OverBudget(BrowserError):
    pass


def results_url(board: str, search: dict, max_age_days: int) -> str:
    keywords = " ".join(str(search.get("keywords") or "").split())
    if not keywords:
        raise BrowserError("the search has no keywords")
    location = " ".join(str(search.get("location") or "").split())
    try:
        page = max(1, int(search.get("page", 1)))
    except (TypeError, ValueError, OverflowError):
        raise BrowserError("invalid search page") from None
    windows = WINDOWS[board]
    try:
        wanted = int(max_age_days)
    except (TypeError, ValueError, OverflowError):
        wanted = max(windows)
    days = next((days for days in windows if days >= wanted), max(windows))
    if board == "indeed":
        params = {"q": keywords, "l": location, "fromage": windows[days], "sort": "date", "start": (page - 1) * 10}
        return f"https://au.indeed.com/jobs?{urlencode(params)}"
    params = {"q": keywords, "l": location, "a": windows[days], "st": "date", "p": page}
    return f"https://au.jora.com/j?{urlencode(params)}"


def listed_iso(value: str, now: datetime) -> str:
    if re.search(r"\b(?:today|just posted|just now|moments? ago)\b", value, re.I):
        return now.isoformat(timespec="seconds")
    age = re.search(r"\b(\d{1,4})\s*\+?\s*(m(?:inutes?)?|h(?:ours?)?|d(?:ays?)?|w(?:eeks?)?)\s*\+?\s+ago\b", value, re.I)
    if not age:
        return ""
    units = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
    return (now - timedelta(**{units[age[2][0].lower()]: int(age[1])})).isoformat(timespec="seconds")


def jora_url(job_id: str, value: str) -> str:
    try:
        u = urlsplit(value)
    except ValueError:
        return ""
    match = JORA_PATH.fullmatch(u.path)
    if (u.scheme == "https" and u.netloc == "au.jora.com" and match and match[1] == job_id
            and not re.search(r"\s|\\|%(?:2f|5c|00)", u.path, re.I)):
        return f"https://au.jora.com{u.path}"
    return ""


def _spawn(board: str) -> subprocess.Popen:
    import osutil
    from common import ROOT, apply_tools_dir, node_env

    return subprocess.Popen([osutil.node(), str(ROOT / "apply/board_read.js"), board], cwd=ROOT / "apply",
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            env=node_env(apply_tools_dir()))


class Client:
    def __init__(self, board: str, slug: str, *, spawn=None, sleep=None, pause=None):
        self.board, self.slug = board, slug
        self.spawn = spawn or _spawn
        self.sleep = sleep or time.sleep
        self.pause = pause or (lambda: random.uniform(*PAUSE_SECONDS))
        self.proc = None
        self.loaded = False
        self.stopped = ""
        self.blocked = ""
        self.day = date.today()
        self.lock = threading.RLock()

    @staticmethod
    def _read(stream, lines) -> None:
        try:
            for line in iter(stream.readline, b""):
                lines.put(line)
        except (OSError, ValueError):
            pass
        finally:
            lines.put(None)

    def _ask(self, request: dict) -> dict:
        try:
            if self.proc is None:
                self.proc = self.spawn(self.board)
                self.lines = queue.SimpleQueue()
                threading.Thread(target=self._read, args=(self.proc.stdout, self.lines), daemon=True).start()
                atexit.register(self.close)
            self.proc.stdin.write(json.dumps(request).encode() + b"\n")
            self.proc.stdin.flush()
            raw = self.lines.get(timeout=REQUEST_SECONDS)
            if raw is None:
                raise ValueError("helper closed")
            reply = json.loads(raw)
        except queue.Empty as exc:
            self._stop("the browser helper did not answer in time", exc)
        except (OSError, ValueError, RecursionError) as exc:
            self._stop("the browser helper stopped or sent an unreadable answer", exc)
        if not isinstance(reply, dict) or not any(reply.get(k) for k in ("ok", "error", "blocked", "unavailable")):
            self._stop("the browser helper sent an unreadable answer")
        if reply.get("ok"):
            if request["cmd"] == "search":
                ads = reply.get("ads")
                if not isinstance(ads, list) or not all(isinstance(card, dict) for card in ads):
                    self._stop("the results page could not be read")
            elif reply.get("state") not in ("open", "closed", "unknown") or not isinstance(reply.get("adHtml"), str):
                self._stop("the ad page could not be read")
        return reply

    def _stop(self, why: str, cause: Exception = None) -> None:
        self.stopped = why
        self.close()
        raise BrowserError(why) from cause

    def close(self) -> None:
        with self.lock:
            proc, self.proc = self.proc, None
            if proc is None:
                return
            atexit.unregister(self.close)
            try:
                proc.stdin.write(b'{"cmd":"close"}\n')
                proc.stdin.flush()
                proc.wait(timeout=5)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    with suppress(OSError, subprocess.TimeoutExpired):
                        proc.kill()
                        proc.wait(timeout=5)
                except OSError:
                    pass
            finally:
                for stream in (proc.stdin, proc.stdout):
                    with suppress(OSError, ValueError):
                        stream.close()

    def _raise_block(self, reason: str) -> None:
        self.blocked = reason
        self.close()
        raise Blocked(reason)

    def _load(self, request: dict, kind: str) -> dict:
        with self.lock:
            today = date.today()
            if today != self.day:
                self.day, self.blocked = today, ""
            if self.blocked:
                raise Blocked(self.blocked)
            if self.stopped:
                raise BrowserError(self.stopped)
            spent = f"browser {'search' if kind == 'searches' else 'ad page'} budget reached"
            if self.loaded:
                state = board_budget.status(self.board)
                if state["block"]:
                    self._raise_block(state["block"]["reason"])
                if state["unreadable"]:
                    raise OverBudget(state["unreadable"])
                if state["people"].get(self.slug, {}).get(kind, 0) >= board_budget.LIMITS[self.board][kind]:
                    raise OverBudget(spent)
                self.sleep(self.pause())
            try:
                with board_budget.page_lock(self.board):
                    # Also checks for a block met by another process during the pause or lock wait.
                    verdict, why = board_budget.take(self.board, self.slug, kind)
                    if verdict == "blocked":
                        self._raise_block(why)
                    if verdict != "ok":
                        raise OverBudget(why or spent)
                    self.loaded = True
                    reply = self._ask(request)
                    if reply.get("blocked"):
                        reason = str(reply.get("reason") or "blocked")
                        board_budget.record_block(self.board, self.slug, reason)
                        self._raise_block(reason)
            except OSError as exc:
                raise OverBudget("the board's page lock could not be used") from exc
            if reply.get("unavailable"):
                self._stop(str(reply.get("error") or "browser method unavailable"))
            if not reply.get("ok"):
                raise BrowserError(str(reply.get("error") or "the page could not be read"))
            return reply

    def search(self, url: str) -> list[dict]:
        reply = self._load({"cmd": "search", "url": url}, "searches")
        ads = reply["ads"]
        if not ads and not reply.get("empty"):
            raise BrowserError("no job cards found on the results page")
        return ads

    def detail(self, job_id: str, url: str = "") -> str:
        request = {"cmd": "detail", "id": job_id}
        if self.board == "jora":
            url = jora_url(job_id, url)
            if not url:
                return ""
            request["url"] = url
        elif not INDEED_ID.fullmatch(job_id):
            return ""
        reply = self._load(request, "ads")
        return reply["adHtml"] if reply["state"] == "open" else ""


class Source:
    """Per-run source state. Creating the client leaves Chrome closed until a page is requested."""

    def __init__(self, board: str):
        self.board = board
        self.active = ContextVar(f"{board}_browser_run", default=None)

    def start_run(self, slug: str):
        import methods

        enabled = methods.board_backend(slug, self.board) == "browser"
        return self.active.set((Client(self.board, slug), {}) if enabled else None)

    def stop(self, token) -> None:
        try:
            run = self.active.get()
            if run:
                run[0].close()
        finally:
            self.active.reset(token)

    def search(self, search: dict, max_age_days: int) -> list[dict]:
        from applyroute import indeed_search
        from sources import base

        run = self.active.get()
        if not run:
            return [{"_error": f"{self.board}.read browser: disabled"}]
        client, links = run
        try:
            results = results_url(self.board, search, max_age_days)
            cards = client.search(results)
        except Blocked as exc:
            return [{"_error": f"{self.board} {base.label(search)}: {exc}, suspended after challenge"}]
        except BrowserError as exc:
            return [{"_error": f"{self.board} {base.label(search)}: {exc}"}]
        now = datetime.now(timezone.utc)
        items = []
        for card in cards:
            jid = card.get("id", "")
            if self.board == "indeed":
                url = indeed_search(jid, url=results) if INDEED_ID.fullmatch(jid) else ""
            else:
                url = jora_url(jid, card.get("url", ""))
                if url:
                    links[jid] = url
            if url:
                items.append(base.feed_item(
                    self.board, "", jid, key=f"{self.board}:{jid}", source_method="browser", url=url,
                    title=base.plain(escape(card.get("title", ""))), company=base.plain(escape(card.get("company", ""))),
                    location=base.plain(escape(card.get("location", ""))), listed=listed_iso(card.get("listed", ""), now),
                    teaser=base.guarded(escape(card.get("teaser", ""))),
                    bullets=[base.guarded(escape(bullet)) for bullet in card.get("bullets", [])],
                    work_type=base.plain(escape(card.get("work_type", ""))), easy_apply=card.get("easy_apply") is True,
                ))
        return items

    def detail(self, job_id: str) -> str:
        from sources.base import guarded

        run = self.active.get()
        if not run:
            return ""
        client, links = run
        url = ""
        if self.board == "jora":
            url = links.get(job_id) or self._stored_url(client.slug, job_id)
        try:
            return guarded(client.detail(job_id, url))
        except BrowserError:
            return ""

    @staticmethod
    def _stored_url(slug: str, job_id: str) -> str:
        from jobdb import connect

        try:
            with connect(slug, readonly=True) as db:
                row = db.execute("SELECT url FROM jobs WHERE key=?", (f"jora:{job_id}",)).fetchone()
                return (row["url"] or "") if row else ""
        except sqlite3.Error:
            return ""


@contextmanager
def run(slug: str):
    """Configure these opt-in sources and close each helper on exit, even if discovery fails."""
    import sources

    with ExitStack() as cleanup:
        for board in board_budget.BOARDS:
            source = sources.get(board)
            cleanup.callback(source.stop, source.start_run(slug))
        yield
