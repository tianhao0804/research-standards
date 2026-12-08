import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from datetime import date
from unittest import mock

from helpers import REVIEW, ReviewCase, review_json

TODAY = date.today().isoformat()
BASIC = ["--reviewer", "codex", "--name", "plan-check", "--artifact", "plan.md",
         "--question", "Review this experiment plan comprehensively."]


def wait_gone(pid, seconds=5.0):
    """True once no process has this pid (polls for up to `seconds`)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def kill_quietly(pid):
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def load_review_module():
    spec = importlib.util.spec_from_file_location("review_under_test", REVIEW)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SingleStageTest(ReviewCase):
    def test_codex_review_writes_record(self):
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 0, r.stderr)
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text(encoding="utf-8")
        for s in ["# Review: plan-check", "- Reviewer: codex\n- Model: fake-codex-model",
                  "- Session: fake-thread-1",
                  "- Artifacts: `plan.md`", "- Blind-first: no", "- Status: ok",
                  "**Verdict:** major", "#### F1 — major (confidence: high)",
                  "- Location: plan.md:3", "Which split is used for tuning?",
                  "## Author response", "- F1: "]:
            self.assertIn(s, md)
        data = json.loads((self.proj / "reviews" / f"{TODAY}_plan-check.json").read_text(encoding="utf-8"))
        self.assertEqual(data["review"]["verdict"], "major")
        self.assertEqual(data["meta"]["session"], "fake-thread-1")
        self.assertEqual(data["meta"]["model"], "fake-codex-model")
        self.assertEqual(data["rereviews"], [])

    def test_codex_command_is_read_only_with_stdin_prompt(self):
        self.run_review(*BASIC)
        call = self.calls()[0]
        argv = call["argv"]
        self.assertEqual(argv[0], "exec")
        self.assertIn("--sandbox", argv)
        self.assertEqual(argv[argv.index("--sandbox") + 1], "read-only")
        self.assertIn("--output-schema", argv)
        self.assertEqual(argv[-1], "-")
        self.assertIn("Review this experiment plan comprehensively.", call["prompt"])
        self.assertIn("- plan.md", call["prompt"])
        self.assertIn("Assume the work contains errors", call["prompt"])

    def test_prompt_recorded_in_md(self):
        self.run_review(*BASIC)
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text(encoding="utf-8")
        self.assertIn("## Prompt", md)
        self.assertIn(self.calls()[0]["prompt"].strip(), md)

    def test_claude_review_uses_read_only_tools(self):
        r = self.run_review("--reviewer", "claude", *BASIC[2:])
        self.assertEqual(r.returncode, 0, r.stderr)
        call = self.calls()[0]
        argv = call["argv"]
        self.assertIn("-p", argv)
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "Read,Grep,Glob")
        self.assertIn("--json-schema", argv)
        self.assertIn("Review this experiment plan comprehensively.", call["prompt"])
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text(encoding="utf-8")
        self.assertIn("- Reviewer: claude\n- Model: fake-claude-model", md)
        self.assertIn("- Session: fake-session-1", md)
        data = json.loads((self.proj / "reviews" / f"{TODAY}_plan-check.json").read_text(encoding="utf-8"))
        self.assertEqual(data["meta"]["model"], "fake-claude-model")

    def test_claude_structured_output(self):
        r = self.run_review("--reviewer", "claude", *BASIC[2:], FAKE_STRUCTURED="1")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_fenced_json_accepted(self):
        self.set_outputs(["```json\n" + review_json() + "\n```"])
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_model_unknown_when_not_reported(self):
        for reviewer, expected in (("codex", "codex default (from ~/.codex/config.toml)"),
                                   ("claude", "unknown")):
            with self.subTest(reviewer=reviewer):
                self.set_outputs([review_json()])
                name = f"model-{reviewer}"
                r = self.run_review("--reviewer", reviewer, "--name", name, *BASIC[4:], FAKE_NO_MODEL="1")
                self.assertEqual(r.returncode, 0, r.stderr)
                md = (self.proj / "reviews" / f"{TODAY}_{name}.md").read_text(encoding="utf-8")
                self.assertIn(f"- Model: {expected}", md)

    def test_template_values_are_not_expanded_again(self):
        question = "Does {{ARTIFACTS}} and {{INSTRUCTIONS}} stay literal?"
        r = self.run_review(*BASIC[:-1], question)
        self.assertEqual(r.returncode, 0, r.stderr)
        prompt = self.calls()[0]["prompt"]
        self.assertIn(f"Review request: {question}", prompt)
        self.assertEqual(prompt.count("Assume the work contains errors"), 1)

    def test_non_ascii_record_under_c_locale(self):
        self.set_outputs([review_json(summary="数据 split — é")])
        r = self.run_review(*BASIC, LC_ALL="C", LANG="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0")
        self.assertEqual(r.returncode, 0, r.stderr)
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text(encoding="utf-8")
        self.assertIn("数据 split — é", md)

    def test_no_channel_for_author_assessment(self):
        out = subprocess.run([sys.executable, str(REVIEW), "--help"],
                             capture_output=True, text=True).stdout
        opts = {tok.split("=")[0].rstrip(",") for tok in out.split() if tok.startswith("--")}
        self.assertEqual(opts, {"--help", "--reviewer", "--name", "--artifact", "--question",
                                "--blind-first", "--resume", "--timeout"})


class ErrorTest(ReviewCase):
    def test_missing_required_args(self):
        r = self.run_review("--reviewer", "codex")
        self.assertEqual(r.returncode, 2)
        self.assertIn("missing required", r.stderr)

    def test_bad_name(self):
        args = list(BASIC)
        args[3] = "Plan_Check"
        self.assertEqual(self.run_review(*args).returncode, 2)

    def test_missing_artifact(self):
        args = list(BASIC)
        args[5] = "nope.md"
        r = self.run_review(*args)
        self.assertEqual(r.returncode, 2)
        self.assertIn("artifact not found", r.stderr)

    def test_artifact_outside_project(self):
        outside = self.tmp / "outside.md"
        outside.write_text("x")
        args = list(BASIC)
        args[5] = str(outside)
        r = self.run_review(*args)
        self.assertEqual(r.returncode, 2)
        self.assertIn("outside project root", r.stderr)

    def test_no_project_root(self):
        (self.proj / "AGENTS.md").unlink()
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 2)
        self.assertIn("AGENTS.md", r.stderr)

    def test_blank_question(self):
        r = self.run_review(*BASIC[:-1], "   ")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--question must not be empty", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_existing_record_not_overwritten(self):
        self.run_review(*BASIC)
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 2)
        self.assertIn("already exists", r.stderr)
        self.assertEqual(len(self.calls()), 1)

    def test_parse_failed(self):
        self.set_outputs(["this is not json"])
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 6)
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text(encoding="utf-8")
        self.assertIn("- Status: parse_failed", md)
        self.assertIn("this is not json", md)
        data = json.loads((self.proj / "reviews" / f"{TODAY}_plan-check.json").read_text(encoding="utf-8"))
        self.assertIsNone(data["review"])
        self.assertEqual(data["raw"], "this is not json")

    def test_schema_violation_is_parse_failed(self):
        self.set_outputs([review_json(verdict="looks fine")])
        self.assertEqual(self.run_review(*BASIC).returncode, 6)

    def test_duplicate_finding_ids_is_parse_failed(self):
        finding = json.loads(review_json())["findings"][0]
        self.set_outputs([review_json(findings=[finding, dict(finding)])])
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 6)
        self.assertIn("duplicate finding id", r.stderr)

    def test_empty_finding_id_is_parse_failed(self):
        finding = dict(json.loads(review_json())["findings"][0], id=" ")
        self.set_outputs([review_json(findings=[finding])])
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 6)
        self.assertIn("empty id", r.stderr)

    def test_cli_failure_writes_nothing(self):
        r = self.run_review(*BASIC, FAKE_MODE="fail")
        self.assertEqual(r.returncode, 5)
        self.assertIn("not logged in", r.stderr)
        self.assertEqual(self.records(), [])

    def test_cli_failure_reports_stdout_when_stderr_is_empty(self):
        r = self.run_review(*BASIC, FAKE_MODE="fail_stdout")
        self.assertEqual(r.returncode, 5)
        self.assertIn("Not logged in", r.stderr)
        self.assertEqual(self.records(), [])

    def test_claude_is_error_result_fails(self):
        r = self.run_review("--reviewer", "claude", *BASIC[2:], FAKE_MODE="claude_error")
        self.assertEqual(r.returncode, 5)
        self.assertIn("Not logged in", r.stderr)
        self.assertEqual(self.records(), [])

    def test_cli_not_found(self):
        r = self.run_review(*BASIC, REVIEW_CMD_CODEX=str(self.tmp / "no-such-cli"))
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.records(), [])

    def test_cli_not_executable(self):
        cli = self.tmp / "not-executable"
        cli.write_text("#!/bin/sh\n", encoding="utf-8")
        cli.chmod(0o644)
        r = self.run_review(*BASIC, REVIEW_CMD_CODEX=str(cli))
        self.assertEqual(r.returncode, 5)
        self.assertIn("not-executable", r.stderr)
        self.assertEqual(self.records(), [])

    def test_timeout(self):
        r = self.run_review(*BASIC, "--timeout", "0.02", FAKE_MODE="sleep")
        self.assertEqual(r.returncode, 4)
        self.assertEqual(self.records(), [])

    def test_timeout_leaves_no_resource_warnings(self):
        for mode in ("sleep", "sleep_child"):
            with self.subTest(mode=mode):
                r = self.run_review(*BASIC, "--timeout", "0.03", FAKE_MODE=mode, PYTHONWARNINGS="error",
                                    FAKE_PIDFILE=str(self.tmp / f"{mode}.pid"))
                self.assertEqual(r.returncode, 4, r.stderr)
                self.assertNotIn("ResourceWarning", r.stderr)
                pidfile = self.tmp / f"{mode}.pid"
                if pidfile.exists():
                    kill_quietly(int(pidfile.read_text(encoding="utf-8")))

    def test_timeout_kills_the_whole_process_group(self):
        pidfile = self.tmp / "child.pid"
        r = self.run_review(*BASIC, "--timeout", "0.03", FAKE_MODE="sleep_child",
                            FAKE_PIDFILE=str(pidfile))
        self.assertEqual(r.returncode, 4)
        child = int(pidfile.read_text(encoding="utf-8"))
        try:
            self.assertTrue(wait_gone(child), "grandchild of the reviewer CLI survived the timeout")
        finally:
            kill_quietly(child)

    def test_timeout_does_not_wait_for_a_child_that_escaped_the_group(self):
        # The escaped grandchild keeps the CLI's pipes open for 30 s; review.py must not wait for it.
        pidfile = self.tmp / "child.pid"
        start = time.monotonic()
        try:
            r = self.run_review(*BASIC, "--timeout", "0.05", FAKE_MODE="sleep_escaped",
                                FAKE_PIDFILE=str(pidfile))
            elapsed = time.monotonic() - start
        finally:
            if pidfile.exists():
                kill_quietly(int(pidfile.read_text(encoding="utf-8")))
        self.assertEqual(r.returncode, 4)
        self.assertLess(elapsed, 15, "review.py waited for a descendant that left the process group")
        self.assertEqual(self.records(), [])

    def test_interrupt_kills_the_whole_process_group(self):
        pidfile = self.tmp / "child.pid"
        proc = self.start_review(*BASIC, FAKE_MODE="sleep_child", FAKE_PIDFILE=str(pidfile),
                                 PYTHONWARNINGS="error")
        child = None
        try:
            for _ in range(100):
                if pidfile.exists() and pidfile.read_text(encoding="utf-8"):
                    break
                time.sleep(0.1)
            else:
                self.fail("the reviewer CLI never started")
            child = int(pidfile.read_text(encoding="utf-8"))
            proc.send_signal(signal.SIGINT)
            _, err = proc.communicate(timeout=15)
            self.assertEqual(proc.returncode, 130)
            self.assertIn("review.py: interrupted", err)
            self.assertNotIn("Traceback", err)
            self.assertNotIn("ResourceWarning", err)
            self.assertTrue(wait_gone(child), "grandchild of the reviewer CLI survived Ctrl-C")
            self.assertEqual(self.records(), [])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
            if child is not None:
                kill_quietly(child)


class KillAndReapTest(unittest.TestCase):
    @staticmethod
    def spawn(code="pass"):
        return subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                start_new_session=True)

    def test_killpg_errors_are_ignored(self):
        # macOS raises PermissionError for a group whose only member is an unreaped zombie
        review = load_review_module()
        for exc in (ProcessLookupError, PermissionError):
            with self.subTest(exc=exc.__name__):
                proc = self.spawn()
                with mock.patch.object(review.os, "killpg", side_effect=exc):
                    review.kill_and_reap(proc)
                self.assertIsNotNone(proc.returncode)

    def test_pipes_are_closed_after_reaping(self):
        review = load_review_module()
        proc = self.spawn("import time; time.sleep(30)")
        review.kill_and_reap(proc)
        self.assertEqual(proc.returncode, -signal.SIGKILL)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            self.assertTrue(pipe.closed)

    def test_close_errors_on_a_dead_pipe_are_ignored(self):
        review = load_review_module()
        proc = self.spawn()
        proc.wait()
        proc.stdin.write("unflushed text")  # closing flushes it into a pipe nobody reads: EPIPE
        review.kill_and_reap(proc)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            self.assertTrue(pipe.closed)


if __name__ == "__main__":
    unittest.main()
