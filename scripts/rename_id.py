#!/usr/bin/env python3
"""
Rename paper ids everywhere and keep the old URLs working.

Rewrites: the paper file and its `id`; every reference in data/ (builds_on, families arcs and
branches, settings key_papers, problems evidence/attacked_by, studies); /papers/<id> links in
content/ and site/src/; data/citations.json and data/cache/openalex.json keys; data/id_overrides.yaml.
Records each rename in data/redirects.yaml, from which the site builds a redirect page per old id.

Usage:
    python scripts/rename_id.py OLD NEW [OLD NEW ...]
    python scripts/rename_id.py --file renames.tsv      # lines: OLD<TAB>NEW
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TEXT_GLOBS = [("data", "**/*.yaml"), ("content", "**/*.mdx"), ("site/src", "**/*.astro"), ("site/src", "**/*.ts")]


def rename_all(pairs: list[tuple[str, str]]) -> None:
    papers = {f.stem for f in (DATA / "papers").glob("*.yaml")}
    for old, new in pairs:
        if old not in papers:
            sys.exit(f"unknown paper id: {old}")
        if new in papers or not ID_RE.match(new):
            sys.exit(f"bad or taken new id: {new}")
        papers.discard(old)
        papers.add(new)

    mapping = dict(pairs)
    # Whole-token replacement: an id is delimited by anything that cannot be part of an id.
    pat = re.compile(r"(?<![a-z0-9-])(" + "|".join(re.escape(o) for o in mapping) + r")(?![a-z0-9-])")

    for base, glob in TEXT_GLOBS:
        for f in (ROOT / base).glob(glob):
            if "cache" in f.parts or f.name == "redirects.yaml":
                continue
            t = f.read_text()
            if base != "data" or f.parent.name != "papers":
                # In prose and code, only rewrite paper links and quoted ids, never ordinary words.
                n = re.sub(r"(/papers/)(" + "|".join(re.escape(o) for o in mapping) + r")(?![a-z0-9-])",
                           lambda m: m.group(1) + mapping[m.group(2)], t)
                if base == "data":
                    n = pat.sub(lambda m: mapping[m.group(1)], n)
            else:
                n = pat.sub(lambda m: mapping[m.group(1)], t)
            if n != t:
                f.write_text(n)

    for old, new in pairs:
        src, dst = DATA / "papers" / f"{old}.yaml", DATA / "papers" / f"{new}.yaml"
        src.rename(dst)

    for path in (DATA / "citations.json", DATA / "cache" / "openalex.json"):
        if path.exists():
            d = json.loads(path.read_text())
            d = {mapping.get(k, k): v for k, v in d.items()}
            path.write_text(json.dumps(dict(sorted(d.items())), indent=1, ensure_ascii=False) + "\n")

    red = DATA / "redirects.yaml"
    cur = yaml.safe_load(red.read_text()) if red.exists() else {}
    cur = cur or {}
    # Chains: anything that pointed at an old id now points at its new id.
    cur = {k: mapping.get(v, v) for k, v in cur.items()}
    cur.update(mapping)
    red.write_text("# Old paper ids -> current ids. Written by scripts/rename_id.py; the site serves a redirect\n"
                   "# page at /papers/<old>/ for each entry.\n" + yaml.safe_dump(dict(sorted(cur.items())), sort_keys=False))
    print(f"renamed {len(pairs)} ids")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pairs", nargs="*")
    ap.add_argument("--file", type=Path)
    a = ap.parse_args()
    pairs = list(zip(a.pairs[::2], a.pairs[1::2]))
    if a.file:
        pairs += [tuple(l.split("\t")[:2]) for l in a.file.read_text().splitlines() if l.strip() and not l.startswith("#")]
    if not pairs:
        ap.error("nothing to rename")
    rename_all([(o.strip(), n.strip()) for o, n in pairs])
    return 0


if __name__ == "__main__":
    sys.exit(main())
