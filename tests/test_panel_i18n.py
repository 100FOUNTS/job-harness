"""Check the panel's translation tables without running JS or starting the server."""

import ast
from collections import Counter
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
KEY = r"[\w][\w.-]*"
STRING = r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')"""
ARG_TOKEN = re.compile(STRING + r"|[()\[\],?:]|[^()\[\],?:'\"\s]+")
PLACEHOLDER = re.compile(
    # A space after % in the panel's copy belongs to a displayed percentage.
    r"\{\w+\}|%%|%(?:\([\w]+\)|\d+\$)?[-+#0]*\d*(?:\.\d+)?[diouxXeEfFgGcrsa](?!\w)"
)


class PanelMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.keys = set()
        self.scripts = []
        self.in_script = False

    def handle_starttag(self, tag, attrs):
        self.in_script = tag == "script"
        for name, value in attrs:
            if name == "data-i18n":
                self.keys.add(value)
            elif name == "data-i18n-attr":
                self.keys.update(pair.split(":", 1)[1] for pair in value.split(";"))

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False

    def handle_data(self, data):
        if self.in_script:
            self.scripts.append(data)


def js_initializer(source, name):
    return re.search(rf"^const {name}\s*=\s*(.*?);\s*$", source, re.M | re.S)[1]


def python_literal(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"Missing Python constant {name}")


def call_keys(js):
    for call in re.finditer(r"\b(t|te|tn|ten)\s*\(", js):
        # Only inspect the first argument. Track nesting in ternary conditions
        # and ignore strings used as conditions or as dynamic key prefixes.
        tokens = []
        depth = 0
        for token in ARG_TOKEN.finditer(js, call.end()):
            value = token[0]
            if depth == 0 and value in (",", ")"):
                break
            if value in ("(", "["):
                depth += 1
            elif value in (")", "]"):
                depth -= 1
            tokens.append(value)
        for index, token in enumerate(tokens):
            before = tokens[index - 1] if index else None
            after = tokens[index + 1] if index + 1 < len(tokens) else None
            if (re.fullmatch(rf"""["']({KEY})["']""", token)
                    and before in (None, "?", ":")
                    and after in (None, ":", ")")):
                key = token[1:-1]
                if call[1] in ("tn", "ten"):
                    yield key + ".one"
                    yield key + ".other"
                else:
                    yield key


def dynamic_keys(js):
    # Translation keys stored in JS tables and passed indirectly to t().
    for name in ("ERR_KEYS", "NOTE_TEXT", "SIZE_GROUPS", "APPLY_TAG", "GATE_TAG", "APPROVAL_TAG"):
        yield from re.findall(rf'"({KEY}\.[\w.-]+)"', js_initializer(js, name))

    for names, prefixes in (
        (("COLS",), ("col.", "board.empty.", "board.verb.")),
        (("CSORTS", "VSORT"), ("sort.",)),
        (("OCC_KEYS",), ("occ.",)),
        (("VST",), ("vst.short.", "vst.long.")),
    ):
        for name in names:
            for value in re.findall(rf'"({KEY})"', js_initializer(js, name)):
                yield from (prefix + value for prefix in prefixes)

    groups = re.findall(rf"(\w+):\s*\"({KEY})\"", js_initializer(js, "ST_GROUP"))
    for code, group in groups:
        yield "state." + group
        yield "state.act." + code
        for suffix in (".one", ".other") if code == "ready" else ("",):
            yield "state.why." + code + suffix

    # Finite filter choices and codes passed in the panel API responses.
    for prefix, codes in {
        "f.applied.": "no yes",
        "f.agency.opt.": "hide all only",
        "f.agency.chip.": "all only",
        "state.": "checking",
        "phase.": "run setup update approval questions seek go-live blocks ready",
        "phase.fix.": "approvals questions blocks login-seek",
        "fn.stage.": "prepared applied interview offer",
        "sp.tip.": "exact likely possible",
        "sp.word.": "exact likely possible",
        "flex.": "hours compressed part-time job-share remote time-in-lieu purchased-leave unpaid-leave",
        "appr.": ("human agent panel terminal pending signed rejected incorrect locked setup input changed error "
                  "master-docs profile-changes targets report go-live"),
        "rv.q.by.": "agent daily-run",
        "rv.kind.": "intake targets cv-master cv-tailored unknown",
        "rv.chg.": "changed added removed",
        "ai.reg.signed.": "yes no unknown",
        "ai.level.": "full compatible unguarded",
        "ai.note.": "full compatible unguarded",
        "ai.sec.": "1 2 3 4",
        "mode.": "guided developer",
        "stage.": "pending in-progress done blocked skipped",
        "rv.status.": "pending applied accepted changes-requested",
        "hire.": "high medium low",
        "size.": "under-100 probably-small agency",
        "imp.cat.": "licence certificate check membership tool knowledge",
        "prof.approved.": "master-docs targets",
        "prof.docs.": "en-AU",
        "prof.tip.": "dry-run go-live",
    }.items():
        yield from (prefix + code for code in codes.split())


class PanelI18nTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        markup = PanelMarkup()
        markup.feed((ROOT / "templates/panel.html").read_text(encoding="utf-8"))
        cls.js = "\n".join(markup.scripts)
        cls.markup_keys = markup.keys
        cls.translations = json.loads(js_initializer(cls.js, "TR"))
        # TR uses positional arrays. Read the language order from the loop
        # that builds I18N, so a new language must be present in every row.
        order = re.search(r"\[k,\s*\[([^\]]+)\]\]\s+of\s+Object\.entries\(TR\)", cls.js)[1]
        cls.languages = [lang.strip() for lang in order.split(",")]
        cls.panel_py = ast.parse((ROOT / "scripts/panel.py").read_text(encoding="utf-8"))
        cls.login_page, cls.login_text, cls.login_errors = (
            python_literal(cls.panel_py, name)
            for name in ("LOGIN_PAGE", "LOGIN_TEXT", "LOGIN_ERRORS")
        )

    def test_all_languages_have_every_key(self):
        declared = set(re.findall(rf"({KEY})\s*:\s*\{{\s*\}}", js_initializer(self.js, "I18N")))
        self.assertGreaterEqual(declared, {"en", "es"})
        self.assertCountEqual(self.languages, declared)
        for key, values in self.translations.items():
            with self.subTest(key=key):
                self.assertEqual(len(values), len(self.languages))
        for key, values in self.login_text.items():
            with self.subTest(login=key):
                self.assertEqual(len(values), 2)

    def test_translations_are_nonempty(self):
        for table in (self.translations, self.login_text,
                      {key: (key, value) for key, value in self.login_errors.items()}):
            for key, values in table.items():
                for index, value in enumerate(values):
                    with self.subTest(key=key, column=index):
                        self.assertIsInstance(value, str)
                        self.assertTrue(value.strip(), "Translation is empty")

    def test_referenced_keys_exist(self):
        js = self.js.replace(js_initializer(self.js, "TR"), "", 1)
        direct = re.findall(
            rf"""\bI18N\s*(?:\[[^\]]+\]|\.\w+)\s*(?:\.({KEY})|\[\s*["']({KEY})["']\s*\])""",
            js,
        )
        keys = self.markup_keys | set(call_keys(js)) | set(dynamic_keys(js))
        keys.update(dot or bracket for dot, bracket in direct)
        for filename, name, prefix in (
            ("state.py", "MODES", "phase."),
            ("state.py", "STAGES", "stage.name."),
            ("tracker.py", "STATUSES", "status."),
            ("panel.py", "PLATFORM_NAME", "plat."),
        ):
            source = ast.parse((ROOT / "scripts" / filename).read_text(encoding="utf-8"))
            keys.update(f"{prefix}{code}" for code in python_literal(source, name))
        self.assertEqual(sorted(keys - self.translations.keys()), [], "Missing panel keys")

        login_keys = {key.lower() for key in re.findall(r"__T_(\w+)__", self.login_page)}
        self.assertEqual(sorted(login_keys - self.login_text.keys()), [], "Missing login keys")
        login_errors = {node.args[0].value for node in ast.walk(self.panel_py)
                        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id == "login_page" and node.args
                        and isinstance(node.args[0], ast.Constant) and node.args[0].value}
        self.assertEqual(sorted(login_errors - self.login_errors.keys()), [], "Missing login errors")

    def test_placeholders_match(self):
        for table in (self.translations, self.login_text,
                      {key: (key, value) for key, value in self.login_errors.items()}):
            for key, values in table.items():
                with self.subTest(key=key):
                    placeholders = [
                        Counter(p for p in PLACEHOLDER.findall(value) if p != "%%")
                        for value in values if isinstance(value, str)
                    ]
                    for other in placeholders[1:]:
                        self.assertEqual(placeholders[0], other)


if __name__ == "__main__":
    unittest.main()
