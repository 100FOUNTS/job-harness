"""Prepare mode: pick the most valuable new jobs and build ready-to-upload documents. No browser, no LLM.

  job prepare <slug> [--max 15]
  → for the top jobs of today's shortlist: tracker status `prepared`, CV (track master) + cover letter
    (template filled with company, role, source and the job's matching skills), checked with lint + facts,
    and a daily package $JOB_PACKAGE_DIR/<slug>/<date>/ with numbered folders, a summary (SUMMARY.md) and index.html.
    The summary also says whether the employer is on a Home Affairs sponsor list (`job sponsors`), for the person
    only: it never goes into the CV or the letter. A second line gives the employer's size and external-hire rate
    (`job employers`), also for the person only.

Ranking (deterministic, see score()): compatibility (the track's core/support keywords found in the ad) + probability
(title level, years asked, and the person's own `ranking` block in targets.json) + recency.
Same ad on both platforms is prepared once; a repost under another title is recognised by its description (jobs.db). The person opens each link, clicks Apply and uploads the two PDFs.
"""
from __future__ import annotations

import argparse
import html
import random
import time
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path
from typing import Any

from common import cand_dir, read_json, run_dir, save_json, setting, today
from discover import GUARD_MARK, alive
from coverage import coverage
from docs import build
from employers import line as employer_line
from facts import extract_text
from flags import check_job
from jobdb import REPOST_SIMILARITY, descriptions, record_outcome, similarity
from sponsor_evidence import HEADINGS, evidence, lines
from sponsorship import FIXED_TERM_NOTES
from tracker import add, load, set_flags, set_status
from triage import (DEFERRED_TRACK_CAP, OFF_FIELD_PENALTY, ad_text, dedupe_key, fixed_term_eligibility,
                    min_years_required, off_field_title_rx, words_rx)

FIXED_TERM_PENALTY = 10

# Everything about the person (keywords, fields they are not in, credentials they lack, preferred places) lives in
# their targets.json; only rules that hold for any candidate are written here.
LEVEL_ADJ = [
    (r"\b(graduate|junior|entry|assistant|technician|trainee|cadet|intern)\b", 18, "entry"),
    (r"\b(officer|coordinator|support)\b", 10, "officer"),
    (r"\bsenior\b", -15, "senior"),
    (r"\bprincipal\b", -25, "principal"),
    (r"\b(team leader|lead)\b", -25, "lead"),
    (r"\bspecialist\b", -5, "specialist"),
]


def level_adj(targets: dict[str, Any]) -> list[tuple[str, int, str]]:
    """LEVEL_ADJ with the person's ranking.level_adjust ({"senior": -5, "entry": 10}) applied: 0 drops the label,
    unknown labels and non-integer values are ignored."""
    own = (targets.get("ranking") or {}).get("level_adjust")
    own = own if isinstance(own, dict) else {}
    ok = lambda v: isinstance(v, int) and not isinstance(v, bool)
    return [(pat, own[label] if label in own and ok(own[label]) else pts, label) for pat, pts, label in LEVEL_ADJ
            if not (label in own and ok(own[label]) and own[label] == 0)]


def track_adjust(targets: dict[str, Any], track_id: str) -> int:
    """Points a track adds to the total. targets["priority"] (track ids, highest first) replaces every track's rank_adjust:
    the i-th of n listed tracks gets int(round(step * ((n - 1) / 2 - i))), step = targets["priority_step"] (default 5);
    Python rounds halves to even, so 4 tracks at step 5 give +8, +2, -2, -8. Tracks missing from the list get the lowest
    value; ids that are not tracks are ignored. Without a usable priority list it is the track's own rank_adjust."""
    tracks = {t.get("id"): t for t in targets.get("tracks", [])}
    order: list[str] = []
    pr = targets.get("priority")
    for i in pr if isinstance(pr, list) else []:
        if i in tracks and i not in order:
            order.append(i)
    try:
        if not order:
            return int(tracks.get(track_id, {}).get("rank_adjust") or 0)
        step = targets.get("priority_step", 5)
        step = step if isinstance(step, int) and not isinstance(step, bool) else 5
    except (TypeError, ValueError):
        return 0
    n = len(order)
    return int(round(step * ((n - 1) / 2 - (order.index(track_id) if track_id in order else n - 1))))


WATCH = ("off_field", "no_credential", "no_licence", "senior_salary", "lead", "deprioritized")
# What the person reads in the daily package. intake.ui_language picks the set (default en).
LABELS = {
    "en": {"entry": "entry-level role", "officer": "officer/coordinator level", "senior": "senior", "principal": "principal",
           "lead": "leadership role", "specialist": "specialist", "off_field": "different specialty",
           "track_down": "lower priority track ({n})", "track_up": "higher priority track (+{n})", "deprioritized": "title on your lower-priority list",
           "no_credential": "asks for a credential not in the profile", "no_licence": "asks for a licence not in the profile",
           "secondary_location": "secondary location", "senior_salary": "senior-level salary", "years": "asks for {n}+ years",
           "years_long": "asks for {n}+ years of experience", "experience_gap": "experience above your maximum ({n} points)",
           "residency": "check residency/citizenship requirements",
           "senior_title": "senior/principal role", "graduate": "graduate program: check eligibility", "closes": "closes {d}", "guard": "the ad has hidden text aimed at an AI: read it yourself", "coverage": "CV covers {p}% of the ad's keywords",
           "have_it": "in your profile but not in the CV", "gaps": "not in your profile", "match": "Keywords",
           "high": "high", "medium": "medium", "low": "low", "score": "score", "check_ad": "check the ad",
           "how_li_easy": "LinkedIn Easy Apply", "how_li": "LinkedIn → Apply (may lead to the employer's site)",
           "how_li_ext": "LinkedIn → Apply (leads to the employer's own site: its form, possibly an account)",
           "how_seek": "SEEK → Quick apply (or the employer's site, as the ad says)",
           "how_seek_quick": "SEEK → Quick apply (SEEK's own form)",
           "how_seek_ext": "SEEK → Apply (leads to the employer's own site: its form, possibly an account)",
           "how_wagov": "WA Government Jobs → Apply Now (account on the agency's portal; often asks for a statement against the selection criteria)",
           "how_sagov": "I WORK FOR SA → Apply (screening questions, email and portal account)",
           "how_ntgov": "NT Government Jobs → Check Apply for eRecruit, direct agency contact or a program page",
           "how_other": "Employer's careers page → Apply (the link opens the ad)",
           "how_link": "Open the link → Apply on the employer's site (a link you pasted: check how the ad says to apply)",
           "title": "Applications", "howto": "How to apply: open the link → Apply → upload the CV and letter from the folder with the same number.",
           "what": "What it is", "fits": "Why it fits", "odds": "Odds", "watch": "Watch out", "apply": "How to apply",
           "ad": "Ad", "folder": "Folder", "open_ad": "Open ad", "sponsor": "Visa sponsor lists (for you only)", "employer": "Employer", "upload": "Upload the CV and cover letter in this folder.",
           "flags": "Red flags", "summary_file": "SUMMARY.md", "readme_file": "README.md"},
    "es": {"entry": "cargo de entrada", "officer": "nivel officer/coordinator", "senior": "senior", "principal": "principal",
           "lead": "jefatura", "specialist": "specialist", "off_field": "otra especialidad",
           "track_down": "línea de menor prioridad ({n})", "track_up": "línea de mayor prioridad (+{n})", "deprioritized": "cargo de tu lista de menor prioridad",
           "no_credential": "pide una certificación que no tiene", "no_licence": "pide una licencia que no tiene",
           "secondary_location": "ubicación secundaria", "senior_salary": "sueldo de nivel senior", "years": "pide {n}+ años",
           "years_long": "pide {n}+ años de experiencia", "experience_gap": "experiencia por encima de tu máximo ({n} puntos)",
           "residency": "revisar requisitos de residencia/ciudadanía",
           "senior_title": "cargo senior/principal", "graduate": "programa de graduados: revisar elegibilidad", "closes": "cierra el {d}", "guard": "el aviso tiene texto dirigido a una IA: léelo tú", "coverage": "el CV cubre {p}% de las palabras clave del aviso",
           "have_it": "lo tienes pero no está en el CV", "gaps": "no está en tu perfil", "match": "Palabras clave",
           "high": "alta", "medium": "media", "low": "baja", "score": "puntaje", "check_ad": "revisar el aviso",
           "how_li_easy": "LinkedIn Easy Apply", "how_li": "LinkedIn → Apply (puede llevar a la web de la empresa)",
           "how_li_ext": "LinkedIn → Apply (lleva a la web de la empresa: su formulario, quizás con cuenta)",
           "how_seek": "SEEK → Quick apply (o web de la empresa, según el aviso)",
           "how_seek_quick": "SEEK → Quick apply (formulario de SEEK)",
           "how_seek_ext": "SEEK → Apply (lleva a la web de la empresa: su formulario, quizás con cuenta)",
           "how_wagov": "WA Government Jobs → Apply Now (cuenta en el portal de la agencia; suele pedir una declaración según los criterios de selección)",
           "how_sagov": "I WORK FOR SA → Apply (preguntas de selección, correo y cuenta en el portal)",
           "how_ntgov": "NT Government Jobs → Revisa Apply para usar eRecruit, contactar a la agencia o ir al programa",
           "how_other": "Página de empleo de la empresa → Apply (el link abre el aviso)",
           "how_link": "Abrir el link → Apply en la web de la empresa (link que pegaste: revisa cómo pide postular el aviso)",
           "title": "Postulaciones", "howto": "Cómo postular: abrir el link → Apply → subir el CV y la carta de la carpeta con el mismo número.",
           "what": "Qué es", "fits": "Por qué calza", "odds": "Probabilidad", "watch": "Ojo", "apply": "Cómo postular",
           "ad": "Aviso", "folder": "Carpeta", "open_ad": "Abrir aviso", "sponsor": "Listas de patrocinio (solo para ti)", "employer": "Empresa", "upload": "Subir el CV y la carta de esta carpeta.",
           "flags": "Alertas", "summary_file": "LISTA.md", "readme_file": "LEEME.md"},
}
SUMMARY_FILES = {v["summary_file"] for v in LABELS.values()}


def labels(slug: str) -> dict[str, str]:
    lang = read_json(cand_dir(slug) / "intake.json", {}).get("ui_language", "en") if slug else "en"
    return LABELS.get(lang, LABELS["en"])


def track_keywords(slug: str, track: dict[str, Any]) -> dict[str, list[str]]:
    """targets.json track `keywords` {core, support}; without them, the terms of the track CV's skills list."""
    if track.get("keywords"):
        return {"core": track["keywords"].get("core", []), "support": track["keywords"].get("support", [])}
    cv = read_json(cand_dir(slug) / track.get("cv", ""), {}) if track.get("cv") else {}
    terms = []
    for row in cv.get("skills", []):
        text = row[1] if isinstance(row, list) and len(row) > 1 else str(row)
        terms += [t.strip().lower() for t in re.split(r"[,;()/]", text) if 2 < len(t.strip()) < 30]
    return {"core": sorted(set(terms)), "support": []}


def score(job: dict[str, Any], targets: dict[str, Any], slug: str = "") -> tuple[int, list[str], dict[str, Any]]:
    """Total 0–100 = compatibility (track keywords in the ad) + probability (title level, years asked, the person's
    off-field titles, credentials they lack, preferred places, senior-level salary) + recency.
    Returns (score, keyword hits, {"prob": high|medium|low, "why": [reason codes], "rank": unclamped score})."""
    rk = targets.get("ranking", {})
    title = job.get("title", "")
    text = ad_text(job).lower()
    track = next((t for t in targets["tracks"] if t["id"] == job["track"]), {})
    kw = track_keywords(slug, track)
    found = lambda ws: [w for w in ws if re.search(rf"\b{re.escape(w)}", text)]
    core, support = found(kw["core"]), found(kw["support"])
    fit = min(55, 7 * len(core) + 3 * len(support))
    prob, why = 0, []
    adj = level_adj(targets)
    for pat, pts, label in adj:
        if re.search(pat, title, re.I):
            prob += pts; why.append(label)
    if (off_field := off_field_title_rx(targets)) and off_field.search(title):
        prob -= OFF_FIELD_PENALTY; why.append("off_field")
    if rk.get("licence_required") and re.search(rk["licence_required"], text, re.I):
        prob -= 6; why.append("no_licence")
    if (r := words_rx(rk.get("missing_credentials", []))) and re.search(r + r"\b", text, re.I):
        prob -= 8; why.append("no_credential")
    yrs = min_years_required(text, title=title)
    if yrs is not None:
        prob += {1: 6, 2: 6, 3: 2, 4: -8}.get(yrs, -15 if yrs >= 5 else 0)
        why.append(f"years:{yrs}")
        maximum = targets.get("max_years_required")
        if maximum is not None and yrs > maximum:
            # The usual years score flattens at 5+. An extra 3 points per year above the profile, capped at 15.
            penalty = -min(15, 3 * (yrs - maximum))
            prob += penalty
            why.append(f"experience_gap:{penalty}")
    loc = job.get("location", "")
    if (r := words_rx(rk.get("preferred_locations", []))) and re.search(r + r"\b", loc, re.I):
        prob += 6
    elif (r := words_rx(rk.get("secondary_locations", []))) and re.search(r + r"\b", loc, re.I):
        prob += 3                                          # second choice: behind preferred, ahead of anywhere else
    m = re.findall(r"\$?\s?(\d{2,3})(?:,000|k)", job.get("salary", "") or "", re.I)
    if m and min(int(x) for x in m) >= rk.get("senior_salary_from_k", 150):   # a range is judged by its floor
        prob -= 10; why.append("senior_salary")
    rec = 0
    try:
        rec = {0: 6, 1: 3}.get((date.today() - date.fromisoformat(job.get("listed", "")[:10])).days, 0)
    except ValueError:
        pass
    adjust = 0                                             # priority knobs: move the total, not the odds label
    if fixed_term_eligibility(job):
        adjust -= FIXED_TERM_PENALTY
        why.append(f"fixed_term_eligibility:{-FIXED_TERM_PENALTY}")
    try:
        if (n := track_adjust(targets, job["track"])):
            adjust += n; why.append(f"track_adjust:{n}")
        dp = rk.get("deprioritize") or {}
        if (r := words_rx(dp.get("terms", []))) and re.search(r + r"\b", title, re.I):
            adjust -= abs(int(dp.get("points", 8))); why.append("deprioritized")
    except (TypeError, ValueError):
        pass
    rank = 30 + fit + prob + rec + adjust
    total = max(0, min(100, rank))
    label = "high" if prob >= 10 else "medium" if prob >= -5 else "low"
    return total, core + support, {"prob": label, "why": why, "rank": rank}


STOP = {"and", "or", "the", "with", "for", "from", "into", "that", "this", "your", "our", "their", "across", "within"}


def focus_phrases(hits: list[str], job: dict[str, Any], track: dict[str, Any], role: str, n: int = 3) -> list[str]:
    """The ad's own wording for the track's core keywords it mentions: "GIS", "hydrology" (from the stem "hydrolog"),
    "spatial information" (an adjective takes the ad's next word, or is dropped). Words in the role title are skipped."""
    core = set(track.get("keywords", {}).get("core", hits))
    display = {k.lower(): v for k, v in track.get("keyword_display", {}).items()}
    text = " ".join([job.get("title", ""), job.get("teaser", ""), " ".join(job.get("bullets", [])), job.get("description", "")])
    out: list[str] = []
    for h in [h for h in hits if h in core]:
        m = re.search(rf"\b{re.escape(h)}\b", text, re.I) or re.search(rf"\b{re.escape(h)}[\w-]*", text, re.I)
        if not m:
            continue
        phrase = m.group()
        tail = phrase[len(h):].lower()
        if tail in ("s", "es"):                           # "audits", "compliances": the keyword itself reads better
            phrase = phrase[:len(h)]
        elif re.fullmatch(r"(or|er)s?", tail):            # "auditors" is a person, not a skill
            continue
        if " " not in phrase and re.search(r"(al|ic|ed)$", phrase, re.I):     # adjective: needs its noun
            nxt = re.match(r"\s+([A-Za-z][\w-]{3,})", text[m.end():])
            if not nxt or nxt.group(1).lower() in STOP:
                continue
            phrase += " " + nxt.group(1)
        acronym = any(re.search(r"[A-Z]", w[1:]) for w in phrase.split())
        if phrase.lower() in display:                     # names the ad may write in any case: Java, TypeScript
            phrase = display[phrase.lower()]
        elif not acronym or (phrase.isupper() and len(phrase.replace(" ", "")) > 5):
            phrase = phrase.lower()                       # keep GIS, ArcGIS, ISO 14001; not "Environmental Management"
        low = phrase.lower()
        if low in role.lower() or any(low in o.lower() or o.lower() in low for o in out):
            continue
        out.append(phrase)
        if len(out) == n:
            break
    return out


# Where the ad was published, as the letter names it ("as advertised on {{source}}"). Company boards and unknown
# platforms fall back to the employer's own careers page, never to another job board.
SOURCE_NAMES = {"seek": "SEEK", "linkedin": "LinkedIn", "indeed": "Indeed", "jora": "Jora", "wagov": "WA Government Jobs",
                "apsjobs": "APSJobs", "actgov": "ACT Government Jobs", "sagov": "I WORK FOR SA", "ntgov": "NT Government Jobs",
                "ethicaljobs": "EthicalJobs", "gumtree": "Gumtree", "workable-connector": "Jobs by Workable"}


def fill_letter(tpl: dict[str, Any], job: dict[str, Any], hits: list[str], track: dict[str, Any] | None = None) -> dict[str, Any]:
    l = json.loads(json.dumps(tpl))
    l.pop("_instrucciones", None)
    track = track or {}
    company = job.get("company") or "your organisation"
    # "(12 Month Fixed Term)", "- 6 month contract": contract notes are not part of the role, and their numbers
    # would fail the facts check
    role = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", "", job["title"].split(" | ")[0])   # "Role | Site | 8/6 Roster"
    role = re.sub(r"\s*[-–|]\s*\d+\s*(month|mth|year|yr|week)\w*.*$", "", role, flags=re.I).strip() or job["title"]
    source = (job.get("source") or SOURCE_NAMES.get(job["platform"])
              or ({"vic": "Careers Vic", "qld": "Smart Jobs and Careers"}.get(str(job.get("id", "")).split("/")[0])
                  if job["platform"] == "jobtools" else None) or "your careers page")
    focus = focus_phrases(hits, job, track, role)
    strengths = track.get("letter_strengths", "practical experience, careful documentation and a reliable approach")
    l["date"] = f"{date.today().day} {date.today():%B %Y}"
    l["recipient"] = ["Hiring Manager", company, job.get("location", "")]
    l["salutation"] = "Dear Hiring Manager"
    l["re"] = f"Re: {role}"
    l["sign_off"] = "Yours faithfully"
    p = l["paragraphs"]
    for k, v in list(p.items()):
        p[k] = (v.replace("{{position}}", role).replace("{{company}}", company).replace("{{source}}", source)
                 .replace("{{team_or_projects}}", "your team"))
    if focus:
        joined = focus[0] if len(focus) == 1 else ", ".join(focus[:-1]) + " and " + focus[-1]
        lead = f"The {role} role at {company}, with its focus on {joined}, matches the work I have done and want to keep doing."
    else:
        lead = (f"The {role} role at {company} is the kind of {track.get('letter_focus_fallback', 'work')} "
                f"I have done and want to keep doing.")
    p["why_company"] = f"{lead} I would bring {strengths}."
    return l


def notes_for(job: dict[str, Any], hits: list[str], odds: dict[str, Any] | None = None, slug: str = "",
              cv_text: str = "") -> dict[str, str]:
    """Plain-language summary for the person: what the role is, why it fits, odds, what to watch, how to apply."""
    L = labels(slug)
    lang = "es" if L is LABELS["es"] else "en"
    text = " ".join([job.get("teaser", ""), " ".join(job.get("bullets", [])), job.get("description", "")])
    first = re.split(r"(?<=[.!?])\s", (job.get("teaser") or job.get("description") or "").strip())[0][:220]
    watch = []
    yrs = min_years_required(text, title=job["title"])
    if yrs:
        watch.append(L["years_long"].format(n=yrs))
    if fixed_term_eligibility(job):
        watch.append(FIXED_TERM_NOTES[lang])
    elif re.search(r"permanent residen|residency|citizen|security clearance", text, re.I):   # not "our residents"
        watch.append(L["residency"])
    if re.search(r"\b(senior|principal|lead)\b", job["title"], re.I):
        watch.append(L["senior_title"])
    if re.search(r"graduate", job["title"], re.I):
        watch.append(L["graduate"])
    if job.get("closes"):
        watch.append(L["closes"].format(d=job["closes"]))
    if GUARD_MARK in text:
        watch.append(L["guard"])
    route = job.get("apply_route")                  # read where the harness reads the ad (applyroute.py); "" = not known
    how = ((L["how_li_easy"] if job.get("easy_apply") or route == "quick" else L["how_li_ext"] if route == "external" else L["how_li"])
           if job["platform"] == "linkedin"
           else L["how_sagov"] if job["platform"] == "sagov" and job.get("apply_ats") == "bigredsky"
           else L["how_ntgov"] if job["platform"] == "ntgov"
           else L["how_wagov"] if job["platform"] == "wagov" else L["how_link"] if job["platform"] == "link"
           else (L["how_seek_quick"] if route == "quick" else L["how_seek_ext"] if route == "external" else L["how_seek"])
           if job["platform"] == "seek" else L["how_other"])
    odds = odds or {}
    watch += [L[w] for w in odds.get("why", []) if w in WATCH]
    for w in odds.get("why", []):
        if w.startswith("track_adjust:"):
            n = int(w.split(":")[1])
            watch.append(L["track_down" if n < 0 else "track_up"].format(n=n if n < 0 else abs(n)))
        elif w.startswith("experience_gap:"):
            watch.append(L["experience_gap"].format(n=w.split(":", 1)[1]))
    cov = ""
    if cv_text and text.strip():
        c = coverage(slug, text, cv_text, job.get("track"))
        if c["match_pct"] is not None:
            cov = L["coverage"].format(p=c["match_pct"]) + "".join(
                f"; {L[k]}: {', '.join(c[k][:6])}" for k in ("have_it", "gaps") if c[k])
    return {"role": first or job["title"], "fits": ", ".join(hits[:5]) or L["check_ad"], "coverage": cov,
            "prob": L.get(odds.get("prob", ""), ""), "watch": "; ".join(watch) or "—", "how": how,
            "employer": employer_line(job.get("company") or "", lang)}


def primary_track(targets: dict[str, Any]) -> dict[str, Any]:
    return next((t for t in targets["tracks"] if t.get("primary")), targets["tracks"][0])


def safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:40]


def package_dir(slug: str, day: str | None = None) -> Path:
    """Daily package for the person: JOB_PACKAGE_DIR (env or .claude/settings.local.json; default ~/job-packages)/<slug>/<YYYY-MM-DD>/.
    Keep it outside ~/Documents on macOS: launchd jobs cannot write there."""
    d = Path(setting("JOB_PACKAGE_DIR", str(Path.home() / "job-packages"))).expanduser() / slug / (day or today())
    d.mkdir(parents=True, exist_ok=True)
    return d


def repost_of(key: str, dk: str, done: dict[str, str], texts: dict[str, str]) -> str | None:
    """Same employer, same text under another title ("Environmental Advisor - Regional WA" reposted as
    "... - Build Your Career in Renewable Energy - Regional WA"): the key of the ad already prepared."""
    company = dk.split("|")[1]
    for other_dk, other in done.items():
        if other_dk.split("|")[1] == company and key in texts and other in texts \
                and similarity(texts[key], texts[other]) >= REPOST_SIMILARITY:
            return other
    return None


def job_folder_name(pkg: Path, i: int, company: str, title: str, first_last: str) -> str:
    name = f"{i:02d}_{safe(company)}_{safe(title)}"
    if sys.platform == "win32":
        # Leave space for generated documents even on machines with the classic MAX_PATH limit.
        longest = max(len(f"{first_last}_Cover_Letter.docx".encode("utf-16-le")) // 2, len("tailored/review-claude.md"))
        available = 259 - len(str(pkg.absolute()).encode("utf-16-le")) // 2 - longest - 2
        if available < len(name):
            if available < len(str(i)) + 2:
                raise SystemExit("Package path too long. Set JOB_PACKAGE_DIR to a shorter folder.")
            name = name[:available]
    return name


def build_one(slug: str, targets: dict[str, Any], pkg: Path, i: int, fit: int, hits: list[str], odds: dict[str, Any],
              j: dict[str, Any], first_last: str, tracked: dict[str, Any], note: str = "") -> dict[str, Any]:
    """The package of ONE job: numbered folder, filled cover letter, the track's CV, tracker entry (prepared). Returns the
    items.json entry. prepare() calls it for each ranked job; addlink.py for a link the person pasted."""
    from jobdb import restore_routes
    restore_routes(slug, [j])
    base = cand_dir(slug)
    track = {t["id"]: t for t in targets["tracks"]}[j["track"]]
    d = pkg / job_folder_name(pkg, i, j.get("company") or "company", j["title"], first_last)
    d.mkdir(exist_ok=True)
    letter_json = d / "letter.json"
    save_json(letter_json, fill_letter(read_json(base / track["letter"]), j, hits, track))
    r = build(slug, letter_json, "letter", d, f"{first_last}_Cover_Letter")
    cv_src = base / track.get("cv_pdf", f"docs/master/{first_last}_Resume.pdf")
    cv = d / f"{first_last}_Resume.pdf"
    shutil.copy(cv_src, cv)
    summary = f"{j['track']} · matches: {', '.join(hits[:5]) or '—'}"
    agency = {"apply_url": j["apply_url"]} if j["platform"] == "apsjobs" and j.get("apply_url") else {}
    if j["key"] not in tracked:
        add(slug, {**agency, "key": j["key"], "title": j["title"], "company": j.get("company"), "url": j["url"],
                   "platform": j["platform"], "track": j["track"], "location": j.get("location", ""), "fit": fit,
                   "summary": summary, **({"closes": j["closes"]} if j.get("closes") else {})})
    if r["ok"]:
        set_status(slug, j["key"], "prepared", cv=str(cv), letter=r["pdf"], summary=summary, note=note)
    else:
        set_status(slug, j["key"], "manual-review", reason=f"letter check failed: {r['problems']}")
    flags = check_job(slug, j, targets)                  # warnings only: they change neither the score nor the order
    set_flags(slug, j["key"], flags)
    notes = notes_for(j, hits, odds, slug, extract_text(cv)) | {"flags": "; ".join(flags)}
    eligibility = {"fixed_term_eligibility": True} if fixed_term_eligibility(j) else {}
    return {**agency, **eligibility, "notes": notes, "n": i, "key": j["key"], "title": j["title"], "company": j.get("company", ""), "url": j["url"],
            "platform": j["platform"], "location": j.get("location", ""), "fit": fit, "track": j["track"],
            "dir": d.name, "ok": r["ok"], "easy_apply": j.get("easy_apply")}


def select_ranked(short, targets, slug, max_n, out, done, texts):
    """Rank unique ads for the space left in today's package. A track's max_per_day limits sending (apply.py), not this."""
    ranked, outcome = [], {}
    remaining = max(0, max_n - len(out))
    done = dict(done)
    for sc, j in sorted(((score(j, targets, slug), j) for j in short), key=lambda x: x[0][2]["rank"], reverse=True):
        key = j["key"]
        dk = dedupe_key(j.get("title", ""), j.get("company") or "")
        twin = done.get(dk) or repost_of(key, dk, done, texts)
        if twin:
            outcome[key] = (sc[0], f"twin of {twin}")
        elif len(ranked) < remaining:
            done[dk] = key
            ranked.append((sc, j))
        else:
            outcome[key] = (sc[0], DEFERRED_TRACK_CAP if j.get("deferred_track_cap") else "below the daily cap")
    return ranked, outcome


MONTHS = "january february march april may june july august september october november december".split()
CLOSES = re.compile(r"\b(?:applications?|advert\w*|position|vacancy|role)\b[^.\n]{0,40}?\bclos(?:e|es|ing)\b[^.\n]{0,40}?"
                    r"(?:(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(20\d\d)|(\d{1,2})/(\d{1,2})/(20\d\d))"
                    r"|\bclosing date\b[^.\n]{0,25}?(?:(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(20\d\d)|(\d{1,2})/(\d{1,2})/(20\d\d))", re.I)


def closing_date(text: str) -> str:
    """The closing date the ad's own text gives, as YYYY-MM-DD ('' when it gives none with its year)."""
    m = CLOSES.search(text or "")
    if not m:
        return ""
    day, month, year = next((g for g in (m.groups()[i:i + 3] for i in range(0, 12, 3)) if g[0]))
    number = int(month) if month.isdigit() else next((i for i, name in enumerate(MONTHS, 1) if name.startswith(month.lower()[:3])), 0)
    try:
        return date(int(year), number, int(day)).isoformat()
    except ValueError:
        return ""


def closed_by_date(closes: str | None, text: str = "") -> str:
    """The closing date, when it has already passed; '' otherwise. The board's own date wins over the ad's text."""
    d = str(closes or "")[:10]
    d = d if re.fullmatch(r"\d{4}-\d\d-\d\d", d) else closing_date(text)
    return d if d and d < today() else ""


def prepare(slug: str, max_n: int, requeue: list[str] | None = None, only: bool = False) -> list[dict[str, Any]]:
    import methods
    from sources import linkedin, ntgov, seek
    base = cand_dir(slug)
    targets = read_json(base / "targets.json")
    ntgov.start_run()
    seek.set_backend(methods.seek_backend(slug), slug, "prepare")              # the SEEK read method the person selected (default: API)
    linkedin.set_backend(methods.linkedin_backend(slug))
    tracked = {a["key"]: a for a in load(slug)}
    seen = set(tracked) - set(requeue or [])
    short = [] if only else [j for j in read_json(run_dir(slug) / "shortlist.json")["shortlist"] if j["key"] not in seen]
    for k in requeue or []:                     # previously skipped jobs the person wants back
        a = tracked.get(k)
        if a and k not in {j["key"] for j in short}:
            short.append({"key": k, "id": k.split(":", 1)[1], "platform": a["platform"], "title": a["title"],
                          "company": a.get("company", ""), "url": a["url"], "apply_url": a.get("apply_url", ""), "location": a.get("location", ""),
                          "track": a.get("track") or primary_track(targets)["id"], "listed": a.get("date", ""), "teaser": a.get("summary", "")})
    done = {dedupe_key(a.get("title", ""), a.get("company") or ""): a["key"] for a in tracked.values() if a["key"] in seen}
    texts = descriptions(slug, [*done.values(), *(j["key"] for j in short)])
    for j in short:
        j["description"] = j.get("description") or texts.get(j["key"], "")
    pkg = package_dir(slug)
    intake = read_json(base / "intake.json")
    first_last = intake["name"].replace(" ", "_")
    manifest = pkg / "items.json"
    out = read_json(manifest, {"items": []})["items"]
    start = max([x["n"] for x in out], default=0)
    ranked, outcome = select_ranked(short, targets, slug, max_n, out, done, texts)
    live = []
    for sc, j in ranked:                                  # never build a package for an ad that has already closed
        if j["platform"] == "gumtree":
            from sources import gumtree
            gumtree.remember(j["id"], j["url"])
        state, closes = alive(j["key"])
        time.sleep(random.uniform(1.0, 2.0))
        if state is False or closed_by_date(closes or j.get("closes"), j.get("description", "")):
            outcome[j["key"]] = (sc[0], "ad closed")
        else:
            live.append((sc, j | ({"closes": closes} if closes else {})))
    ranked = live
    for i, ((fit, hits, odds), j) in enumerate(ranked, start + 1):
        out.append(build_one(slug, targets, pkg, i, fit, hits, odds, j, first_last, tracked))
        save_json(manifest, {"items": out})  # A retry counts items built before a later job failed.
        record_outcome(slug, j["key"], fit, "prepared")
    for k, (fit, why) in outcome.items():
        record_outcome(slug, k, fit, why)
    if not ranked:
        save_json(manifest, {"items": out})
    write_index(pkg, out, slug)
    return [x for x in out if x["n"] > start]


def esc(value: Any) -> str:
    """Everything that reaches the package's index.html goes through this: the ads and their notes are untrusted text."""
    return html.escape(str(value), quote=True)


def ad_link(url: Any, label: str) -> str:
    """A link to the ad only when it is http(s); any other scheme (javascript:, data:...) or garbage stays plain text."""
    u = str(url or "").strip()
    if re.match(r"https?://[^\s<>\"']+$", u, re.I):
        return f"<a href='{esc(u)}'>{esc(label)}</a>"
    return esc(label)


def write_index(pkg: Path, items: list[dict[str, Any]], slug: str) -> None:
    from jobdb import connect
    day, L = pkg.name, labels(slug)
    lang = "es" if L is LABELS["es"] else "en"
    *headings, caveat = HEADINGS[lang]
    db = cand_dir(slug) / "jobs.db"
    ads = {}
    if db.is_file():
        with connect(slug, readonly=True) as con:
            for item in items:
                row = con.execute("SELECT * FROM jobs WHERE key = ?", (item.get("key"),)).fetchone()
                if row:
                    ads[row["key"]] = {k: v for k, v in dict(row).items() if v}
    cards, md = [], [f"# {L['title']} · {day} ({len(items)})", "", L["howto"], ""]
    for x in items:
        # Render only after document generation. Do not enrich items.json or the original ad.
        display = lines(evidence(x | ads.get(x.get("key"), {}), db), lang)
        rows = list(zip(headings, (display[k] for k in ("ad", "history", "official"))))
        md_evidence = [f"- **{label}:** {html.escape(value, quote=False)}" for label, value in rows] + [f"- {caveat}"]
        n = x.get("notes") or {"role": x["title"], "fits": "", "watch": "—", "how": x["platform"]}
        apply_url = ""
        if x.get("platform") == "apsjobs":
            from sources.apsjobs import agency_url
            apply_url = agency_url(x.get("apply_url"))
        how = n["how"] + (f" · {apply_url}" if apply_url else "")
        apply_link = " · " + ad_link(apply_url, L["apply"]) if apply_url else ""
        prob = f"{n['prob']} ({L['score']} {x['fit']})" if n.get("prob") else f"{L['score']} {x['fit']}"
        md += [f"## {x['n']}. {x['title']} — {x['company']}", f"- **{L['what']}:** {n['role']}", f"- **{L['fits']}:** {n['fits']}",
               f"- **{L['odds']}:** {prob}", f"- **{L['watch']}:** {n['watch']}", f"- **{L['apply']}:** {how}",
               *([f"- **{L['flags']}:** {n['flags']}"] if n.get("flags") else []),
               *([f"- **{L['match']}:** {n['coverage']}"] if n.get("coverage") else []),
               *md_evidence,
               *([f"- **{L['employer']}:** {n['employer']}"] if n.get("employer") else []),
               f"- **{L['ad']}:** {x['url']}", f"- **{L['folder']}:** `{x['dir']}`", ""]
        (pkg / x["dir"]).mkdir(exist_ok=True)
        (pkg / x["dir"] / L["readme_file"]).write_text(
            f"# {x['title']} — {x['company']}\n\n- {L['what']}: {n['role']}\n- {L['fits']}: {n['fits']}\n- {L['odds']}: {prob}\n"
            f"- {L['watch']}: {n['watch']}\n- {L['apply']}: {how}\n"
            + (f"- {L['flags']}: {n['flags']}\n" if n.get("flags") else "")
            + (f"- {L['match']}: {n['coverage']}\n" if n.get("coverage") else "")
            + "\n".join(md_evidence) + "\n"
            + (f"- {L['employer']}: {n['employer']}\n" if n.get("employer") else "") + f"- {L['ad']}: {x['url']}\n\n{L['upload']}\n", encoding="utf-8")
        cards.append(f"<li style='margin-bottom:14px'><b>{esc(x['n'])}. {esc(x['title'])}</b> — {esc(x['company'])}"
                     f"<br><i>{esc(n['role'])}</i><br>✅ {esc(n['fits'])}<br>🎯 {esc(L['odds'])}: {esc(prob)}"
                     f"<br>⚠️ {esc(n['watch'])}"
                     + (f"<br>🚩 {esc(L['flags'])}: {esc(n['flags'])}" if n.get("flags") else "")
                     + (f"<br>🔑 {esc(L['match'])}: {esc(n['coverage'])}" if n.get("coverage") else "")
                     + "".join(f"<br><b>{esc(label)}</b>: {esc(value)}" for label, value in rows)
                     + f"<br><small>{esc(caveat)}</small>"
                     + (f"<br>🏢 {esc(L['employer'])}: {esc(n['employer'])}" if n.get("employer") else "") +
                     f"<br>📝 {esc(n['how'])}{apply_link} · {ad_link(x['url'], L['open_ad'])} · <a href='{esc(x['dir'])}/'>{esc(L['folder'])}</a></li>")
    pkg.joinpath(L["summary_file"]).write_text("\n".join(md), encoding="utf-8")
    pkg.joinpath("index.html").write_text(
        f"<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>{esc(L['title'])} {esc(day)}</title>"
        f"<body style='font-family:system-ui;max-width:760px;margin:auto;padding:16px'><h2>{esc(L['title'])} · {esc(day)}</h2>"
        f"<p>{esc(L['howto'])}</p>"
        f"<ol style='list-style:none;padding:0;line-height:1.45'>{''.join(cards)}</ol></body>", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("--max", type=int, default=15, help="jobs per day (a later run the same day only tops up)")
    ap.add_argument("--requeue", nargs="*", default=[], help="tracker keys previously skipped to prepare anyway")
    ap.add_argument("--only", action="store_true", help="build only the --requeue jobs (the panel's rescue button)")
    a = ap.parse_args()
    import board_browser                                        # Indeed/Jora ad pages: only when methods.json selects the browser read
    with board_browser.run(a.slug):
        items = prepare(a.slug, a.max, a.requeue, a.only)
    print(json.dumps({"prepared": len(items), "package": str(package_dir(a.slug)),
                      "jobs": [f"{x['n']}. {x['title']} — {x['company']} (fit {x['fit']})" for x in items]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
