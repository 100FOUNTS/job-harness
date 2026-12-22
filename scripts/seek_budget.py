"""The daily allowance of the SEEK "browser" read method, shared by every process on this machine.

discover, triage, prepare and the tracker sweep are separate processes, so a per-process limit would let one person use
the allowance several times a day. This file keeps the counters per person and per local date, and one block for the
whole machine (same connection):

  <data dir>/.cache/seek-browser.json   {"version": 1, "date": "2026-12-20", "block": null or {...}, "all_spent": "",
                                        "people": {"<slug>": {"searches": 3, "ads": {"triage": 20, "sweep": 2}}},
                                        "swept": {"<slug>": {"seek:123": "2026-12-19"}}}

Rules:
  * Each person can read up to 15 result pages (including later pages of a search) and 40 ad pages per day.
  * A page is counted before it is loaded, under a file lock (fcntl, or msvcrt on Windows) and saved with an atomic replace.
  * A new local date starts a new day: counters and the block are cleared.
  * A file that cannot be read, locked or written means the day's allowance is spent for everybody, never unlimited:
    an unreadable file is moved aside and today's file says why.
  * A block (403, 429, challenge, CAPTCHA, sign-in wall) stops every process and every person on this machine until the
    next local date.
Standard library only."""
from __future__ import annotations

import contextlib
import json
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

SEARCHES = 15                       # result pages per person per day
ADS = 40                            # ad pages per person per day
# Ad pages are split so that one stage cannot use them all: triage reads descriptions first (up to TRIAGE_ADS); prepare
# (up to PREPARE_ADS), the tracker sweep and add-link share the rest (ADS - TRIAGE_ADS).
TRIAGE_ADS = 25
PREPARE_ADS = 10
SHARED_ADS = ADS - TRIAGE_ADS
OTHER_ADS = SHARED_ADS - PREPARE_ADS      # sweep and add-link together: the last PREPARE_ADS pages are kept for prepare
LOCK_SECONDS = 20                         # waiting longer for the file lock counts as "spent for this run", never a hang
SWEPT_KEEP_DAYS = 45

UNREADABLE = "the browser budget file was unreadable: treated as spent for today"


def path() -> Path:
    from common import data_dir
    return data_dir() / ".cache" / "seek-browser.json"


def _day() -> str:
    return date.today().isoformat()


def _fresh(day: str, keep: Optional[dict] = None, spent: str = "") -> dict[str, Any]:
    return {"version": 1, "date": day, "block": None, "all_spent": spent, "people": {}, "swept": dict((keep or {}).get("swept") or {})}


def _valid(raw: Any) -> bool:
    if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("date"), str):
        return False
    people, swept, block = raw.get("people"), raw.get("swept", {}), raw.get("block")
    if not isinstance(people, dict) or not isinstance(swept, dict) or not (block is None or isinstance(block, dict)):
        return False
    for row in people.values():
        if not isinstance(row, dict) or not isinstance(row.get("searches", 0), int) or not isinstance(row.get("ads", {}), dict):
            return False
        if not all(isinstance(n, int) and n >= 0 for n in row.get("ads", {}).values()) or row.get("searches", 0) < 0:
            return False
    return all(isinstance(v, dict) for v in swept.values()) and isinstance(raw.get("all_spent", ""), str)


def _read(file: Path, day: str, *, repair: bool) -> dict[str, Any]:
    """Today's state. A missing file or an older date is a fresh day; anything unreadable is a spent day."""
    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _fresh(day)
    except (OSError, UnicodeError):
        return _fresh(day, spent=UNREADABLE)
    try:
        raw = json.loads(text)
    except ValueError:
        raw = None
    if not _valid(raw):
        spent = _fresh(day, spent=UNREADABLE)
        if repair:
            # Keep a copy of the bad file, then replace it with the "spent" marker in one atomic step: a crash in between
            # leaves the bad file in place, which the next process reads as spent again. It never reopens the allowance.
            try:
                import shutil
                shutil.copy2(file, file.with_name(f"{file.name}.bad-{datetime.now().strftime('%Y%m%dT%H%M%S')}"))
                _save(file, spent)
            except OSError:
                pass
        return spent
    if raw["date"] < day:
        return _fresh(day, keep=raw)
    # The same day, or a later date written by another process whose clock or timezone is ahead: keep its counters and block.
    raw.setdefault("swept", {})
    raw.setdefault("all_spent", "")
    return raw


def _save(file: Path, state: dict[str, Any]) -> None:
    from passphrase import atomic_file
    atomic_file(file, (json.dumps(state, indent=1) + "\n").encode("utf-8"))


@contextlib.contextmanager
def _lock_with_deadline(lock_file: Path):
    """The exclusive inter-process lock of visits._flock, but giving up after LOCK_SECONDS (raises OSError)."""
    try:
        import fcntl
    except ImportError:
        fcntl = None
    try:
        import msvcrt
    except ImportError:
        msvcrt = None
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_file, "a+b") as fh:
        end = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                elif msvcrt is not None:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise OSError("the browser budget lock is busy")
                time.sleep(0.05)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            elif msvcrt is not None:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


class Open:
    """The state, held under the lock, for one read-modify-write."""

    def __init__(self, repair: bool = True, write: bool = True):
        self.repair, self.write = repair, write

    def __enter__(self) -> dict[str, Any]:
        self.file = path()
        self.lock = _lock_with_deadline(self.file.with_name("seek-browser.lock"))
        self.lock.__enter__()
        try:
            self.state = _read(self.file, _day(), repair=self.repair)
        except BaseException:
            self.lock.__exit__(None, None, None)
            raise
        return self.state

    def __exit__(self, *exc: Any) -> None:
        try:
            if exc[0] is None and self.write:
                _save(self.file, self.state)
        finally:
            self.lock.__exit__(*exc)


def _person(state: dict[str, Any], slug: str) -> dict[str, Any]:
    row = state["people"].setdefault(slug, {"searches": 0, "ads": {}})
    row.setdefault("searches", 0)           # a row saved by an older or damaged file may lack either field
    row.setdefault("ads", {})
    return row


def ads_used(person: dict[str, Any]) -> int:
    return sum(person.get("ads", {}).values())


def _ad_room(person: dict[str, Any], stage: str) -> bool:
    ads = person.get("ads", {})
    if stage == "triage":
        return ads.get("triage", 0) < TRIAGE_ADS
    shared = sum(n for s, n in ads.items() if s != "triage")
    if stage == "prepare":
        return shared < SHARED_ADS and ads.get("prepare", 0) < PREPARE_ADS
    return sum(n for s, n in ads.items() if s not in ("triage", "prepare")) < OTHER_ADS


def take(slug: str, kind: str, stage: str) -> tuple[str, str]:
    """Count one page for `slug` before it is loaded. Returns ("ok", ""), ("blocked", reason), ("spent", "") or
    ("unreadable", why). Anything that goes wrong with the file counts as spent."""
    try:
        with Open() as state:
            if state.get("block"):
                return "blocked", str(state["block"].get("reason") or "blocked")
            if state.get("all_spent"):
                return "unreadable", UNREADABLE
            person = _person(state, slug)
            if kind == "search":
                if person["searches"] >= SEARCHES:
                    return "spent", ""
                person["searches"] += 1
            else:
                if not _ad_room(person, stage):
                    return "spent", ""
                person["ads"][stage or "other"] = person["ads"].get(stage or "other", 0) + 1
            return "ok", ""
    except (OSError, ValueError):
        return "unreadable", "the browser budget file could not be used: treated as spent for today"


def ads_left(slug: str, stage: str) -> bool:
    """Is there ad-page allowance left for this stage right now? Looks only; counts nothing. Unknown means no."""
    try:
        with Open(repair=False, write=False) as state:
            if state.get("block") or state.get("all_spent"):
                return False
            return _ad_room(_person(state, slug), stage)
    except (OSError, ValueError):
        return False


def record_block(slug: str, reason: str) -> None:
    """Remember a block for the whole machine until the next local date."""
    try:
        with Open() as state:
            if not state.get("block"):
                state["block"] = {"reason": reason, "at": datetime.now().astimezone().isoformat(timespec="seconds"), "by": slug}
    except (OSError, ValueError):
        pass


def blocked_today() -> Optional[dict[str, Any]]:
    """The block of today (reason, time, who met it), or None. A file that cannot be used is not a block: `take`
    reports it, and counts the day as spent."""
    try:
        with Open(repair=False, write=False) as state:
            return dict(state["block"]) if state.get("block") else None
    except (OSError, ValueError):
        return None


def mark_checked(slug: str, key: str) -> None:
    """The sweep looked at this ad today (so tomorrow it goes last)."""
    try:
        with Open() as state:
            mine = state["swept"].setdefault(slug, {})
            mine[key] = _day()
            cutoff = date.fromordinal(date.today().toordinal() - SWEPT_KEEP_DAYS).isoformat()
            state["swept"][slug] = {k: v for k, v in mine.items() if v >= cutoff}
    except (OSError, ValueError):
        pass


def last_checked(slug: str) -> dict[str, str]:
    try:
        with Open(repair=False, write=False) as state:
            return dict(state["swept"].get(slug, {}))
    except (OSError, ValueError):
        return {}


def status() -> dict[str, Any]:
    """What `job doctor` shows: the date, the block and each person's use. Reads only; never changes the file."""
    try:
        with Open(repair=False, write=False) as state:
            people = {slug: {"searches": p.get("searches", 0), "searches_max": SEARCHES, "ads": ads_used(p), "ads_max": ADS}
                      for slug, p in state["people"].items()}
            return {"date": state["date"], "block": state.get("block"), "unreadable": state.get("all_spent", ""), "people": people}
    except (OSError, ValueError) as exc:
        return {"date": _day(), "block": None, "unreadable": f"cannot read the budget file: {exc}", "people": {}}
