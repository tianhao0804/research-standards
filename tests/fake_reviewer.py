#!/usr/bin/env python3
"""Stand-in for the codex / claude CLIs in tests.

Env:
  FAKE_LOG      file; one JSON line {"argv": [...], "prompt": "..."} is appended per call
  FAKE_OUTPUTS  file with a JSON list of reply strings, consumed one per call
  FAKE_MODE     ok (default) | fail | sleep
  FAKE_STRUCTURED  if set, claude replies via "structured_output" instead of "result"
"""
import json
import os
import sys
import time
from pathlib import Path


def next_output():
    path = Path(os.environ["FAKE_OUTPUTS"])
    outputs = json.loads(path.read_text())
    counter = Path(str(path) + ".count")
    n = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(n + 1))
    return outputs[min(n, len(outputs) - 1)]


def main():
    argv = sys.argv[1:]
    prompt = sys.stdin.read()
    with open(os.environ["FAKE_LOG"], "a") as fh:
        fh.write(json.dumps({"argv": argv, "prompt": prompt}) + "\n")
    mode = os.environ.get("FAKE_MODE", "ok")
    if mode == "fail":
        print("Error: not logged in", file=sys.stderr)
        return 1
    if mode == "sleep":
        time.sleep(10)
        return 0
    reply = next_output()
    if argv and argv[0] == "exec":  # codex
        Path(argv[argv.index("-o") + 1]).write_text(reply)
        print(json.dumps({"type": "thread.started", "thread_id": "fake-thread-1"}))
        print(json.dumps({"type": "turn.completed"}))
    else:  # claude
        obj = {"type": "result", "is_error": False, "session_id": "fake-session-1", "result": reply}
        if os.environ.get("FAKE_STRUCTURED"):
            obj["structured_output"] = json.loads(reply)
            obj["result"] = ""
        print(json.dumps(obj))
    return 0


sys.exit(main())
