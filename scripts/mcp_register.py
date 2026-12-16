"""Install and remove the job MCP entry using each client's own configuration."""
import argparse
from difflib import unified_diff
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

from common import agent_mode, private_dir, read_json

START = "# >>> job-harness (managed by job mcp register) >>>"
END = "# <<< job-harness <<<"
BLOCK = re.compile(r"^" + re.escape(START) + r"\r?\n.*?^" + re.escape(END) + r"(?:\r?\n|$)", re.M | re.S)
APPS = ("claude-code", "codex", "opencode", "gemini", "cursor")
COMMAND = [str(Path(sys.executable).absolute()), str(Path(__file__).with_name("mcp_server.py").resolve())]


def locations():
    home = Path(os.environ.get("JOB_APPS_HOME", Path.home())).expanduser()
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")).expanduser()
    codex = Path(os.environ.get("CODEX_HOME", home / ".codex")).expanduser()
    return {"claude-code": home / ".claude", "codex": codex / "config.toml",
            "opencode": xdg / "opencode" / "opencode.json", "gemini": home / ".gemini" / "settings.json",
            "cursor": home / ".cursor" / "mcp.json"}


def executable(app):
    return shutil.which({"claude-code": "claude"}.get(app, app))


def installed(app, path):
    return bool(executable(app) or (path if app == "claude-code" else path.parent).is_dir())


def cli(args):
    return subprocess.run([shutil.which(args[0]) or args[0], *args[1:]], capture_output=True, encoding="utf-8", errors="replace", timeout=5, check=False)


def claude_command(action):
    if action == "register":
        return ["claude", "mcp", "add", "--scope", "user", "job", "--", *COMMAND]
    return ["claude", "mcp", "remove", "--scope", "user", "job"]


def claude_registration():
    binary = executable("claude-code")
    if not binary:
        return False, None
    result = cli([binary, "mcp", "get", "job"])
    output = result.stdout
    registered = result.returncode == 0
    match = re.search(r"^\s*Command:\s*(.+)$", output, re.M)
    args = re.search(r"^\s*Args:\s*(.+)$", output, re.M)
    command = match[1].strip() if match else None
    owned = bool(registered and command == COMMAND[0] and args and args[1].strip() == COMMAND[1]
                 and re.search(r"^\s*Scope:\s*User", output, re.M | re.I))
    return registered, {"command": command, "owned": owned} if registered else None


def read_config(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return handle.read()


def codex_config(old, remove):
    blocks = list(BLOCK.finditer(old))
    outside = BLOCK.sub("", old)
    if outside.count(START) or outside.count(END) or len(blocks) > 1:
        raise ValueError("Malformed managed Codex block")
    if remove:
        return outside
    try:
        import tomllib
    except ImportError:
        foreign = re.search(
            r"""^\s*\[+\s*["']?mcp_servers["']?\s*\.\s*["']?job["']?\s*(?:\.|\])|"""
            r"""^\s*["']?mcp_servers["']?\s*(?:=|\.\s*["']?job["']?\s*[.=])""",
            outside, re.M)
        foreign = foreign or any(
            re.search(r"""^\s*["']?job["']?\s*(?:\.|=)""", table, re.M)
            for table in re.split(r"(?m)^\s*\[", outside)
            if re.match(r"""\s*["']?mcp_servers["']?\s*\]""", table))
    else:
        foreign = "job" in tomllib.loads(outside).get("mcp_servers", {})
    if foreign:
        raise ValueError("A foreign [mcp_servers.job] already exists. Remove or rename it first.")
    block = (f"{START}\n[mcp_servers.job]\ncommand = {json.dumps(COMMAND[0], ensure_ascii=False)}\n"
             f"args = {json.dumps(COMMAND[1:], ensure_ascii=False)}\nstartup_timeout_sec = 15\n"
             f"env_vars = ['HARNESS_LINKEDIN_RUN', 'HARNESS_LINKEDIN_PERMITS']\n{END}\n")
    newline = "\r\n" if "\r\n" in old else "\n"
    block = block.replace("\n", newline)
    if blocks:
        match = blocks[0]
        new = old[:match.start()] + block + old[match.end():]
    else:
        new = old + (newline if old and not old.endswith("\n") else "") + block
    try:
        import tomllib
    except ImportError:
        pass
    else:
        tomllib.loads(new)
    return new


def json_config(app, old, previous, remove, guided):
    data = json.loads(old) if old.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    group = "mcp" if app == "opencode" else "mcpServers"
    servers = data.get(group, {})
    if not isinstance(servers, dict):
        raise ValueError(f"Expected a JSON object at {group}")
    entry = ({"type": "local", "command": COMMAND, "enabled": True} if app == "opencode" else
             {"command": COMMAND[0], "args": COMMAND[1:]})
    ownership = dict(previous)
    if remove:
        if "entry" in previous and servers.get("job") == previous["entry"]:
            del servers["job"]
            if not servers and previous.get("created_group"):
                del data[group]
        else:
            if "entry" in previous and "job" in servers:
                print(f"{app}: user-modified job entry preserved")
        ownership = {}
    else:
        if "job" in servers and ("entry" not in previous or servers["job"] != previous["entry"]):
            raise ValueError("A user-managed job entry already exists")
        ownership.update(entry=entry, created_group=previous.get("created_group", group not in data))
        data[group] = servers | {"job": entry}
    if app == "opencode":
        permission = {"bash": "deny", "edit": "deny"}
        if remove or not guided:
            if previous.get("permission") and data.get("permission") == permission:
                del data["permission"]
            ownership.pop("permission", None)
        elif "permission" not in data:
            data["permission"] = permission
            ownership["permission"] = True
        elif not previous.get("permission") or data["permission"] != permission:
            print("opencode: existing permission settings preserved")
            ownership.pop("permission", None)
    if data == (json.loads(old) if old.strip() else {}):
        return old, ownership
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n", ownership


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".job-mcp-", delete=False) as handle:
        temp = Path(handle.name)
    try:
        temp.write_bytes(content.encode("utf-8"))        # the line endings are already the file's own; text mode would double \r on Windows
        if path.exists():
            shutil.copymode(path, temp)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def write_config(path, new):
    if path.exists():
        prefix = path.name + ".job-harness-backup-"
        shutil.copy2(path, path.with_name(prefix + str(time.time_ns())))
        for stale in sorted(path.parent.glob(prefix + "*"), reverse=True)[5:]:
            stale.unlink()
    atomic_write(path, new)


def change(app, path, registry, remove, dry, guided):
    action = "unregister" if remove else "register"
    if app == "claude-code":
        command = claude_command(action)
        if dry or not executable(app):
            print(shlex.join(command))
            return
        registered, detail = claude_registration()
        if remove and (not detail or not detail["owned"] or not registry.get(app)):
            print(f"{app}: no managed entry to remove")
            return
        if not remove and registered:
            if detail and detail["owned"] and registry.get(app):
                print(f"{app}: already registered")
                return
            raise ValueError("A user-managed job entry already exists")
        result = cli(command)
        if result.returncode:
            raise ValueError(result.stderr.strip() or result.stdout.strip() or "Claude MCP command failed")
        if remove:
            registry.pop(app, None)
        else:
            registry[app] = True
        print(f"{app}: {action} complete")
        return
    old = read_config(path) if path.exists() else ""
    if app == "codex":
        new = codex_config(old, remove)
    else:
        previous = registry.get(app, {}).get(str(path), {})
        new, updated = json_config(app, old, previous, remove, guided)
    if dry:
        print(f"{app}: {path}")
        print("".join(unified_diff(old.splitlines(True), new.splitlines(True), "before", "after")), end="")
        return
    if new != old:
        write_config(path, new)
    if app != "codex":
        if updated:
            registry.setdefault(app, {})[str(path)] = updated
        elif app in registry:
            registry[app].pop(str(path), None)
            if not registry[app]:
                del registry[app]
    print(f"{app}: {action} complete" if new != old else f"{app}: no changes")


def command_exists(command):
    if not isinstance(command, str) or not command:
        return False
    return bool(shutil.which(command))


def status_line(app, path, present):
    command = None
    registered = False
    if app == "claude-code":
        registered, detail = claude_registration()
        command = detail["command"] if detail else None
    elif path.is_file():
        raw = read_config(path)
        if app == "codex":
            try:
                import tomllib
            except ImportError:
                match = re.search(r'(?m)^\[mcp_servers\.job\]\s*$([^\[]*)', raw)
                found = re.search(r'(?m)^command\s*=\s*("(?:[^"\\]|\\.)*")', match[1]) if match else None
                registered, command = bool(match), json.loads(found[1]) if found else None
            else:
                entry = tomllib.loads(raw).get("mcp_servers", {}).get("job")
                registered = entry is not None
                command = entry.get("command") if isinstance(entry, dict) else None
        else:
            group = "mcp" if app == "opencode" else "mcpServers"
            entry = json.loads(raw).get(group, {}).get("job")
            registered = entry is not None
            command = entry.get("command") if isinstance(entry, dict) else None
            if isinstance(command, list):
                command = command[0] if command else None
    result = (f"{app}: installed={'yes' if present else 'no'}, registered={'yes' if registered else 'no'}, "
              f"command exists={'yes' if command_exists(command) else 'no'}")
    if app in ("claude-code", "codex"):
        binary = executable(app)
        flag = "auth" if app == "claude-code" else "login"
        signed = "unknown"
        if binary:
            try:
                check = cli([binary, flag, "status"])
                signed = "yes" if check.returncode == 0 else "no"
                if app == "claude-code" and check.stdout.lstrip().startswith("{"):
                    signed = "yes" if json.loads(check.stdout).get("loggedIn") else "no"
            except (OSError, subprocess.TimeoutExpired, ValueError):
                pass
        result += f", signed in={signed}"
    print(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("register", "unregister", "status"))
    parser.add_argument("--app", choices=(*APPS, "all"), default="all")
    parser.add_argument("--dry", action="store_true")
    args = parser.parse_args()
    registry_path = private_dir() / "registered.json"
    registry = read_json(registry_path, {}) if args.action != "status" else {}
    guided = agent_mode() == "guided" if args.action == "register" else False
    failed = False
    paths = locations()
    for app in APPS if args.app == "all" else (args.app,):
        path = paths[app]
        present = installed(app, path)
        try:
            if args.action == "status":
                status_line(app, path, present)
            elif not present:
                print(f"{app}: not installed, skipped")
            else:
                previous = json.dumps(registry, sort_keys=True)
                change(app, path, registry, args.action == "unregister", args.dry, guided)
                if not args.dry and json.dumps(registry, sort_keys=True) != previous:
                    atomic_write(registry_path, json.dumps(registry, indent=2) + "\n")
        except (OSError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
            print(f"{app}: {exc}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
