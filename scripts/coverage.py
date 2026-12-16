#!/usr/bin/env python3
"""
List papers in the harvested Awesome-Dataset-Distillation candidates (and optional recon JSONL
files) that are not yet in data/papers/ or data/rejected/ (or local drafts).

Usage:
    python scripts/coverage.py                 # plain list
    python scripts/coverage.py --markdown      # issue-ready Markdown (used by .github/workflows/coverage.yml)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", t.lower())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--jsonl", type=Path, action="append", default=[])
    args = ap.parse_args()

    known_arxiv, known_titles = set(), set()
    for d in ("papers", "rejected", "drafts", "drafts/rejected"):
        for f in (ROOT / "data" / d).glob("*.yaml"):
            p = yaml.safe_load(f.read_text()) or {}
            if p.get("arxiv"):
                known_arxiv.add(p["arxiv"])
            if p.get("title"):
                known_titles.add(norm(p["title"]))

    cands = json.loads((ROOT / "data/cache/awesome-candidates.json").read_text())
    for j in args.jsonl:
        cands += [json.loads(l) for l in j.read_text().splitlines() if l.strip()]

    missing = [c for c in cands
               if not (c.get("arxiv") and c["arxiv"] in known_arxiv) and norm(c["title"]) not in known_titles]
    if args.markdown:
        print(f"{len(missing)} papers are listed in Awesome Dataset Distillation but not catalogued.\n")
        print("Run `scripts/fetch_arxiv.py --from-candidates` and `scripts/triage.py`, then classify per "
              "`docs/classification-guide.md`.\n")
    for c in missing:
        where = ", ".join(c.get("sections", [])) or c.get("topic", "")
        link = f"https://arxiv.org/abs/{c['arxiv']}" if c.get("arxiv") else c.get("url", "")
        print(f"- [{c['title']}]({link}) — {c.get('venue_listed') or c.get('venue', '')} · {where}")
    if not args.markdown:
        print(f"\n{len(missing)} missing", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
