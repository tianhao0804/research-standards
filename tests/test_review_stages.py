import json
import unittest
from datetime import date

from helpers import ReviewCase, review_json

TODAY = date.today().isoformat()
BASIC = ["--reviewer", "codex", "--name", "plan-check", "--artifact", "plan.md",
         "--question", "Review this experiment plan comprehensively."]
APPROACH = "Use a held-out split and a linear baseline."


def stage1_reply(**overrides):
    fields = dict(verdict="accept", summary="My approach.", findings=[], open_questions=[],
                  independent_approach=APPROACH)
    fields.update(overrides)
    return review_json(**fields)


class BlindFirstTest(ReviewCase):
    def setUp(self):
        super().setUp()
        self.set_outputs([stage1_reply(), review_json()])

    def record(self):
        return (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text(encoding="utf-8")

    def test_two_calls_second_resumes_same_session(self):
        r = self.run_review(*BASIC, "--blind-first")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertNotIn("resume", calls[0]["argv"])
        self.assertIn("stage 1", calls[0]["prompt"])
        self.assertIn("do NOT open", calls[0]["prompt"])
        self.assertIn("- plan.md", calls[0]["prompt"])
        self.assertEqual(calls[1]["argv"][:2], ["exec", "resume"])
        self.assertIn("fake-thread-1", calls[1]["argv"])
        self.assertIn("stage 2", calls[1]["prompt"])

    def test_record_contains_both_prompts_and_approach(self):
        self.run_review(*BASIC, "--blind-first")
        md = self.record()
        self.assertIn("### Prompt: stage 1 (blind)", md)
        self.assertIn("### Prompt: stage 2 (artifacts)", md)
        self.assertIn("- Blind-first: yes", md)
        self.assertIn(APPROACH, md)

    def test_model_is_recorded(self):
        self.run_review(*BASIC, "--blind-first")
        self.assertIn("- Model: fake-codex-model", self.record())
        data = json.loads((self.proj / "reviews" / f"{TODAY}_plan-check.json").read_text(encoding="utf-8"))
        self.assertEqual(data["meta"]["model"], "fake-codex-model")

    def test_claude_second_call_resumes_same_session(self):
        r = self.run_review("--reviewer", "claude", *BASIC[2:], "--blind-first")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertNotIn("--resume", calls[0]["argv"])
        argv = calls[1]["argv"]
        self.assertEqual(argv[argv.index("--resume") + 1], "fake-session-1")

    def test_stage1_reply_that_is_not_json_is_kept_as_the_approach(self):
        self.set_outputs(["I would split by group and fit a linear baseline.", review_json()])
        r = self.run_review(*BASIC, "--blind-first")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("I would split by group and fit a linear baseline.", self.record())

    def test_no_session_id_aborts_before_stage_2(self):
        r = self.run_review(*BASIC, "--blind-first", FAKE_NO_SESSION="1")
        self.assertEqual(r.returncode, 5)
        self.assertIn("no session id", r.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.records(), [])


class ResumeTest(ReviewCase):
    def make_record(self):
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 0, r.stderr)
        md_path = self.proj / "reviews" / f"{TODAY}_plan-check.md"
        md_path.write_text(md_path.read_text(encoding="utf-8").replace(
            "- F1: ", "- F1: accept — added a linear baseline in section 2."), encoding="utf-8")
        return md_path

    def test_resume_appends_rereview(self):
        md_path = self.make_record()
        self.set_outputs([review_json(verdict="accept", summary="Fixed.", findings=[],
                                      open_questions=[], resolved_ids=["F1"])])
        r = self.run_review("--resume", str(md_path.relative_to(self.proj)))
        self.assertEqual(r.returncode, 0, r.stderr)
        call = self.calls()[-1]
        self.assertEqual(call["argv"][:2], ["exec", "resume"])
        self.assertIn("fake-thread-1", call["argv"])
        self.assertIn("added a linear baseline", call["prompt"])
        self.assertIn("- plan.md", call["prompt"])
        md = md_path.read_text(encoding="utf-8")
        self.assertIn("## Re-review — ", md)
        self.assertIn("**Resolved:** F1", md)
        self.assertIn("- Model: fake-codex-model", md.split("## Re-review — ")[1])
        self.assertEqual(md.count("# Review: plan-check"), 1)
        data = json.loads(md_path.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["rereviews"]), 1)
        self.assertEqual(data["rereviews"][0]["review"]["resolved_ids"], ["F1"])
        self.assertEqual(data["rereviews"][0]["meta"]["model"], "fake-codex-model")

    def test_resume_twice_adds_two_rereviews(self):
        md_path = self.make_record()
        for _ in range(2):
            r = self.run_review("--resume", str(md_path))
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(md_path.read_text(encoding="utf-8").count("## Re-review — "), 2)
        data = json.loads(md_path.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["rereviews"]), 2)

    def test_resume_non_ascii_response_under_c_locale(self):
        md_path = self.make_record()
        md_path.write_text(md_path.read_text(encoding="utf-8").replace(
            "added a linear baseline", "划分 by group — é"), encoding="utf-8")
        r = self.run_review("--resume", str(md_path), LC_ALL="C", LANG="C", PYTHONUTF8="0",
                            PYTHONCOERCECLOCALE="0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("划分 by group — é", self.calls()[-1]["prompt"])
        self.assertIn("划分 by group — é", md_path.read_text(encoding="utf-8"))

    def test_resume_parse_failed(self):
        md_path = self.make_record()
        self.set_outputs(["not json"])
        r = self.run_review("--resume", str(md_path))
        self.assertEqual(r.returncode, 6)
        self.assertIn("parse_failed", md_path.read_text(encoding="utf-8").split("## Re-review — ")[1])
        data = json.loads(md_path.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(data["rereviews"][0]["raw"], "not json")

    def test_resume_reviewer_mismatch(self):
        md_path = self.make_record()
        r = self.run_review("--resume", str(md_path), "--reviewer", "claude")
        self.assertEqual(r.returncode, 2)
        self.assertIn("made by codex", r.stderr)

    def test_resume_without_session(self):
        md_path = self.make_record()
        md_path.write_text(md_path.read_text(encoding="utf-8").replace(
            "- Session: fake-thread-1", "- Session: unknown"), encoding="utf-8")
        r = self.run_review("--resume", str(md_path))
        self.assertEqual(r.returncode, 2)
        self.assertIn("no resumable session", r.stderr)

    def test_resume_missing_record(self):
        r = self.run_review("--resume", "reviews/nope.md")
        self.assertEqual(r.returncode, 2)

    def test_resume_rejects_blind_first(self):
        md_path = self.make_record()
        r = self.run_review("--resume", str(md_path), "--blind-first")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
