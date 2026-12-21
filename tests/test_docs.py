"""Offline field-guide integrity checks. No external tools, network or disk management."""
from html.parser import HTMLParser
from pathlib import Path
import unittest

DOCS = Path(__file__).resolve().parents[1] / "docs"


class Guide(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.sections = []
        self.links = []
        self.assets = []
        self.menu = []
        self.in_nav = False

    def handle_starttag(self, tag, raw):
        a = dict(raw)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "section":
            self.sections.append(a["id"])
        if tag == "nav":
            self.in_nav = True
        if tag == "a":
            self.links.append(a["href"])
            if self.in_nav:
                self.menu.append(a["href"])
        if tag == "script":
            self.assets.append(a["src"])
        if tag == "link" and a.get("rel") == "stylesheet":
            self.assets.append(a["href"])

    def handle_endtag(self, tag):
        if tag == "nav":
            self.in_nav = False


class TestFieldGuide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guide = Guide()
        cls.guide.feed((DOCS / "index.html").read_text(encoding="utf-8"))

    def test_sidebar_reaches_every_section(self):
        self.assertGreaterEqual(len(self.guide.sections), 6)
        self.assertEqual(self.guide.menu, ["#" + s for s in self.guide.sections])

    def test_anchors_and_ids(self):
        self.assertEqual(len(self.guide.ids), len(set(self.guide.ids)))
        for href in self.guide.links:
            if href.startswith("#"):
                self.assertIn(href[1:], self.guide.ids)
            else:
                self.assertTrue(href.startswith("https://"))

    def test_local_assets(self):
        self.assertCountEqual(self.guide.assets, ["guide.css", "guide.js"])
        for asset in self.guide.assets:
            self.assertTrue((DOCS / asset).is_file())

    def test_search_is_progressive(self):
        for required in ("searchbar", "query", "results", "status"):
            self.assertIn(required, self.guide.ids)
        self.assertTrue((DOCS / ".nojekyll").is_file())


if __name__ == "__main__":
    unittest.main()
