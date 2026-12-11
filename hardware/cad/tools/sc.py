#!/usr/bin/env python3
"""Tiny MCP stdio client for SolidCraft.

Drives the running SolidCraft app (bridged), so a person can watch the model
build live. Falls back to a headless session with --headless.

Usage:
  sc.py [--headless] tool NAME '{"json":"args"}'   call one MCP tool
  sc.py [--headless] batch FILE.json                send a {"commands":[...]} script as one batch
  sc.py [--headless] tools                          list tool names
"""
import json
import os
import subprocess
import sys

CLI = "/Applications/SolidCraft.app/Contents/MacOS/solidcraft-cli"
# The app listens here when started with: open -a SolidCraft --args --control 7878
PORT = os.environ.get("SOLIDCRAFT_PORT", "7878")


class Client:
    def __init__(self, headless: bool):
        args = [CLI, "mcp", "--allow-any-path"]
        args += ["--headless"] if headless else ["--connect", f"127.0.0.1:{PORT}"]
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, bufsize=1)
        self.n = 0
        init = self.request("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "sc.py", "version": "1"}})
        self.instructions = init.get("instructions", "")
        self.notify("notifications/initialized", {})

    def notify(self, method, params):
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n")
        self.p.stdin.flush()

    def request(self, method, params):
        self.n += 1
        rid = self.n
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise SystemExit("server closed: " + self.p.stderr.read()[-2000:])
            msg = json.loads(line)
            if msg.get("id") == rid:
                if "error" in msg:
                    raise SystemExit(json.dumps(msg["error"]))
                return msg["result"]

    def call(self, name, args):
        return self.request("tools/call", {"name": name, "arguments": args})

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=30)


def show(result):
    is_error = result.get("isError", False)
    for c in result.get("content", []):
        if c.get("type") == "text":
            print(c["text"])
        elif c.get("type") == "image":
            print(f"[image {c.get('mimeType')} {len(c.get('data', ''))} b64 chars]")
    return 1 if is_error else 0


def main(argv):
    headless = "--headless" in argv
    argv = [a for a in argv if a != "--headless"]
    if not argv:
        print(__doc__)
        return 2
    c = Client(headless)
    try:
        if argv[0] == "tools":
            print(c.instructions.splitlines()[-1] if c.instructions else "")
            for t in c.request("tools/list", {})["tools"]:
                print(t["name"])
            return 0
        if argv[0] == "tool":
            return show(c.call(argv[1], json.loads(argv[2]) if len(argv) > 2 else {}))
        if argv[0] == "batch":
            script = json.load(open(argv[1]))
            args = {"commands": script["commands"], "verbose": False}
            return show(c.call("batch", args))
        print(__doc__)
        return 2
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
