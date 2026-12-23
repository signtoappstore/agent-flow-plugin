#!/usr/bin/env python3
"""Maestro's MCP server for the plugin's agents (.mcp.json → `maestro`), started only when a tool is called.

`maestro mcp` is a JVM of about 240 MB that every Claude Code session of the repo would otherwise keep running. This
launcher answers `initialize` and `tools/list` with what Maestro answered the last time (CACHE, kept per Maestro binary and
protocol version) and starts Maestro at the first `tools/call`.
Only the tools that work on this machine pass (TOOLS): the cloud tools upload the app, the viewer opens a window.
Without Maestro on the machine the server has no tools.
"""

import json
import os
import shutil
import subprocess
import sys
import threading

TMP = os.environ.get("AGENTFLOW_E2E_TMP") or "/tmp"
CACHE = os.path.join(TMP, "af-maestro-mcp.json")
TOOLS = ("list_devices", "inspect_screen", "take_screenshot", "run", "cheat_sheet")
PROTOCOL = "2025-06-18"
SERVER = {"name": "maestro", "version": "0"}
HELLO_ID = "af-hello"
NO_MAESTRO = "thiếu Maestro CLI trên máy này (https://maestro.dev): dùng `agentflow-e2e drive … --tree|--shot`"
NOT_OPEN = "công cụ `%s` không mở cho agent — chỉ: " + ", ".join(TOOLS)
DEAD = "Maestro MCP đã thoát giữa chừng: gọi lại"


def maestro_bin():
    found = shutil.which("maestro")
    if found:
        return found
    home = os.path.expanduser("~/.maestro/bin/maestro")
    if os.access(home, os.X_OK):
        return home
    return None


def parse(line):
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        return json.loads(line)
    except ValueError:
        return None


def local_tools(tools):
    return [t for t in tools or [] if t.get("name") in TOOLS]


class Proxy:
    def __init__(self, binary, out):
        self.binary, self.out = binary, out
        self.child, self.hello, self.key = None, {}, None
        self.listing, self.pending = set(), set()
        self.lock = threading.Lock()

    # ── what Maestro answered last time ──

    def cached(self):
        try:
            with open(CACHE, encoding="utf-8") as fh:
                entry = json.load(fh)
        except (OSError, ValueError):
            return {}
        if isinstance(entry, dict) and entry.get("key") == self.key:
            return entry
        return {}

    def remember(self, **parts):
        entry = dict(self.cached(), key=self.key, **parts)
        try:
            with open(CACHE + ".%d.tmp" % os.getpid(), "w", encoding="utf-8") as fh:
                json.dump(entry, fh, ensure_ascii=False)
            os.replace(CACHE + ".%d.tmp" % os.getpid(), CACHE)
        except OSError:
            pass

    # ── the two ends ──

    def emit(self, message):
        with self.lock:
            self.out.write(json.dumps(message, ensure_ascii=False) + "\n")
            self.out.flush()

    def reply(self, ident, result=None, error=None):
        message = {"jsonrpc": "2.0", "id": ident}
        if error is None:
            message["result"] = result
        else:
            message["error"] = {"code": -32000, "message": error}
        self.emit(message)

    def forward(self, message):
        try:
            self.child.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            self.child.stdin.flush()
            return True
        except (OSError, ValueError, AttributeError):
            return False

    def start(self):
        """Maestro running and greeted with the client's own `initialize`; False when it does not come up."""
        if self.child and self.child.poll() is None:
            return True
        try:
            self.child = subprocess.Popen([self.binary, "mcp", "--no-viewer"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", bufsize=1)
        except OSError:
            self.child = None
            return False
        self.forward({"jsonrpc": "2.0", "id": HELLO_ID, "method": "initialize", "params": self.hello})
        answer = None
        for line in self.child.stdout:
            message = parse(line)
            if message and message.get("id") == HELLO_ID:
                answer = message.get("result")
                break
        if answer is None:
            self.stop()
            return False
        self.greeting = {k: v for k, v in answer.items() if k != "instructions"}  # what to do is in the agents' prompts
        self.forward({"jsonrpc": "2.0", "method": "notifications/initialized"})
        threading.Thread(target=self.pump, args=(self.child,), daemon=True).start()
        return True

    def pump(self, child):
        for line in child.stdout:
            message = parse(line)
            if message is None:
                continue
            ident = message.get("id")
            if "method" not in message:
                self.pending.discard(ident)
                if ident in self.listing:
                    self.listing.discard(ident)
                    if isinstance(message.get("result"), dict):
                        message["result"]["tools"] = local_tools(message["result"].get("tools"))
                        self.remember(tools=message["result"]["tools"])
            self.emit(message)
        for ident in sorted(self.pending, key=str):  # Maestro went away with calls unanswered
            self.reply(ident, error=DEAD)
        self.pending.clear()

    def stop(self):
        child, self.child = self.child, None
        if not child:
            return
        try:
            child.terminate()
            child.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            child.kill()

    def ask(self, message):
        """Hand a request of the client to Maestro; its answer comes back through pump()."""
        ident = message.get("id")
        if ident is not None:
            self.pending.add(ident)
        if not self.forward(message) and ident is not None:
            self.pending.discard(ident)
            self.reply(ident, error=DEAD)

    def handle(self, message):
        method, ident = message.get("method"), message.get("id")
        if method is None:  # the client's answer to a request of Maestro's
            if self.child:
                self.forward(message)
            return
        if method == "initialize":
            self.hello = message.get("params") or {}
            protocol = self.hello.get("protocolVersion") or PROTOCOL
            plain = {"protocolVersion": protocol, "capabilities": {"tools": {}}, "serverInfo": SERVER}
            if not self.binary:
                return self.reply(ident, plain)
            stat = os.stat(self.binary)
            self.key = "%s|%d|%d|%s" % (os.path.realpath(self.binary), stat.st_mtime_ns, stat.st_size, protocol)
            greeting = self.cached().get("hello")
            if not greeting and self.start():
                greeting = self.greeting
                self.remember(hello=greeting)
            return self.reply(ident, greeting or plain)
        if method == "notifications/initialized":
            return  # Maestro gets its own when it starts
        if method == "tools/list":
            tools = self.cached().get("tools") if self.binary else []
            if tools is not None and not self.child:
                return self.reply(ident, {"tools": tools})
            if not self.start():
                return self.reply(ident, {"tools": []})
            self.listing.add(ident)
            return self.ask(message)
        if method == "tools/call":
            name = (message.get("params") or {}).get("name")
            if not self.binary:
                return self.reply(ident, error=NO_MAESTRO)
            if name not in TOOLS:
                return self.reply(ident, error=NOT_OPEN % name)
            if not self.start():
                return self.reply(ident, error=DEAD)
            return self.ask(message)
        if self.child and self.child.poll() is None:
            return self.ask(message)
        if method == "ping":
            return self.reply(ident, {})
        if ident is not None:
            self.emit({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "Method not found: %s" % method}})


def main():
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    proxy = Proxy(maestro_bin(), sys.stdout)
    try:
        for line in sys.stdin:
            message = parse(line)
            if message is not None:
                proxy.handle(message)
    finally:
        proxy.stop()


if __name__ == "__main__":
    main()
