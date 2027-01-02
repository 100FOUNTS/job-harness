"""LinkedIn "account" read method: search results and ads read in a dedicated Chrome profile with a saved session.

  job linkedin login       open that profile on LinkedIn's login page; the person types, then it closes by itself
  job linkedin status      is there a profile, and how many pages were read today (no request to LinkedIn)

LinkedIn's terms do not allow automated reading and it can restrict the account used, so this is off until a person
approves `riesgo-linkedin-account` and methods.json says {"linkedin": {"read": "account"}}. It only reads
(apply/linkedin_read.js): it never clicks, types, applies or writes to anyone. Limits, counted for the ACCOUNT (shared by
every candidate on this machine): 12 result pages and 30 ad pages a day, one page per search, long pauses. The first time
LinkedIn says no (429, security check), nothing else is read until the next day."""
from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import board_budget
from board_browser import Blocked, BrowserError, Client, listed_iso

BOARD = "linkedin"
WHO = "account"                          # one allowance for the account, whoever the search is for
LOGGED_OUT = "logged out"
PAUSE_SECONDS = (15.0, 30.0)
LOGIN_SECONDS = 16 * 60
DEFAULT_LOCATION = "Western Australia, Australia"


def profile_dir() -> Path:
    from common import private_dir
    return private_dir() / "browser-readers" / "linkedin"


def _spawn(_board: str = BOARD) -> subprocess.Popen:
    import osutil
    from common import ROOT, apply_tools_dir, node_env

    folder = profile_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return subprocess.Popen([osutil.node(), str(ROOT / "apply/linkedin_read.js"), str(folder)], cwd=ROOT / "apply",
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            env=node_env(apply_tools_dir()))


def place(location: Any) -> str:
    """'Western Australia, Australia' -> 'Western Australia' (LinkedIn reads the place from the words of the search)."""
    parts = [p.strip() for p in str(location or DEFAULT_LOCATION).split(",") if p.strip()]
    return ", ".join(parts[:-1] if len(parts) > 1 and parts[-1].lower() == "australia" else parts)


def results_url(search: dict[str, Any], max_age_days: int) -> str:
    keywords = " ".join(str(search.get("keywords") or "").split())
    if not keywords:
        raise BrowserError("the search has no keywords")
    query = {"keywords": f"{keywords} jobs in {place(search.get('location'))}", "f_TPR": f"r{max_age_days * 86400}"}
    return f"https://www.linkedin.com/jobs/search-results/?{urlencode(query)}"


class Account(Client):
    def __init__(self, *, spawn=None, sleep=None, pause=None):
        super().__init__(BOARD, WHO, spawn=spawn or _spawn, sleep=sleep, pause=pause or (lambda: random.uniform(*PAUSE_SECONDS)))

    def results(self, search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
        reply = self._load({"cmd": "search", "url": results_url(search, max_age_days)}, "searches")
        ads = reply["ads"]
        if not ads:
            if reply.get("empty"):
                return []
            raise BrowserError("no job cards found on the results page")
        wanted = place(search.get("location"))
        if wanted.split(",")[0].lower() not in str(reply.get("where") or "").lower():
            raise BrowserError(f"LinkedIn did not apply the place ({wanted}): results not used")
        return ads

    def ad(self, job_id: str) -> dict[str, Any]:
        if not re.fullmatch(r"\d{6,12}", str(job_id)):
            raise BrowserError("not a LinkedIn job id")
        return self._load({"cmd": "detail", "id": str(job_id)}, "ads")


_client: Account | None = None


def client() -> Account:
    global _client
    if _client is None:
        _client = Account()
    return _client


def reset() -> None:
    global _client
    if _client is not None:
        _client.close()
    _client = None


def error_text(exc: Exception) -> str:
    """Words for the run log. A stop matches discover.BLOCKED_ERROR and is not retried the same day."""
    if isinstance(exc, Blocked):
        if str(exc) == LOGGED_OUT:
            return "the LinkedIn session ended: run `job linkedin login` again, suspended after challenge"
        return f"LinkedIn said no ({exc}), suspended after challenge"
    return str(exc)


def search(query: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    from sources import base

    try:
        cards = client().results(query, max_age_days)
    except BrowserError as exc:
        return [{"_error": f"linkedin {query.get('keywords', '')}: {error_text(exc)}"}]
    _mark_done(query)
    now, items = datetime.now(timezone.utc), []
    for card in cards:
        jid = str(card.get("id") or "")
        if re.fullmatch(r"\d{6,12}", jid):
            text = {k: base.plain(escape(str(card.get(k) or ""))) for k in ("title", "company", "location", "salary")}
            items.append({"platform": BOARD, "id": jid, **text, "listed": listed_iso(str(card.get("listed") or ""), now),
                          "url": f"https://www.linkedin.com/jobs/view/{jid}/", "easy_apply": card.get("easy_apply") is True,
                          "teaser": "", "bullets": []})
    return items


# ---------- which searches go first ----------

def _done_file() -> Path:
    from common import data_dir
    return data_dir() / ".cache" / "linkedin-searches.json"


def _key(query: dict[str, Any]) -> str:
    return f"{query.get('keywords', '')}|{place(query.get('location'))}".lower()


def _done() -> dict[str, str]:
    try:
        data = json.loads(_done_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str)} if isinstance(data, dict) else {}


def _mark_done(query: dict[str, Any]) -> None:
    from passphrase import atomic_file
    try:
        _done_file().parent.mkdir(parents=True, exist_ok=True)
        atomic_file(_done_file(), (json.dumps(_done() | {_key(query): date.today().isoformat()}, indent=1) + "\n").encode())
    except OSError:
        pass                                              # only the order of tomorrow's searches depends on it


def pending_first(items: list, query_of) -> list:
    """The LinkedIn searches read longest ago go first, so what one day had no room for opens the next one. Equal dates
    keep the person's priority order, and the other platforms keep their places."""
    done = _done()
    places = [i for i, item in enumerate(items) if query_of(item).get("platform") == BOARD]
    order = sorted((items[i] for i in places), key=lambda item: done.get(_key(query_of(item)), ""))
    out = list(items)
    for i, item in zip(places, order):
        out[i] = item
    return out


# ---------- commands ----------

def login() -> None:
    proc = _spawn()
    print("A Chrome window opens on LinkedIn's login page. Enter your own details there (15 minutes); it closes by itself.", flush=True)
    try:
        out, _ = proc.communicate(b'{"cmd":"login"}\n', timeout=LOGIN_SECONDS)
        reply = json.loads(out.splitlines()[0])
    except subprocess.TimeoutExpired:
        proc.terminate()
        raise SystemExit("Nobody logged in. Run it again when ready.")
    except (ValueError, IndexError):
        raise SystemExit("The browser helper stopped. Check `job doctor`.")
    if not reply.get("ok"):
        raise SystemExit(str(reply.get("error") or "The login did not finish."))
    board_budget.clear_block(BOARD, LOGGED_OUT)
    print("Session saved on this machine only.")


def status() -> dict[str, Any]:
    state = board_budget.status(BOARD)
    return {"profile": profile_dir().is_dir(), "used": state["people"].get(WHO, {"searches": 0, "ads": 0}),
            "limits": board_budget.LIMITS[BOARD], "block": state["block"], "unreadable": state["unreadable"]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("login", "status"))
    if ap.parse_args().action == "login":
        login()
    else:
        json.dump(status(), sys.stdout, indent=2)
        print()


if __name__ == "__main__":
    main()
