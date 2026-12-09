#!/usr/bin/env python3
"""Stand-in for the codex / claude CLIs in tests.

Env:
  FAKE_LOG      file; one JSON line {"argv": [...], "prompt": "...", "sighup_ignored": bool}
                is appended per call
  FAKE_OUTPUTS  file with a JSON list of reply strings, consumed one per call
  FAKE_MODE     ok (default) | slow | fail | fail_stdout | claude_error | sleep | sleep_child
                | sleep_escaped
                slow         sleep FAKE_SLEEP seconds (default 1.5), then reply normally
                fail         stderr "Error: not logged in", exit 1
                fail_stdout  stdout "Not logged in", exit 1 (claude reports errors on stdout)
                claude_error claude-style is_error result on stdout, exit 0
                sleep        sleep 10 s
                sleep_child  spawn a grandchild (pid written to FAKE_PIDFILE), then sleep 10 s
                sleep_escaped  like sleep_child, but the grandchild leaves the process group
                             (new session) while still holding the pipes, and sleeps 30 s
  FAKE_STRUCTURED  if set, claude replies via "structured_output" instead of "result"
  FAKE_NO_MODEL    if set, no model is reported (codex event / claude modelUsage)
  FAKE_NO_SESSION  if set, no session id is reported (codex thread_id / claude session_id)
  FAKE_SESSION_SEQ comma-separated session ids, one per call (the last repeats); replaces
                   "fake-thread-1" / "fake-session-1" in the codex thread_id / claude session_id
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def next_output():
    path = Path(os.environ["FAKE_OUTPUTS"])
    outputs = json.loads(path.read_text(encoding="utf-8"))
    counter = Path(str(path) + ".count")
    n = int(counter.read_text(encoding="utf-8")) if counter.exists() else 0
    counter.write_text(str(n + 1), encoding="utf-8")
    return outputs[min(n, len(outputs) - 1)], n


def session_id(default, n):
    ids = os.environ.get("FAKE_SESSION_SEQ", "").split(",") if os.environ.get("FAKE_SESSION_SEQ") else []
    return ids[min(n, len(ids) - 1)] if ids else default


def main():
    argv = sys.argv[1:]
    sys.stdin.reconfigure(encoding="utf-8")
    prompt = sys.stdin.read()
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": argv, "prompt": prompt,
                             "sighup_ignored": signal.getsignal(signal.SIGHUP) == signal.SIG_IGN}) + "\n")
    mode = os.environ.get("FAKE_MODE", "ok")
    if mode == "slow":
        time.sleep(float(os.environ.get("FAKE_SLEEP", "1.5")))
    if mode == "fail":
        print("Error: not logged in", file=sys.stderr)
        return 1
    if mode == "fail_stdout":
        print("Not logged in")
        return 1
    if mode == "claude_error":
        print(json.dumps({"type": "result", "is_error": True, "result": "Not logged in",
                          "session_id": "x"}))
        return 0
    if mode in ("sleep", "sleep_child", "sleep_escaped"):
        if mode != "sleep":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                     start_new_session=(mode == "sleep_escaped"))
            Path(os.environ["FAKE_PIDFILE"]).write_text(str(child.pid), encoding="utf-8")
        time.sleep(10)
        return 0
    reply, n = next_output()
    with_model = not os.environ.get("FAKE_NO_MODEL")
    if argv and argv[0] == "exec":  # codex
        Path(argv[argv.index("-o") + 1]).write_text(reply, encoding="utf-8")
        if not os.environ.get("FAKE_NO_SESSION"):
            print(json.dumps({"type": "thread.started", "thread_id": session_id("fake-thread-1", n)}))
        if with_model:
            print(json.dumps({"type": "session.configured", "model": "fake-codex-model"}))
        print(json.dumps({"type": "turn.completed"}))
    else:  # claude
        obj = {"type": "result", "is_error": False, "result": reply}
        if not os.environ.get("FAKE_NO_SESSION"):
            obj["session_id"] = session_id("fake-session-1", n)
        if with_model:
            obj["modelUsage"] = {"fake-claude-model": {}}
        if os.environ.get("FAKE_STRUCTURED"):
            obj["structured_output"] = json.loads(reply)
            obj["result"] = ""
        print(json.dumps(obj))
    return 0


sys.exit(main())
