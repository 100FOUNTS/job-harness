"""Policy and approved answers for the review-only Indeed browser workflow."""
from __future__ import annotations

from contextlib import closing
import re

import answer
import applyroute
from common import cand_dir, load_intake, read_json
from jobdb import connect
import methods
from run_prepare import stopped

METHOD = "indeed-apply"
READY = "Ready to submit — review in your browser."
CONTACT = {
    "full name": "name", "name": "name", "first name": "first_name", "given name": "first_name",
    "last name": "last_name", "family name": "last_name", "surname": "last_name",
    "email": "email", "email address": "email", "phone": "phone", "phone number": "phone",
    "mobile number": "phone", "mobile phone": "phone", "mobile phone number": "phone",
}
TEXT_TYPES = {"text", "search", "email", "tel", "url", "number", "textarea"}
SENSITIVE = re.compile(answer.SENSITIVE.pattern + r"|working rights|work authori[sz]ation|immigration|subclass", re.I)
CONSENT = re.compile(r"privacy policy|terms (?:of (?:use|service)|and conditions)|\b(?:consent|i agree|i certify|i acknowledge)\b", re.I)


def check(slug, row):
    if stopped(slug):
        raise ValueError("The harness is stopped for this candidate.")
    method = next(r for r in methods.effective(slug, "apply") if r["id"] == METHOD)
    if not method["enabled"]:
        raise ValueError(f"Indeed Apply disabled ({method['reason']}). Ask the person to sign {method['approval']}.")
    if row.get("platform") != "indeed" or not row["key"].startswith("indeed:"):
        raise ValueError("Select a tracked Indeed job.")
    if not (cand_dir(slug) / "jobs.db").is_file():
        raise ValueError("The tracked job has no Indeed Apply badge on record.")
    with closing(connect(slug, readonly=True)) as con:
        route = con.execute("SELECT * FROM jobs WHERE key=?", (row["key"],)).fetchone()
    if not route or applyroute.indeed_route(dict(route)).get("apply_route") != "quick":
        raise ValueError("The tracked job has no Indeed Apply badge on record.")
    if row["status"] not in {"prepared", "manual-review", "dry-run"} or row.get("submitted") or not row.get("title"):
        raise ValueError("Indeed Apply requires a prepared, unsent job with a title.")


def norm(value):
    text = str(value).strip().casefold()
    return re.sub(r"\s*(?:\*|\(required\))\s*$", "", " ".join(text.split()))


def approved(slug, question, intake, kind):
    if CONSENT.search(question):
        return None
    entry = answer.from_answers(slug, question, strict=True)
    if entry:
        value = entry["answer"]
        sensitive = SENSITIVE.search(question)
        sensitive_source = entry.get("sensitive") or any(SENSITIVE.search(phrase) for phrase in entry["match"])
        if sensitive and kind == "textarea" or not sensitive and (sensitive_source or SENSITIVE.search(str(value))):
            return None
        return value
    if kind not in TEXT_TYPES or SENSITIVE.search(question):
        return None
    field = CONTACT.get(norm(question))
    if field == "name":
        return intake.get("name")
    if field:
        return intake.get("contact", {}).get(field)
    claims = read_json(cand_dir(slug) / "facts.json", {}).get("claims", [])
    values = {claim["value"] for claim in claims if claim.get("status", "approved") == "approved"
              and type(claim.get("value")) in (str, int, float) and norm(claim.get("text", "")) == norm(question)
              and not SENSITIVE.search(str(claim["value"]))}
    return values.pop() if len(values) == 1 else None


def plan_answers(slug, fields):
    """Match explicit labels. Return pending questions before doing any edits on their step."""
    intake = load_intake(slug)
    changes, pending, groups = [], [], set()
    indexed = {field["id"]: field for field in fields}
    for field in fields:
        kind = field["type"]
        if not field["required"] and (field["disabled"] or field["clickable"] and kind != "file"):
            continue
        group = field.get("radioGroup")
        if group and group in groups:
            continue
        if group:
            groups.add(group)
        question = field.get("question") if group or kind not in TEXT_TYPES | {"checkbox", "select-one"} else ""
        question = question or (field["label"] if field.get("explicit") and not group else "")
        options = [item for item in field["options"] if not item["disabled"] and item["label"] and
                   (kind != "select-one" or item["value"])]
        required = field["required"] or any(indexed.get(item.get("id"), {}).get("required") for item in options)
        value = approved(slug, question, intake, kind) if question else None
        target = field
        if options:
            label = ("yes" if value else "no") if isinstance(value, bool) else norm(value)
            matches = [item for item in options if value is not None and norm(item["label"]) == label]
            if len(matches) != 1:
                value = None
            elif group:
                target = indexed.get(matches[0]["id"], {})
                value = True if target else None
            else:
                value = matches[0]["label"]
        if kind in TEXT_TYPES and type(value) in (str, int, float):
            action, value = "text", str(value)
            unchanged = value == field["value"]
        elif kind == "select-one" and value is not None and options:
            action = "select"
            unchanged = field["value"] == matches[0]["value"]
        elif kind in {"checkbox", "radio"} and isinstance(value, bool):
            action = kind
            unchanged = target["value"] == value
        else:
            action = None
            unchanged = False
        if action and unchanged:
            continue
        if action and not target.get("disabled") and not target.get("readonly"):
            changes.append({"id": target["id"], "label": target["label"], "question": target["question"],
                            "kind": action, "value": value})
        elif required or (field.get("value") and kind in TEXT_TYPES | {"select-one", "checkbox", "radio", "file"}):
            pending.append((question or "Unlabelled required Indeed field", [option["label"] for option in options]))
    return changes, list(dict.fromkeys((question, tuple(options)) for question, options in pending))
