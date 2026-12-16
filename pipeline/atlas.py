"""
What the atlas already contains, and the deterministic signals the pipeline reads from it:
known ids and titles (for the dedupe), the family and setting vocabularies (for the writer's
schema), the embargo list (D006), atlas papers named in a text, and venue / admission signals
computed with the same code the validator uses (scripts/atlas_lib.py, D013).
"""
from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

from . import config


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def _yaml_dir(d: Path) -> list[dict]:
    out = []
    for f in sorted(d.glob("*.yaml")) if d.exists() else []:
        try:
            doc = yaml.safe_load(f.read_text()) or {}
        except yaml.YAMLError:
            continue
        if isinstance(doc, dict):
            doc.setdefault("id", f.stem)
            out.append(doc)
    return out


def papers() -> dict[str, dict]:
    return {p["id"]: p for p in _yaml_dir(config.DATA / "papers")}


def families() -> dict[str, dict]:
    return {f["id"]: f for f in _yaml_dir(config.DATA / "families")}


def settings() -> dict[str, dict]:
    return {s["id"]: s for s in _yaml_dir(config.DATA / "settings")}


def known_index() -> dict:
    """arXiv ids, normalized titles and ids of everything already catalogued or rejected."""
    arxiv, titles, ids = set(), set(), set()
    for sub in ("papers", "rejected", "drafts", "drafts/rejected"):
        for p in _yaml_dir(config.DATA / sub):
            ids.add(p["id"])
            if p.get("arxiv"):
                arxiv.add(str(p["arxiv"]))
            if p.get("title"):
                titles.add(norm_title(p["title"]))
    return {"arxiv": arxiv, "titles": titles, "ids": ids}


# ------------------------------------------------------------------ schema vocabularies

@lru_cache(maxsize=None)
def _schema(name: str) -> dict:
    return json.loads((config.SCHEMA / name).read_text())


def enum(kind: str) -> list[str]:
    """Allowed values, read from the schema so the writer can never drift from the validator."""
    common = _schema("common.schema.json")["$defs"]
    if kind in ("setting", "kind", "tier"):
        return list(common[kind]["enum"])
    facets = _schema("paper.schema.json")["properties"]["facets"]["properties"]
    f = facets[kind]
    return list(f["items"]["enum"] if "items" in f else f["enum"])


# ------------------------------------------------------------------ embargo (D006)

def embargo_fragments(path: Path | None = None) -> list[str]:
    path = path or config.EMBARGO_FILE
    if not path.exists():
        return []
    return [l.strip().lower() for l in path.read_text().splitlines() if l.strip() and not l.startswith("#")]


def embargoed(title: str, fragments: list[str] | None = None) -> bool:
    frags = embargo_fragments() if fragments is None else fragments
    t = (title or "").lower()
    tn = norm_title(title)
    return any(f in t or (norm_title(f) and norm_title(f) in tn) for f in frags)


# ------------------------------------------------------------------ atlas papers named in a text

def has_term(term: str, text: str, *, case_sensitive: bool = False) -> bool:
    """Whole-word match tolerating a plural 's' ("DM" must not hit "DMs-free" or "admin")."""
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(term) + r"s?(?![A-Za-z0-9])", text, flags) is not None


def mentioned_papers(text: str, atlas: dict[str, dict] | None = None) -> list[str]:
    """Ids of atlas papers whose short name (acronyms: exact case) or full title appears in `text`."""
    atlas = papers() if atlas is None else atlas
    low = norm_title(text)
    out = []
    for pid, p in atlas.items():
        short = (p.get("short") or "").strip()
        hit = False
        if short and len(short) >= 3:
            acronym = short.upper() == short or any(c.isdigit() for c in short)
            hit = has_term(short, text, case_sensitive=acronym)
        if not hit and p.get("title") and len(norm_title(p["title"])) > 25:
            hit = norm_title(p["title"]) in low
        if hit:
            out.append(pid)
    return sorted(out)


# ------------------------------------------------------------------ venue and admission signals

_NOT_ACCEPTED = re.compile(r"\b(submitted|under review|in submission|under submission|preprint|"
                           r"rejected|withdrawn)\b", re.I)


def venue_from_comment(text: str) -> tuple[str, int] | None:
    """('CVPR', 2026) from 'Accepted to CVPR 2026'. Never from 'Submitted to' or 'Under review at'."""
    if not text or _NOT_ACCEPTED.search(text):
        return None
    import check_venues  # scripts/check_venues.py, on sys.path via config
    return check_venues.from_arxiv_comment(text)


def openalex_venue(works: list[dict]) -> tuple[str, int, str] | None:
    import check_venues
    for w in works or []:
        if w.get("type") == "preprint":
            continue
        for s in w.get("sources") or []:
            ser = check_venues.series_of(s)
            if ser:
                return ser, w.get("year"), s
    return None


def listed_venue(listed: str) -> tuple[str, int] | None:
    """A tier A/B venue from the Awesome list's '(..., CVPR 2025)' text; workshops never count."""
    from atlas_lib import parse_venue, venue_table
    if not listed or re.search(r"workshop", listed, re.I):
        return None
    v = parse_venue(listed)
    if v["year"] and v["track"] == "main" and v["series"] in venue_table():
        return v["series"], v["year"]
    return None


def decide_venue(comment: str = "", journal_ref: str = "", works: list[dict] | None = None,
                 listed: str = "", year: str | int | None = None) -> tuple[dict, str]:
    """The venue object for an entry and the evidence for it. Sources that disagree -> preprint."""
    cm = venue_from_comment(comment) or venue_from_comment(journal_ref)
    oa = openalex_venue(works or [])
    ls = listed_venue(listed)
    pick, why = None, ""
    if cm and oa and cm[0] != oa[0]:
        why = f"sources disagree (arXiv comment {cm[0]} {cm[1]}, OpenAlex {oa[2]}); kept as preprint"
    elif cm:
        pick, why = (cm[0], cm[1]), "arXiv comment/journal_ref"
    elif oa and oa[1]:
        pick, why = (oa[0], oa[1]), f"OpenAlex source '{oa[2]}'"
    elif ls:
        pick, why = ls, "Awesome Dataset Distillation listing"
    if pick:
        status = "journal" if pick[0] in config.JOURNAL_SERIES else "conference"
        return {"name": f"{pick[0]} {pick[1]}", "status": status}, why
    y = str(year or date.today().year)[:4]
    return {"name": f"arXiv {y}", "status": "preprint"}, why or "no published version found"


def venue_tier(venue: dict) -> str:
    from atlas_lib import venue_tier as vt
    return vt(venue)


def strong_org(affiliations: list[str] | None) -> str | None:
    from atlas_lib import strong_org as so
    return so(affiliations)


def predicted_shown(venue: dict, published: str, affiliations: list[str] | None,
                    today: date | None = None) -> tuple[bool, str]:
    """Would the admission rule (D013) show this paper as a catalogued entry? Uses atlas_lib itself."""
    from atlas_lib import admission
    probe = {"id": "probe-candidate", "venue": venue, "date": published or date.today().isoformat(),
             "tier": "catalogued", "kind": "method", "status": {"depth": "abstract"},
             "affiliations": affiliations or []}
    return admission(probe, set(), today)
