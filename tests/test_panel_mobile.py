"""Offline checks for the panel's phone layout."""
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest


class PanelHead(HTMLParser):
    viewport = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("name") == "viewport":
            self.viewport = attrs.get("content", "")


class PanelMobileTest(unittest.TestCase):
    html = (Path(__file__).resolve().parents[1] / "templates/panel.html").read_text(encoding="utf-8")

    def test_viewport(self):
        head = PanelHead()
        head.feed(self.html)
        values = {item.strip() for item in head.viewport.split(",")}
        self.assertTrue({"width=device-width", "initial-scale=1"} <= values)

    def test_phone_rules(self):
        css = self.html.split("<style>", 1)[1].split("</style>", 1)[0]
        blocks = re.findall(r"@media\s*\(max-width:\s*600px\)\s*\{((?:[^{}]|\{[^{}]*\})*)\}", css)
        self.assertTrue(blocks)
        rules = {}
        for selectors, declarations in re.findall(r"([^{}]+)\{([^{}]+)\}", blocks[-1]):
            for selector in selectors.split(","):
                rules.setdefault(selector.strip(), set()).update(
                    item.strip() for item in declarations.split(";")
                )
        for selector, expected in {
            "button": {"min-height: 44px", "min-width: 44px"},
            ".field > select": {"min-width: 44px", "min-height: 44px"},
            ".field > input": {"min-width: 44px", "min-height: 44px"},
            "input": {"font-size: 16px", "min-height: 44px"},
            "select": {"font-size: 16px", "max-width: 100%"},
            "textarea": {"font-size: 16px"},
            "body": {"overflow-wrap: anywhere"},
            ".tabs": {"flex-wrap: nowrap", "overflow-x: auto"},
            ".scroll": {"overflow-x: auto", "min-width: 0"},
            ".drawer": {"max-height: 100dvh", "overflow-y: auto"},
            ".help > div": {"max-height: 90dvh", "overflow-y: auto"},
        }.items():
            with self.subTest(selector=selector):
                self.assertLessEqual(expected, rules.get(selector, set()))

        for selector in (".field > select", ".field > input"):
            self.assertNotIn("min-width: 0", rules[selector])
