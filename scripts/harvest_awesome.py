#!/usr/bin/env python3
"""
Parse the community-maintained Awesome-Dataset-Distillation README into structured
candidate records, so coverage can be checked mechanically instead of by memory.

This is a discovery tool, not a source of truth (D004): a record produced here is a
*candidate*. It becomes an atlas entry only after its metadata is fetched from the
primary source (scripts/fetch_arxiv.py) and it is classified by a person or model.

Re-running it later and diffing against data/papers/ is how the atlas finds papers
it has not yet catalogued (see scripts/coverage.py).

Usage:
    python scripts/harvest_awesome.py                      # fetch README, write data/cache/awesome-candidates.json
    python scripts/harvest_awesome.py --readme PATH        # parse a local copy instead
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
README_URL = "https://raw.githubusercontent.com/Guang000/Awesome-Dataset-Distillation/main/README.md"
OUT = ROOT / "data" / "cache" / "awesome-candidates.json"

# Sections that list the same papers again, or are not papers.
SKIP_SECTIONS = {"Latest Updates", "Contents", "Media Coverage", "Citing Awesome Dataset Distillation",
                 "Acknowledgments"}

ITEM = re.compile(r"^\+\s*\[(?P<title>.+?)\]\((?P<url>[^)]+)\)\s*\((?P<meta>[^)]*)\)(?P<rest>.*)$")
ARXIV = re.compile(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})")
CODE = re.compile(r"\[:octocat:\]\(([^)]+)\)")
PROJECT = re.compile(r"\[:globe_with_meridians:\]\(([^)]+)\)")
YEAR = re.compile(r"(19|20)\d{2}")


def parse(text: str) -> list[dict]:
    records: list[dict] = []
    h2 = h3 = h4 = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            h2, h3, h4 = line[3:].strip(), None, None
            continue
        if line.startswith("### "):
            h3, h4 = line[4:].strip(), None
            continue
        if line.startswith("#### "):
            h4 = line[5:].strip()
            continue
        if h2 in SKIP_SECTIONS or not line.startswith("+"):
            continue
        m = ITEM.match(line)
        if not m:
            continue
        meta = m.group("meta")
        # "(First Author & Second et al., VENUE YEAR)" -> authors part, venue part
        authors, _, venue = meta.rpartition(",")
        if not authors:
            authors, venue = meta, ""
        url = m.group("url").strip()
        arx = ARXIV.search(url)
        year = YEAR.search(venue or meta)
        code = CODE.search(m.group("rest"))
        proj = PROJECT.search(m.group("rest"))
        records.append({
            "title": m.group("title").strip(),
            "url": url,
            "arxiv": arx.group(1) if arx else None,
            "authors_listed": authors.strip(),
            "venue_listed": venue.strip(),
            "year_listed": int(year.group(0)) if year else None,
            "code": code.group(1) if code else None,
            "project": proj.group(1) if proj else None,
            "section": " / ".join(s for s in (h2, h3, h4) if s),
        })
    return records


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--readme", type=Path)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    text = args.readme.read_text() if args.readme else requests.get(README_URL, timeout=60).text
    recs = parse(text)

    # One paper can sit under several headings (e.g. Privacy and Medical). Keep one record,
    # remember every section it was listed under.
    merged: dict[str, dict] = {}
    for r in recs:
        key = r["arxiv"] or r["url"]
        if key in merged:
            merged[key]["sections"].append(r["section"])
        else:
            r["sections"] = [r.pop("section")]
            merged[key] = r
    out = list(merged.values())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    n_arx = sum(1 for r in out if r["arxiv"])
    print(f"{len(recs)} list items -> {len(out)} unique papers ({n_arx} with arXiv ids) -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
