"""Shared helpers: candidate paths, JSON, HTTP and dates.

Standard library only, so every script runs from cron/launchd without installing anything.
"""
from __future__ import annotations

import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from copy import copy
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

for _s in (sys.stdout, sys.stderr):      # Windows defaults to cp1252 and crashes on arrows and emoji
    if hasattr(_s, "reconfigure") and (_s.encoding or "").lower().replace("-", "") != "utf8":
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
HARNESS_VERSION = "0.13.0"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")


def plugin_mode() -> bool:
    """True when the harness runs from Claude Code's plugin cache (installed from a marketplace), not from a clone.
    Decided by the path alone: hooks get CLAUDE_PLUGIN_ROOT but the Bash tool does not, and both must agree."""
    parts = tuple(part.casefold() for part in ROOT.parts) if sys.platform == "win32" else ROOT.parts
    return any(a == "plugins" and b in ("cache", "marketplaces") for a, b in zip(parts, parts[1:]))


def data_dir() -> Path:
    """Where the person's data lives. JOB_DATA_DIR; else ~/job-harness-data when installed as a plugin (outside the
    plugin code, so updates never touch it, and not in ${CLAUDE_PLUGIN_DATA}, which Claude deletes on uninstall and
    which the Bash tool cannot see); else, in a clone, the repo itself (today's layout)."""
    if os.environ.get("JOB_DATA_DIR"):
        return Path(os.environ["JOB_DATA_DIR"]).expanduser()
    return Path.home() / "job-harness-data" if plugin_mode() else ROOT


def agent_mode() -> str:
    """Use developer mode only when settings.json explicitly selects it."""
    try:
        settings = read_json(data_dir() / "settings.json", {})
    except ValueError:
        return "guided"
    mode = settings.get("agent_mode") if isinstance(settings, dict) else None
    return "developer" if isinstance(mode, str) and mode.lower() == "developer" else "guided"


def setting(name: str, default: str) -> str:
    """A JOB_* setting: the environment first, then <data dir>/settings.json `env` (plugin users), then the repo's
    .claude/settings.local.json `env` (so a run started from another folder or a schedule installed from a plain
    shell still honours the owner's choice), then default."""
    if name in os.environ:
        return os.environ[name]
    for f in (data_dir() / "settings.json", ROOT / ".claude/settings.local.json"):
        env = read_json(f, {}).get("env", {})
        if name in env:
            return str(env[name])
    return default


def workspace(project_dir: Any) -> bool:
    """Is this Claude project a job-harness workspace? Clone: the repo folder. Plugin: the data folder (or inside it),
    or any folder holding a `.job-harness` marker file."""
    p = Path(project_dir or ".").expanduser().resolve()
    if not plugin_mode():
        return p == ROOT.resolve()
    d = data_dir().resolve()
    return (p / ".job-harness").exists() or d.exists() and (p == d or d in p.parents)


def private_dir() -> Path:
    """The person's private harness folder, outside the data folder an agent works in: the panel password, the
    passphrase, the signing key, send permits and (roadmap #14) browser profiles. JOB_PRIVATE_DIR overrides it (tests).
    The hook blocks reading it; an agent sandboxed to the data folder cannot write it."""
    if os.environ.get("JOB_PRIVATE_DIR"):
        return Path(os.environ["JOB_PRIVATE_DIR"]).expanduser()
    return Path.home() / ".config" / "job-harness"


def candidates_dir() -> Path:
    return Path(os.environ.get("JOB_CANDIDATES_DIR", data_dir() / "candidates")).expanduser()


def migrate_browser_profile(old: Path, new: Path) -> Path:
    """Move the saved session once Chrome has released the old profile."""
    if os.path.lexists(new) or not old.is_dir():
        return new
    for lock in ("SingletonLock", "SingletonSocket", "lockfile"):
        if os.path.lexists(old / lock):
            print(f"Keeping browser profile at {old}: {lock} is present.", file=sys.stderr)
            return old
    new.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(old), str(new))
    print(f"Moved browser profile from {old} to {new}.", file=sys.stderr)
    return new


def browser_dir(slug: str) -> Path:
    """Keep the scripted browser's saved session outside the data workspace."""
    return migrate_browser_profile(data_dir() / ".browser" / slug, private_dir() / "browser" / slug)


def stop_file() -> Path:
    return data_dir() / "STOP"


def reference_dir() -> Path:
    """Public reference data shipped alongside the harness code."""
    return ROOT / "reference"


def sponsors_file() -> Path:
    return data_dir() / "data" / "sponsors.json"


def learn_dir() -> Path:
    return data_dir() / "learn"


def tools_dir() -> Path:
    """Where the document/PDF Node tools (node_modules) live. Plugin: in the data dir, so a plugin update (which replaces
    the code folder) never removes them. Clone: next to the generators, as always."""
    return data_dir() / "tools" if plugin_mode() else ROOT / "templates" / "docs"


def apply_tools_dir() -> Path:
    return data_dir() / "tools" / "apply" if plugin_mode() else ROOT / "apply"


def node_env(tools: Path | None = None) -> dict[str, str] | None:
    """Environment for every `node` child. Plugin: NODE_PATH (CommonJS require) and JOB_NODE_MODULES (ESM import, which
    ignores NODE_PATH) point at the tools folder. Clone: None, i.e. inherit, exactly as before."""
    if not plugin_mode():
        return None
    mods = str((tools or tools_dir()) / "node_modules")
    env = dict(os.environ)
    env["NODE_PATH"] = os.pathsep.join(x for x in (mods, env.get("NODE_PATH", "")) if x)
    env["JOB_NODE_MODULES"] = mods
    return env


def remember_root() -> None:
    """Plugin: note where the current harness code is in <data dir>/.harness_root, which the schedule launcher reads,
    so a schedule keeps working after a plugin update moves the code. Cheap, never raises; no-op in a clone."""
    if not plugin_mode():
        return
    f = data_dir() / ".harness_root"
    try:
        if not f.is_file() or f.read_text(encoding="utf-8").strip() != str(ROOT):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(str(ROOT) + "\n", encoding="utf-8")
    except OSError:
        pass


def cand_dir(slug: str) -> Path:
    d = candidates_dir() / slug
    if not d.exists():
        raise SystemExit(f"Candidate '{slug}' does not exist in {candidates_dir()}. Use: job new <slug>")
    return d


def list_candidates() -> list[str]:
    base = candidates_dir()
    return sorted(p.name for p in base.iterdir() if p.is_dir() and (p / "intake.json").exists()) if base.exists() else []


def read_json(path: Path, default: Any = None) -> Any:
    path = Path(path)
    if not path.exists():
        if default is not None:
            return default
        raise SystemExit(f"Missing file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return path


def load_intake(slug: str) -> dict[str, Any]:
    return read_json(cand_dir(slug) / "intake.json")


def today() -> str:
    return date.today().isoformat()


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def run_dir(slug: str, day: str | None = None) -> Path:
    """Dated data folder: candidates/<slug>/data/YYYY-MM-DD/."""
    d = cand_dir(slug) / "data" / (day or today())
    d.mkdir(parents=True, exist_ok=True)
    return d


def keep_previous(path: Path) -> None:
    """A second run on the same day must not erase the first: the earlier file becomes <name>.<HHMMSS>.json."""
    path = Path(path)
    if path.exists():
        stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%H%M%S")
        path.replace(path.with_name(f"{path.stem}.{stamp}{path.suffix}"))        # replace: Windows refuses rename onto an existing file


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class _RestrictedRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed: Callable[[str], bool]):
        self.allowed = allowed

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.allowed(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def macos_ca_bundle() -> Path:
    return data_dir() / ".cache" / "macos-ca-bundle.pem"


def _macos_ssl_context() -> ssl.SSLContext:
    bundle = macos_ca_bundle()
    if not bundle.is_file():
        certificates = []
        for keychain in ("/System/Library/Keychains/SystemRootCertificates.keychain",
                         "/Library/Keychains/System.keychain"):
            result = subprocess.run(
                ["/usr/bin/security", "find-certificate", "-a", "-p", keychain],
                capture_output=True, timeout=15, check=False)
            if result.returncode == 0 and b"-----BEGIN CERTIFICATE-----" in result.stdout:
                certificates.append(result.stdout.rstrip() + b"\n")
        if not certificates:
            raise OSError("macOS system keychains did not export any certificates")
        bundle.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=bundle.parent, prefix=bundle.name + ".", delete=False) as pem:
            temporary = Path(pem.name)
            try:
                pem.write(b"".join(certificates))
                pem.close()
                os.replace(temporary, bundle)
            finally:
                temporary.unlink(missing_ok=True)
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=str(bundle))
    return context


def _opener_with_context(opener: urllib.request.OpenerDirector,
                         context: ssl.SSLContext) -> urllib.request.OpenerDirector:
    """Keep source-specific pacing, cookies and redirect policy on the verified retry."""
    retry = urllib.request.OpenerDirector()
    for handler in opener.handlers:
        # ProxyHandler installs closures bound to that instance when constructed.
        clone = (urllib.request.ProxyHandler(handler.proxies)
                 if type(handler) is urllib.request.ProxyHandler else copy(handler))
        if isinstance(clone, urllib.request.HTTPSHandler):
            clone._context = context
        retry.add_handler(clone)
    return retry


def http_get(url: str, timeout: int = 25, *, redirect_ok: Callable[[str], bool] | None = None,
             opener: urllib.request.OpenerDirector | None = None, follow_redirects: bool = True,
             read_error_body: bool = False) -> tuple[int, str]:
    """GET a page. opener: a source's own opener (pacing, cookies). redirect_ok: follow only redirects it accepts.
    follow_redirects=False: stop at the first redirect (its status is returned). read_error_body: keep the start
    of any HTTP error page.
    Keep a bounded 403/429 body so sources can distinguish a challenge from a bare error."""
    def fetch(context: ssl.SSLContext | None = None) -> tuple[int, str]:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-AU,en;q=0.9"})
        try:
            if opener is not None:
                selected = _opener_with_context(opener, context) if context is not None else opener
                response = selected.open(req, timeout=timeout)
            elif context is not None:
                response = urllib.request.urlopen(req, timeout=timeout, context=context)
            else:
                response = urllib.request.urlopen(req, timeout=timeout)
            with response as r:
                return r.status, r.read().decode("utf-8", errors="ignore")
        except urllib.error.HTTPError as e:
            with e:
                try:
                    body = e.read(256 * 1024).decode("utf-8", errors="ignore") if (read_error_body or e.code in (403, 429)) and e.fp else ""
                except OSError:
                    body = ""
                return e.code, body

    try:
        if opener is None and not follow_redirects:
            opener = urllib.request.build_opener(_NoRedirect())
        elif opener is None and redirect_ok is not None:
            opener = urllib.request.build_opener(_RestrictedRedirect(redirect_ok))
        return fetch()
    except Exception as e:  # network errors are reported, never raised into the daily run
        reason = e.reason if isinstance(e, urllib.error.URLError) else e
        if sys.platform == "darwin" and isinstance(reason, ssl.SSLCertVerificationError):
            try:
                return fetch(_macos_ssl_context())
            except Exception as retry_error:
                return 0, str(retry_error)
        return 0, str(e)


def emit(data: Any, as_json: bool) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2) if as_json else data)


if __name__ == "__main__":  # python3 scripts/common.py where|init
    import sys
    if sys.argv[1:] == ["init"]:
        data_dir().mkdir(parents=True, exist_ok=True)
        (data_dir() / ".job-harness").touch()
    print(f"mode: {'plugin' if plugin_mode() else 'clone'}\ndata: {data_dir()}\ncandidates: {candidates_dir()}")
