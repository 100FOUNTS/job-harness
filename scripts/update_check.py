"""Check the public release without sending candidate or installation data."""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from pathlib import Path

from common import HARNESS_VERSION, plugin_mode, private_dir, read_json, setting
from passphrase import atomic_file
from run_prepare import acquire

URL = "https://api.github.com/repos/100FOUNTS/job-harness/releases/latest"
INTERVAL = 6 * 3600
LOCK = threading.Lock()
ACTIVE = False
MEMORY: dict[Path, dict] = {}


def version(tag: str) -> tuple[int, ...]:
    if re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
        return tuple(map(int, tag.removeprefix("v").split(".")))
    return ()


def fetch() -> str:
    req = urllib.request.Request(URL, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=5) as response:
        tag = json.loads(response.read(65536)).get("tag_name", "")
    return tag if version(tag) else ""


def cached(path: Path) -> tuple[bool, str]:
    try:
        now = time.time()
        record = MEMORY.get(path, {})
        if not 0 <= now - record.get("checked", 0) < INTERVAL:
            record = read_json(path, {})
        fresh = 0 <= now - float(record.get("checked", 0)) < INTERVAL
        tag = record.get("tag", "")
        return fresh, tag if isinstance(tag, str) else ""
    except (OSError, ValueError, TypeError, AttributeError):
        return False, ""


def refresh(path: Path) -> None:
    global ACTIVE
    lock = path.with_suffix(".lock")
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not acquire(lock, stale_hours=1 / 60):
            return
        try:
            if cached(path)[0]:
                return
            try:
                tag = fetch()
            except Exception:  # Cache failed attempts too.
                tag = ""
            record = {"checked": time.time(), "tag": tag}
            with LOCK:
                MEMORY[path] = record
                atomic_file(path, json.dumps(record).encode("utf-8"))
        finally:
            lock.unlink(missing_ok=True)
    except OSError:
        pass
    finally:
        with LOCK:
            ACTIVE = False


def status() -> dict:
    global ACTIVE
    if setting("JOB_UPDATE_CHECK", "1") == "0":
        return {}
    path = private_dir() / "update_check.json"
    with LOCK:
        fresh, tag = cached(path)
        if fresh:
            if version(tag) > version(HARNESS_VERSION):
                return {"version": tag, "command": "claude plugin update job-harness@100founts" if plugin_mode() else "git pull"}
            return {}
        if not ACTIVE:
            ACTIVE = True
            threading.Thread(target=refresh, args=(path,), daemon=True).start()
        return {"checking": True}
