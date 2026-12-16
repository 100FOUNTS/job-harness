"""CV presentation choices share the same content and ATS constraints."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pdftext  # noqa: E402
from facts import extract_text  # noqa: E402

DOCS = ROOT / "templates/docs"
GENERATORS = {"docx": ["generar_cv.js"], "pdf": ["generar_pdf.js", "cv"]}


@unittest.skipUnless(shutil.which("node"), "requires Node")
class TestCVLayouts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cv = json.loads((ROOT / "candidates/example/docs/cv_main.json").read_text(encoding="utf-8"))
        self.cv.update(
            entrepreneurship=[dict(role="Founder", org="Example", bullets=["Managed budgets."])],
            projects_heading="Selected Projects",
            projects=["Mapped rivers.", ["GIS", "Surveyed roads."],
                      dict(role="Analyst", org="Lab", bullets=["Checked maps."])],
            other_employment=[dict(role="Tutor", org="School", bullets=["Taught maths."])],
            publications=["Water quality report."],
        )

    def render(self, fmt, **options):
        src = self.folder / "cv.json"
        src.write_text(json.dumps({**self.cv, **options}), encoding="utf-8")
        out = self.folder / f"{options.get('layout', 'default')}.{fmt}"
        result = subprocess.run(["node", *GENERATORS[fmt], src, out], cwd=DOCS, capture_output=True, text=True)
        return result, out

    def test_layout_selection_without_rendering_dependencies(self):
        script = """
        const {cvLayout, inlineSkills} = require("./cvtext.js");
        const cv = JSON.parse(require("fs").readFileSync(0, "utf8"));
        console.log(JSON.stringify([
          ...[undefined, "classic", "compact", "technical"].map(layout => cvLayout({layout})),
          inlineSkills(cv.skills)
        ]));
        """
        result = subprocess.run(["node", "-e", script], cwd=DOCS, input=json.dumps(self.cv),
                                capture_output=True, text=True, check=True)
        default, classic, compact, technical, inline = json.loads(result.stdout)
        self.assertEqual(default, classic)
        self.assertEqual(classic, {"compact": False, "technical": False})
        self.assertEqual(compact, {"compact": True, "technical": False})
        self.assertEqual(technical, {"compact": False, "technical": True})
        self.assertEqual(inline.split("  |  "), [f"{k}: {v}" for k, v in self.cv["skills"]])

    def test_invalid_layout_rejected_before_output(self):
        for fmt in GENERATORS:
            for value in ("modern", "", None, ["classic"]):
                with self.subTest(fmt=fmt, value=value):
                    result, out = self.render(fmt, layout=value)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Unknown CV layout", result.stderr)
                    self.assertIn("classic, compact, technical", result.stderr)
                    self.assertFalse(out.exists())

    def check_layouts(self, fmt):
        cv = self.cv
        expected = ["PROFESSIONAL SUMMARY", "KEY SKILLS", "WORK EXPERIENCE", "ENTREPRENEURSHIP",
                    "SELECTED PROJECTS", "OTHER EMPLOYMENT", "EDUCATION AND QUALIFICATIONS",
                    "PUBLICATIONS", "ADDITIONAL INFORMATION", cv["summary"], cv["languages"], cv["referees"],
                    *cv["certificates"], *cv["publications"], *cv["education"][0],
                    cv["projects"][0], "GIS: Surveyed roads."]
        expected.extend(f"{k}: {v}" for k, v in cv["skills"])
        for entry in [*cv["experience"], *cv["entrepreneurship"], *cv["other_employment"], cv["projects"][2]]:
            expected.extend([entry["role"], entry["org"], *entry["bullets"]])
        for layout in (None, "classic", "compact", "technical"):
            result, out = self.render(fmt, **({"layout": layout} if layout else {}))
            self.assertEqual(result.returncode, 0, result.stderr)
            text = " ".join(extract_text(out).split())
            for phrase in expected:
                self.assertIn(phrase, text, layout)
            self.assertEqual(text.index("KEY SKILLS") < text.index("PROFESSIONAL SUMMARY"), layout == "technical")
            self.assertEqual(" | Design: " in text, layout == "compact")
            if fmt == "docx":
                with zipfile.ZipFile(out) as archive:
                    content = archive.read("word/document.xml")
                for tag in (b"<w:tbl>", b"<w:txbxContent", b"<w:drawing"):
                    self.assertNotIn(tag, content)
            else:
                content = pdftext.lines(out)
                self.assertLessEqual(len(content), 2 if layout == "compact" else 3)
            if layout is None:
                baseline = content
            elif layout == "classic":
                self.assertEqual(content, baseline)

    @unittest.skipUnless((DOCS / "node_modules/docx").exists(), "requires docx")
    def test_docx_layouts(self):
        self.check_layouts("docx")

    @unittest.skipUnless((DOCS / "node_modules/pdfkit").exists() and
                         (pdftext.node_ready() or pdftext.poppler_ready()), "requires pdfkit and a PDF reader")
    def test_pdf_layouts(self):
        self.check_layouts("pdf")
