"""Decision-only display data. Never attach these fields to a job or package manifest."""
from functools import lru_cache
from pathlib import Path
import sqlite3

import sponsor_history
import sponsors
from sponsorship import classify_job


@lru_cache(maxsize=256)
def _summary(db, stamp, company, min_ads):
    # history filters by normalised name before classifying descriptions.
    rows = sponsor_history.history(db, company, min_ads)
    if rows and rows[0]["ads_seen"] >= min_ads:
        return {k: rows[0][k] for k in ("label", "counts", "ads_seen", "first_seen", "last_seen")}


def _stamp(path):
    try:
        stat = path.stat()
        return stat.st_ino, stat.st_mtime_ns, stat.st_size
    except FileNotFoundError:
        return None


# The sponsor index is replaced wholesale on import. Keep the dates of the
# actual snapshots searched, including for employers with no match.
_snapshots = (None, ())


def _list_tags():
    global _snapshots
    entries = sponsors._index()[0]
    previous, tags = _snapshots
    if entries is not previous:
        tags = tuple(sorted({tag for entry in entries.values() for tag in entry["lists"]}))
        _snapshots = entries, tags
    return list(tags)


def evidence(job: dict, db: Path, min_ads: int = 3) -> dict:
    company = job.get("company") or ""
    name = sponsors.normalize(company)
    summary = None
    if name and db.is_file():
        try:
            summary = _summary(db, (_stamp(db), _stamp(Path(str(db) + "-wal"))), name, min_ads)
        except (OSError, sqlite3.Error):
            pass  # A missing or unreadable history does not invalidate the ad.
    match = sponsors.lookup(company) if name else None
    tags = match["lists"] if match else (_list_tags() if name else [])
    result = classify_job(job)
    return {"ad": {"verdict": result["verdict"], "quotes": result["quotes"],
                   "source": job.get("platform"), "seen": job.get("last_seen") or job.get("first_seen"),
                   "listed": job.get("listed")},
            "history": summary, "official": {"match": match, "lists": tags}}


HEADINGS = {
    "en": ("In the ad", "From the ads you have seen of this employer", "Official lists",
           "Evidence only. Sponsorship is not guaranteed."),
    "es": ("En el anuncio", "De los anuncios que has visto de esta empresa", "Listas oficiales",
           "Son indicios. No garantizan el patrocinio."),
}


def lines(data: dict, lang: str) -> dict[str, str]:
    es = lang == "es"
    missing = "sin datos" if es else "no data"
    words = ({"yes": "sí", "no": "no", "ambiguous": "ambiguo", "not_stated": "no se indica",
              "offers_sponsorship": "ofrece patrocinio", "excludes": "excluye el patrocinio",
              "mixed": "señales mixtas", "silent": "sin mención", "exact": "exacta",
              "likely": "probable", "possible": "posible"} if es else {})

    def word(key):
        return words.get(key, key.replace("_", " "))

    ad = data["ad"]
    date = (("visto " if es else "seen ") + ad["seen"]) if ad["seen"] else ad["listed"] or missing
    parts = [ad["source"] or missing, date, word(ad["verdict"]), *(f"“{q}”" for q in ad["quotes"])]
    history = missing
    if h := data["history"]:
        counts = ", ".join(f"{word(k)} {v}" for k, v in h["counts"].items())
        history = (f"{h['first_seen'] or missing} – {h['last_seen'] or missing} · {word(h['label'])} · "
                   f"{h['ads_seen']} {'anuncios' if es else 'ads'} ({counts})")
    official = data["official"]
    status = missing
    if m := official["match"]:
        status = (f"coincidencia {word(m['match'])}" if es else f"{word(m['match'])} match") + " · " + " / ".join(m["names"])
    elif official["lists"]:
        status = "sin coincidencia" if es else "no match"
    names = {"active": "Patrocinadores empresariales activos" if es else "Active Standard Business Sponsors",
             "accredited": "Patrocinadores acreditados" if es else "Accredited sponsors"}
    lists = []
    for tag in official["lists"]:
        kind, _, as_at = tag.rpartition(" ")
        lists.append(f"{names.get(kind, kind)} {as_at}" if kind else tag)
    labour = "Acuerdos laborales" if es else "Labour agreements"
    return {"ad": " · ".join(parts), "history": history,
            "official": " · ".join(["Home Affairs", status, *lists, f"{labour} ({missing})"])}
