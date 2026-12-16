"""Answer engine for application questions: never blocks, never lies, always records what was improvised.

  job answer <slug> --question "..." [--type select|radio|checkbox|text|number] [--options "A|B|C"] [--job seek:123]
  → JSON {answer, source, confidence}; anything not from answers.json is appended to pending_questions.json
  job answer <slug> pending            list improvised answers waiting for the person to confirm
  job answer <slug> gaps               the common questions in answers.json that still have no answer (each one stops a form that asks it)

Order: answers.json (approved) → rules (willingness → Yes; credential/experience not in profile → No;
years → from CV dates; salary/education → closest option; free text → short true sentence) → safest option.
Sensitive questions (visa, work rights, sponsorship) only come from answers.json: never improvised.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date
from typing import Any

from common import cand_dir, now_iso, read_json, save_json

SENSITIVE = re.compile(r"visa|right to work|work rights|sponsor|citizen|permanent resident|legally entitled|authori[sz]ed to work", re.I)
WILLING = re.compile(r"\b(are you )?(willing|prepared|happy|able|comfortable|open) to\b|\bwould you\b|\bcan you\b", re.I)
HAVE = re.compile(r"\b(do you (have|hold|possess)|have you (completed|got|obtained|held|worked)|are you (licen[cs]ed|certified|registered|qualified|trained))\b", re.I)
YEARS = re.compile(r"how many years|years of (experience|work)|years'? experience", re.I)


def load_answers(slug: str) -> list[dict[str, Any]]:
    return read_json(cand_dir(slug) / "answers.json", {"answers": []})["answers"]


def gaps(slug: str) -> list[dict[str, Any]]:
    """Questions in answers.json whose answer is still empty: a form that asks one has to stop for the person. `sensitive` ones
    (visa, work rights, sponsorship, citizenship) are only ever used in a field that asks, and only the person can word them."""
    return [{"question": a["match"][0], "sensitive": bool(SENSITIVE.search(" ".join(a["match"])))}
            for a in load_answers(slug) if a.get("answer") in (None, "")]


def from_answers(slug: str, q: str, *, strict: bool = False) -> Any:
    ql = q.lower()
    best = None
    ambiguous = False
    for a in load_answers(slug):
        hits = [m for m in a["match"] if (m in ql if not strict else
                m.strip() and re.search(r"(?<!\w)" + re.escape(m.strip().lower()) + r"(?!\w)", ql))]
        if not hits or a.get("answer") in (None, ""):
            continue
        score = max(map(len, hits))
        if best is None or score > best[0]:
            best, ambiguous = (score, a), False
        elif score == best[0] and a["answer"] != best[1]["answer"]:
            ambiguous = True
    return best[1] if best and not (strict and ambiguous) else None


def main_cv(slug: str) -> dict[str, Any]:
    """The primary track's CV (targets.json `primary`, else the first track); else any docs/cv_*.json."""
    base = cand_dir(slug)
    tracks = read_json(base / "targets.json", {"tracks": []}).get("tracks", [])
    t = next((t for t in tracks if t.get("primary")), tracks[0] if tracks else {})
    paths = ([base / t["cv"]] if t.get("cv") else []) + sorted((base / "docs").glob("cv_*.json"))
    return next((read_json(p) for p in paths if p.exists()), {"experience": []})


FILLER = {"and", "the", "for", "experience", "years", "year", "working", "work", "role", "roles", "position", "similar",
          "you", "your", "have", "had", "does", "did"}


def role_words(keyword: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{3,}", keyword.lower()) if w not in FILLER]


def related_in_cvs(slug: str, keyword: str) -> bool:
    """Some word of the asked role appears in the person's CVs (any track): the work touched it even if no entry is
    titled that way ("environmental health officer" for an environmental engineer who did health and compliance work)."""
    text = " ".join(json.dumps(read_json(p, {})) for p in sorted((cand_dir(slug) / "docs").glob("cv_*.json"))).lower()
    return any(w[:6] in text for w in role_words(keyword))


def experience_years(slug: str, keyword: str = "") -> float:
    """Years of experience from the main CV. With a keyword (e.g. 'field officer', 'gis'), only entries whose
    role/bullets mention it count; questions about the person's own profession (CV title) count every professional role."""
    cv = main_cv(slug)
    mon = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
    prof = [w[:7] for w in re.findall(r"[a-z]{4,}", cv.get("title", "").lower())] + ["industry", "professional", "relevant"]
    # Generic only when EVERY word of the asked role belongs to the person's profession: "environmental engineer" for an
    # Environmental Engineer, yes; "environmental health officer" shares one word and is a different profession.
    words = role_words(keyword)
    generic = not keyword or (all(any(w.startswith(p) or p.startswith(w[:7]) for p in prof) for w in words)
                              and not re.search(r"consult|gis|field|lead|supervis|manag", keyword))
    months = 0
    for e in cv.get("experience", []):
        text = (e.get("role", "") + " " + " ".join(e.get("bullets", []))).lower()
        if not generic and not all(w[:6] in text for w in keyword.split() if len(w) > 2):   # stems: consulting ~ consultant
            continue
        m = re.findall(r"([A-Z][a-z]{2}) (\d{4})", e.get("dates", ""))
        if not m:
            continue
        (m1, y1) = m[0]
        (m2, y2) = m[1] if len(m) > 1 else (date.today().strftime("%b"), str(date.today().year))
        months += (int(y2) - int(y1)) * 12 + mon[m2.lower()] - mon[m1.lower()] + 1
    return round(months / 12, 1)


def closest_option(options: list[str], target: float) -> str | None:
    nums = []
    for o in options:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(k)?", o.replace(",", ""), re.I)
        if m:
            v = float(m.group(1)) * (1000 if m.group(2) else 1)
            nums.append((abs(v - target), o))
    return min(nums)[1] if nums else None


def floor_option(options: list[str], value: float) -> str | None:
    """Largest numeric option that does not exceed the real value (e.g. 3.9 years → '3 years')."""
    vals = []
    for o in options:
        m = re.search(r"(\d+(?:\.\d+)?)", o)
        if not m or re.search(r"less than|under|fewer", o, re.I):
            continue                                   # "less than 1" only when nothing else fits (handled by caller)
        if float(m.group(1)) <= value:
            vals.append((float(m.group(1)), o))
    return max(vals)[1] if vals else None


def pick(options: list[str], *prefer: str) -> str | None:
    for p in prefer:
        for o in options:
            if o.strip().lower() == p.lower() or o.strip().lower().startswith(p.lower()):
                return o
    return None


def own_salary(slug: str) -> float | None:
    """The person's own expected salary: intake.preferences.salary_expectation, else the salary answer in answers.json."""
    text = read_json(cand_dir(slug) / "intake.json", {}).get("preferences", {}).get("salary_expectation", "")
    if not text:
        text = str((from_answers(slug, "salary") or {}).get("answer", ""))
    m = re.search(r"\d[\d,]*(?:\.\d+)?\s*k?", text, re.I)
    if not m:
        return None
    v = m.group().replace(",", "").strip()
    return float(v.rstrip("kK")) * (1000 if v.lower().endswith("k") else 1)


# Qualification levels, most specific first ("advanced diploma" before "diploma"), with their rank.
LEVELS = [("doctor(?:al|ate)?", 9), ("phd", 9), ("masters?", 8), ("graduate diploma", 7), ("graduate certificate", 6),
          ("honours", 5.5), ("bachelor", 5), ("associate degree", 4), ("advanced diploma", 3.5), ("diploma", 3),
          ("certificate iv", 2.4), ("certificate iii", 2.3), ("certificate ii", 2.2), ("certificate i", 2.1)]
STOP = {"and", "the", "of", "in", "or", "for", "a", "an", "with", "qualification", "completed", "have", "you"}


def level_of(text: str) -> float | None:
    t = text.lower()
    if "bachelor" in t and "honours" in t:
        return 5.5
    return next((r for name, r in LEVELS if re.search(rf"\b{name}\b", t)), None)


def held_qualifications(slug: str) -> list[dict[str, Any]]:
    """Completed qualifications: each education row of the main CV (never one 'in progress' or 'expected'), plus
    answers.json `qualifications` [{"name", "covers": [fields]}]: fields the person says a qualification also covers
    (an environmental engineering degree that covers water operations). Each → {"name", "level", "text"}."""
    extra = {q["name"].lower(): q.get("covers", []) for q in
             read_json(cand_dir(slug) / "answers.json", {}).get("qualifications", [])}
    out = []
    for row in main_cv(slug).get("education", []) or []:
        name = row[0] if isinstance(row, list) and row else str(row.get("degree", "")) if isinstance(row, dict) else ""
        full = " ".join(map(str, row)) if isinstance(row, list) else json.dumps(row)
        lvl = level_of(name)
        if lvl is None or re.search(r"in progress|expected|ongoing|current", full, re.I):
            continue
        covers = next((c for k, c in extra.items() if k in name.lower() or name.lower() in k), [])
        out.append({"name": name, "level": lvl, "text": (name + " " + " ".join(covers)).lower()})
    return out


def qualification_option(slug: str, q: str, options: list[str]) -> str | None:
    """'Have you completed a qualification in engineering?' → the option of the person's level for that field
    ('Yes, Bachelor Degree'); a field none of their qualifications covers → 'I don't have…'; held but a level the form
    does not list → '…which isn't listed'. Never a level the person does not hold. No field asked → highest one."""
    held = held_qualifications(slug)
    m = re.search(r"qualification (?:in|of) (.+?)\s*\??$", q.strip(), re.I)
    if m:
        words = [w for w in re.findall(r"[a-z]{3,}", m.group(1).lower()) if w not in STOP]
        held = [h for h in held if words and all(w[:5] in h["text"] for w in words)]
    if not held:
        return next((o for o in options if re.match(r"\s*(i )?(don'?t|do not) have|\s*no\b|\s*none\b", o, re.I)), None)
    best = max(h["level"] for h in held)
    same = [o for o in options if level_of(o) == best]
    if same:
        return same[0]
    return next((o for o in options if re.search(r"(isn'?t|not) listed", o, re.I)), None)


YES_LIKE = re.compile(r"^(yes|willing|available|happy|able)\b", re.I)
NO_LIKE = re.compile(r"^(no|none|not)\b", re.I)


def to_option(ans: Any, options: list[str], prefer: list[str] | None = None) -> Any:
    """Map an approved answer onto the form's options without ever guessing a numeric neighbour for text."""
    if not options:
        return ans
    for p in prefer or []:
        for o in options:
            if p.lower() in o.lower():
                return o
    a = str(ans)
    exact = pick(options, a)
    if exact:
        return exact
    if YES_LIKE.search(a):
        return pick(options, "Yes")
    if NO_LIKE.search(a):
        return pick(options, "No", "None")
    if re.fullmatch(r"\$?[\d,.]+k?", a.strip(), re.I):
        return closest_option(options, float(re.sub(r"[^\d.]", "", a)) * (1000 if a.lower().endswith("k") else 1))
    return None


def decide(slug: str, q: str, typ: str, options: list[str]) -> dict[str, Any]:
    if YEARS.search(q):                       # computed from the CV, never a generic number
        a = from_answers(slug, q)             # ...unless the person answered this one ("years": true in answers.json)
        if a and a.get("years"):
            ans = to_option(a.get("answer"), options, a.get("option_prefer"))
            if ans is not None:
                return {"answer": ans, "source": "answers.json", "confidence": "approved"}
        kw =re.search(r"(?:as an?|in|with|of) ([a-z][a-z /&-]{2,40}?)(?:\?|$| role| position| work)", q.lower())
        yrs = experience_years(slug, kw.group(1) if kw else "")
        src = f"rule:years-from-cv ({yrs})"
        if yrs < 1 and kw and experience_years(slug) >= 1:
            if not related_in_cvs(slug, kw.group(1)):
                # nothing in any CV touches it (a different profession): neither 0 nor a guess, the person answers
                return {"answer": None, "source": "rule:years-unrelated (not in any CV)", "confidence": "low"}
            # Owner's rule: the person did this kind of work inside their roles, so never 0 → at least 1 year
            yrs, src = 1.0, f"rule:years-related-min-1 ({yrs} named in the CV)"
        cap = read_json(cand_dir(slug) / "intake.json", {}).get("preferences", {}).get("years_experience_claimed")
        if cap is not None:                   # never more than the CV and profiles claim (e.g. "5+")
            yrs = min(yrs, float(cap))
        ans = floor_option(options, yrs) if options else str(int(yrs))      # never round experience up
        if options and yrs < 1:
            ans = pick(options, "Less than 1", "None", "0") or ans
        return {"answer": ans, "source": src if "related" in src else f"rule:years-from-cv ({yrs})", "confidence": "medium"}
    a = from_answers(slug, q)
    if a:
        ans = to_option(a.get("answer"), options, a.get("option_prefer"))
        if ans is not None:
            return {"answer": ans, "source": "answers.json", "confidence": "approved"}
    if SENSITIVE.search(q):
        return {"answer": None, "source": "sensitive-not-in-answers", "confidence": "none"}
    ql = q.lower()
    if ("salary" in ql or "remuneration" in ql) and options and pick(options, "Yes") and pick(options, "No"):
        # "Is the advertised salary of $125,000 + super in line with your expectations?": yes only when the figure
        # reaches the person's own expectation; below it the person decides (it may still be acceptable)
        offered, own = re.search(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(k)?", q, re.I), own_salary(slug)
        if offered and own:
            v = float(offered.group(1).replace(",", "")) * (1000 if offered.group(2) else 1)
            if v >= own:
                return {"answer": pick(options, "Yes"), "source": "rule:salary-meets-expectation", "confidence": "medium"}
        return {"answer": None, "source": "rule:salary-below-expectation", "confidence": "none"}
    if "salary" in ql or "remuneration" in ql:
        m = re.search(r"\d[\d,]*(?:\.\d+)?\s*k?", read_json(cand_dir(slug) / "intake.json", {}).get("preferences", {}).get("salary_expectation", ""), re.I)
        if m:                                 # the person's own figure: "AUD 90,000 + super"
            v = m.group().replace(",", "").strip()
            target = float(v.rstrip("kK")) * (1000 if v.lower().endswith("k") else 1)
            ans = closest_option(options, target) if options else str(int(target))
            return {"answer": ans, "source": "rule:salary", "confidence": "medium"}
    if ("education" in ql or "qualification" in ql) and options:
        ans = qualification_option(slug, q, options)
        return {"answer": ans, "source": "rule:education", "confidence": "medium" if ans else "none"}
    if WILLING.search(q):
        ans = pick(options, "Yes") if options else "Yes"
        return {"answer": ans, "source": "rule:willingness", "confidence": "medium"}
    if HAVE.search(q):
        ans = pick(options, "No", "None", "I don't") if options else "No"
        return {"answer": ans, "source": "rule:credential-not-in-profile", "confidence": "safe-no"}
    if typ in ("text", "textarea"):
        summary = re.split(r"(?<=\.)\s", main_cv(slug).get("summary", "").strip())[0].rstrip(".")
        return {"answer": f"{summary}; available to start immediately." if summary else None,
                "source": "rule:short-true-text", "confidence": "low"}
    if options:
        ans = pick(options, "No", "Prefer not to say", "None") or options[0]
        return {"answer": ans, "source": "rule:safest-option", "confidence": "low"}
    return {"answer": None, "source": "unknown", "confidence": "none"}


def record(slug: str, q: str, res: dict[str, Any], job: str, options: list[str]) -> None:
    p = cand_dir(slug) / "pending_questions.json"
    data = read_json(p, {"questions": []})
    data["questions"].append({"date": now_iso(), "job": job, "question": q, "options": options,
                              "answered": res["answer"], "source": res["source"], "status": "to-confirm"})
    save_json(p, data)


def ask_person(slug: str, question: str, why: str, options=(), *, job: str = "") -> dict[str, Any]:
    """Leave a question for the person in the panel, without proposing an answer."""
    p = cand_dir(slug) / "pending_questions.json"
    data = read_json(p, {"questions": []})
    for row in data["questions"]:
        if (job and row.get("job") == job and row["question"].casefold() == question.casefold()
                and row.get("status") == "to-confirm"):
            return row
    row = {"date": now_iso(), "job": job, "question": question, "why": why,
           "options": list(options), "answered": None, "source": "agent", "status": "to-confirm"}
    data["questions"].append(row)
    save_json(p, data)
    return row


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("action", nargs="?", default="ask", choices=["ask", "pending", "gaps"])
    ap.add_argument("--question", default=""); ap.add_argument("--type", default="radio")
    ap.add_argument("--options", default=""); ap.add_argument("--job", default="")
    a = ap.parse_args()
    if a.action == "gaps":
        g = gaps(a.slug)
        print(json.dumps({"unanswered": len(g), "questions": g}, ensure_ascii=False, indent=2))
        return
    if a.action == "pending":
        for x in read_json(cand_dir(a.slug) / "pending_questions.json", {"questions": []})["questions"]:
            if x["status"] == "to-confirm":
                print(f"{x['date'][:10]} {x['job']}: {x['question']} → {x['answered']} ({x['source']})")
        return
    opts = [o for o in a.options.split("|") if o.strip()]
    res = decide(a.slug, a.question, a.type, opts)
    if res["source"] != "answers.json":
        record(a.slug, a.question, res, a.job, opts)
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
