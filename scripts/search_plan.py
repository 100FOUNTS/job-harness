"""Validate and expand the optional shared discovery plan."""
from __future__ import annotations

from collections.abc import Collection, Mapping
from types import ModuleType
from typing import Any

DEFAULT_MAX_PAGES = 2


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def search_plan_errors(targets: dict[str, Any], platforms: Collection[str]) -> list[str]:
    if "search_plan" not in targets:
        return []
    plan = targets["search_plan"]
    if not isinstance(plan, dict):
        return ["search_plan must be an object"]
    errors = []
    window = plan.get("window_days", 1)
    if type(window) is not int or not 1 <= window <= 14:
        errors.append("search_plan.window_days must be an integer from 1 to 14")

    selected = plan.get("platforms")
    if not isinstance(selected, list) or not selected:
        errors.append("search_plan.platforms must be a non-empty list of registered source names")
    else:
        for i, platform in enumerate(selected):
            if not _text(platform):
                errors.append(f"search_plan.platforms[{i}] must be a non-empty string")
            elif platform not in platforms:
                errors.append(f"search_plan.platforms[{i}] names an unknown platform {platform!r}")

    locations = plan.get("locations")
    if not isinstance(locations, list) or not locations:
        errors.append("search_plan.locations must be a non-empty list")
    else:
        for i, location in enumerate(locations):
            path = f"search_plan.locations[{i}]"
            if not isinstance(location, dict) or not location:
                errors.append(f"{path} must be a non-empty object with string values")
                continue
            for key, value in location.items():
                if key != "id" and key not in platforms:
                    errors.append(f"{path} names an unknown platform {key!r}")
                if not _text(value):
                    errors.append(f"{path}.{key} must be a non-empty string")

    terms = plan.get("terms")
    if not isinstance(terms, list) or not terms:
        errors.append("search_plan.terms must be a non-empty list")
    else:
        track_ids = [track.get("id") for track in targets.get("tracks", []) if isinstance(track, dict)]
        for i, term in enumerate(terms):
            path = f"search_plan.terms[{i}]"
            if not isinstance(term, dict):
                errors.append(f"{path} must be an object")
                continue
            if not _text(term.get("keywords")):
                errors.append(f"{path}.keywords must be a non-empty string")
            track = term.get("track")
            if not _text(track) or track not in track_ids:
                errors.append(f"{path}.track must name an existing track id (got {track!r})")
            pages = term.get("max_pages", DEFAULT_MAX_PAGES)
            if type(pages) is not int or not 1 <= pages <= 5:
                errors.append(f"{path}.max_pages must be an integer from 1 to 5")
            if "first" in term and type(term["first"]) is not bool:
                errors.append(f"{path}.first must be true or false")
            only = term.get("locations")
            if only is not None:
                ids = {loc.get("id") for loc in (locations if isinstance(locations, list) else []) if isinstance(loc, dict)}
                if not isinstance(only, list) or not only or any(not _text(x) or x not in ids for x in only):
                    errors.append(f"{path}.locations must list ids of search_plan.locations (known: {sorted(i for i in ids if i)})")
    return errors


def plan_searches(targets: dict[str, Any]) -> list[dict[str, Any]]:
    """The plan's searches for read-only views (profile, alerts, links); [] when there is no valid plan."""
    plan = targets.get("search_plan")
    if not isinstance(plan, dict):
        return []
    import sources
    if search_plan_errors(targets, sources.REGISTRY):
        return []
    return expand_search_plan(plan, sources.REGISTRY)


def expand_search_plan(plan: dict[str, Any], registry: Mapping[str, ModuleType]) -> list[dict[str, Any]]:
    """Expand a validated plan in plan order, retaining all tracks of a duplicate query."""
    searches = {}
    staged = any(term.get("first") for term in plan["terms"])
    for platform in plan["platforms"]:
        source = registry[platform]
        location_key = getattr(source, "PLAN_LOCATION_KEY", "location")
        pages_key = getattr(source, "PAGES_KEY", "max_pages")
        for term in plan["terms"]:
            keywords, track = term["keywords"], term["track"]
            only = term.get("locations")        # optional: this term only runs in these location ids (others skip it)
            places = [(i, loc[platform]) for i, loc in enumerate(plan["locations"])
                      if platform in loc and (only is None or loc.get("id") in only)] if location_key else [(0, None)]
            pages = term.get("max_pages", DEFAULT_MAX_PAGES)
            for where, place in places:
                key = (platform, keywords, place)
                search = searches.setdefault(key, {"platform": platform, "keywords": keywords, "track": track,
                                                    "tracks": [], "max_pages": pages})
                search["max_pages"] = search[pages_key] = max(pages, search["max_pages"])
                if track not in search["tracks"]:
                    search["tracks"].append(track)
                if location_key:
                    search[location_key] = place
                if staged:        # the `first` terms in every place, in the order of the places; then the other terms, the same way
                    stage = where + (0 if term.get("first") else len(plan["locations"]))
                    search["stage"] = min(stage, search.get("stage", stage))
                if "window_days" in plan:
                    search["window_days"] = plan["window_days"]
    return list(searches.values())
