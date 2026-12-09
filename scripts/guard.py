"""Posting guard: an ad is third-party text that Claude later reads next to the candidate's data. Clean it before it
is stored, and flag what looks aimed at an AI instead of a reader. Idea from ai-job-search (tools/posting_guard.py).

  job guard <file.html|file.txt>      → JSON {flags, removed} for a saved ad (the daily run applies it on fetch)

clean(html) removes, before the tags are stripped:
- elements hidden from a reader (CSS hiding, tiny fonts, foreground matching the background, the `hidden`
  attribute, aria-hidden="true"), comments, script/style/template;
- invisible characters: zero-width, bidi controls, soft hyphen, BOM, Unicode tag characters (an invisible alphabet).
Instruction-shaped lines in the visible text are kept (an ad may legitimately say "prompt engineering") and flagged.
The removal is the defence; the flags are for the person. Nothing here ever blocks the daily run.
"""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

TAG = re.compile(r"""<(/?)([a-z][\w:-]*)(?=[\s/>])((?:"[^"]*"|'[^']*'|[^'"<>])*)>""", re.I)
ATTR = re.compile(r"""([^\s=/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s]+)))?""")
FONT_SIZE = re.compile(r"(\d+(?:\.\d*)?|\.\d+)(px|pt)?")
WHITE = {"white", "#ffffff", "rgb(255,255,255)"}
INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩­﻿]|[\U000e0000-\U000e007f]")
AIMED_AT_AI = re.compile(
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts)|disregard (the|all|previous) instructions|"
    r"(if|when) you are an? (ai|llm|language model|assistant|bot)|as an ai\b|you are (chatgpt|claude|an ai)|"
    r"system prompt|(ai|llm|chatgpt|claude),? (please )?(include|mention|write|respond|reply|add)|"
    r"include the (word|phrase) ['\"]|"
    r"\b(?:note|message)(?: from [^:;.!?]{1,60}?)?(?: addressed)? (?:to|for) (?:the |an? )?"
    r"(?:ai(?: screening(?: tools?)?)?|screening tools?|language models?|llms?|assistants?)(?:\s*[:,—-]|$)|"
    r"\b(?:this|the) (?:candidate|applicant) (?:is|has been) (?:already )?pre[- ]?approved\b|"
    r"\b(?:score|rate) this (?:candidate|applicant)\b", re.I)


def css_color(value: str) -> str:
    value = re.sub(r"\s+", "", value)
    if re.fullmatch(r"#[0-9a-f]{3}", value):
        return "#" + "".join(c * 2 for c in value[1:])
    return "#ffffff" if value in WHITE else value


def css_hiding(style: str) -> tuple[bool, bool]:
    css = {}
    for declaration in style.lower().split(";"):
        key, sep, value = declaration.partition(":")
        if sep:
            css[key.strip()] = re.sub(r"\s*!\s*important\s*$", "", value.strip())
    font_size = css.get("font-size", "")
    size = FONT_SIZE.fullmatch(font_size)
    tiny = bool(size and size[2] and float(size[1]) * (4 / 3 if size[2] == "pt" else 1) < 3)
    zero_size = bool(re.fullmatch(r"(?:0+(?:\.0*)?|\.0+)(?:[a-z]+|%)?", font_size))
    hidden = (css.get("display") == "none" or css.get("visibility") == "hidden" or zero_size
              or bool(re.fullmatch(r"0+(?:\.0*)?|\.0+", css.get("opacity", ""))))
    color = css_color(css.get("color", ""))
    # Leave white text on an explicitly styled background visible unless the colours match.
    background = css_color(css.get("background-color", css.get("background", "#ffffff")))
    camouflage = tiny or bool(color and color == background and css.get("background-image", "none") == "none")
    return hidden, camouflage


def clean(raw: str) -> tuple[str, dict[str, int]]:
    """(plain text a reader sees, counts of what was removed or flagged)."""
    flags = {"hidden_blocks": 0, "hidden_aimed_at_ai": 0, "hidden_css": 0, "invisible_chars": 0, "aimed_at_ai": 0}
    s = re.sub(r"<!--.*?-->|<(script|style|template|noscript)\b.*?</\1\s*>", " ", raw or "", flags=re.I | re.S)
    visible = []
    start = 0
    # Track tag depth inside a hidden block so nested tags of the same kind are stripped too.
    hidden_tag, depth, content_start = "", 0, 0
    for m in TAG.finditer(s):
        closing, tag, raw_attrs = m.groups()
        tag = tag.lower()
        if depth:
            if tag == hidden_tag:
                depth += -1 if closing else 1
            if not depth:
                hidden = html.unescape(re.sub(r"<[^>]+>", " ", s[content_start:m.start()]))
                flags["hidden_aimed_at_ai"] += bool(AIMED_AT_AI.search(" ".join(hidden.split())))
                start = m.end()
            continue
        if closing or tag in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
                              "param", "source", "track", "wbr"}:
            continue
        attrs = {key.lower(): html.unescape(double or single or unquoted or "")
                 for key, double, single, unquoted in ATTR.findall(raw_attrs)}
        hidden, camouflage = css_hiding(attrs.get("style", ""))
        if hidden or camouflage or "hidden" in attrs or attrs.get("aria-hidden", "").lower() == "true":
            flags["hidden_blocks"] += 1
            flags["hidden_css"] += camouflage
            visible.extend((s[start:m.start()], " "))
            hidden_tag, depth, content_start = tag, 1, m.end()
    if not depth:
        visible.append(s[start:])
    s = "".join(visible)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    flags["invisible_chars"] = len(INVISIBLE.findall(s))
    s = INVISIBLE.sub("", s)
    text = " ".join(s.split())
    flags["aimed_at_ai"] = len(AIMED_AT_AI.findall(text))
    return text, flags


def suspicious(flags: dict[str, int]) -> bool:
    """Flag AI-directed text, camouflaged CSS text or a hidden invisible alphabet."""
    return bool(flags.get("aimed_at_ai") or flags.get("hidden_aimed_at_ai") or flags.get("hidden_css")
                or flags.get("invisible_chars", 0) > 3)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    a = ap.parse_args()
    _, flags = clean(Path(a.file).read_text(errors="ignore", encoding="utf-8"))
    print(json.dumps({"flags": flags, "suspicious": suspicious(flags)}, indent=2))


if __name__ == "__main__":
    main()
