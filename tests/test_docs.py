import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCS = ["AGENTS.md", "STRUCTURE.md", "NAMING.md", "PRACTICES.md", "REVIEWER.md", "README.md"]
DIRS = ["notes/", "data/", "src/", "tests/", "scripts/", "configs/", "runs/", "analysis/",
        "results/", "paper/", "reviews/", "docs/", "envs/", "transfer/", "_archive/"]


class DocsTest(unittest.TestCase):
    def read(self, name):
        path = REPO / name
        self.assertTrue(path.is_file(), f"{name} missing")
        return path.read_text()

    def test_docs_exist_without_placeholders(self):
        for name in DOCS:
            text = self.read(name)
            self.assertNotRegex(text, r"\b(TBD|TODO|FIXME)\b", name)

    def test_structure_lists_every_directory(self):
        text = self.read("STRUCTURE.md")
        for d in DIRS:
            self.assertIn(f"`{d}", text, d)

    def test_agents_md_is_short_and_links_docs(self):
        text = self.read("AGENTS.md")
        self.assertLessEqual(len(text.splitlines()), 150)
        for ref in ["STRUCTURE.md", "NAMING.md", "PRACTICES.md", "REVIEWER.md", "## Cross-model review"]:
            self.assertIn(ref, text)

    def test_relative_links_resolve(self):
        for name in DOCS:
            for target in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", self.read(name)):
                self.assertTrue((REPO / target).exists(), f"{name} links to missing {target}")

    def test_item_templates_exist(self):
        for name in ["templates/run.md", "templates/data-README.md", "templates/transfer-LOG.md"]:
            self.assertTrue((REPO / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
