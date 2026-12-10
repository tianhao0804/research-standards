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
        agents = (p / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("# demo-proj", agents)
        self.assertIn("_standards/AGENTS.md", agents)
        claude_md = (p / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(claude_md.startswith("@AGENTS.md\n@_standards/AGENTS.md\n"))
        self.assertIn("read it with the Read tool", claude_md)
        self.assertIn("approve external imports", r.stdout)
        self.assertIn(date.today().isoformat(), (p / "README.md").read_text(encoding="utf-8"))
        self.assertIn("_standards", (p / ".gitignore").read_text(encoding="utf-8").splitlines())
        self.assertTrue((p / "notes" / "decisions.md").is_file())
        self.assertTrue((p / "scratch").is_dir())
        self.assertIn("created  scratch/", r.stdout)
        self.assertTrue((p / "_standards").is_symlink())
        self.assertEqual(os.readlink(p / "_standards"), str(self.std_home))
        self.assertTrue((p / ".git").is_dir())
        self.assertIn("created  AGENTS.md", r.stdout)

    def test_project_inside_an_existing_repo_gets_its_own_repo(self):
        parent = self.tmp / "parent"
        parent.mkdir()
        subprocess.run(["git", "init", "-q"], check=True, cwd=str(parent))
        r = self.run_init("parent/proj")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((parent / "proj" / ".git").is_dir())
        self.assertIn("created  .git", r.stdout)

    def test_existing_repo_is_not_reinitialized(self):
        (self.tmp / "proj").mkdir()
        subprocess.run(["git", "init", "-q"], check=True, cwd=str(self.tmp / "proj"))
        r = self.run_init("proj")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("created  .git\n", r.stdout)

    def test_default_name_is_directory_name(self):
        r = self.run_init("my-study", "--no-git")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("# my-study", (self.tmp / "my-study" / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertFalse((self.tmp / "my-study" / ".git").exists())

    def test_rerun_never_overwrites(self):
        self.run_init("proj", "--no-git")
        (self.tmp / "proj" / "AGENTS.md").write_text("custom\n", encoding="utf-8")
        r = self.run_init("proj", "--no-git")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.tmp / "proj" / "AGENTS.md").read_text(encoding="utf-8"), "custom\n")
        self.assertIn("skipped  AGENTS.md", r.stdout)
        self.assertIn("skipped  _standards", r.stdout)
        self.assertIn("skipped  scratch/", r.stdout)

    def test_link_mode_adopts_existing_project(self):
        p = self.tmp / "old"
        p.mkdir()
        (p / ".gitignore").write_text("*.log\n", encoding="utf-8")
        r = subprocess.run(["bash", str(INIT), "--link"], capture_output=True, text=True,
                           env=self.env, cwd=str(p))
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = (p / ".gitignore").read_text(encoding="utf-8").splitlines()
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

    def test_local_clone_mode(self):
        p = self.tmp / "proj"
        p.mkdir()
        shutil.copytree(REPO, p / "_standards",
                        ignore=shutil.ignore_patterns(".git", ".superpowers", "__pycache__"))
        env = dict(self.env, RESEARCH_STANDARDS_HOME=str(self.tmp / "no-shared-copy"))
        r = subprocess.run(["bash", str(p / "_standards" / "init.sh"), "."], capture_output=True,
                           text=True, env=env, cwd=str(p))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((p / "_standards").is_symlink())
        self.assertIn("skipped  _standards (local copy)", r.stdout)
        self.assertIn("git -C _standards pull", r.stdout)
        self.assertNotIn("approve external imports", r.stdout)
        self.assertIn("# proj", (p / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertIn("_standards", (p / ".gitignore").read_text(encoding="utf-8").splitlines())
        out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                             capture_output=True, text=True, cwd=str(p)).stdout
        self.assertNotIn("_standards", out)
        rerun = subprocess.run(["bash", str(p / "_standards" / "init.sh"), "--link"], capture_output=True,
                               text=True, env=env, cwd=str(p))
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        self.assertFalse((p / "_standards").is_symlink())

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
        self.assertIn("# Study_2026.v1", (p / "AGENTS.md").read_text(encoding="utf-8"))

    def test_gitignore_policy(self):
        self.run_init("proj")
        p = self.tmp / "proj"
        latex = [f"paper/main.{ext}" for ext in
                 ("aux", "log", "out", "toc", "bbl", "blg", "fls", "fdb_latexmk", "synctex.gz")]
        files = ["data/raw/x.csv", "data/README.md", "runs/2026-01-01_a/run.md",
                 "runs/2026-01-01_a/outputs/big.bin", "runs/2026-01-01_a/slurm-123.out",
                 "runs/2026-01-01_a/submit.sh", "transfer/pkg.tar.gz", "transfer/LOG.md",
                 "envs/_installed/a/bin/python", "envs/analysis.yml", ".env", "results/figures/f.pdf",
                 "scratch/2026-01-01_x/README.md", "scratch/2026-01-01_x/check.py", "scratch/2026-01-01_x/outputs/big.csv",
                 "paper/main.tex", "paper/refs.bib"] + latex
        for f in files:
            (p / f).parent.mkdir(parents=True, exist_ok=True)
            (p / f).write_text("x", encoding="utf-8")
        out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                             capture_output=True, text=True, cwd=str(p)).stdout
        tracked = {line[3:] for line in out.splitlines()}
        for f in ["data/README.md", "runs/2026-01-01_a/run.md", "runs/2026-01-01_a/submit.sh",
                  "transfer/LOG.md", "envs/analysis.yml", "results/figures/f.pdf", "scratch/2026-01-01_x/README.md",
                  "scratch/2026-01-01_x/check.py",
                  "paper/main.tex", "paper/refs.bib"]:
            self.assertIn(f, tracked)
        for f in ["data/raw/x.csv", "runs/2026-01-01_a/outputs/big.bin", "runs/2026-01-01_a/slurm-123.out",
                  "transfer/pkg.tar.gz", "envs/_installed/a/bin/python", ".env", "_standards",
                  "scratch/2026-01-01_x/outputs/big.csv"] + latex:
            self.assertNotIn(f, tracked)


if __name__ == "__main__":
    unittest.main()
