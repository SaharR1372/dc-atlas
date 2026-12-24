#!/usr/bin/env python3
"""
Re-check every paper against OpenAlex and the arXiv API: title, first author, published venue,
affiliations and citation count.

Writes:
  data/cache/openalex.json     what OpenAlex returned, per paper (source names, years, institutions)
  data/citations.json          citation counts (used only to choose labels on the sky map, never to rank)
  data/cache/venue-report.md   proposed changes, for review

With --apply it also writes, for each paper:
  affiliations, venue_checked_on (today),
  and a new venue when a preprint or workshop paper was found in the main track of a tier A/B venue
  and the sources agree (see `decide`).

Usage:
    python scripts/check_venues.py                 # all papers, report only
    python scripts/check_venues.py --apply
    python scripts/check_venues.py --only ID [ID ...]
    python scripts/check_venues.py --stale-days 60 # only papers whose venue was checked longer ago
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from yaml_style import write_preserving  # noqa: E402
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_lib import DATA, ROOT, parse_venue, venue_table  # noqa: E402

OA = "https://api.openalex.org/works"
ARXIV = "https://export.arxiv.org/api/query"
UA = {"User-Agent": "dc-atlas-venue-check/1.0"}
CACHE = DATA / "cache" / "openalex.json"
CITES = DATA / "citations.json"
REPORT = DATA / "cache" / "venue-report.md"
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def phrase(t: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip() + " "


def get(url: str, params: dict, tries: int = 4) -> requests.Response | None:
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=40)
            if r.status_code == 200:
                return r
            if r.status_code in (429, 500, 502, 503):
                time.sleep(3 * (i + 1))
                continue
            return None
        except requests.RequestException:
            time.sleep(3 * (i + 1))
    return None


def series_of(source_name: str) -> str | None:
    """Map a database source name to a tier A/B series by its longest matching alias."""
    if re.search(r"workshop|companion|adjunct|doctoral|findings|extended abstract", source_name, re.I):
        return None  # never the main track
    s = phrase(source_name)
    best, best_len = None, 0
    for series, (_tier, aliases) in venue_table().items():
        for a in aliases + [series]:
            pa = phrase(a)
            # Short acronyms only count when they are the whole name or a bracketed token.
            if len(a) <= 6 and not (s.strip() == pa.strip() or f"({a.lower()})" in source_name.lower()
                                    or re.search(rf"\b{re.escape(a.lower())}\s*'?\d{{2,4}}\b", source_name.lower())):
                continue
            if pa in s and len(pa) > best_len:
                best, best_len = series, len(pa)
    return best


_SEARCH_BUDGET = {"openalex": True}


def _work(w: dict) -> dict:
    return {
        "id": w["id"],
        "type": w.get("type"),
        "year": w.get("publication_year"),
        "sources": sorted({(l.get("source") or {}).get("display_name") or "" for l in w.get("locations") or []} - {""}),
        "first_author": ((w.get("authorships") or [{}])[0].get("author") or {}).get("display_name"),
        "institutions": sorted({i.get("display_name") for a in w.get("authorships") or []
                                for i in a.get("institutions") or [] if i.get("display_name")}),
        "cited_by": w.get("cited_by_count") or 0,
    }


def _title_ok(t: str, other: str) -> bool:
    o = norm(other)
    return bool(o) and (o == t or (len(t) > 30 and (o.startswith(t) or t.startswith(o))))


def openalex(p: dict) -> list[dict]:
    """OpenAlex works whose title matches the paper's title.

    Singleton lookups by arXiv DOI are free; searches draw on a small daily budget for anonymous
    clients, so they run only for papers without an arXiv id and stop for the run at the first 429.
    """
    works = []
    if p.get("arxiv"):
        r = get(f"{OA}/doi:10.48550/arxiv.{p['arxiv']}", {})
        if r:
            works.append(r.json())
    elif _SEARCH_BUDGET["openalex"]:
        q = re.sub(r"[^A-Za-z0-9 ]+", " ", p["title"])
        try:
            r = requests.get(OA, params={"search": q, "per-page": 8}, headers=UA, timeout=40)
            if r.status_code == 429:
                _SEARCH_BUDGET["openalex"] = False
            elif r.status_code == 200:
                works += r.json().get("results", [])
        except requests.RequestException:
            pass
    t, seen, out = norm(p["title"]), set(), []
    for w in works:
        if w["id"] in seen or not _title_ok(t, w.get("display_name") or w.get("title") or ""):
            continue
        seen.add(w["id"])
        out.append(_work(w))
    return out + crossref(p)


def crossref(p: dict) -> list[dict]:
    """Published versions in Crossref (proceedings and journals with DOIs: IEEE/CVF, Springer, AAAI, ACM)."""
    r = get("https://api.crossref.org/works", {"query.bibliographic": p["title"], "rows": 5,
                                                "select": "title,container-title,type,issued,author,is-referenced-by-count"})
    if not r:
        return []
    t, out = norm(p["title"]), []
    for it in r.json().get("message", {}).get("items", []):
        if not _title_ok(t, (it.get("title") or [""])[0]) or it.get("type") == "posted-content":
            continue
        year = ((it.get("issued") or {}).get("date-parts") or [[None]])[0][0]
        a0 = (it.get("author") or [{}])[0]
        out.append({"id": "crossref", "type": it.get("type"), "year": year,
                    "sources": [c for c in it.get("container-title") or [] if c],
                    "first_author": " ".join(x for x in (a0.get("given"), a0.get("family")) if x),
                    "institutions": [], "cited_by": it.get("is-referenced-by-count") or 0})
    return out


def arxiv_meta(ids: list[str]) -> dict[str, dict]:
    out = {}
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        r = get(ARXIV, {"id_list": ",".join(chunk), "max_results": len(chunk)})
        time.sleep(3)
        if not r:
            continue
        for e in ET.fromstring(r.text).findall("a:entry", ATOM):
            aid = re.sub(r"v\d+$", "", e.findtext("a:id", "", ATOM).rsplit("/", 1)[-1])
            out[aid] = {
                "comment": (e.findtext("arxiv:comment", "", ATOM) or "").strip(),
                "journal_ref": (e.findtext("arxiv:journal_ref", "", ATOM) or "").strip(),
                "first_author": e.findtext("a:author/a:name", "", ATOM),
            }
    return out


_ACCEPT = re.compile(r"(accepted|to appear|published|camera[- ]ready|in proceedings|oral|spotlight|poster|conference)", re.I)


def from_arxiv_comment(text: str) -> tuple[str, int] | None:
    """('CVPR', 2026) from 'Accepted by CVPR 2026' style comments. Workshops are ignored, and so are
    comments that say the paper is only submitted or under review."""
    if not text or re.search(r"workshop", text, re.I):
        return None
    if re.search(r"\b(submitted|under review|in submission|under submission|rejected|withdrawn)\b", text, re.I):
        return None
    for series, (_t, aliases) in venue_table().items():
        for a in [series] + aliases:
            m = re.search(rf"\b{re.escape(a)}\b[^0-9]{{0,12}}'?((?:20)?\d{{2}})\b", text, re.I)
            if m and (_ACCEPT.search(text) or len(a) <= 7):
                y = int(m.group(1))
                return series, (y + 2000 if y < 100 else y)
    return None


def decide(p: dict, works: list[dict], ax: dict | None) -> tuple[str | None, str]:
    """A proposed venue name for a preprint/workshop paper, and the evidence."""
    oa = None
    for w in works:
        if w["type"] == "preprint":
            continue
        for s in w["sources"]:
            ser = series_of(s)
            if ser:
                oa = (ser, w["year"], s)
                break
        if oa:
            break
    cm = None
    if ax:
        cm = from_arxiv_comment(ax.get("comment", "")) or from_arxiv_comment(ax.get("journal_ref", ""))
    if oa and cm:
        if oa[0] == cm[0]:
            return f"{cm[0]} {cm[1]}", f"OpenAlex source '{oa[2]}' ({oa[1]}) and arXiv comment agree"
        return None, f"CONFLICT: OpenAlex '{oa[2]}' ({oa[1]}) vs arXiv comment {cm[0]} {cm[1]}"
    if cm:
        return f"{cm[0]} {cm[1]}", f"arXiv comment: {ax.get('comment') or ax.get('journal_ref')}"
    if oa:
        return f"{oa[0]} {oa[1]}", f"OpenAlex source '{oa[2]}' ({oa[1]})"
    return None, ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--stale-days", type=int)
    ap.add_argument("--from-cache", action="store_true", help="no network: rebuild the report (and --apply) from data/cache/openalex.json")
    args = ap.parse_args()

    files = sorted((DATA / "papers").glob("*.yaml"))
    papers = {f.stem: yaml.safe_load(f.read_text()) for f in files}
    todo = list(papers)
    if args.only:
        todo = [i for i in todo if i in args.only]
    if args.stale_days:
        cut = (date.today() - timedelta(days=args.stale_days)).isoformat()
        todo = [i for i in todo if (papers[i].get("venue_checked_on") or "") < cut]

    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    cites = json.loads(CITES.read_text()) if CITES.exists() else {}
    if args.from_cache:
        todo = [i for i in todo if i in cache]
        axm = {papers[i]["arxiv"]: cache[i].get("arxiv") for i in todo if papers[i].get("arxiv") and cache[i].get("arxiv")}
    else:
        axm = arxiv_meta([papers[i]["arxiv"] for i in todo if papers[i].get("arxiv")])

    rows, today = [], date.today().isoformat()
    for n, pid in enumerate(todo, 1):
        p = papers[pid]
        checked = today
        if args.from_cache:
            works = cache[pid].get("works") or []
            checked = cache[pid].get("checked") or today
        else:
            works = openalex(p)
            time.sleep(0.15)
        ax = axm.get(p.get("arxiv") or "")
        cache[pid] = {"checked": checked, "works": works, "arxiv": ax}
        if works:
            # OpenAlex or Crossref, whichever is higher; a count never goes down (a paper can have two records)
            cites[pid] = max([cites.get(pid) or 0] + [w["cited_by"] for w in works])
        issues = []
        if not works:
            issues.append("not found in OpenAlex")
        fa = (p["authors"] or [""])[0].split()[-1].lower()
        names = [w["first_author"] for w in works if w["first_author"]] + ([ax["first_author"]] if ax else [])
        if names and not any(fa in norm(x) for x in names):
            issues.append(f"first author '{p['authors'][0]}' vs sources {sorted(set(names))[:2]}")
        proposal, why = (None, "")
        if p["venue"]["status"] in ("preprint", "workshop"):
            proposal, why = decide(p, works, ax)
            if not proposal:
                other = sorted({s for w in works if w["type"] != "preprint" for s in w["sources"]} - {"arXiv"})
                if other:
                    issues.append(f"preprint has a published record in {other[:3]} (check by hand)")
        else:
            v = parse_venue(p["venue"]["name"])
            seen = {series_of(s) for w in works for s in w["sources"]} - {None}
            cm = from_arxiv_comment((ax or {}).get("comment", ""))
            if seen and v["series"] in venue_table() and v["series"] not in seen and not (cm and cm[0] == v["series"]):
                issues.append(f"recorded {p['venue']['name']}, sources show {sorted(seen)}")
        if proposal and proposal == p["venue"]["name"]:
            proposal = None
        rows.append((pid, p, proposal, why, issues))

        if args.apply:
            f = DATA / "papers" / f"{pid}.yaml"
            insts = sorted({i for w in works for i in w["institutions"]})
            if insts:
                p["affiliations"] = insts
            p["venue_checked_on"] = checked
            if proposal and not why.startswith("CONFLICT"):
                old = p["venue"]["name"]
                p["venue"] = {"name": proposal, "status": "journal" if parse_venue(proposal)["series"] in
                              ("TPAMI", "IJCV", "JMLR", "TMLR", "TIP", "TKDE", "PR", "NN", "VLDB") else "conference"}
                p["notes"] = ((p.get("notes") or "").rstrip() + f"\nVenue updated {checked} from '{old}': {why}.").strip()
            write_preserving(f, p)  # keeps the file's formatting for unchanged keys
        if n % 10 == 0:
            print(f"{n}/{len(todo)}", file=sys.stderr, flush=True)
            CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True) + "\n")

    CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    CITES.write_text(json.dumps(dict(sorted(cites.items())), indent=1) + "\n")

    out = [f"# Venue and metadata check, {today}\n",
           f"{len(rows)} papers checked against OpenAlex and the arXiv API.\n",
           "## Preprints and workshop papers with a published version\n"]
    out += [f"- `{pid}`: {p['venue']['name']} → **{prop}** — {why}" for pid, p, prop, why, _ in rows if prop]
    out += ["\n## Conflicts\n"] + [f"- `{pid}`: {why}" for pid, p, prop, why, _ in rows if why.startswith("CONFLICT")]
    out += ["\n## Other differences\n"] + [f"- `{pid}`: " + "; ".join(iss) for pid, p, _, _, iss in rows if iss]
    REPORT.write_text("\n".join(out) + "\n")
    print(f"report: {REPORT.relative_to(ROOT)}; {sum(1 for r in rows if r[2])} venue proposals")
    return 0


if __name__ == "__main__":
    sys.exit(main())
