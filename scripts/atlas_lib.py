"""Shared helpers: venue parsing, venue tiers and the admission rule.

A paper is *shown* on the site when any of these holds; otherwise it stays in data/ on the
watchlist (validated, searchable by the pipeline, no page built):

1. it was published in the main track of a tier A or B venue (data/venues.yaml);
2. it is a preprint younger than 12 months with an author from data/orgs.yaml;
3. its tier is landmark, core or notable (the atlas narrates it);
4. it is a baseline, or the atlas cites it as evidence (family arc or branch, setting key paper,
   open-problem evidence);
5. it carries an explicit `admit: true` (with `admit_reason`).

`admit: false` hides a paper whatever else holds.
"""
from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

_VENUE_RE = re.compile(r"^(?P<series>.+?)\s+(?P<year>(?:19|20)\d{2})(?:\s+(?P<track>.+))?$")


def parse_venue(name: str) -> dict:
    """'CVPR 2025 Workshop' -> {series: CVPR, year: 2025, track: workshop}."""
    m = _VENUE_RE.match(name.strip())
    if not m:
        return {"series": name.strip(), "year": None, "track": "main"}
    track = (m.group("track") or "").lower()
    if "workshop" in track:
        track = "workshop"
    elif "datasets" in track or "benchmark" in track:
        track = "datasets-benchmarks"
    else:
        track = "main"
    return {"series": m.group("series"), "year": int(m.group("year")), "track": track}


@lru_cache(maxsize=None)
def venue_table(data_dir: Path = DATA) -> dict[str, tuple[str, list[str]]]:
    """series -> (tier, aliases)."""
    f = data_dir / "venues.yaml"
    raw = yaml.safe_load((f if f.exists() else DATA / "venues.yaml").read_text())
    return {series: (tier, aliases or []) for tier in ("A", "B") for series, aliases in (raw.get(tier) or {}).items()}


def venue_tier(venue: dict, data_dir: Path = DATA) -> str:
    """'A', 'B' or 'C' for a paper's venue object."""
    if venue.get("status") in ("preprint", "workshop"):
        return "C"
    v = parse_venue(venue.get("name", ""))
    if v["track"] == "workshop":
        return "C"
    entry = venue_table(data_dir).get(v["series"])
    return entry[0] if entry else "C"


@lru_cache(maxsize=None)
def org_names(data_dir: Path = DATA) -> tuple[str, ...]:
    f = data_dir / "orgs.yaml"
    raw = yaml.safe_load((f if f.exists() else DATA / "orgs.yaml").read_text()) or {}
    return tuple(n.lower() for group in raw.values() for n in (group or []))


def strong_org(affiliations: list[str] | None, data_dir: Path = DATA) -> str | None:
    names = org_names(data_dir)
    for a in affiliations or []:
        al = a.lower()
        for n in names:
            if n in al:
                return a
    return None


def _months_old(d: str, today: date) -> int:
    y, m = int(d[:4]), int(d[5:7])
    return (today.year - y) * 12 + (today.month - m)


def cited_as_evidence(families: dict, settings: dict, problems: dict) -> set[str]:
    out: set[str] = set()
    for f in families.values():
        out |= {s["paper"] for s in f.get("arc") or []}
        for br in f.get("branches") or []:
            out |= set(br.get("papers") or [])
    for s in settings.values():
        out |= set(s.get("key_papers") or [])
    for pr in problems.values():
        out |= {e["paper"] for e in pr.get("evidence") or []}
        out |= set(pr.get("attacked_by") or [])
    return out


def admission(p: dict, evidence: set[str], today: date | None = None, data_dir: Path = DATA) -> tuple[bool, str]:
    """(shown, reason) for one paper."""
    today = today or date.today()
    if p.get("admit") is False:
        return False, p.get("admit_reason") or "excluded by hand"
    if p.get("admit") is True:
        return True, p.get("admit_reason") or "admitted by hand"
    if (p.get("status") or {}).get("depth") == "metadata" and p["id"] not in evidence:
        return False, "watchlist: only metadata has been read"
    vt = venue_tier(p["venue"], data_dir)
    if vt in ("A", "B"):
        return True, f"tier {vt} venue"
    if p.get("tier") in ("landmark", "core", "notable"):
        return True, f"{p['tier']} paper"
    if p.get("kind") == "baseline":
        return True, "baseline"
    if p["id"] in evidence:
        return True, "cited as evidence"
    # A recent workshop paper is a preprint that also had a workshop; it should not drop out for that.
    if p["venue"].get("status") in ("preprint", "workshop") and _months_old(p["date"], today) < 12:
        org = strong_org(p.get("affiliations"), data_dir)
        if org:
            return True, f"recent preprint from {org}"
    return False, "watchlist: not at a tier A/B venue"
