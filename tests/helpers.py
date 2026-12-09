import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
REVIEW = REPO / "review.py"
FAKE = Path(__file__).resolve().parent / "fake_reviewer.py"


def review_json(**overrides):
    data = {
        "verdict": "major",
        "summary": "The baseline is missing.",
        "findings": [{
            "id": "F1", "severity": "major", "location": "plan.md:3",
            "claim": "No baseline model.", "evidence": "Section 2 compares only variants.",
            "suggestion": "Add a linear baseline.", "confidence": "high",
        }],
        "open_questions": ["Which split is used for tuning?"],
        "resolved_ids": [],
        "independent_approach": "",
    }
    data.update(overrides)
    return json.dumps(data)


class ReviewCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        (self.proj / "AGENTS.md").write_text("# proj\n", encoding="utf-8")
        (self.proj / "plan.md").write_text("# Plan\n\nTrain variants A and B.\n", encoding="utf-8")
        self.log = self.tmp / "calls.jsonl"
        self.outputs = self.tmp / "outputs.json"
        self.set_outputs([review_json()])

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def set_outputs(self, replies):
        self.outputs.write_text(json.dumps(replies), encoding="utf-8")
        counter = Path(str(self.outputs) + ".count")
        if counter.exists():
            counter.unlink()

    def review_env(self, **extra_env):
        # CODEX_HOME points at an empty directory so the tests never read the developer's real codex config.
        env = dict(os.environ, REVIEW_CMD_CODEX=str(FAKE), REVIEW_CMD_CLAUDE=str(FAKE),
                   FAKE_LOG=str(self.log), FAKE_OUTPUTS=str(self.outputs),
                   CODEX_HOME=str(self.tmp / "codex-home"))
        env.update(extra_env)
        return env

    def run_review(self, *args, cwd=None, **extra_env):
        return subprocess.run([sys.executable, str(REVIEW), *args], capture_output=True,
                              text=True, encoding="utf-8", env=self.review_env(**extra_env),
                              cwd=str(cwd or self.proj))

    def start_review(self, *args, ignore=(), **extra_env):
        """Like run_review, but returns the running Popen (stdout/stderr piped).

        `ignore`: signals the child starts with set to SIG_IGN (as under `nohup`).
        """
        def prepare():
            signal.signal(signal.SIGINT, signal.SIG_DFL)  # a parent that ignores SIGINT would be inherited
            for signum in ignore:
                signal.signal(signum, signal.SIG_IGN)
        return subprocess.Popen([sys.executable, str(REVIEW), *args], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                env=self.review_env(**extra_env), cwd=str(self.proj),
                                preexec_fn=prepare)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def records(self):
        d = self.proj / "reviews"
        return sorted(p.name for p in d.iterdir()) if d.exists() else []
