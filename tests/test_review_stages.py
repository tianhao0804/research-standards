import json
import re
import unittest
from datetime import date

from helpers import ReviewCase, review_json

TODAY = date.today().isoformat()
BASIC = ["--reviewer", "codex", "--name", "plan-check", "--artifact", "plan.md",
         "--question", "Review this experiment plan comprehensively."]
APPROACH = "Use a held-out split and a linear baseline."
STUB_COMMENT = "For each finding: accept | reject"
ROUND1_TEXT = "added a linear baseline in section 2."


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

    def test_stage1_approach_wins_over_stage2_approach(self):
        self.set_outputs([stage1_reply(), review_json(independent_approach="Stage two rewrote its approach.")])
        r = self.run_review(*BASIC, "--blind-first")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(APPROACH, self.record())
        self.assertNotIn("Stage two rewrote its approach.", self.record())
        data = json.loads((self.proj / "reviews" / f"{TODAY}_plan-check.json").read_text(encoding="utf-8"))
        self.assertEqual(data["review"]["independent_approach"], APPROACH)
        self.assertEqual(data["independent_approach"], APPROACH)

    def test_stage2_approach_used_when_stage1_has_none(self):
        self.set_outputs([stage1_reply(independent_approach="  "),
                          review_json(independent_approach="Only stage two had one.")])
        r = self.run_review(*BASIC, "--blind-first")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Only stage two had one.", self.record())

    def test_stage1_approach_survives_a_parse_failed_stage_2(self):
        self.set_outputs([stage1_reply(), "stage two is not json"])
        r = self.run_review(*BASIC, "--blind-first")
        self.assertEqual(r.returncode, 6)
        md = self.record()
        self.assertIn("- Status: parse_failed", md)
        self.assertIn("### Independent approach (blind-first)", md)
        self.assertLess(md.index("### Independent approach (blind-first)"), md.index("stage two is not json"))
        self.assertLess(md.index(APPROACH, md.index("## Review")), md.index("stage two is not json"))
        data = json.loads((self.proj / "reviews" / f"{TODAY}_plan-check.json").read_text(encoding="utf-8"))
        self.assertIsNone(data["review"])
        self.assertEqual(data["raw"], "stage two is not json")
        self.assertEqual(data["independent_approach"], APPROACH)

    def test_single_stage_has_no_approach_block(self):
        self.set_outputs([review_json()])
        r = self.run_review(*BASIC)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Independent approach", self.record())

    def test_no_session_id_aborts_before_stage_2(self):
        r = self.run_review(*BASIC, "--blind-first", FAKE_NO_SESSION="1")
        self.assertEqual(r.returncode, 5)
        self.assertIn("no session id", r.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.records(), [])


class ResumeTest(ReviewCase):
    def make_record(self, respond=True, extra_args=()):
        r = self.run_review(*BASIC, *extra_args)
        self.assertEqual(r.returncode, 0, r.stderr)
        md_path = self.proj / "reviews" / f"{TODAY}_plan-check.md"
        if respond:
            md_path.write_text(md_path.read_text(encoding="utf-8").replace(
                "- F1: ", f"- F1: accept — {ROUND1_TEXT}"), encoding="utf-8")
        return md_path

    def fill_last_stub(self, md_path, finding, answer):
        """Write an author answer into the last empty `- <finding>: ` stub of the record."""
        text = md_path.read_text(encoding="utf-8")
        head, sep, tail = text.rpartition(f"- {finding}: ")
        self.assertTrue(sep, f"no stub for {finding}")
        md_path.write_text(head + sep + answer + tail, encoding="utf-8")

    def prompts_of_calls(self):
        return [c["prompt"] for c in self.calls()]

    def two_findings(self):
        f1 = json.loads(review_json())["findings"][0]
        f2 = dict(f1, id="F2", claim="Split leaks.")
        return review_json(verdict="major", findings=[f1, f2])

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
        self.assertNotIn("## Author response (round", md)  # no findings, so nothing to respond to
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

    def test_second_resume_continues_from_the_latest_session(self):
        # claude returns a fresh session id on every resume; the next resume must use the newest one
        env = {"FAKE_SESSION_SEQ": "s1,s2,s3"}
        r = self.run_review("--reviewer", "claude", *BASIC[2:], **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        md_path = self.proj / "reviews" / f"{TODAY}_plan-check.md"
        for _ in range(2):
            r = self.run_review("--resume", str(md_path), **env)
            self.assertEqual(r.returncode, 0, r.stderr)
        resumed = []
        for call in self.calls():
            argv = call["argv"]
            resumed.append(argv[argv.index("--resume") + 1] if "--resume" in argv else None)
        self.assertEqual(resumed, [None, "s1", "s2"])
        self.assertIn("- Session: s3", md_path.read_text(encoding="utf-8"))

    def test_resume_uses_the_last_session_header_in_the_record(self):
        md_path = self.make_record()
        with md_path.open("a", encoding="utf-8") as fh:
            fh.write("\n## Re-review — 2026-01-01 00:00\n\n- Date: 2026-01-01 00:00\n- Reviewer: codex\n"
                     "- Model: m\n- Session: other-thread\n- Commit: none\n- Artifacts: `plan.md`\n"
                     "- Status: ok\n")
        r = self.run_review("--resume", str(md_path))
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.calls()[-1]["argv"]
        self.assertIn("other-thread", argv)
        self.assertNotIn("fake-thread-1", argv)

    def test_resume_artifact_option_overrides_recorded_artifacts(self):
        md_path = self.make_record()
        (self.proj / "plan2.md").write_text("# Plan 2\n", encoding="utf-8")
        r = self.run_review("--resume", str(md_path), "--artifact", "plan2.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        prompt = self.calls()[-1]["prompt"]
        self.assertIn("- plan2.md", prompt)
        self.assertNotIn("- plan.md", prompt)
        self.assertIn("- Artifacts: `plan2.md`", md_path.read_text(encoding="utf-8").split("## Re-review — ")[1])
        data = json.loads(md_path.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(data["rereviews"][0]["meta"]["artifacts"], ["plan2.md"])

    def test_resume_artifact_option_must_exist(self):
        md_path = self.make_record()
        r = self.run_review("--resume", str(md_path), "--artifact", "nope.md")
        self.assertEqual(r.returncode, 2)
        self.assertIn("artifact not found", r.stderr)
        self.assertEqual(len(self.calls()), 1)

    def test_resume_appends_a_round_2_author_response_stub(self):
        md_path = self.make_record()
        self.set_outputs([self.two_findings()])
        r = self.run_review("--resume", str(md_path))
        self.assertEqual(r.returncode, 0, r.stderr)
        md = md_path.read_text(encoding="utf-8")
        head, _, stub = md.partition("## Author response (round 2)")
        self.assertTrue(stub, "no round 2 author response section")
        self.assertIn("## Re-review — ", head)
        self.assertIn(STUB_COMMENT, stub)
        self.assertIn("- F1: \n", stub)
        self.assertIn("- F2: \n", stub)
        self.assertEqual(len(re.findall(r"^## Author response", md, re.M)), 2)

    def test_second_resume_sends_the_round_2_author_response(self):
        md_path = self.make_record()
        self.set_outputs([self.two_findings()])
        self.assertEqual(self.run_review("--resume", str(md_path)).returncode, 0)
        self.fill_last_stub(md_path, "F1", "reject — a baseline is out of scope here.")
        self.fill_last_stub(md_path, "F2", "accept — split by group now.")
        self.assertEqual(self.run_review("--resume", str(md_path)).returncode, 0)
        prompt = self.calls()[-1]["prompt"]
        self.assertIn("reject — a baseline is out of scope here.", prompt)
        self.assertIn("accept — split by group now.", prompt)
        self.assertNotIn(ROUND1_TEXT, prompt)  # only the latest round is sent
        self.assertIn("## Author response (round 3)", md_path.read_text(encoding="utf-8"))
        data = json.loads(md_path.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["rereviews"]), 2)

    def test_untouched_stubs_count_as_no_author_response(self):
        md_path = self.make_record(respond=False)
        self.assertEqual(self.run_review("--resume", str(md_path)).returncode, 0)
        prompt = self.calls()[-1]["prompt"]
        self.assertIn("(no author response recorded)", prompt)
        self.assertNotIn(STUB_COMMENT, prompt)

    def test_untouched_round_2_stubs_do_not_fall_back_to_round_1(self):
        md_path = self.make_record()
        self.assertEqual(self.run_review("--resume", str(md_path)).returncode, 0)
        self.assertEqual(self.run_review("--resume", str(md_path)).returncode, 0)
        prompt = self.calls()[-1]["prompt"]
        self.assertIn("(no author response recorded)", prompt)
        self.assertNotIn(ROUND1_TEXT, prompt)
        self.assertNotIn(STUB_COMMENT, prompt)

    def test_partly_answered_section_is_sent(self):
        md_path = self.make_record(respond=False)
        self.set_outputs([self.two_findings()])
        self.assertEqual(self.run_review("--resume", str(md_path)).returncode, 0)
        self.fill_last_stub(md_path, "F2", "accept — fixed.")
        self.assertEqual(self.run_review("--resume", str(md_path)).returncode, 0)
        prompt = self.calls()[-1]["prompt"]
        self.assertIn("- F2: accept — fixed.", prompt)
        self.assertNotIn("(no author response recorded)", prompt)

    def test_corrupt_sidecar_is_rejected_before_calling_the_reviewer(self):
        md_path = self.make_record()
        json_path = md_path.with_suffix(".json")
        for label, content in (("not json", "{not json"), ("not an object", "[]"),
                               ("no rereviews", '{"meta": {}}'), ("rereviews not a list", '{"rereviews": {}}')):
            with self.subTest(label):
                json_path.write_text(content, encoding="utf-8")
                before = md_path.read_text(encoding="utf-8")
                r = self.run_review("--resume", str(md_path))
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(json_path.name, r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertEqual(len(self.calls()), 1)  # only the original review
                self.assertEqual(md_path.read_text(encoding="utf-8"), before)
                self.assertEqual(json_path.read_text(encoding="utf-8"), content)

    def test_missing_sidecar_is_rejected_before_calling_the_reviewer(self):
        md_path = self.make_record()
        md_path.with_suffix(".json").unlink()
        before = md_path.read_text(encoding="utf-8")
        r = self.run_review("--resume", str(md_path))
        self.assertEqual(r.returncode, 2)
        self.assertIn(md_path.with_suffix(".json").name, r.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(md_path.read_text(encoding="utf-8"), before)

    def test_missing_recorded_artifact_is_rejected_before_calling_the_reviewer(self):
        md_path = self.make_record()
        (self.proj / "plan.md").unlink()
        before = md_path.read_text(encoding="utf-8")
        before_json = md_path.with_suffix(".json").read_text(encoding="utf-8")
        r = self.run_review("--resume", str(md_path))
        self.assertEqual(r.returncode, 2)
        self.assertIn("artifact not found", r.stderr)
        self.assertIn("plan.md", r.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(md_path.read_text(encoding="utf-8"), before)
        self.assertEqual(md_path.with_suffix(".json").read_text(encoding="utf-8"), before_json)

    def test_recorded_artifacts_resolve_against_the_project_root_not_the_cwd(self):
        md_path = self.make_record()
        sub = self.proj / "notes"
        sub.mkdir()
        r = self.run_review("--resume", str(md_path), cwd=str(sub))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- plan.md", self.calls()[-1]["prompt"])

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
