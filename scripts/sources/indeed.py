"""Opt-in reader for Indeed Australia's public search and ad pages."""
from __future__ import annotations

from board_browser import Source

NAME, COUNTRY, NEEDS_LOGIN = "indeed", "AU", False
DESCRIPTION = "Indeed Australia public pages in a signed-out browser (opt-in)"
KEYS = "keywords, location, page"

_reader = Source(NAME)
start_run, stop = _reader.start_run, _reader.stop
search = _reader.search          # no detail(): Indeed answers 401 for a direct ad page and its text needs a click, which the helper never does


def route(job_id: str) -> None:
    return None
