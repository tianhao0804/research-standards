import importlib.util
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCS = ["AGENTS.md", "STRUCTURE.md", "NAMING.md", "PRACTICES.md", "REVIEWER.md", "README.md"]
DIRS = ["notes/", "scratch/", "data/", "src/", "tests/", "scripts/", "configs/", "runs/", "analysis/",
        "results/", "paper/", "reviews/", "docs/", "envs/", "transfer/", "_archive/"]


class DocsTest(unittest.TestCase):
    def read(self, name):
        path = REPO / name
        self.assertTrue(path.is_file(), f"{name} missing")
        return path.read_text(encoding="utf-8")

    def test_docs_exist_without_placeholders(self):
        for name in DOCS:
            text = self.read(name)
            self.assertNotRegex(text, r"\b(TBD|TODO|FIXME)\b", name)

    def test_structure_lists_every_directory(self):
        lines = self.read("STRUCTURE.md").splitlines()
        for d in DIRS:
            self.assertTrue(any(line.startswith(f"| `{d}") for line in lines),
                            f"no table row for {d}")

    def test_agents_md_is_short_and_links_docs(self):
        text = self.read("AGENTS.md")
        self.assertLessEqual(len(text.splitlines()), 150)
        for ref in ["STRUCTURE.md", "NAMING.md", "PRACTICES.md", "REVIEWER.md", "## Cross-model review"]:
            self.assertIn(ref, text)

    def test_reviewer_md_has_sections(self):
        text = self.read("REVIEWER.md")
        for heading in ["## Acting as reviewer", "## When to review", "## What the reviewer sees",
                        "## Responding to a review", "## Known limitations"]:
            self.assertRegex(text, rf"(?m)^{re.escape(heading)}$")

    def test_agents_md_names_sibling_docs_by_their_project_path(self):
        # Agents read AGENTS.md through the project's `_standards/` link, so the text says so.
        links = re.findall(r"\[([^\]]+)\]\(([^)#:]+)\)", self.read("AGENTS.md"))
        self.assertTrue(links)
        for label, target in links:
            self.assertEqual(label, f"_standards/{target}")

    def test_reviewer_md_matches_review_py(self):
        spec = importlib.util.spec_from_file_location("review_for_docs_test", REPO / "review.py")
        review = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review)
        codes = {getattr(review, n) for n in dir(review) if n.startswith("EXIT_")}
        self.assertTrue(codes)
        text = self.read("REVIEWER.md")
        errors = text.split("## Errors", 1)[1].split("\n## ", 1)[0]
        documented = set()
        for row in errors.splitlines():
            if row.startswith("|"):
                documented |= {int(n) for n in re.findall(r"\d+", row.split("|")[1])}
        self.assertEqual(codes - documented, set(), "exit code missing from the REVIEWER.md Errors table")
        help_text = subprocess.run([sys.executable, str(REPO / "review.py"), "--help"], capture_output=True,
                                   text=True, encoding="utf-8", check=True).stdout
        flags = set(re.findall(r"--[a-z][a-z-]*", help_text)) - {"--help"}  # --help is standard argparse
        self.assertTrue(flags)
        for flag in sorted(flags):
            self.assertIn(flag, text, f"review.py {flag} is not described in REVIEWER.md")

    def test_relative_links_resolve(self):
        for name in DOCS:
            for target in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", self.read(name)):
                self.assertTrue((REPO / target).exists(), f"{name} links to missing {target}")

    def git_table_row(self, in_git):
        text = self.read("PRACTICES.md")
        section = text.split("## 9. Git", 1)[1].split("\n## ", 1)[0]
        rows = [l for l in section.splitlines() if l.rstrip().endswith(f"| {in_git} |")]
        self.assertEqual(len(rows), 1, f"expected one '{in_git}' row in the PRACTICES git table")
        return set(re.findall(r"`([^`]+)`", rows[0]))

    def test_git_table_matches_gitignore(self):
        lines = (REPO / "templates/project/gitignore").read_text(encoding="utf-8").splitlines()
        rules = [l.strip() for l in lines if l.strip() and not l.lstrip().startswith("#")]
        ignored = {r for r in rules if not r.startswith("!")}
        negated = {r[1:] for r in rules if r.startswith("!")}
        no_row, yes_row = self.git_table_row("no"), self.git_table_row("yes")
        self.assertEqual(no_row - ignored, set(), "in the 'no' row but not in gitignore")
        self.assertEqual(ignored - no_row, set(), "in gitignore but not in the 'no' row")
        self.assertEqual(negated - yes_row, set(), "gitignore exception missing from the 'yes' row")

    def test_item_templates_exist(self):
        for name in ["templates/run.md", "templates/data-README.md", "templates/transfer-LOG.md", "templates/scratch-README.md"]:
            self.assertTrue((REPO / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
