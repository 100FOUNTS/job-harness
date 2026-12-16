"""Create or remove a double-click shortcut for the local panel."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shlex
import sys
from pathlib import Path

from common import ROOT, private_dir, read_json
from passphrase import atomic_file


def shortcuts() -> dict[Path, bytes]:
    home = Path.home()
    desktop = home / "Desktop"
    job = str(ROOT / "bin" / "job")
    python = str(Path(sys.executable).absolute())
    system = platform.system()
    if system == "Darwin":
        cmd = shlex.join([python, job, "panel"])
        return {desktop / "Job Panel.command": f"#!/bin/sh\nexec {cmd}\n".encode()}
    if system == "Windows":
        desktop = Path(os.environ.get("OneDrive", str(home))) / "Desktop" if not desktop.is_dir() else desktop
        def quote(value: str) -> str:
            return '"' + value.replace("%", "%%") + '"'
        return {desktop / "Job Panel.bat": f"@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n{quote(python)} {quote(job)} panel\r\n".encode()}
    if system != "Linux":
        raise SystemExit(f"Unsupported launcher platform: {system}")
    def desktop_arg(value: str) -> str:
        escaped = "".join("\\" + c if c in '\\"\x60$' else c for c in value)
        return '"' + escaped.replace("\\", "\\\\").replace("%", "%%") + '"'
    entry = ("[Desktop Entry]\nType=Application\nName=Job Panel\nTerminal=true\n"
             f"Exec={desktop_arg(python)} {desktop_arg(job)} panel\n").encode()
    paths = [home / ".local/share/applications/job-panel.desktop"]
    if desktop.is_dir():
        paths.append(desktop / "job-panel.desktop")
    return dict.fromkeys(paths, entry)


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def manage(remove: bool = False) -> list[str]:
    manifest = private_dir() / "launcher.json"
    owned = read_json(manifest, {})
    messages = []
    entries = {Path(name): b"" for name in owned} if remove else shortcuts()
    for path, content in entries.items():
        name = str(path)
        matches = (not path.is_symlink() and path.is_file() and
                   digest(path.read_bytes()) == owned.get(name))
        if remove:
            if matches:
                path.unlink()
                messages.append(f"Removed {path}")
            elif path.exists() or path.is_symlink():
                messages.append(f"Skipped changed shortcut {path}")
            owned.pop(name, None)
        elif path.exists() or path.is_symlink():
            messages.append(f"Already installed at {path}" if matches else f"Skipped existing file {path}")
        else:
            atomic_file(path, content, create_only=True)
            if path.suffix in (".command", ".desktop"):
                path.chmod(0o700)
            owned[name] = digest(content)
            messages.append(f"Created {path}")
        atomic_file(manifest, (json.dumps(owned, indent=2) + "\n").encode())
    return messages


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remove", action="store_true", help="remove the shortcuts created by job launcher")
    for message in manage(parser.parse_args().remove):
        print(message)


if __name__ == "__main__":
    main()
