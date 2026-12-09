import ast
import contextlib
import io
import json
import os
import re
import signal
import sys
import time
import unittest
from datetime import date
from unittest import mock

from helpers import REVIEW, ReviewCase, review_json
from test_review import kill_quietly, load_review_module, wait_gone

TODAY = date.today().isoformat()
BASIC = ["--reviewer", "codex", "--name", "plan-check", "--artifact", "plan.md",
         "--question", "Review this experiment plan comprehensively."]
NO_REVIEWS = "Do not read anything under reviews/; earlier review records are not part of this review."


class SignalTest(ReviewCase):
    def signal_running_review(self, signum, ignore=()):
        pidfile = self.tmp / f"child-{int(signum)}.pid"  # one per subTest: a stale file would end the wait early
        proc = self.start_review(*BASIC, ignore=ignore, FAKE_MODE="sleep_child", FAKE_PIDFILE=str(pidfile),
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
            proc.send_signal(signum)
            _, err = proc.communicate(timeout=15)
            self.assertTrue(wait_gone(child), "grandchild of the reviewer CLI survived the signal")
            return proc.returncode, err
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
            if child is not None:
                kill_quietly(child)

    def test_sigterm_and_sighup_kill_the_process_group_and_exit_128_plus_signum(self):
        for signum, name, code in ((signal.SIGTERM, "SIGTERM", 143), (signal.SIGHUP, "SIGHUP", 129)):
            with self.subTest(signal=name):
                returncode, err = self.signal_running_review(signum)
                self.assertEqual(returncode, code, err)
                self.assertIn(f"review.py: terminated by signal {name}", err)
                self.assertNotIn("Traceback", err)
                self.assertNotIn("ResourceWarning", err)
                self.assertEqual(self.records(), [])

    def test_ignored_sighup_is_kept_so_a_nohup_review_survives_a_hangup(self):
        proc = self.start_review(*BASIC, ignore=(signal.SIGHUP,), FAKE_MODE="slow", PYTHONWARNINGS="error")
        try:
            for _ in range(100):
                if self.calls():
                    break
                time.sleep(0.1)
            else:
                self.fail("the reviewer CLI never started")
            proc.send_signal(signal.SIGHUP)
            _, err = proc.communicate(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(self.records(), [f"{TODAY}_plan-check.json", f"{TODAY}_plan-check.md"])
        self.assertTrue(self.calls()[0]["sighup_ignored"], "the reviewer CLI should inherit the ignored SIGHUP")

    def test_sigterm_is_still_handled_when_only_sighup_is_ignored(self):
        returncode, err = self.signal_running_review(signal.SIGTERM, ignore=(signal.SIGHUP,))
        self.assertEqual(returncode, 143, err)
        self.assertIn("review.py: terminated by signal SIGTERM", err)
        self.assertEqual(self.records(), [])


class ReviewerPromptAndCommandTest(ReviewCase):
    def test_every_session_starts_with_the_rule_not_to_read_earlier_records(self):
        # Stage 2 and re-review prompts resume that session and follow its rules.
        self.assertEqual(self.run_review(*BASIC).returncode, 0)
        self.assertEqual(self.run_review(*BASIC[:3], "blind-check", *BASIC[4:], "--blind-first").returncode, 0)
        self.assertEqual(self.run_review("--resume", f"reviews/{TODAY}_plan-check.md").returncode, 0)
        calls = self.calls()
        self.assertEqual(len(calls), 4)  # review, stage 1, stage 2, re-review
        openers = [c for c in calls if "resume" not in c["argv"]]
        self.assertEqual(len(openers), 2)
        for call in openers:
            self.assertIn(NO_REVIEWS, call["prompt"])

    def test_claude_ignores_user_mcp_config_and_keeps_setting_sources(self):
        r = self.run_review("--reviewer", "claude", *BASIC[2:], "--blind-first")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertIn("--strict-mcp-config", call["argv"])
            self.assertNotIn("--setting-sources", call["argv"])


class TimeoutValueTest(ReviewCase):
    def test_non_positive_timeout_is_a_usage_error(self):
        for value in ("0", "-1", "-0.5"):
            with self.subTest(timeout=value):
                r = self.run_review(*BASIC, "--timeout", value)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("--timeout must be greater than 0", r.stderr)
                self.assertEqual(self.calls(), [])
                self.assertEqual(self.records(), [])

    def test_non_positive_timeout_is_refused_when_resuming_too(self):
        self.assertEqual(self.run_review(*BASIC).returncode, 0)
        r = self.run_review("--resume", f"reviews/{TODAY}_plan-check.md", "--timeout", "0")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--timeout must be greater than 0", r.stderr)
        self.assertEqual(len(self.calls()), 1)


class PythonVersionTest(ReviewCase):
    def test_old_python_is_refused_before_argument_parsing(self):
        review = load_review_module()
        err = io.StringIO()
        with mock.patch.object(sys, "version_info", (3, 7, 9, "final", 0)), contextlib.redirect_stderr(err):
            code = review.main(["--help"])  # argparse would exit 0 here
        self.assertEqual(code, 2)
        self.assertIn("review.py: Python 3.8+ required (found 3.7); activate a newer environment",
                      err.getvalue())
        self.assertEqual(self.calls(), [])

    def test_source_parses_on_python_3_6_and_avoids_new_annotation_syntax(self):
        tree = ast.parse(REVIEW.read_text(encoding="utf-8"), feature_version=(3, 6))
        annotations = []
        for node in ast.walk(tree):
            self.assertFalse(isinstance(node, ast.ImportFrom) and node.module == "__future__",
                             "from __future__ import ... would not compile on Python 3.6")
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = node.args
                every_arg = a.args + a.kwonlyargs + [x for x in (a.vararg, a.kwarg) if x]
                annotations += [x.annotation for x in every_arg] + [node.returns]
            elif isinstance(node, ast.AnnAssign):
                annotations.append(node.annotation)
        builtin_generics = {"list", "dict", "tuple", "set", "frozenset", "type"}
        for ann in filter(None, annotations):
            for sub in ast.walk(ann):
                if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr):
                    self.fail(f"`X | Y` annotation at line {sub.lineno}; use typing.Optional/Union")
                if isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Name) \
                        and sub.value.id in builtin_generics:
                    self.fail(f"`{sub.value.id}[...]` annotation at line {sub.lineno}; use typing.List etc.")


class ArtifactContainmentTest(ReviewCase):
    def test_symlink_to_scratch_storage_inside_the_project_is_accepted(self):
        scratch = self.tmp / "scratch"
        scratch.mkdir()
        (scratch / "out.csv").write_text("a,b\n", encoding="utf-8")
        (self.proj / "runs" / "r1").mkdir(parents=True)
        (self.proj / "runs" / "r1" / "outputs").symlink_to(scratch)
        r = self.run_review(*BASIC[:5], "runs/r1/outputs/out.csv", *BASIC[6:])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- runs/r1/outputs/out.csv", self.calls()[0]["prompt"])
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text(encoding="utf-8")
        self.assertIn("- Artifacts: `runs/r1/outputs/out.csv`", md)

    def test_lexically_outside_paths_are_rejected(self):
        (self.tmp / "outside.md").write_text("x", encoding="utf-8")
        for path in ("../outside.md", "runs/../../outside.md", str(self.tmp / "outside.md")):
            with self.subTest(path=path):
                (self.proj / "runs").mkdir(exist_ok=True)
                r = self.run_review(*BASIC[:5], path, *BASIC[6:])
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("outside project root", r.stderr)
                self.assertEqual(self.calls(), [])

    def test_symlinked_file_inside_the_project_is_accepted(self):
        (self.tmp / "outside.md").write_text("x", encoding="utf-8")
        (self.proj / "link.md").symlink_to(self.tmp / "outside.md")
        r = self.run_review(*BASIC[:5], "link.md", *BASIC[6:])
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_absolute_path_through_a_symlinked_alias_of_the_project_is_accepted(self):
        alias = self.tmp / "alias"
        alias.symlink_to(self.proj)
        r = self.run_review(*BASIC[:5], str(alias / "plan.md"), *BASIC[6:])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- plan.md", self.calls()[0]["prompt"])


class ProjectRootTest(ReviewCase):
    def make_nested(self, marker):
        sub = self.proj / "sub"
        sub.mkdir()
        (sub / "AGENTS.md").write_text("# nested\n", encoding="utf-8")
        if marker == ".git":
            (self.proj / ".git").mkdir()
        elif marker == ".git file":
            (self.proj / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8")
        elif marker == "_standards":
            (self.proj / "_standards").symlink_to(self.tmp)
        return sub

    def assert_outer_project_is_the_root(self, marker):
        sub = self.make_nested(marker)
        r = self.run_review(*BASIC[:5], "../plan.md", *BASIC[6:], cwd=sub)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.proj / "reviews" / f"{TODAY}_plan-check.md").is_file())
        self.assertFalse((sub / "reviews").exists())
        self.assertIn("- plan.md", self.calls()[0]["prompt"])

    def test_nested_agents_md_inside_a_git_project_resolves_to_the_outer_project(self):
        self.assert_outer_project_is_the_root(".git")

    def test_git_file_of_a_worktree_counts_as_a_marker(self):
        self.assert_outer_project_is_the_root(".git file")

    def test_standards_link_counts_as_a_marker(self):
        self.assert_outer_project_is_the_root("_standards")

    def test_without_any_marker_the_nearest_agents_md_is_the_root(self):
        sub = self.make_nested(None)
        (sub / "plan.md").write_text("# nested plan\n", encoding="utf-8")
        r = self.run_review(*BASIC, cwd=sub)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((sub / "reviews" / f"{TODAY}_plan-check.md").is_file())
        self.assertFalse((self.proj / "reviews").exists())


class ResumeArtifactsTest(ReviewCase):
    def make_record(self):
        self.assertEqual(self.run_review(*BASIC).returncode, 0)
        return self.proj / "reviews" / f"{TODAY}_plan-check.md"

    def test_resume_uses_the_artifacts_of_the_last_header(self):
        md_path = self.make_record()
        (self.proj / "other.md").write_text("# Other\n", encoding="utf-8")
        r = self.run_review("--resume", str(md_path), "--artifact", "other.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.run_review("--resume", str(md_path))
        self.assertEqual(r.returncode, 0, r.stderr)
        prompt = self.calls()[-1]["prompt"]
        self.assertIn("- other.md", prompt)
        self.assertNotIn("- plan.md", prompt)

    def test_parse_failed_record_can_be_resumed(self):
        self.set_outputs(["this is not json", review_json()])
        self.assertEqual(self.run_review(*BASIC).returncode, 6)
        md_path = self.proj / "reviews" / f"{TODAY}_plan-check.md"
        r = self.run_review("--resume", str(md_path))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.calls()), 2)
        self.assertIn("## Re-review — ", md_path.read_text(encoding="utf-8"))

    def assert_unreadable_artifacts(self, old, new):
        md_path = self.make_record()
        text = md_path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        md_path.write_text(text.replace(old, new), encoding="utf-8")
        r = self.run_review("--resume", str(md_path))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("cannot read artifacts from record", r.stderr)
        self.assertEqual(len(self.calls()), 1)  # only the original review
        # an explicit --artifact makes the record's own list unnecessary
        r = self.run_review("--resume", str(md_path), "--artifact", "plan.md")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_record_without_an_artifacts_line_is_a_usage_error(self):
        self.assert_unreadable_artifacts("- Artifacts: `plan.md`\n", "")

    def test_record_with_no_artifact_paths_is_a_usage_error(self):
        self.assert_unreadable_artifacts("- Artifacts: `plan.md`", "- Artifacts: (none)")


@unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file permissions")
class RecordWriteFailureTest(ReviewCase):
    def run_review_with_tmpdir(self, *args):
        rawtmp = self.tmp / "rawtmp"
        rawtmp.mkdir(exist_ok=True)
        return self.run_review(*args, TMPDIR=str(rawtmp)), rawtmp

    def assert_raw_saved(self, r, rawtmp, expected):
        self.assertEqual(r.returncode, 5, r.stderr)
        m = re.search(r"(\S*review-raw-\S+)", r.stderr)
        self.assertIsNotNone(m, r.stderr)
        saved = m.group(1)
        self.assertEqual(os.path.dirname(saved), str(rawtmp))
        with open(saved, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), expected)
        self.assertNotIn("Traceback", r.stderr)

    def test_unwritable_reviews_dir_saves_the_raw_reply_and_exits_5(self):
        reviews = self.proj / "reviews"
        reviews.mkdir()
        reviews.chmod(0o500)
        try:
            r, rawtmp = self.run_review_with_tmpdir(*BASIC)
        finally:
            reviews.chmod(0o700)
        self.assert_raw_saved(r, rawtmp, review_json())
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.records(), [])

    def test_unwritable_record_on_resume_saves_the_raw_reply_and_exits_5(self):
        self.assertEqual(self.run_review(*BASIC).returncode, 0)
        md_path = self.proj / "reviews" / f"{TODAY}_plan-check.md"
        md_path.chmod(0o444)
        try:
            r, rawtmp = self.run_review_with_tmpdir("--resume", str(md_path))
        finally:
            md_path.chmod(0o644)
        self.assert_raw_saved(r, rawtmp, review_json())

    def test_failed_json_write_leaves_no_md_so_the_name_can_be_reused(self):
        reviews = self.proj / "reviews"
        reviews.mkdir()
        # A dangling symlink is not seen by the "already exists" check, but writing through it fails.
        blocker = reviews / f"{TODAY}_plan-check.json"
        blocker.symlink_to(self.tmp / "no-such-dir" / "x.json")
        r, rawtmp = self.run_review_with_tmpdir(*BASIC)
        self.assert_raw_saved(r, rawtmp, review_json())
        self.assertEqual(self.records(), [blocker.name])
        blocker.unlink()
        self.assertEqual(self.run_review(*BASIC).returncode, 0)

    def test_failed_json_write_on_resume_appends_nothing_to_the_md(self):
        self.assertEqual(self.run_review(*BASIC).returncode, 0)
        md_path = self.proj / "reviews" / f"{TODAY}_plan-check.md"
        json_path = md_path.with_suffix(".json")
        md_before, json_before = md_path.read_text(encoding="utf-8"), json_path.read_text(encoding="utf-8")
        json_path.chmod(0o444)
        try:
            r, rawtmp = self.run_review_with_tmpdir("--resume", str(md_path))
        finally:
            json_path.chmod(0o644)
        self.assert_raw_saved(r, rawtmp, review_json())
        self.assertEqual(md_path.read_text(encoding="utf-8"), md_before)
        self.assertEqual(json_path.read_text(encoding="utf-8"), json_before)

    def test_failed_md_append_on_resume_keeps_round_numbering_in_step_with_the_json(self):
        self.assertEqual(self.run_review(*BASIC).returncode, 0)
        md_path = self.proj / "reviews" / f"{TODAY}_plan-check.md"
        md_path.chmod(0o444)
        try:
            r, rawtmp = self.run_review_with_tmpdir("--resume", str(md_path))
        finally:
            md_path.chmod(0o644)
        self.assert_raw_saved(r, rawtmp, review_json())
        self.assertEqual(len(json.loads(md_path.with_suffix(".json").read_text(encoding="utf-8"))["rereviews"]), 1)
        self.assertNotIn("## Re-review", md_path.read_text(encoding="utf-8"))
        self.assertEqual(self.run_review("--resume", str(md_path)).returncode, 0)
        self.assertIn("## Author response (round 3)", md_path.read_text(encoding="utf-8"))


class CodexModelFromConfigTest(ReviewCase):
    def codex_home(self, config):
        home = self.tmp / "codex-home"
        home.mkdir(exist_ok=True)
        (home / "config.toml").write_text(config, encoding="utf-8")
        return home

    def model_line(self, **env):
        r = self.run_review(*BASIC, **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        md = (self.proj / "reviews" / f"{TODAY}_plan-check.md").read_text(encoding="utf-8")
        return re.search(r"^- Model: (.*)$", md, re.M).group(1)

    def test_top_level_model_is_used_when_the_events_report_none(self):
        self.codex_home('# model = "commented"\nmodel_provider = "x"\nmodel = "gpt-test-5"  # default\n'
                        '\n[profiles.fast]\nmodel = "other"\n')
        self.assertEqual(self.model_line(FAKE_NO_MODEL="1"), "gpt-test-5 (from config)")

    def test_single_quoted_model_and_codex_home_default(self):
        home = self.tmp / "fakehome"
        (home / ".codex").mkdir(parents=True)
        (home / ".codex" / "config.toml").write_text("model = 'gpt-single'\n", encoding="utf-8")
        self.assertEqual(self.model_line(FAKE_NO_MODEL="1", CODEX_HOME="", HOME=str(home)),
                         "gpt-single (from config)")

    def test_model_inside_a_table_is_ignored(self):
        self.codex_home('[profiles.fast]\nmodel = "other"\n')
        self.assertEqual(self.model_line(FAKE_NO_MODEL="1"), "codex default (from ~/.codex/config.toml)")

    def test_missing_config_keeps_the_placeholder(self):
        self.assertEqual(self.model_line(FAKE_NO_MODEL="1"), "codex default (from ~/.codex/config.toml)")

    def test_model_reported_in_events_wins_over_config(self):
        self.codex_home('model = "gpt-test-5"\n')
        self.assertEqual(self.model_line(), "fake-codex-model")


if __name__ == "__main__":
    unittest.main()
