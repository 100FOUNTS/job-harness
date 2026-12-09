"""Serve job-harness MCP over JSON-only Streamable HTTP."""
from __future__ import annotations

import argparse
from collections import OrderedDict, deque
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
import json
import re
import secrets
import signal
import sys
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from common import private_dir
from mcp_server import Server, TOOLS, compact, error, invalid_constant
from panel import TunnelError, start_tunnel, stop_process
from passphrase import atomic_file

MAX_BODY = 1024 * 1024
AUTH_WINDOW = 60
AUTH_FAILURES = 10
MAX_CLIENTS = 4096
MAX_SESSIONS = 256


def token_file():
    return private_dir() / "mcp_http.json"


def digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def load_digest():
    try:
        record = json.loads(token_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    value = record.get("sha256") if isinstance(record, dict) else None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Invalid MCP token file. Run `job mcp token --rotate`.")
    return value


def issue_token(rotate):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SystemExit("Run `job mcp token` in your own interactive terminal.")
    token = secrets.token_urlsafe(32)
    try:
        atomic_file(token_file(), compact({"sha256": digest(token)}).encode(), create_only=not rotate)
    except FileExistsError:
        raise SystemExit("An MCP token already exists. Use `job mcp token --rotate` to replace it.")
    print(token)


class HTTPServer(ThreadingHTTPServer):
    def __init__(self, port, remote=False, allow_writes=False):
        self.require_token = load_digest() is not None
        if remote and not self.require_token:
            raise ValueError("Run `job mcp token` before starting remote MCP.")
        self.remote = remote
        self.tunnel_host = None
        self.auth_lock = Lock()
        self.failures = OrderedDict()
        # Serialize MCP calls so concurrent HTTP requests do not race candidate file writes.
        self.dispatch_lock = Lock()
        self.sessions = OrderedDict()
        self.tools = {
            name: entry for name, entry in TOOLS.items()
            if not remote or (not name.startswith("browser_") and
                              (allow_writes or entry[1].get("annotations", {}).get("readOnlyHint") is True))
        }
        super().__init__(("127.0.0.1", port), Handler)

    def authorize(self, client, token):
        with self.auth_lock:
            now = monotonic()
            failures = self.failures.get(client, deque())
            while failures and failures[0] <= now - AUTH_WINDOW:
                failures.popleft()
            try:
                expected = load_digest()
            except (OSError, ValueError):
                return 503
            if expected is None and not self.require_token:
                return 200
            if token and expected and hmac.compare_digest(digest(token), expected):
                return 200
            if len(failures) >= AUTH_FAILURES:
                return 429
            failures.append(now)
            self.failures[client] = failures
            self.failures.move_to_end(client)
            if len(self.failures) > MAX_CLIENTS:
                self.failures.popitem(last=False)
            return 401

    def dispatch(self, message, session):
        with self.dispatch_lock:
            initialize = (isinstance(message, dict) and message.get("method") == "initialize")
            if initialize:
                if session is not None:
                    return 400, error(None, -32600, "Initialize must start a new session"), None
                dispatcher = Server()
                dispatcher.tools = self.tools
                result = dispatcher.dispatch(message)
                if result and "result" in result:
                    session = secrets.token_urlsafe(32)
                    self.sessions[session] = dispatcher
                    if len(self.sessions) > MAX_SESSIONS:
                        self.sessions.popitem(last=False)
                return 200 if result else 202, result, session
            if session is None:
                return 400, error(None, -32600, "Mcp-Session-Id required"), None
            if session not in self.sessions:
                return 404, error(None, -32600, "Unknown MCP session"), None
            self.sessions.move_to_end(session)
            dispatcher = self.sessions[session]
            if isinstance(message, list):
                result = [reply for item in message if (reply := dispatch_request(dispatcher, item)) is not None]
                if not message:
                    result = error(None, -32600, "Empty batch")
            else:
                result = dispatch_request(dispatcher, message)
            return (200, result, None) if result else (202, None, None)


def dispatch_request(dispatcher, message):
    if isinstance(message, dict) and message.get("method") == "initialize":
        return error(message.get("id"), -32600, "Initialize must be a standalone request")
    return dispatcher.dispatch(message)


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *_):
        """Keep request data out of server logs."""

    def reply(self, status, result=None, **headers):
        body = compact(result).encode("utf-8", errors="backslashreplace") if result is not None else b""
        self.send_response(status)
        if body:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def valid_endpoint(self):
        if self.path != "/mcp":
            self.reply(404)
            return False
        host = self.headers.get("Host", "").lower()
        tunnel_host = self.server.tunnel_host
        loopback = {"127.0.0.1", "localhost"}
        hosts = loopback | {f"{name}:{self.server.server_port}" for name in loopback}
        if tunnel_host:
            hosts.update((tunnel_host, f"{tunnel_host}:443"))
        origins = self.headers.get_all("Origin", [])
        allowed_origins = [[f"https://{tunnel_host}"], [f"https://{tunnel_host}:443"]] if tunnel_host else []
        if (len(self.headers.get_all("Host", [])) != 1 or host not in hosts or
                (origins and origins not in allowed_origins)):
            self.reply(403)
            return False
        return True

    def client_ip(self):
        # Quick tunnels forward Cloudflare's client address over a loopback connection.
        if self.server.tunnel_host and self.headers.get("CF-Ray"):
            try:
                return str(ip_address(self.headers.get("CF-Connecting-IP", "")))
            except ValueError:
                pass
        return self.client_address[0]

    def method_not_allowed(self):
        if self.valid_endpoint():
            self.reply(405, Allow="POST")

    do_GET = do_DELETE = do_HEAD = do_OPTIONS = method_not_allowed

    def do_POST(self):
        if not self.valid_endpoint():
            return
        auth = self.headers.get_all("Authorization", [])
        scheme, _, token = auth[0].partition(" ") if len(auth) == 1 else ("", "", "")
        status = self.server.authorize(self.client_ip(), token if scheme.lower() == "bearer" else "")
        if status != 200:
            headers = {401: {"WWW-Authenticate": "Bearer"}, 429: {"Retry-After": str(AUTH_WINDOW)}}
            self.reply(status, **headers.get(status, {}))
            return
        if self.headers.get_content_type() != "application/json":
            self.reply(415)
            return
        lengths = self.headers.get_all("Content-Length", [])
        if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0]) or
                "Transfer-Encoding" in self.headers):
            self.reply(400)
            return
        length = int(lengths[0])
        if length > MAX_BODY:
            self.reply(413)
            return
        try:
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("Incomplete request body")
            message = json.loads(body.decode("utf-8"), parse_constant=invalid_constant)
        except (ValueError, RecursionError):
            self.reply(400, error(None, -32700, "Parse error"))
            return
        status, result, session = self.server.dispatch(message, self.headers.get("Mcp-Session-Id"))
        self.reply(status, result, **({"Mcp-Session-Id": session} if session else {}))


def serve(port, remote, allow_writes):
    tunnel = None
    with HTTPServer(port, remote, allow_writes) as server:
        try:
            if remote:
                tunnel, url = start_tunnel(server.server_port)
                server.tunnel_host = urlsplit(url).hostname
                print(f"MCP endpoint: {url}/mcp (use your MCP token as an Authorization bearer)", flush=True)
            else:
                print(f"MCP endpoint: http://127.0.0.1:{server.server_port}/mcp", flush=True)
            server.timeout = 1
            while tunnel is None or tunnel.poll() is None:
                server.handle_request()
            raise SystemExit("The MCP tunnel stopped. Restart remote MCP to get a new address.")
        except KeyboardInterrupt:
            pass
        finally:
            stop_process(tunnel)


def interrupt(*_):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    http = commands.add_parser("http")
    http.add_argument("--port", type=int, default=8766)
    http.add_argument("--remote", action="store_true")
    http.add_argument("--allow-writes", action="store_true")
    commands.add_parser("token").add_argument("--rotate", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "token":
            issue_token(args.rotate)
        else:
            if not 0 <= args.port <= 65535:
                parser.error("--port must be between 0 and 65535")
            signal.signal(signal.SIGTERM, interrupt)
            serve(args.port, args.remote, args.allow_writes)
    except (OSError, TunnelError, ValueError) as exc:
        raise SystemExit(str(exc))


if __name__ == "__main__":
    main()
