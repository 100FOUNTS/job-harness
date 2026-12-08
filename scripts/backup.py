"""Create, list or restore local snapshots of the candidates directory."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tarfile
from copy import copy
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from uuid import uuid4

from common import ROOT, candidates_dir, data_dir, private_dir

ARCHIVE = re.compile(r"candidates-\d{8}T\d{12}Z-[0-9a-f]{12}\.tar\.gz")


def within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def backup_dir() -> Path:
    path = Path(os.environ.get("JOB_BACKUP_DIR") or private_dir() / "backups").expanduser().resolve()
    if any(within(path, root.resolve()) for root in (ROOT, data_dir(), candidates_dir())):
        raise ValueError("The backup folder must be outside the repository and data folders.")
    return path


def archives(folder: Path) -> list[Path]:
    return sorted((p for p in folder.glob("candidates-*.tar.gz")
                   if ARCHIVE.fullmatch(p.name) and p.is_file() and not p.is_symlink()), reverse=True)


def entries(root: Path):
    """Walk the candidate tree without following directory symlinks."""
    for path in sorted(root.iterdir()):
        if path.name in (".browser", "__pycache__") or path.name.endswith(".pyc"):
            continue
        info = path.lstat()
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise ValueError(f"Unsupported candidate file type: {path}")
        yield path, info
        if stat.S_ISDIR(info.st_mode):
            yield from entries(path)


def inventory(root: Path):
    listing = list(entries(root))
    digest = hashlib.sha256()
    for path, info in listing:
        directory = stat.S_ISDIR(info.st_mode)
        record = (path.relative_to(root).as_posix(), directory,
                  0 if directory else info.st_size, 0 if directory else info.st_mtime_ns)
        digest.update(json.dumps(record).encode("ascii") + b"\n")
    return listing, digest.hexdigest()


def run() -> None:
    root = candidates_dir().resolve()
    folder = backup_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    manifest = folder / "manifest.json"
    listing, digest = inventory(root)
    current = archives(folder)
    try:
        previous = json.loads(manifest.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        previous = None
    if current and previous == {"archive": current[0].name, "digest": digest}:
        for old in current[5:]:
            old.unlink(missing_ok=True)
        print("unchanged")
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    name = f"candidates-{stamp}-{uuid4().hex[:12]}.tar.gz"
    with TemporaryDirectory(dir=folder) as work:
        pending = Path(work) / name
        with pending.open("xb") as stream:
            pending.chmod(0o600)
            with tarfile.open(fileobj=stream, mode="w:gz", dereference=True) as archive:
                for path, _ in listing:
                    archive.add(path, arcname=path.relative_to(root).as_posix(), recursive=False)
        if inventory(root)[1] != digest:
            raise ValueError("Candidate files changed during backup. Run the backup again.")
        metadata = Path(work) / "manifest.json"
        metadata.write_text(json.dumps({"archive": name, "digest": digest}) + "\n", encoding="utf-8")
        pending.replace(folder / name)
        metadata.replace(manifest)
    for old in archives(folder)[5:]:
        old.unlink(missing_ok=True)
    print(name)


def safe_members(archive: tarfile.TarFile):
    """Reject traversal, special files and links on all supported Python versions."""
    seen = set()
    for member in archive.getmembers():
        path = PurePosixPath(member.name)
        if (not path.parts or path.is_absolute() or ".." in path.parts
                or "\\" in member.name or ":" in member.name or path in seen
                or not (member.isfile() or member.isdir())):
            raise ValueError(f"Unsafe archive member: {member.name}")
        seen.add(path)
        if not hasattr(tarfile, "data_filter"):
            member = copy(member)
            member.mode = 0o700 if member.isdir() or member.mode & 0o100 else 0o600
            member.uid = member.gid = -1
            member.uname = member.gname = ""
        yield member


def restore(name: str, target: Path) -> None:
    folder = backup_dir()
    if not ARCHIVE.fullmatch(name) or folder / name not in archives(folder):
        raise ValueError(f"Unknown backup: {name}")
    target = target.expanduser()
    if os.path.lexists(target):
        raise ValueError("Restore needs a new folder.")
    target = target.resolve()
    if within(target, candidates_dir().resolve()):
        raise ValueError("Restore target must be outside the candidates folder.")
    with tarfile.open(folder / name, "r:gz") as archive:
        members = list(safe_members(archive))
        target.mkdir(parents=True, mode=0o700)
        try:
            options = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
            archive.extractall(target, members=members, **options)
        except (OSError, tarfile.TarError, ValueError):
            shutil.rmtree(target)
            raise
    print(f"Restored {name} to {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("run")
    commands.add_parser("list")
    recover = commands.add_parser("restore")
    recover.add_argument("name")
    recover.add_argument("--to", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == "list":
            for path in archives(backup_dir()):
                print(path.name)
        elif args.command == "restore":
            restore(args.name, args.to)
        else:
            run()
    except (OSError, ValueError, tarfile.TarError) as exc:
        sys.exit(f"Backup: {exc}")


if __name__ == "__main__":
    main()
