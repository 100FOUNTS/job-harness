"""Opt-in reader for Jora Australia's public search and ad pages."""
from __future__ import annotations

from board_browser import Source

NAME, COUNTRY, NEEDS_LOGIN = "jora", "AU", False
DESCRIPTION = "Jora Australia public pages in a signed-out browser (opt-in)"
KEYS = "keywords, location, page"

_reader = Source(NAME)
start_run, stop = _reader.start_run, _reader.stop
search, detail = _reader.search, _reader.detail


def route(job_id: str) -> None:
    return None
