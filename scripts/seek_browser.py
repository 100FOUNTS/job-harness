"""Client for the opt-in SEEK "browser" read method (apply/seek_read.js).

SEEK answers 403 to plain HTTP calls, but its public pages open normally in the installed Chrome. This module starts the
helper once per process, sends it one request at a time and keeps the limits:

  * at most SEARCH_BUDGET result pages and AD_BUDGET ad pages per person per day, counted in a small file shared by
    every process (scripts/seek_budget.py), with a random pause between page loads. Without a person (a test or a manual
    call) the same numbers count per process, in memory;
  * the browser is signed out, undisguised and stops at the first block (the helper refuses every page after it, and the
    block is remembered for the rest of the day for the whole machine);
  * a helper that crashes, hangs or answers nonsense is killed and not restarted during the run.

Nothing here touches the person's own browser profile. Standard library only."""
from __future__ import annotations

import atexit
import json
import queue
import random
import re
import subprocess
import threading
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional

import seek_budget

SEARCH_BUDGET = seek_budget.SEARCHES
AD_BUDGET = seek_budget.ADS
PAUSE_SECONDS = (6.0, 12.0)          # between two page loads
REQUEST_SECONDS = 120                # one page load: the helper allows 45 s to load plus 15 s for the content
START_SECONDS = 90                   # first request also starts Chrome
DATERANGES = (1, 3, 7, 14, 31)       # the values SEEK accepts for daterange
HOST = "https://au.seek.com"
DEFAULT_LOCATION = "Western Australia WA"


class BrowserError(Exception):
    """A page could not be read; the message is plain text for the run log."""


class Unavailable(BrowserError):
    """Node, Playwright or Chrome is missing."""


class Blocked(BrowserError):
    """SEEK said no (403/429, challenge, CAPTCHA, login wall). `status` is 403 or 429 when it was an HTTP answer."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason
        self.status = 403 if reason == "HTTP 403" else 429 if reason == "HTTP 429" else 0


class OverBudget(BrowserError):
    """The current limit of pages was reached."""


# ---------- pure helpers ----------

def daterange(max_age_days: int) -> int:
    """The smallest value SEEK accepts that still covers `max_age_days`."""
    try:
        wanted = int(max_age_days)
    except (TypeError, ValueError):
        wanted = DATERANGES[-1]
    return next((n for n in DATERANGES if n >= wanted), DATERANGES[-1])


def _slug(text: str) -> str:
    """Words joined by hyphens, URL-safe: 'Western Australia WA' -> 'Western-Australia-WA'."""
    words = re.findall(r"[^\W_]+", str(text), re.UNICODE)
    return "-".join(urllib.parse.quote(w, safe="") for w in words)


def results_url(search: dict[str, Any], max_age_days: int) -> str:
    """Build a public results URL, keeping the existing first-page URL."""
    keywords = _slug(search.get("keywords", ""))
    if not keywords:
        raise BrowserError("the search has no keywords")
    where = " ".join(str(search.get("where") or DEFAULT_LOCATION).split())
    # "Adelaide SA" and "Perth WA" are cities: SEEK writes them in-All-Adelaide-SA. A whole state has no "All-".
    plain = where.lower() in STATE_PHRASES or where.lower().startswith("all ")
    place = _slug(where) if plain else "All-" + _slug(where)
    page = search.get("page", 1)
    suffix = f"&page={page}" if page > 1 else ""
    return f"{HOST}/{keywords}-jobs/in-{place}?daterange={daterange(max_age_days)}&sortmode=ListedDate{suffix}"


STATES = (("Western Australia", "WA"), ("New South Wales", "NSW"), ("Victoria", "VIC"), ("Queensland", "QLD"),
          ("South Australia", "SA"), ("Tasmania", "TAS"), ("Northern Territory", "NT"),
          ("Australian Capital Territory", "ACT"))
STATE_PHRASES = ({f"{name} {code}".lower() for name, code in STATES} | {name.lower() for name, _ in STATES}
                 | {code.lower() for _, code in STATES} | {"australia"})

_AGO = re.compile(r"(\d+)\s*([mhdw])\s*\+?\s*ago", re.I)
_UNIT = {"m": timedelta(minutes=1), "h": timedelta(hours=1), "d": timedelta(days=1), "w": timedelta(weeks=1)}


def listed_iso(text: str, now: Optional[datetime] = None) -> str:
    """'5h ago', '2d ago', '30d+ ago', 'Just now' -> ISO timestamp (UTC, seconds); '' when it cannot be read."""
    text = " ".join(str(text or "").split())
    now = now or datetime.now(timezone.utc)
    if re.search(r"\b(?:just now|moments? ago)\b", text, re.I):
        return now.isoformat(timespec="seconds")
    m = _AGO.search(text)
    if not m:
        return ""
    return (now - int(m.group(1)) * _UNIT[m.group(2).lower()]).isoformat(timespec="seconds")


def rotate(items: list, is_seek: Callable[[Any], bool], today: Optional[date] = None, budget: int = SEARCH_BUDGET) -> list:
    """When there are more SEEK searches than the budget, start each day at a different place in the list, so every
    search runs within a few days. The SEEK searches keep their positions among the other platforms' searches."""
    positions = [i for i, item in enumerate(items) if is_seek(item)]
    if len(positions) <= budget:
        return list(items)
    day = (today or date.today()).toordinal()
    start = (day * budget) % len(positions)
    order = [items[positions[(start + k) % len(positions)]] for k in range(len(positions))]
    out = list(items)
    for pos, item in zip(positions, order):
        out[pos] = item
    return out


# ---------- the helper process ----------

def _spawn() -> Any:
    """Start apply/seek_read.js. Separate function so the tests can put a fake in its place."""
    import osutil
    from common import ROOT, apply_tools_dir, node_env
    env = node_env(apply_tools_dir()) or None
    try:
        return subprocess.Popen([osutil.node(), str(ROOT / "apply/seek_read.js")], cwd=ROOT / "apply",
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    except OSError as exc:
        raise Unavailable("Node.js could not be started (install Node 20 or newer)") from exc


class Client:
    """One helper process and its budgets. One request at a time: a lock covers each whole exchange (the panel is threaded)."""

    def __init__(self, *, spawn: Callable[[], Any] = None, sleep: Callable[[float], None] = None,
                 pause: Callable[[], float] = None, search_budget: int = None, ad_budget: int = None,
                 slug: Optional[str] = None, stage: str = ""):
        self.spawn = spawn or _spawn
        self.sleep = sleep or time.sleep
        self.pause = pause or (lambda: random.uniform(*PAUSE_SECONDS))
        self.search_budget = SEARCH_BUDGET if search_budget is None else search_budget
        self.ad_budget = AD_BUDGET if ad_budget is None else ad_budget
        self.slug, self.stage = slug, stage          # with a slug the budget lives in the shared daily file
        self.searches = self.ads = self.loads = 0
        self.proc: Any = None
        self.lines: "queue.Queue[Optional[bytes]]" = queue.Queue()
        self.stopped = ""            # why no further request is made (block or broken helper)
        self.blocked: Optional[Blocked] = None
        self.unavailable = ""
        self.registered = False
        self.day = date.today()
        self._lock = threading.RLock()

    # -- transport --
    def _start(self) -> None:
        if self.proc is not None:
            return
        self.proc = self.spawn()
        self.lines = queue.Queue()        # a fresh queue per helper: the goodbye or EOF of an old one is never an answer
        threading.Thread(target=self._read, args=(self.proc, self.lines), daemon=True).start()
        if not self.registered:
            atexit.register(self.close)
            self.registered = True

    @staticmethod
    def _read(proc: Any, lines: "queue.Queue[Optional[bytes]]") -> None:
        try:
            for line in iter(proc.stdout.readline, b""):
                lines.put(line)
        except (OSError, ValueError):
            pass
        lines.put(None)

    def _kill(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.terminate()                  # the helper closes Chrome and deletes its profile on SIGTERM
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
        except OSError:
            pass
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except (OSError, ValueError, AttributeError):
                pass

    def _ask(self, request: dict[str, Any]) -> dict[str, Any]:
        first = self.proc is None
        self._start()
        try:
            self.proc.stdin.write(json.dumps(request).encode() + b"\n")
            self.proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            self._break("the browser helper stopped")
        try:
            line = self.lines.get(timeout=START_SECONDS if first else REQUEST_SECONDS)
        except queue.Empty:
            self._break("the browser helper did not answer in time")
        if line is None:
            self._break("the browser helper stopped")
        try:
            reply = json.loads(line)
        except ValueError:
            reply = None
        if not isinstance(reply, dict):
            self._break("the browser helper sent an unreadable answer")
        return reply

    def _break(self, why: str) -> None:
        self.stopped = why
        self._kill()
        raise BrowserError(why)

    def close(self) -> None:
        proc = self.proc
        if proc is None:
            return
        try:
            proc.stdin.write(b'{"cmd":"close"}\n')
            proc.stdin.flush()
            proc.wait(timeout=5)
        except Exception:                      # last-chance cleanup (also runs at exit): never raise from here
            pass
        self._kill()

    # -- one page --
    def _take_daily(self, kind: str) -> None:
        """Count the page in the shared daily file before it is loaded; raise when it may not be."""
        verdict, why = seek_budget.take(self.slug, kind, self.stage)
        if verdict == "blocked":
            self.blocked = Blocked(why)
            raise self.blocked
        if verdict == "unreadable":
            raise OverBudget(why)
        if verdict == "spent":
            raise OverBudget("browser search budget reached" if kind == "search" else "browser ad page budget reached")

    def _load(self, request: dict[str, Any], kind: str) -> dict[str, Any]:
        with self._lock:
            return self._load_one(request, kind)

    def _load_one(self, request: dict[str, Any], kind: str) -> dict[str, Any]:
        if date.today() != self.day:                 # a long-lived process (the panel): a new day, a new allowance, no block
            self.day, self.searches, self.ads, self.blocked = date.today(), 0, 0, None
        if self.blocked:
            raise self.blocked
        if self.unavailable:
            raise Unavailable(self.unavailable)
        if self.stopped:
            raise BrowserError(self.stopped)
        if self.slug:
            self._take_daily(kind)
        else:
            if kind == "search":
                if self.searches >= self.search_budget:
                    raise OverBudget("browser search budget reached")
            elif self.ads >= self.ad_budget:
                raise OverBudget("browser ad page budget reached")
        if self.loads:
            self.sleep(self.pause())
            if self.slug:                            # another process may have met a block while this one waited
                met = seek_budget.blocked_today()
                if met:
                    self.blocked = Blocked(str(met.get("reason") or "blocked"))
                    raise self.blocked
        self.loads += 1
        if kind == "search":
            self.searches += 1
        else:
            self.ads += 1
        try:
            reply = self._ask(request)
        except Unavailable as exc:
            self.unavailable = str(exc)
            raise
        if reply.get("blocked"):
            self.blocked = Blocked(str(reply.get("reason") or "blocked"))
            if self.slug:
                seek_budget.record_block(self.slug, self.blocked.reason)       # every process and person, until tomorrow
            self.close()
            raise self.blocked
        if reply.get("unavailable"):
            self.unavailable = str(reply.get("error") or "the browser could not be started")
            self.close()
            raise Unavailable(self.unavailable)
        if reply.get("error") or not reply.get("ok"):
            raise BrowserError(str(reply.get("error") or "the page could not be read"))
        return reply

    def search(self, url: str) -> list[dict[str, Any]]:
        reply = self._load({"cmd": "search", "url": url}, "search")
        ads = reply.get("ads")
        if not isinstance(ads, list) or not all(isinstance(a, dict) for a in ads):
            raise BrowserError("the results page could not be read")
        if not ads and not reply.get("empty"):
            raise BrowserError("no job cards found on the results page")
        return ads

    def detail(self, job_id: str) -> dict[str, Any]:
        if not re.fullmatch(r"\d{1,12}", str(job_id)):
            raise BrowserError("not a SEEK job id")
        reply = self._load({"cmd": "detail", "id": str(job_id)}, "detail")
        if reply.get("state") not in ("open", "closed", "unknown"):
            raise BrowserError("the ad page could not be read")
        return reply


_client: Optional[Client] = None
_who: Optional[str] = None
_stage = ""


def configure(slug: Optional[str], stage: str = "") -> None:
    """Whose daily allowance the pages count against, and which stage of the run is asking (triage, prepare, sweep...)."""
    global _who, _stage
    _who, _stage = slug or None, stage
    if _client is not None:
        _client.slug, _client.stage = _who, _stage


def client() -> Client:
    global _client
    if _client is None:
        _client = Client(slug=_who, stage=_stage)
    return _client


def ads_left() -> bool:
    """Can another ad page be read now for this stage? False after a block. Looks only; counts nothing."""
    c = client()
    if c.blocked or c.unavailable or c.stopped:
        return False
    if c.slug:
        return seek_budget.ads_left(c.slug, c.stage)
    return c.ads < c.ad_budget


def reset() -> None:
    """New run: close the helper and forget the in-memory counters and who the pages count for."""
    global _client, _who, _stage
    if _client is not None:
        _client.close()
    _client = None
    _who, _stage = None, ""


def search(url: str) -> list[dict[str, Any]]:
    return client().search(url)


def detail(job_id: str) -> dict[str, Any]:
    return client().detail(job_id)


def available() -> dict[str, Any]:
    """Is the browser method ready on this machine? Looks at local files only: no page is loaded."""
    import osutil
    import shutil
    from common import apply_tools_dir
    node = bool(shutil.which(osutil.node()))
    playwright = (apply_tools_dir() / "node_modules/playwright").exists()
    chrome = bool(osutil.chrome_path())
    if osutil.os_name() == "mac":
        from pathlib import Path
        chrome = any(Path(p).exists() for p in ("/Applications/Google Chrome.app",
                                                str(Path.home() / "Applications/Google Chrome.app")))
    return {"node": node, "playwright": playwright, "chrome": chrome, "ok": node and playwright and chrome}
