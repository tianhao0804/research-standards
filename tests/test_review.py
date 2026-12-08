import json
import subprocess
import sys
import unittest
from datetime import date

from helpers import REVIEW, ReviewCase, review_json

TODAY = date.today().isoformat()
BASIC = ["--reviewer", "codex", "--name", "plan-check", "--artifact", "plan.md",
         "--question", "Review this experiment plan comprehensively."]


class SingleStageTest(ReviewCase):
    def test_codex_review_writes_record(self):
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 0, r.stderr)
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text()
        for s in ["# Review: plan-check", "- Reviewer: codex", "- Session: fake-thread-1",
                  "- Artifacts: `plan.md`", "- Blind-first: no", "- Status: ok",
                  "**Verdict:** major", "#### F1 — major (confidence: high)",
                  "- Location: plan.md:3", "Which split is used for tuning?",
                  "## Author response", "- F1: "]:
            self.assertIn(s, md)
        data = json.loads((self.proj / "reviews" / f"{TODAY}_plan-check.json").read_text())
        self.assertEqual(data["review"]["verdict"], "major")
        self.assertEqual(data["meta"]["session"], "fake-thread-1")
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
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text()
        self.assertIn("## Prompt", md)
        self.assertIn(self.calls()[0]["prompt"].strip(), md)

    def test_claude_review_uses_read_only_tools(self):
        r = self.run_review("--reviewer", "claude", *BASIC[2:])
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.calls()[0]["argv"]
        self.assertIn("-p", argv)
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob")
        self.assertIn("--json-schema", argv)
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text()
        self.assertIn("- Session: fake-session-1", md)

    def test_claude_structured_output(self):
        r = self.run_review("--reviewer", "claude", *BASIC[2:], FAKE_STRUCTURED="1")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_fenced_json_accepted(self):
        self.set_outputs(["```json\n" + review_json() + "\n```"])
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 0, r.stderr)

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

    def test_existing_record_not_overwritten(self):
        self.run_review(*BASIC)
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 2)
        self.assertIn("already exists", r.stderr)

    def test_parse_failed(self):
        self.set_outputs(["this is not json"])
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 6)
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text()
        self.assertIn("- Status: parse_failed", md)
        self.assertIn("this is not json", md)
        data = json.loads((self.proj / "reviews" / f"{TODAY}_plan-check.json").read_text())
        self.assertIsNone(data["review"])
        self.assertEqual(data["raw"], "this is not json")

    def test_schema_violation_is_parse_failed(self):
        self.set_outputs([review_json(verdict="looks fine")])
        self.assertEqual(self.run_review(*BASIC).returncode, 6)

    def test_cli_failure_writes_nothing(self):
        r = self.run_review(*BASIC, FAKE_MODE="fail")
        self.assertEqual(r.returncode, 5)
        self.assertIn("not logged in", r.stderr)
        self.assertEqual(self.records(), [])

    def test_cli_not_found(self):
        r = self.run_review(*BASIC, REVIEW_CMD_CODEX=str(self.tmp / "no-such-cli"))
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.records(), [])

    def test_timeout(self):
        r = self.run_review(*BASIC, "--timeout", "0.02", FAKE_MODE="sleep")
        self.assertEqual(r.returncode, 4)
        self.assertEqual(self.records(), [])


if __name__ == "__main__":
    unittest.main()
