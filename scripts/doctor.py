"""What is available on this machine for the harness, and the exact command to fix what is missing (never prints secrets).

  job doctor [--json]
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import zlib
from calendar import monthrange
from datetime import date
from pathlib import Path

import osutil
import pdftext
import methods
import sources
from common import apply_tools_dir, macos_ca_bundle, plugin_mode, reference_dir, setting, sponsors_file, tools_dir

MIN_PY, MIN_NODE = (3, 9), 20
SPONSOR_MAX_AGE_MONTHS = 18
WGEA_MAX_AGE_MONTHS = 24
REBUILD_EMPLOYERS = "job employers build (use current source data)"
IMPORT_SPONSORS = "job sponsors import --from <path-to-migrations> (use current sponsor lists)"


def newest_sponsor_date(lists: list | dict, kind: str) -> date:
    dates = []
    for label in lists:
        match = re.fullmatch(kind + r" (\d{4}-\d{2}-\d{2})$", str(label))
        if match:
            try:
                dates.append(date.fromisoformat(match[1]))
            except ValueError:
                continue
    return max(dates)


def wgea_cutoff(year: str) -> date:
    # The WGEA source records a reporting year such as 2024-25.
    match = re.fullmatch(r"(\d{4})-(\d{2})", year)
    if not match or int(match[2]) != (int(match[1]) + 1) % 100:
        raise ValueError("Invalid WGEA reporting year")
    return date(int(match[1]) + 1, 6, 30)


def freshness_check(label: str, cutoff: date, months: int, today: date, fix: str) -> tuple[bool, str, str]:
    year, month = divmod(cutoff.month - 1 + months, 12)
    year += cutoff.year
    month += 1
    expires = date(year, month, min(cutoff.day, monthrange(year, month)[1]))
    stale = today > expires
    age = f", older than {months} months" if stale else ""
    return not stale, f"{label} (as at {cutoff}{age})", fix


def reference_checks(today: date) -> list[tuple[bool, str, str]]:
    checks = []
    reference = reference_dir() / "employers.json.gz"
    try:
        with gzip.open(reference, "rt", encoding="utf-8") as f:
            directory = json.load(f)
    except FileNotFoundError:
        checks.append((False, "Employer reference data missing (reference/employers.json.gz)", REBUILD_EMPLOYERS))
    except (OSError, EOFError, ValueError, zlib.error):
        checks.append((False, "Employer reference data unreadable (reference/employers.json.gz)", REBUILD_EMPLOYERS))
    else:
        try:
            sponsors = directory["sources"]["sponsors"]
        except (KeyError, TypeError):
            sponsors = {}
        checks.extend(sponsor_checks(sponsors, "Reference", today, REBUILD_EMPLOYERS))
        label = "WGEA employer data"
        try:
            cutoff = wgea_cutoff(directory["sources"]["wgea"]["year"])
        except (KeyError, TypeError, ValueError):
            checks.append((False, f"{label} (no usable cut-off date)", REBUILD_EMPLOYERS))
        else:
            checks.append(freshness_check(label, cutoff, WGEA_MAX_AGE_MONTHS, today, REBUILD_EMPLOYERS))

    local_label = "Local sponsor lists (data/sponsors.json, takes priority over reference sponsor lists)"
    try:
        local = json.loads(sponsors_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        checks.append((False, f"{local_label} unreadable", IMPORT_SPONSORS))
    else:
        checks.extend(sponsor_checks(local, local_label, today, IMPORT_SPONSORS))
    return checks


def sponsor_checks(source: dict, prefix: str, today: date, fix: str) -> list[tuple[bool, str, str]]:
    checks = []
    for kind in ("active", "accredited"):
        label = f"{prefix} {kind} sponsors"
        try:
            cutoff = newest_sponsor_date(source["lists"], kind)
        except (KeyError, TypeError, ValueError):
            checks.append((False, f"{label} (no usable cut-off date)", fix))
        else:
            checks.append(freshness_check(label, cutoff, SPONSOR_MAX_AGE_MONTHS, today, fix))
    return checks


def check(cmd: list[str]) -> bool:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=15).returncode == 0
    except Exception:
        return False


def os_name() -> str:
    return {"Darwin": "mac", "Windows": "windows"}.get(platform.system(), "linux")


def package_dir() -> Path:
    return Path(setting("JOB_PACKAGE_DIR", str(Path.home() / "job-packages"))).expanduser()


def node_version() -> int:
    try:
        out = subprocess.run([osutil.node(), "-v"], capture_output=True, encoding="utf-8", errors="replace", timeout=15).stdout
        return int(re.match(r"v(\d+)", out.strip()).group(1))
    except Exception:
        return 0


def writable(d: Path) -> bool:
    while not d.exists() and d != d.parent:
        d = d.parent
    return os.access(d, os.W_OK)


def seek_search_status() -> str:
    seek = sources.seek
    url = seek.search_url({"keywords": "engineer", "page_size": 1}, 3)
    code, body = sources.base.http_get(url, timeout=15, follow_redirects=False, read_error_body=True)
    if seek.search_blocked(code, body):
        return seek.BLOCKED
    return "ok" if code == 200 and seek.search_data(body) is not None else "unreachable"


def seek_browser_rows(found: dict | None) -> list[tuple[bool, str, str]]:
    """Report rows for the SEEK browser read method (only when a candidate selected it). Local checks and the local
    budget file: no request to SEEK."""
    if not found:
        return []
    rows = [(found["node"] and found["playwright"] and found["chrome"],
             "SEEK browser read method: Node.js, Playwright and Google Chrome" +
             "".join(f" ({name} missing)" for name in ("node", "playwright", "chrome") if not found[name]),
             "job setup --apply-tools, and install Google Chrome")]
    budget = found.get("budget") or {}
    if block := budget.get("block"):
        rows.append((False, f"SEEK said no today ({block.get('reason')}, {str(block.get('at') or '')[:16].replace('T', ' ')}"
                            f"{', met by ' + block['by'] if block.get('by') else ''}): the browser method is off for the whole "
                            "machine until tomorrow", "use SEEK email alerts; nothing to fix"))
    if budget.get("unreadable"):
        rows.append((False, f"SEEK browser budget file: {budget['unreadable']}", "wait for tomorrow, or delete .cache/seek-browser.json.bad-* after checking it"))
    for slug, use in sorted((budget.get("people") or {}).items()):
        rows.append((True, f"SEEK browser pages today, {slug}: {use['searches']}/{use['searches_max']} searches, {use['ads']}/{use['ads_max']} ads", ""))
    return rows


def board_browser_rows(board: str, found: dict) -> list[tuple[bool, str, str]]:
    from board_budget import LIMITS

    name = {"indeed": "Indeed", "jora": "Jora"}[board]
    limits = LIMITS[board]
    missing = [tool for tool in ("node", "playwright", "chrome") if not found[tool]]
    requirements = f" ({', '.join(missing)} missing)" if missing else ""
    rows = [(not missing, f"{name} browser read method{requirements}. {limits['searches']} search pages and "
             f"{limits['ads']} ad pages per person per day. First block stops this board until tomorrow.",
             "job setup --apply-tools, and install Google Chrome")]
    budget = found["budget"]
    if budget["block"]:
        rows.append((False, f"{name} browser stopped today ({budget['block']['reason']})", "use email alerts or wait for tomorrow"))
    if budget["unreadable"]:
        rows.append((False, f"{name} browser budget file: {budget['unreadable']}", "wait for tomorrow"))
    for slug, used in sorted(budget["people"].items()):
        rows.append((True, f"{name} browser pages today for {slug}: {used['searches']}/{limits['searches']} searches, "
                     f"{used['ads']}/{limits['ads']} ads", ""))
    return rows


def macos_tls_hint() -> str | None:
    if sys.platform == "darwin" and (bundle := macos_ca_bundle()).is_file():
        return (f"A TLS certificate check needed the macOS keychain fallback ({bundle}). "
                "Update Python's CA bundle if its default trust store is missing system roots.")
    return None


def install_hint(tool: str) -> str:
    o = os_name()
    return {
        "node": {"mac": "brew install node   (or the LTS installer from https://nodejs.org)",
                 "windows": "winget install OpenJS.NodeJS.LTS",
                 "linux": "install Node.js 20+ from https://nodejs.org (or: sudo apt install nodejs npm / sudo dnf install nodejs)"},
        "python": {"mac": "brew install python   (or https://www.python.org/downloads/)",
                   "windows": "winget install Python.Python.3.12",
                   "linux": "sudo apt install python3   (or: sudo dnf install python3)"},
    }[tool][o]


def chrome_flag() -> bool:
    try:
        return "--chrome" in subprocess.run([shutil.which("claude") or "claude", "--help"], capture_output=True, encoding="utf-8", errors="replace", timeout=15).stdout
    except Exception:
        return False


def long_paths_enabled() -> bool | None:
    """Read the Windows policy without changing it or requiring elevation."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            return winreg.QueryValueEx(key, "LongPathsEnabled")[0] == 1
    except (ImportError, OSError):
        return None


def gather(seek_probe: bool = True) -> dict:
    """`seek_probe=False` skips the one request to SEEK's search API (a candidate reads SEEK through the browser method,
    for which that API check says nothing)."""
    nv, mods = node_version(), {m: (tools_dir() / "node_modules" / m).exists() for m in ("docx", "pdfkit", "pdfjs-dist")}
    pkg = package_dir()
    seek_status = seek_search_status() if seek_probe else "not checked"
    windows = os_name() == "windows"
    plists = [] if windows else sorted(p.name for p in (Path.home() / "Library/LaunchAgents").glob("com.jobharness.daily.*.plist"))
    extra = {}
    if windows:
        extra = {"windows_long_paths": long_paths_enabled(), "chrome": bool(osutil.chrome_path()),
                 "npm": bool(shutil.which("npm.cmd"))}
    return {
        "python": ".".join(map(str, sys.version_info[:3])),
        "python_ok": sys.version_info[:2] >= MIN_PY,
        "node": bool(shutil.which("node")),
        "node_major": nv,
        "node_ok": nv >= MIN_NODE,
        "docx_module": mods["docx"],
        "pdfkit_module (headless PDF)": mods["pdfkit"],
        "pdfjs_module": mods["pdfjs-dist"],
        "pdf_reader": "pdf.js" if pdftext.node_ready() else "poppler" if pdftext.poppler_ready() else None,
        "pdftotext/pdfinfo (fallback)": pdftext.poppler_ready(),
        "package_dir": str(pkg),
        "package_dir_writable": writable(pkg),
        "claude_cli": bool(shutil.which("claude")),
        "claude --chrome flag": chrome_flag(),
        "playwright (apply/)": (apply_tools_dir() / "node_modules/playwright").exists(),
        "launchd schedules": plists,
        **extra,
        "network: seek search": seek_status == "ok",
        "network: seek search status": seek_status,
        "macos_tls_hint": macos_tls_hint(),
        "cloudflared": bool(shutil.which("cloudflared")),
        "sources": sources.info(),
        "reference_data": reference_checks(date.today()),
    }


def report(r: dict) -> tuple[list[tuple[bool, str, str]], list[tuple[bool, str, str]]]:
    """(ok, what, fix) for the required and the optional checks."""
    node_fix = install_hint("node")
    seek_status = r.get("network: seek search status", "ok" if r["network: seek search"] else "unreachable")
    seek_hint = "use SEEK email alerts" if seek_status == sources.seek.BLOCKED else "check your internet connection"
    docs_ok = r["docx_module"] and r["pdfkit_module (headless PDF)"] and r["pdfjs_module"]
    required = [
        (r["python_ok"], f"Python {r['python']} (3.9 or newer)", install_hint("python")),
        (r["node_ok"], f"Node.js {r['node_major']} (20 or newer)" if r["node"] else "Node.js (20 or newer)", node_fix),
        (docs_ok, "Document tools installed (" + (f"{tools_dir()}/node_modules" if plugin_mode() else "templates/docs/node_modules") + ")", "job setup"),
        (bool(r["pdf_reader"]), f"PDF reader works ({r['pdf_reader']})" if r["pdf_reader"] else "PDF reader works", "job setup"),
        (r["package_dir_writable"], f"Can write to the package folder {r['package_dir']}",
         "pick a folder you own: set JOB_PACKAGE_DIR in .claude/settings.local.json"),
    ]
    optional = [
        (r["claude_cli"], "Claude Code (onboarding, judgment steps)", "npm install -g @anthropic-ai/claude-code"),
        (r["claude --chrome flag"], "Claude in Chrome (profile/alerts stages, LinkedIn extraction; connect with /chrome in Claude Code)",
         "install Claude Code, then run /chrome in it"),
        (r["playwright (apply/)"], "Playwright module (only for SEEK Quick Apply)", "job setup --apply-tools"),
        *([] if seek_status == "not checked" else [(r["network: seek search"], f"Network to SEEK search ({seek_status})", seek_hint)]),
        *seek_browser_rows(r.get("seek browser")),
        (r.get("cloudflared", False), "cloudflared (only for the panel away from home: job panel --remote)",
         "brew install cloudflared (macOS) or https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"),
    ]
    for board, found in r.get("board browsers", {}).items():
        optional.extend(board_browser_rows(board, found))
    optional.extend(r.get("reference_data", []))
    if "windows_long_paths" in r:
        optional.extend([
            (r["npm"], "npm for installing document tools", node_fix),
            (r["chrome"], "Google Chrome for Playwright (SEEK Quick Apply)", "install Google Chrome and reopen PowerShell"),
            (r["windows_long_paths"] is True, "Windows long paths enabled" +
             (" (could not check)" if r["windows_long_paths"] is None else ""),
             r"Use a short folder such as C:\Jobs or ask your administrator to enable Win32 long paths."),
        ])
    return required, optional


def mark(ok: bool, optional: bool = False) -> str:
    sym = ("✓", "-" if optional else "✗")
    enc = sys.stdout.encoding or "ascii"
    try:
        "✓✗".encode(enc)
    except UnicodeEncodeError:
        sym = ("ok", "-" if optional else "x")
    return sym[0] if ok else sym[1]


def show(r: dict) -> int:
    required, optional = report(r)
    for title, rows, opt in (("Required", required, False), ("Optional", optional, True)):
        print(title)
        for ok, what, fix in rows:
            print(f"  {mark(ok, opt)} {what}" + ("" if ok else f"\n      fix: {fix}"))
        print()
    if hint := r.get("macos_tls_hint"):
        print(hint)
        print()
    print("Job sources (platform names for targets.json searches; docs/ADDING-A-SOURCE.md)")
    for x in r.get("sources", []):
        note = "" if x["configured"] else f"\n      not configured: {x['setup'] or 'see docs/ADDING-A-SOURCE.md'}"
        print(f"  {mark(x['configured'], True)} {x['name']} [{'any country' if x['country'] == '*' else x['country']}] {x['description']}{note}")
    print()
    for slug, rows in r.get("methods", {}).items():
        print(f"Access methods ({slug})")
        methods.show(rows)
    bad = sum(not ok for ok, _, _ in required)
    print("Ready to prepare applications" if not bad else f"{bad} thing{'s' if bad > 1 else ''} to fix first")
    return bad


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug", nargs="?")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    a = ap.parse_args()
    from common import list_candidates
    slugs = [a.slug] if a.slug else list_candidates()
    browser = any(methods.seek_backend(s) == "browser" for s in slugs)
    r = gather(seek_probe=not browser)
    if browser:
        import seek_browser
        import seek_budget
        r["seek browser"] = seek_browser.available() | {"budget": seek_budget.status()}
    import board_browser
    import board_budget
    chosen = [board for board in board_budget.BOARDS if any(methods.board_backend(s, board) == "browser" for s in slugs)]
    if chosen:
        found = board_browser.available()
        r["board browsers"] = {board: found | {"budget": board_budget.status(board), "limits": board_budget.LIMITS[board]}
                              for board in chosen}
    r["methods"] = {s: methods.effective(s) for s in slugs} or {"defaults": methods.effective()}
    if a.json:
        print(json.dumps(r, indent=2))
    else:
        show(r)


if __name__ == "__main__":
    main()
