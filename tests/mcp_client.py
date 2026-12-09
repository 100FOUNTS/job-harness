"""Small stdio MCP client for exercising the real server without an agent."""
from contextlib import suppress
import json
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from tempfile import TemporaryFile
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "scripts/mcp_server.py"


class MCPClient:
    def __init__(self, env):
        self.env = env
        self.ident = 0
        self.lines = Queue()

    def __enter__(self):
        self.stderr = TemporaryFile()
        try:
            self.child = subprocess.Popen(
                [sys.executable, str(SERVER)], env=self.env, cwd=ROOT,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr,
                text=True, encoding="utf-8",
            )
        except BaseException:
            self.stderr.close()
            raise
        self.reader = Thread(target=self.read_stdout, daemon=True)
        self.reader.start()
        return self

    def read_stdout(self):
        try:
            for line in self.child.stdout:
                self.lines.put(line)
        except UnicodeError as exc:
            self.lines.put(exc)
        finally:
            self.lines.put(None)

    def __exit__(self, exc_type, exc, traceback):
        try:
            try:
                with suppress(BrokenPipeError):
                    self.child.stdin.close()
                self.child.wait(timeout=5)
            finally:
                if self.child.poll() is None:
                    self.child.kill()
                    self.child.wait()
                self.reader.join()
                self.child.stdout.close()
            if exc_type is None:
                if self.child.returncode:
                    raise AssertionError(f"MCP server exited with code {self.child.returncode}")
                extra = self.lines.get_nowait()
                if extra is not None:
                    raise AssertionError(f"Unexpected MCP stdout after the last reply: {extra!r}")
        finally:
            self.stderr.close()

    def rpc(self, method, params, notification=False):
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notification:
            self.ident += 1
            message["id"] = self.ident
        try:
            self.child.stdin.write(json.dumps(message) + "\n")
            self.child.stdin.flush()
            if notification:
                return
            line = self.lines.get(timeout=10)
            if not isinstance(line, str):
                raise ValueError(f"MCP stdout closed or was unreadable: {line!r}")
            try:
                reply = json.loads(line)
            except ValueError as exc:
                raise ValueError(f"Non-JSON MCP stdout: {line!r}") from exc
            if (not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0"
                    or reply.get("id") != self.ident or "result" not in reply or "error" in reply):
                raise ValueError(f"Unexpected JSON-RPC response: {reply!r}")
        except Empty as exc:
            raise AssertionError(f"MCP {method} timed out") from exc
        except (OSError, ValueError) as exc:
            diagnostic = ""
            if self.child.poll() is not None:
                self.stderr.seek(0)
                diagnostic = self.stderr.read().decode("utf-8", errors="replace")
            raise AssertionError(f"MCP {method} failed: {exc}. stderr: {diagnostic}") from exc
        return reply["result"]

    def initialize(self):
        result = self.rpc("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "engine scenario", "version": "1"},
        })
        self.rpc("notifications/initialized", {}, notification=True)
        return result

    def tools(self):
        return self.rpc("tools/list", {})["tools"]

    def call(self, name, *, expect_error=False, **arguments):
        result = self.rpc("tools/call", {"name": name, "arguments": arguments})
        if bool(result.get("isError")) != expect_error:
            raise AssertionError(f"MCP tool {name}: unexpected result {result!r}")
        content = result["content"][0]["text"]
        return content if expect_error else json.loads(content)
