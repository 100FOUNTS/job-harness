"""Keep passphrase hashing, retry state and signing material in the owner's private directory."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from getpass import getpass
from pathlib import Path
from typing import Any

from common import private_dir
from tracker import origin

SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}
PBKDF2_ITERATIONS = 600_000                # OWASP's figure for PBKDF2-HMAC-SHA256


def hash_password(password: str, salt: bytes | None = None, algo: str | None = None) -> dict[str, Any]:
    """scrypt when this Python has it; PBKDF2-HMAC-SHA256 otherwise (macOS's own Python 3.9 is built on LibreSSL, which
    has no scrypt). The record says which, so a password set with one still verifies after a Python upgrade."""
    salt = salt or os.urandom(16)
    algo = algo or ("scrypt" if hasattr(hashlib, "scrypt") else "pbkdf2_sha256")
    if algo == "scrypt":
        return {"version": 1, "algo": "scrypt", **SCRYPT, "salt": salt.hex(),
                "hash": hashlib.scrypt(password.encode("utf-8"), salt=salt, **SCRYPT).hex()}
    return {"version": 1, "algo": "pbkdf2_sha256", "iterations": PBKDF2_ITERATIONS, "salt": salt.hex(),
            "hash": hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS).hex()}


def verify_password(password: str, rec: dict[str, Any] | None) -> bool:
    """Constant-time check against a stored record; anything malformed (or scrypt on a Python without it) is simply 'no'."""
    try:
        want, salt = bytes.fromhex(rec["hash"]), bytes.fromhex(rec["salt"])     # type: ignore[index]
        if rec.get("algo", "scrypt") == "pbkdf2_sha256":                         # type: ignore[union-attr]
            it = int(rec["iterations"])                                          # type: ignore[index]
            if not 100_000 <= it <= 10_000_000:
                return False
            got = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, it)
        else:
            params = {k: int(rec[k]) for k in ("n", "r", "p", "dklen")}        # type: ignore[index]
            if not (2 <= params["n"] <= 2 ** 16 and 1 <= params["r"] <= 16 and 1 <= params["p"] <= 4 and 16 <= params["dklen"] <= 64):
                return False
            got = hashlib.scrypt(password.encode("utf-8"), salt=salt, **params)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return False
    return hmac.compare_digest(got, want)


MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60


class Refused(SystemExit):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.reason = code


def atomic_file(path: Path, content: bytes, *, create_only: bool = False) -> None:
    """Publish complete private files, even when two processes start at once."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        if create_only:
            os.link(name, path)
        else:
            os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def password_file() -> Path:
    return private_dir() / "passphrase.json"


def configured() -> bool:
    return password_file().is_file()


def verify(passphrase: str) -> bool:
    """Serialize attempts across CLI and panel processes, including after a restart."""
    if not configured():
        raise Refused("setup", "Run `job passphrase set` in your terminal first.")
    db = private_dir() / "passphrase_attempts.db"
    os.close(os.open(db, os.O_CREAT | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(db, timeout=15)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS attempts (failures INTEGER, until REAL)")
        con.execute("BEGIN IMMEDIATE")
        failures, until = con.execute("SELECT failures, until FROM attempts").fetchone() or (0, 0)
        now = time.time()
        if until > now:
            raise Refused("locked", "Too many attempts. Try again in 15 minutes.")
        if until:
            failures = 0
        rec = json.loads(password_file().read_text(encoding="utf-8"))
        ok = verify_password(passphrase, rec)
        con.execute("DELETE FROM attempts")
        if not ok:
            failures += 1
            con.execute("INSERT INTO attempts VALUES (?, ?)",
                        (failures, now + LOCK_SECONDS if failures >= MAX_FAILURES else 0))
    if not ok and failures >= MAX_FAILURES:
        raise Refused("locked", "Too many attempts. Try again in 15 minutes.")
    return ok


def sign_key(*, create: bool = False) -> bytes:
    path = private_dir() / "sign_key"
    if create and not path.exists():
        try:
            atomic_file(path, secrets.token_bytes(32), create_only=True)
        except FileExistsError:
            pass
    key = path.read_bytes()
    if len(key) != 32:
        raise ValueError("Invalid signing key")
    return key


def set_passphrase() -> None:
    if not sys.stdin.isatty() or origin() == "agent":
        raise SystemExit("Run `job passphrase set` in your own interactive terminal.")
    first = getpass("New passphrase: ")
    if len(first) < 8:
        raise SystemExit("Use at least 8 characters.")
    if first != getpass("Repeat passphrase: "):
        raise SystemExit("Passphrases do not match.")
    atomic_file(password_file(), json.dumps(hash_password(first)).encode("utf-8"))
    print("Passphrase saved.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("set", "status"))
    if parser.parse_args().action == "set":
        set_passphrase()
    else:
        print("Passphrase is set." if configured() else "Run `job passphrase set` in your terminal.")


if __name__ == "__main__":
    main()
