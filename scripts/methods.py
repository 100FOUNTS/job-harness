"""Candidate access policy for read, profile, alerts and apply methods."""
from __future__ import annotations

import argparse
import json

import sources
from common import cand_dir, read_json

CAPABILITIES = ("read", "profile", "alerts", "apply", "applications")
EMAIL_METHOD = "email-alerts"
EMAIL_PLATFORMS = ("seek", "linkedin", "indeed", "jora", "wagov", "nsw", "tas", "apsjobs", "ethicaljobs",
                   "gumtree", "workday", "successfactors", "backpacker", "pageup", "eightfold")
WORKABLE_CONNECTOR = "Jobs by Workable connector (your account)"
BROWSER_READ = "Public pages in a signed-out browser (site rules may restrict automated reading)"


def method(capability, key, label, *, needs_account=False, permitted=True, implemented=True, opt_in=False):
    """`opt_in`: off unless methods.json selects this method for its platform and capability."""
    risk = "none" if permitted else "account" if needs_account else "ip"
    return dict(capability=capability, id=key, label=label, needs_account=needs_account,
                permitted=permitted, risk=risk, implemented=implemented, opt_in=opt_in)


# Central declarations keep the submission policy inside the go-live code seal.
PORTALS = {
    "seek": [method("read", "search", "Internal search API", permitted=False),
             method("read", "browser", "Public pages in a signed-out browser (robots.txt disallows ad pages)",
                    permitted=False, opt_in=True),
             method("apply", "quick-apply", "Scripted Quick Apply", needs_account=True, permitted=False)],
    "linkedin": [method("read", "guest", "Guest search", permitted=False),
                 method("read", "account", "Logged-in account, read-only (LinkedIn can restrict it)", needs_account=True,
                        permitted=False, opt_in=True),
                 method("apply", "easy-apply", "Easy Apply", needs_account=True, permitted=False, implemented=True)],
    "indeed": [method("read", "browser", BROWSER_READ, opt_in=True),
               method("apply", "indeed-apply", "Indeed Apply (your logged-in browser)",
                      needs_account=True, permitted=False)],
    "jora": [method("read", "browser", BROWSER_READ, opt_in=True)],
    "wagov": [method("read", "search", "WA Government search", permitted=False)],
    "adzuna": [method("read", "api", "Developer API", needs_account=True)],
    "workable": [method("read", "api", "Public jobs API"),
                 method("profile", "connector", WORKABLE_CONNECTOR, needs_account=True),
                 method("applications", "connector", WORKABLE_CONNECTOR, needs_account=True)],
    # Public pages without an account whose robots.txt or terms do not allow automated reading: on like the other
    # account-free reads (they only run when the person adds a search for them), but shown with their real risk.
    "dayforce": [method("read", "api", "Job feed (robots.txt disallows)", permitted=False)],
    "ethicaljobs": [method("read", "search", "Public listings (terms §9 restrict copying)", permitted=False)],
    "gumtree": [method("read", "search", "Public listings (written permission required)", permitted=False)],
}

SESSION_PLATFORMS = ("seek", "linkedin", "indeed")
SESSION_METHODS = tuple(method(cap, "session", "Your logged-in browser (read-only)",
                               needs_account=True, permitted=False) for cap in ("profile", "alerts"))


def catalog():
    registered = sources.names()
    for platform in dict.fromkeys((*registered, *SESSION_PLATFORMS, *EMAIL_PLATFORMS)):
        rows = PORTALS.get(platform) or getattr(sources.get(platform), "METHODS", None)
        if rows is None:
            rows = [method("read", "api", "Public jobs API")] if platform in registered else []
        rows = list(rows)
        if platform in SESSION_PLATFORMS:
            rows.extend(SESSION_METHODS)
        if platform in EMAIL_PLATFORMS:
            rows.append(method("read", EMAIL_METHOD, "Email alerts", needs_account=True))
        for row in rows:
            approval = f"riesgo-{platform}-{row['id']}" if row["needs_account"] and not row["permitted"] else None
            yield dict(row, platform=platform, approval=approval)


def settings(slug):
    path = cand_dir(slug) / "methods.json"
    if not path.exists():
        return None
    try:
        data = read_json(path)
    except ValueError as exc:
        raise SystemExit(f"methods.json: {exc}") from exc
    if not isinstance(data, dict):
        raise SystemExit("methods.json: expected a platform object")
    known = {}
    for row in catalog():
        known.setdefault((row["platform"], row["capability"]), []).append(row["id"])
    for platform, choices in data.items():
        if not any(p == platform for p, _ in known):
            raise SystemExit(f"methods.json: unknown platform {platform}")
        if not isinstance(choices, dict):
            raise SystemExit(f"methods.json: expected capability object for {platform}")
        for capability, choice in choices.items():
            keys = known.get((platform, capability))
            if not keys:
                raise SystemExit(f"methods.json: unknown or unavailable capability {platform}.{capability}")
            if choice is not False and choice not in keys:
                raise SystemExit(f"methods.json: unknown method {platform}.{capability}={choice!r}, "
                                 f"expected {' or '.join(keys)} or false")
    return data


def effective(slug=None, capability=None):
    import gates

    config = settings(slug) if slug else {}
    rows = []
    for row in catalog():
        cap, platform, approval = row["capability"], row["platform"], row["approval"]
        if capability and cap != capability:
            continue
        choice = (config or {}).get(platform, {}).get(cap)
        if not row["implemented"]:
            reason = "unimplemented"
        elif choice is False:
            reason = "settings"
        elif choice and choice != row["id"] and not (cap == "read" and row["id"] == EMAIL_METHOD):
            reason = "settings"                     # email alerts are the backup of any chosen read method: they stay on
        elif row["opt_in"] and choice != row["id"]:
            reason = "settings"                     # opt-in methods stay off until methods.json names them
        elif not approval:
            reason = "permitted" if row["permitted"] else "public"
        elif slug and gates.valid_approval(slug, approval, readonly=True)[0]:
            reason = "signed"
        elif (slug and approval == "riesgo-seek-quick-apply"
              and gates.legacy_seek_consent(slug, approval)):
            reason = "legacy"
        else:
            reason = "unsigned"
        rows.append(dict(row, enabled=reason in ("signed", "legacy", "permitted", "public"), reason=reason))
    return rows


def read_state(slug):
    """Per platform, the non-email read methods: {platform: [rows]} (email alerts are a separate switch)."""
    rows = {}
    for row in effective(slug, "read"):
        if row["id"] != EMAIL_METHOD:
            rows.setdefault(row["platform"], []).append(row)
    return rows


def read_disabled(slug):
    """{platform: row} for platforms where no non-email read method is on. A platform with two read methods is not
    disabled just because the one the person did not choose is off."""
    return {platform: rows[0] for platform, rows in read_state(slug).items() if not any(r["enabled"] for r in rows)}


def seek_backend(slug):
    """"browser" when the person selected SEEK's browser read method, otherwise "search" (today's behaviour)."""
    if not slug:
        return "search"
    rows = read_state(slug).get("seek", [])
    return "browser" if any(r["id"] == "browser" and r["enabled"] for r in rows) else "search"


def linkedin_backend(slug):
    """"account" when the person selected and approved LinkedIn's account read method, otherwise "guest"."""
    rows = read_state(slug).get("linkedin", []) if slug else []
    return "account" if any(r["id"] == "account" and r["enabled"] for r in rows) else "guest"


def board_backend(slug, board):
    """Indeed and Jora read email alerts by default. Browser reads require an explicit choice."""
    config = settings(slug) if slug else None
    return (config or {}).get(board, {}).get("read", EMAIL_METHOD)


def seek_refusal(slug):
    row = next(r for r in effective(slug, "apply") if r["platform"] == "seek")
    if row["enabled"]:
        return ""
    return (f"SEEK Quick Apply disabled ({row['reason']}). Check methods.json and request "
            f"{row['approval']} for the person to sign in Profile → Approvals.")


def show(rows):
    for r in rows:
        print(f"{r['platform']}.{r['capability']} {r['id']} ({r['label']}): "
              f"{'enabled' if r['enabled'] else 'disabled'} — {r['reason']}, risk={r['risk']} "
              f"{r['approval'] or ''}".rstrip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = effective(args.slug)
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        show(rows)


if __name__ == "__main__":
    main()
