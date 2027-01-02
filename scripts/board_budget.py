"""Daily, local allowances for the Indeed and Jora browser readers, and for the LinkedIn account reader."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

from common import data_dir

BOARDS = ("indeed", "jora")
LIMITS = {board: {"searches": 8, "ads": 15} for board in BOARDS}
LIMITS["linkedin"] = {"searches": 12, "ads": 30}       # the account session (linkedin_account.py), not a signed-out board
LOCK_SECONDS = 20
UNREADABLE = "the browser budget file could not be used: treated as spent for today"


def path(board: str) -> Path:
    if board not in LIMITS:
        raise ValueError(f"unknown board: {board}")
    return data_dir() / ".cache" / f"{board}-browser.json"


@contextlib.contextmanager
def _lock(file: Path):
    try:
        import fcntl
    except ImportError:
        import msvcrt

        def lock(fh, acquire):
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK if acquire else msvcrt.LK_UNLCK, 1)
    else:
        def lock(fh, acquire):
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB if acquire else fcntl.LOCK_UN)

    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a+b") as fh:
        end = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                lock(fh, True)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise OSError("the browser budget lock is busy")
                time.sleep(0.05)
        try:
            yield
        finally:
            lock(fh, False)


@contextlib.contextmanager
def page_lock(board: str):
    """Serialise page loads across processes, so the next caller sees any block before it opens a page."""
    with _lock(path(board).with_suffix(".page.lock")):
        yield


def _fresh(day: str, spent: str = "") -> dict:
    return {"version": 1, "date": day, "block": None, "unreadable": spent, "people": {}}


def _valid(data) -> bool:
    if not isinstance(data, dict) or data.get("version") != 1:
        return False
    if date.fromisoformat(data["date"]).isoformat() != data["date"]:
        return False
    block = data["block"]
    if block is not None and (not isinstance(block, dict) or not all(isinstance(block.get(k), str) and block[k]
                                                                     for k in ("reason", "at", "by"))):
        return False
    return (isinstance(data["unreadable"], str) and isinstance(data["people"], dict)
            and all(isinstance(row, dict) and all(type(row.get(k)) is int and row[k] >= 0 for k in ("searches", "ads"))
                    for row in data["people"].values()))


def _read(file: Path, repair: bool) -> dict:
    day = date.today().isoformat()
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        if not _valid(data):
            raise ValueError("invalid budget")
    except FileNotFoundError:
        return _fresh(day)
    except OSError:
        return _fresh(day, spent=UNREADABLE)
    except (ValueError, TypeError, KeyError, RecursionError):
        data = _fresh(day, spent=UNREADABLE)
        if repair:
            try:
                stamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
                shutil.copyfile(file, file.with_name(f"{file.name}.bad-{stamp}"))
                _save(file, data)
            except OSError:
                pass  # The original still fails closed if the repair could not be saved.
    return _fresh(day) if data["date"] < day else data


def _save(file: Path, data: dict) -> None:
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=file.parent, delete=False) as stream:
            tmp = Path(stream.name)
            json.dump(data, stream)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, file)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


def take(board: str, slug: str, kind: str) -> tuple[str, str]:
    """Reserve and persist one page before loading it. A failed reservation permits no navigation."""
    file = path(board)
    limit = LIMITS[board][kind]
    try:
        with _lock(file.with_suffix(".lock")):
            data = _read(file, repair=True)
            if data["block"]:
                return "blocked", data["block"]["reason"]
            if data["unreadable"]:
                return "unreadable", data["unreadable"]
            row = data["people"].setdefault(slug, {"searches": 0, "ads": 0})
            if row[kind] >= limit:
                return "spent", ""
            row[kind] += 1
            _save(file, data)
    except OSError:
        return "unreadable", UNREADABLE
    return "ok", ""


def record_block(board: str, slug: str, reason: str) -> None:
    """Keep the first stop for every candidate of this board until the next local date."""
    file = path(board)
    try:
        with _lock(file.with_suffix(".lock")):
            data = _read(file, repair=True)
            if not data["block"]:
                data["block"] = {"reason": reason, "by": slug, "at": datetime.now().astimezone().isoformat(timespec="seconds")}
                _save(file, data)
    except OSError:
        pass


def clear_block(board: str, reason: str) -> None:
    """Forget today's stop when it was for `reason` and the person has just fixed it (a new login)."""
    file = path(board)
    try:
        with _lock(file.with_suffix(".lock")):
            data = _read(file, repair=True)
            if data["block"] and data["block"]["reason"] == reason:
                data["block"] = None
                _save(file, data)
    except OSError:
        pass


def status(board: str) -> dict:
    """Read the local state. Budget tools never open a board page."""
    file = path(board)
    try:
        with _lock(file.with_suffix(".lock")):
            return _read(file, repair=False)
    except OSError:
        return _fresh(date.today().isoformat(), spent=UNREADABLE)
