"""
Stage 2: filter and rank, with no LLM.

1. Embargo (D006): a title matching an embargo fragment is dropped silently, never recorded.
2. Topic gate: the title or abstract must name dataset condensation / distillation (or the paper is
   on the Awesome Dataset Distillation list); vocabulary shared with other fields (LLM data
   synthesis, diffusion step distillation, model compression) excludes a paper whose title does not
   name the topic.
3. Admission signals, computed with the validator's own rule (scripts/atlas_lib.py, D013): venue
   tier from the arXiv comment / journal_ref, OpenAlex, or the Awesome listing, and a strong
   organization from OpenAlex institutions.
4. A score that ranks the queue: venue, organization, topic in the title, code, atlas papers named.

Only candidates the admission rule would show are queued for curation; the rest go to the
watchlist and are re-checked as venues and affiliations appear.
"""
from __future__ import annotations

from datetime import date
from typing import Callable

from . import atlas, config


def _hits(terms: list[str], text: str) -> list[str]:
    return [t for t in terms if atlas.has_term(t, text)]


def assess(rec: dict, atlas_papers: dict[str, dict], today: date | None = None,
           openalex_lookup: Callable[[str], dict | None] | None = None,
           embargo: list[str] | None = None) -> dict:
    """An assessment dict: excluded_by | (score, reasons, venue, affiliations, eligible)."""
    title, abstract = rec.get("title", ""), rec.get("abstract", "")
    text = f"{title}\n{abstract}"
    a = {"arxiv": rec.get("arxiv"), "score": 0.0, "reasons": [], "excluded_by": None, "eligible": False}

    if atlas.embargoed(title, embargo):
        a["excluded_by"] = "embargo"
        return a

    listed = "awesome" in (rec.get("found_by") or [])
    core = _hits(config.CORE_TERMS, text)
    if not core and not listed:
        a["excluded_by"] = "no dataset-condensation term"
        return a
    off = _hits(config.OFF_TOPIC_TERMS, text)
    if off and not _hits(config.CORE_TERMS, title) and not listed:
        a["excluded_by"] = f"off-topic: {off[0]}"
        return a

    works = rec.get("openalex") or []
    if not works and openalex_lookup and rec.get("arxiv"):
        w = openalex_lookup(rec["arxiv"])
        works = [w] if w else []
        rec["openalex"] = works
    affiliations = sorted({i for w in works for i in w.get("institutions") or []})
    venue, why = atlas.decide_venue(rec.get("comment", ""), rec.get("journal_ref", ""), works,
                                    (rec.get("awesome") or {}).get("venue_listed", ""),
                                    (rec.get("published") or "")[:4])
    tier = atlas.venue_tier(venue)
    org = atlas.strong_org(affiliations)
    shown, reason = atlas.predicted_shown(venue, rec.get("published", ""), affiliations, today)
    a.update(venue=venue, venue_why=why, venue_tier=tier, affiliations=affiliations,
             strong_org=org, eligible=shown, admission=reason)

    w = config.SCORE_WEIGHTS
    if tier in ("A", "B"):
        a["score"] += w[f"venue_{tier}"]
        a["reasons"].append(f"tier {tier} venue: {venue['name']} ({why})")
    if org:
        a["score"] += w["strong_org"]
        a["reasons"].append(f"author affiliation: {org}")
    if _hits(config.CORE_TERMS, title):
        a["score"] += w["core_in_title"]
        a["reasons"].append("topic named in the title")
    code = (rec.get("awesome") or {}).get("code") or ("github.com" in text.lower() and "github")
    if code:
        a["score"] += w["has_code"]
        a["reasons"].append("code released")
    named = atlas.mentioned_papers(text, atlas_papers)
    if named:
        a["score"] += w["mentions_atlas_paper"]
        a["reasons"].append(f"names atlas papers: {', '.join(named[:4])}")
    a["mentions"] = named
    if listed:
        a["score"] += w["awesome_listed"]
        a["reasons"].append("listed in Awesome Dataset Distillation")
    if rec.get("cites_landmarks"):
        a["score"] += w["cites_landmark"]
        a["reasons"].append(f"cites {', '.join(rec['cites_landmarks'][:3])}")
    a["reasons"].append(f"admission: {reason}")
    return a
