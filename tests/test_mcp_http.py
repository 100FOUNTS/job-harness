"""Exercise real HTTP parsing without requiring the sandbox to bind a port."""
from contextlib import ExitStack
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import mcp_http
from mcp_server import Server, TOOLS


def rpc(method, **params):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


class MCPHTTPTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        temp = self.stack.enter_context(TemporaryDirectory())
        self.stack.enter_context(patch.dict(os.environ, JOB_PRIVATE_DIR=temp, JOB_DATA_DIR=temp,
                                     JOB_CANDIDATES_DIR=temp))
        self.bind = self.stack.enter_context(patch.object(mcp_http.HTTPServer, "server_bind"))
        self.stack.enter_context(patch.object(mcp_http.HTTPServer, "server_activate"))
        self.token = self.issue()
        self.server = self.make_server()

    def issue(self, rotate=False):
        output = io.StringIO()
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout", output), \
                patch.object(output, "isatty", return_value=True):
            mcp_http.issue_token(rotate)
        return output.getvalue().strip()

    def make_server(self, remote=True, allow_writes=False):
        server = self.stack.enter_context(mcp_http.HTTPServer(8766, remote, allow_writes))
        self.assertEqual(server.server_address, ("127.0.0.1", 8766))
        server.server_port = 8766
        if remote:
            server.tunnel_host = "test.trycloudflare.com"
        return server

    def request(self, message=None, *, method="POST", token=True, session=None, server=None, **headers):
        body = b"" if message is None else json.dumps(message).encode()
        fields = {"Host": "localhost:8766", "Content-Type": "application/json",
                  "Content-Length": str(len(body)), "MCP-Protocol-Version": "2025-06-18"}
        if token:
            fields["Authorization"] = "Bearer " + (self.token if token is True else token)
        if session:
            fields["Mcp-Session-Id"] = session
        fields.update(headers)
        head = "".join(f"{key}: {value}\r\n" for key, value in fields.items())
        request = Mock()
        request.makefile.return_value = io.BytesIO(f"{method} /mcp HTTP/1.1\r\n{head}\r\n".encode() + body)
        mcp_http.Handler(request, ("127.0.0.1", 12345), server or self.server)
        raw = b"".join(call.args[0] for call in request.sendall.call_args_list)
        head, body = raw.split(b"\r\n\r\n", 1)
        status, *headers = head.decode().split("\r\n")
        return int(status.split()[1]), dict(line.split(": ", 1) for line in headers), json.loads(body) if body else None

    def initialize(self, **kwargs):
        status, headers, result = self.request(rpc("initialize", protocolVersion="2025-06-18"), **kwargs)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(result["result"]["protocolVersion"], "2025-06-18")
        return headers["Mcp-Session-Id"]

    def test_initialize_session_and_batch(self):
        session = self.initialize()
        self.assertEqual(self.request(rpc("ping"))[0], 400)
        self.assertEqual(self.request(rpc("ping"), session="unknown")[0], 404)
        notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        self.assertEqual(self.request(notification, session=session)[0], 202)
        status, _, replies = self.request([rpc("ping"), notification], session=session)
        self.assertEqual(status, 200)
        self.assertEqual(replies, [{"jsonrpc": "2.0", "id": 1, "result": {}}])

    def test_missing_and_wrong_token_throttled_per_client(self):
        with patch.object(mcp_http, "monotonic", return_value=100) as now:
            self.assertEqual(self.request(rpc("initialize"), token=False)[0], 401)
            for _ in range(9):
                self.assertEqual(self.request(rpc("initialize"), token="wrong")[0], 401)
            status, headers, _ = self.request(rpc("initialize"), token="wrong")
            self.assertEqual(status, 429)
            self.assertEqual(headers["Retry-After"], "60")
            self.assertEqual(self.request(rpc("initialize"), token="wrong", **{
                "CF-Ray": "example", "CF-Connecting-IP": "192.0.2.1",
            })[0], 401)
            self.initialize()
            now.return_value = 161
            self.assertEqual(self.request(rpc("initialize"), token="wrong")[0], 401)

    def test_remote_tool_list_and_calls_use_the_same_policy(self):
        browser = Mock()
        browser_info = {"name": "browser_test", "annotations": {"readOnlyHint": True}}
        with patch.dict(TOOLS, browser_test=(browser, browser_info)):
            remote = self.make_server()
            session = self.initialize(server=remote)
            stdio = Server().dispatch(rpc("tools/list"))["result"]["tools"]
            expected = [info for info in stdio if info["annotations"]["readOnlyHint"]
                        and not info["name"].startswith("browser_")]
            status, _, response = self.request(rpc("tools/list"), session=session, server=remote)
            self.assertEqual(status, 200)
            self.assertEqual(response["result"]["tools"], expected)
            calls = [rpc("tools/call", name="ask_person"), rpc("tools/call", name="browser_test")]
            _, _, responses = self.request(calls, session=session, server=remote)
            for response in responses:
                self.assertTrue(response["result"]["isError"])
                self.assertIn("Unknown tool", response["result"]["content"][0]["text"])

            remote_writes = self.make_server(allow_writes=True)
            session = self.initialize(server=remote_writes)
            _, _, response = self.request(rpc("tools/list"), session=session, server=remote_writes)
            self.assertEqual(response["result"]["tools"],
                             [info for info in stdio if not info["name"].startswith("browser_")])
            _, _, response = self.request(calls[1], session=session, server=remote_writes)
            self.assertTrue(response["result"]["isError"])
            browser.assert_not_called()

            local = self.make_server(remote=False)
            session = self.initialize(server=local)
            _, _, response = self.request(rpc("tools/list"), session=session, server=local)
            self.assertEqual(response["result"]["tools"], stdio)

    def test_write_tool_runs_only_with_opt_in(self):
        _, info = TOOLS["ask_person"]
        write = Mock(return_value={"saved": True})
        candidate = Path(os.environ["JOB_CANDIDATES_DIR"]) / "test"
        candidate.mkdir()
        (candidate / "intake.json").write_text("{}", encoding="utf-8")
        with patch.dict(TOOLS, ask_person=(write, info)):
            call = rpc("tools/call", name="ask_person",
                       arguments={"slug": "test", "question": "When?", "why": "Planning"})
            remote = self.make_server()
            session = self.initialize(server=remote)
            _, _, response = self.request(call, session=session, server=remote)
            self.assertTrue(response["result"]["isError"])
            write.assert_not_called()

            remote = self.make_server(allow_writes=True)
            session = self.initialize(server=remote)
            _, _, response = self.request(call, session=session, server=remote)
            result = response["result"]
            self.assertFalse(result.get("isError"), result)
            self.assertEqual(json.loads(result["content"][0]["text"]), {"saved": True})
            write.assert_called_once_with(slug="test", question="When?", why="Planning")

    def test_host_origin_and_get(self):
        host = self.server.tunnel_host
        self.initialize(Host=host, Origin=f"https://{host}")
        self.assertEqual(self.request(rpc("initialize"), Host="outside.example")[0], 403)
        for origin in ("null", "https://outside.example", f"http://{host}", f"https://{host}/"):
            with self.subTest(origin=origin):
                self.assertEqual(self.request(rpc("initialize"), Origin=origin)[0], 403)
        status, headers, _ = self.request(method="GET")
        self.assertEqual(status, 405)
        self.assertEqual(headers["Allow"], "POST")

    def test_token_hash_and_rotation(self):
        path = mcp_http.token_file()
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"sha256": hashlib.sha256(self.token.encode()).hexdigest()})
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with self.assertRaisesRegex(SystemExit, "already exists"):
            self.issue()
        new = self.issue(rotate=True)
        self.assertNotEqual(new, self.token)
        self.assertEqual(self.request(rpc("initialize"))[0], 401)
        self.initialize(token=new)

    def test_token_command_requires_tty(self):
        run = subprocess.run([sys.executable, str(ROOT / "bin/job"), "mcp", "token", "--rotate"],
                             stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("interactive terminal", run.stderr)
        self.assertEqual(run.stdout, "")
        self.initialize()

    def test_remote_requires_token_before_binding(self):
        mcp_http.token_file().unlink()
        self.bind.reset_mock()
        with patch.object(mcp_http, "start_tunnel") as start, self.assertRaisesRegex(ValueError, "job mcp token"):
            mcp_http.serve(8766, True, False)
        self.bind.assert_not_called()
        start.assert_not_called()

    def test_tunnel_url_and_cleanup_on_interrupt(self):
        tunnel = Mock()
        tunnel.poll.return_value = None
        url = "https://test.trycloudflare.com"
        output = io.StringIO()
        with patch.object(mcp_http, "HTTPServer", return_value=self.server), \
                patch.object(mcp_http, "start_tunnel", return_value=(tunnel, url)) as start, \
                patch.object(mcp_http, "stop_process") as stop, \
                patch.object(self.server, "handle_request", side_effect=KeyboardInterrupt), \
                patch("sys.stdout", output):
            mcp_http.serve(8766, True, False)
        start.assert_called_once_with(8766)
        stop.assert_called_once_with(tunnel)
        self.assertIn(url + "/mcp", output.getvalue())
        self.assertNotIn(self.token, output.getvalue())
