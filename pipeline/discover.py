"""
Stage 1: discovery. Deterministic, no LLM. Three sources, merged on arXiv id:

  (a) arXiv API: cs.CV / cs.LG / cs.AI / cs.CL submissions whose title or abstract contains a
      dataset-condensation phrase, newest first, back to the start of the window;
  (b) the Awesome Dataset Distillation list: entries the atlas does not yet have (the same diff as
      scripts/coverage.py), resolved to arXiv by id or by exact title;
  (c) OpenAlex: works citing the atlas's landmark papers, published inside the window.

Everything already in data/papers, data/rejected, the queue or the watchlist is dropped here.
Nothing here decides what enters the atlas.
"""
from __future__ import annotations

import importlib.util
import json
import re
import time
from datetime import date, datetime, timedelta, timezone

import requests

from . import atlas, config, sources

OPENALEX = "https://api.openalex.org/works"
_ARXIV_IN = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.)(\d{4}\.\d{4,5})", re.I)


# ------------------------------------------------------------------ window

def lookback_days(state: dict, now: datetime | None = None) -> int:
    """Everything since the last recorded run, at least a week, at most MAX_LOOKBACK_DAYS."""
    now = now or datetime.now(timezone.utc)
    last = state.get("last_run")
    if not last:
        return config.MIN_LOOKBACK_DAYS
    try:
        gap = (now - datetime.fromisoformat(last)).days + 1
    except ValueError:
        return config.MIN_LOOKBACK_DAYS
    return max(config.MIN_LOOKBACK_DAYS, min(gap, config.MAX_LOOKBACK_DAYS))


# ------------------------------------------------------------------ (a) arXiv

def arxiv_query() -> str:
    cats = " OR ".join(f"cat:{c}" for c in config.ARXIV_CATEGORIES)
    terms = " OR ".join(f'abs:"{t}" OR ti:"{t}"' for t in config.ARXIV_PHRASES)
    return f"({cats}) AND ({terms})"


def from_arxiv(days: int, page: int = 100, max_results: int = 2000) -> tuple[list[dict], bool]:
    """(records since the cutoff, whether the sweep reached the cutoff)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    found: dict[str, dict] = {}
    reached = False
    for start in range(0, max_results, page):
        r = sources.get(sources.ARXIV_API, {"search_query": arxiv_query(), "sortBy": "submittedDate",
                                            "sortOrder": "descending", "start": start, "max_results": page})
        if r is None or r.status_code != 200:
            print(f"  arXiv query failed at offset {start}; coverage is partial")
            break
        batch = sources.parse_atom(r.text)
        if not batch:
            reached = True
            break
        for rec in batch:
            found[rec["arxiv"]] = rec
        if batch[-1]["published"] and batch[-1]["published"] < cutoff:
            reached = True
            break
    kept = [r for r in found.values() if r["published"] >= cutoff]
    for r in kept:
        r["found_by"] = ["arxiv-search"]
    return kept, reached


# ------------------------------------------------------------------ (b) Awesome Dataset Distillation

def _harvest_module():
    spec = importlib.util.spec_from_file_location("harvest_awesome", config.SCRIPTS / "harvest_awesome.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def awesome_records(write_cache: bool) -> list[dict]:
    """The list's current entries, merged per paper (as scripts/harvest_awesome.py writes them)."""
    h = _harvest_module()
    try:
        text = requests.get(h.README_URL, timeout=60, headers=sources.HEADERS).text
    except requests.RequestException as e:
        print(f"  Awesome list unavailable ({e}); using the cached harvest")
        return json.loads(config.AWESOME_CACHE.read_text()) if config.AWESOME_CACHE.exists() else []
    merged: dict[str, dict] = {}
    for r in h.parse(text):
        key = r["arxiv"] or r["url"]
        if key in merged:
            merged[key]["sections"].append(r["section"])
        else:
            r["sections"] = [r.pop("section")]
            merged[key] = r
    out = list(merged.values())
    if write_cache and out:
        config.AWESOME_CACHE.parent.mkdir(parents=True, exist_ok=True)
        config.AWESOME_CACHE.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    return out


def awesome_missing(records: list[dict], index: dict) -> list[dict]:
    """The coverage diff: listed papers not catalogued or rejected (scripts/coverage.py logic)."""
    return [c for c in records
            if not (c.get("arxiv") and c["arxiv"] in index["arxiv"]) and atlas.norm_title(c["title"]) not in index["titles"]]


# ------------------------------------------------------------------ (c) OpenAlex citations

OA_HOST = "api.openalex.org"
_oa_list_used = {"n": 0}


def _oa_get(url: str, params: dict | None = None, list_query: bool = False) -> dict | None:
    """One OpenAlex request, never retried. Anonymous list/filter queries draw on a small daily
    budget, so at most OPENALEX_MAX_LIST_QUERIES run per process; singleton /works/<id> lookups are
    free. A 429 marks OpenAlex unavailable for the rest of the run (no back-off, no retry)."""
    if OA_HOST in sources.limited:
        return None
    if list_query:
        if _oa_list_used["n"] >= config.OPENALEX_MAX_LIST_QUERIES:
            return None
        _oa_list_used["n"] += 1
    try:
        r = requests.get(url, params=params, headers=sources.HEADERS, timeout=40)
    except requests.RequestException:
        return None
    if r.status_code == 429:
        sources.limited.add(OA_HOST)
        print("  OpenAlex answered 429: skipped for the rest of this run")
        return None
    return r.json() if r.status_code == 200 else None


def summarize_work(w: dict) -> dict:
    """The check_venues.py record shape for one OpenAlex work."""
    return {
        "id": w.get("id"),
        "type": w.get("type"),
        "year": w.get("publication_year"),
        "sources": sorted({(l.get("source") or {}).get("display_name") or "" for l in w.get("locations") or []} - {""}),
        "first_author": ((w.get("authorships") or [{}])[0].get("author") or {}).get("display_name"),
        "institutions": sorted({i.get("display_name") for a in w.get("authorships") or []
                                for i in a.get("institutions") or [] if i.get("display_name")}),
        "cited_by": w.get("cited_by_count") or 0,
    }


def arxiv_id_of(w: dict) -> str | None:
    blob = json.dumps({"ids": w.get("ids"), "doi": w.get("doi"), "locations": [
        {"u": l.get("landing_page_url"), "p": l.get("pdf_url")} for l in w.get("locations") or []]})
    m = _ARXIV_IN.search(blob)
    return m.group(1) if m else None


def openalex_for_arxiv(aid: str) -> dict | None:
    w = _oa_get(f"{OPENALEX}/doi:10.48550/arxiv.{aid}")
    return summarize_work(w) if w else None


def landmark_work_ids(dry_run: bool) -> dict[str, list[str]]:
    """Landmark paper id -> OpenAlex work ids, from data/cache/openalex.json or a DOI lookup."""
    cached = json.loads(config.OPENALEX_CACHE.read_text()) if config.OPENALEX_CACHE.exists() else {}
    known = json.loads(config.OPENALEX_IDS.read_text()) if config.OPENALEX_IDS.exists() else {}
    out: dict[str, list[str]] = {}
    for pid, p in atlas.papers().items():
        if p.get("tier") != "landmark":
            continue
        ids = [w["id"] for w in (cached.get(pid) or {}).get("works") or [] if w.get("id")] or known.get(pid) or []
        if not ids and p.get("arxiv"):
            w = openalex_for_arxiv(str(p["arxiv"]))
            ids = [w["id"]] if w and w.get("id") else []
        if ids:
            out[pid] = [i.rsplit("/", 1)[-1] for i in ids]
    if not dry_run:
        config.OPENALEX_IDS.parent.mkdir(parents=True, exist_ok=True)
        config.OPENALEX_IDS.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    return out


def from_openalex(days: int, dry_run: bool) -> tuple[dict[str, dict], str]:
    """(arXiv id -> {work, cites: [landmark ids]}, status) for recent works citing a landmark paper.

    All landmark work ids go into one OR-filter, so a run normally costs one or two list queries
    (capped by OPENALEX_MAX_LIST_QUERIES); `referenced_works` says which landmark each result cites.
    """
    ids = landmark_work_ids(dry_run)
    by_work = {w: pid for pid, ws in ids.items() for w in ws}
    since = (date.today() - timedelta(days=days + config.OPENALEX_SLACK_DAYS)).isoformat()
    out: dict[str, dict] = {}
    works = sorted(by_work)
    status = "ok"
    for k in range(0, len(works), 50):
        cursor = "*"
        while cursor:
            data = _oa_get(OPENALEX, {
                "filter": f"cites:{'|'.join(works[k:k + 50])},from_publication_date:{since}",
                "sort": "publication_date:desc", "per-page": 200, "cursor": cursor,
                "select": "id,ids,doi,display_name,publication_year,publication_date,type,locations,"
                          "authorships,cited_by_count,referenced_works",
            }, list_query=True)
            if data is None:
                status = ("skipped: OpenAlex rate limit (429)" if OA_HOST in sources.limited
                          else "partial: list-query cap or request failure")
                break
            for w in data.get("results", []):
                aid = arxiv_id_of(w)
                if not aid:
                    continue
                cited = {by_work[r.rsplit("/", 1)[-1]] for r in w.get("referenced_works") or []
                         if r.rsplit("/", 1)[-1] in by_work}
                rec = out.setdefault(aid, {"work": summarize_work(w), "cites": []})
                rec["cites"] = sorted(set(rec["cites"]) | cited)
            cursor = (data.get("meta") or {}).get("next_cursor") if data.get("results") else None
        if status != "ok":
            break
    return out, status


# ------------------------------------------------------------------ merge

def discover(days: int, state: dict, queued: set[str], watch: set[str], dry_run: bool,
             use_awesome: bool = True, use_openalex: bool = True) -> tuple[list[dict], dict]:
    """New candidate records (arXiv metadata + discovery evidence) and run statistics."""
    index = atlas.known_index()
    seen = index["arxiv"] | queued | watch | set(state.get("dropped") or []) | set(state.get("rejected") or [])
    stats: dict = {"days": days}
    merged: dict[str, dict] = {}

    recs, reached = from_arxiv(days)
    stats["arxiv"] = len(recs)
    stats["arxiv_reached_cutoff"] = reached
    for r in recs:
        merged[r["arxiv"]] = r

    if use_awesome:
        missing = awesome_missing(awesome_records(write_cache=not dry_run), index)
        tried = set(state.get("awesome_title_tried") or [])
        need_meta, listed = [], {}
        for c in missing:
            aid = c.get("arxiv")
            if not aid and atlas.norm_title(c["title"]) not in tried:
                hit = sources.arxiv_by_title(c["title"])
                tried.add(atlas.norm_title(c["title"]))
                if hit:
                    aid = hit["arxiv"]
                    merged.setdefault(aid, hit)
            if aid:
                listed[aid] = c
                if aid not in merged:
                    need_meta.append(aid)
        merged.update({k: v for k, v in sources.arxiv_meta([a for a in need_meta if a not in seen]).items()})
        for aid, c in listed.items():
            if aid in merged:
                merged[aid].setdefault("found_by", []).append("awesome")
                merged[aid]["awesome"] = {"venue_listed": c.get("venue_listed") or "", "code": c.get("code"),
                                          "sections": c.get("sections") or [], "url": c.get("url")}
        stats["awesome_missing"] = len(missing)
        if not dry_run:
            state["awesome_title_tried"] = sorted(tried)[-3000:]

    if use_openalex:
        citing, oa_status = from_openalex(days, dry_run)
        stats["openalex_citing"] = len(citing)
        stats["openalex_status"] = oa_status
        if oa_status != "ok":
            print(f"  OpenAlex citation discovery: {oa_status}")
        need = [a for a in citing if a not in merged and a not in seen]
        merged.update(sources.arxiv_meta(need))
        for aid, c in citing.items():
            if aid in merged:
                merged[aid].setdefault("found_by", []).append("openalex-cites")
                merged[aid]["openalex"] = [c["work"]]
                merged[aid]["cites_landmarks"] = sorted(set(c["cites"]))

    fresh = []
    for aid, r in merged.items():
        if aid in seen or atlas.norm_title(r["title"]) in index["titles"]:
            continue
        r.setdefault("found_by", ["arxiv-search"])
        fresh.append(r)
    stats["new"] = len(fresh)
    return fresh, stats
