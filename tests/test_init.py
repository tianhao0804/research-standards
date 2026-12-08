import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
INIT = REPO / "init.sh"


class InitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.std_home = self.tmp / "research-standards"
        self.std_home.symlink_to(REPO)
        self.env = dict(os.environ, RESEARCH_STANDARDS_HOME=str(self.std_home))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_init(self, *args, env=None):
        return subprocess.run(["bash", str(INIT), *args], capture_output=True, text=True,
                              env=env or self.env, cwd=str(self.tmp))

    def test_new_project_creates_core(self):
        r = self.run_init("proj", "--name", "demo-proj")
        self.assertEqual(r.returncode, 0, r.stderr)
        p = self.tmp / "proj"
        agents = (p / "AGENTS.md").read_text()
        self.assertIn("# demo-proj", agents)
        self.assertIn("_standards/AGENTS.md", agents)
        self.assertEqual((p / "CLAUDE.md").read_text(), "@AGENTS.md\n@_standards/AGENTS.md\n")
        self.assertIn(date.today().isoformat(), (p / "README.md").read_text())
        self.assertIn("_standards", (p / ".gitignore").read_text().splitlines())
        self.assertTrue((p / "notes" / "decisions.md").is_file())
        self.assertTrue((p / "_standards").is_symlink())
        self.assertEqual(os.readlink(p / "_standards"), str(self.std_home))
        self.assertTrue((p / ".git").is_dir())
        self.assertIn("created  AGENTS.md", r.stdout)

    def test_default_name_is_directory_name(self):
        r = self.run_init("my-study", "--no-git")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("# my-study", (self.tmp / "my-study" / "AGENTS.md").read_text())
        self.assertFalse((self.tmp / "my-study" / ".git").exists())

    def test_rerun_never_overwrites(self):
        self.run_init("proj", "--no-git")
        (self.tmp / "proj" / "AGENTS.md").write_text("custom\n")
        r = self.run_init("proj", "--no-git")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.tmp / "proj" / "AGENTS.md").read_text(), "custom\n")
        self.assertIn("skipped  AGENTS.md", r.stdout)
        self.assertIn("skipped  _standards", r.stdout)

    def test_link_mode_adopts_existing_project(self):
        p = self.tmp / "old"
        p.mkdir()
        (p / ".gitignore").write_text("*.log\n")
        r = subprocess.run(["bash", str(INIT), "--link"], capture_output=True, text=True,
                           env=self.env, cwd=str(p))
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = (p / ".gitignore").read_text().splitlines()
        self.assertIn("*.log", lines)
        self.assertIn("_standards", lines)
        self.assertTrue((p / "_standards").is_symlink())
        self.assertTrue((p / "AGENTS.md").is_file())
        self.assertFalse((p / ".git").exists())

    def test_link_mode_relinks_stale_symlink(self):
        p = self.tmp / "proj"
        self.run_init("proj", "--no-git")
        (p / "_standards").unlink()
        (p / "_standards").symlink_to(self.tmp / "elsewhere")
        r = self.run_init("--link", "proj")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.readlink(p / "_standards"), str(self.std_home))

    def test_missing_standards_home_fails(self):
        env = dict(self.env, RESEARCH_STANDARDS_HOME=str(self.tmp / "nope"))
        r = self.run_init("proj", env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("standards not found", r.stderr)

    def test_refuses_real_directory_named_standards(self):
        p = self.tmp / "proj"
        (p / "_standards").mkdir(parents=True)
        r = self.run_init("proj", "--no-git")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not a symlink", r.stderr)

    def test_invalid_name_fails(self):
        r = self.run_init("proj", "--name", "bad/name")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("invalid project name", r.stderr)

    def test_link_mode_accepts_conventional_directory_name(self):
        p = self.tmp / "Study_2026.v1"
        p.mkdir()
        r = subprocess.run(["bash", str(INIT), "--link"], capture_output=True, text=True,
                           env=self.env, cwd=str(p))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("# Study_2026.v1", (p / "AGENTS.md").read_text())

    def test_gitignore_policy(self):
        self.run_init("proj")
        p = self.tmp / "proj"
        files = ["data/raw/x.csv", "data/README.md", "runs/2026-01-01_a/run.md",
                 "runs/2026-01-01_a/outputs/big.bin", "transfer/pkg.tar.gz", "transfer/LOG.md",
                 "envs/_installed/a/bin/python", "envs/analysis.yml", ".env", "results/figures/f.pdf"]
        for f in files:
            (p / f).parent.mkdir(parents=True, exist_ok=True)
            (p / f).write_text("x")
        out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                             capture_output=True, text=True, cwd=str(p)).stdout
        tracked = {line[3:] for line in out.splitlines()}
        for f in ["data/README.md", "runs/2026-01-01_a/run.md", "transfer/LOG.md",
                  "envs/analysis.yml", "results/figures/f.pdf"]:
            self.assertIn(f, tracked)
        for f in ["data/raw/x.csv", "runs/2026-01-01_a/outputs/big.bin", "transfer/pkg.tar.gz",
                  "envs/_installed/a/bin/python", ".env", "_standards"]:
            self.assertNotIn(f, tracked)


if __name__ == "__main__":
    unittest.main()
