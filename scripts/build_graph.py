#!/usr/bin/env python3
"""
Compile data/**/*.yaml into one JSON document the site imports at build time
(site/src/data/atlas.json) and publishes for download (site/public/atlas.json).

Does not validate — run scripts/validate.py first.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_lib import admission, cited_as_evidence, venue_tier  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "site" / "src" / "data" / "atlas.json"
PUBLIC = ROOT / "site" / "public" / "atlas.json"


def load_dir(name: str) -> list[dict]:
    out = []
    for f in sorted((DATA / name).glob("*.yaml")):
        try:
            out.append(yaml.safe_load(f.read_text()))
        except yaml.YAMLError as e:
            # validate.py (run first in CI) fails on this; locally, keep building around a file mid-edit.
            print(f"WARN skipping unparsable {f.relative_to(ROOT)}: {str(e).splitlines()[0]}", file=sys.stderr)
    return [d for d in out if isinstance(d, dict) and d.get("id")]


def read_side_file(name: str) -> dict:
    """{paper id: value} from an optional JSON file in data/ (a mapping, or a list of {id, ...})."""
    f = DATA / name
    if not f.exists():
        return {}
    try:
        doc = json.loads(f.read_text())
    except (json.JSONDecodeError, OSError) as e:
        # Another process may be rewriting the file; build without it rather than fail.
        print(f"WARN ignoring unreadable {f.relative_to(ROOT)}: {e}", file=sys.stderr)
        return {}
    if isinstance(doc, dict) and isinstance(doc.get("papers"), (dict, list)):
        doc = doc["papers"]
    if isinstance(doc, list):
        return {d["id"]: d for d in doc if isinstance(d, dict) and d.get("id")}
    return doc if isinstance(doc, dict) else {}


def side_value(v, keys: tuple[str, ...], cast):
    """A bare value, or the first of `keys` in a dict value; None when absent or malformed."""
    if isinstance(v, dict):
        v = next((v[k] for k in keys if v.get(k) is not None), None)
    if v is None or isinstance(v, bool):
        return None
    try:
        return cast(v)
    except (TypeError, ValueError):
        return None


def main() -> int:
    papers = load_dir("papers")
    families = sorted(load_dir("families"), key=lambda f: (f.get("order", 99), f["id"]))
    settings = sorted(load_dir("settings"), key=lambda s: (s.get("order", 99), s["id"]))
    problems = load_dir("problems")
    paradigms = yaml.safe_load((DATA / "paradigms.yaml").read_text())
    papers.sort(key=lambda p: (str(p.get("date", "")), p["id"]), reverse=True)

    # Admission rule (DECISIONS D013): papers that fail it stay in data/ but get no page.
    evidence = cited_as_evidence({f["id"]: f for f in families}, {s["id"]: s for s in settings},
                                 {p["id"]: p for p in problems})
    shown, watchlist = [], 0
    for p in papers:
        ok, reason = admission(p, evidence)
        if ok:
            p["venue_tier"] = venue_tier(p["venue"])
            p["admitted_because"] = reason
            for k in ("notes", "admit", "admit_reason", "venue_checked_on"):
                p.pop(k, None)
            shown.append(p)
        else:
            watchlist += 1
    ids = {p["id"] for p in shown}
    # Citation counts (data/citations.json, from OpenAlex) only choose which star the home-page
    # sky map names in each family; they never rank or filter content. Missing entries stay null.
    cites = read_side_file("citations.json")
    # Day each paper entered the atlas (data/updates.json, written by the pipeline when present);
    # the RSS feed prefers it over the paper's own date.
    added = read_side_file("updates.json")
    for p in shown:
        p["builds_on"] = [b for b in p.get("builds_on") or [] if b in ids]
        p["studies"] = p.get("studies") or []
        p["citations"] = side_value(cites.get(p["id"]), ("count", "citations", "cited_by_count"), int)
        p["added_on"] = side_value(added.get(p["id"]), ("added_on", "date"), str)
    papers = shown

    stats = {
        "papers": len(papers),
        "watchlist": watchlist,
        "verified": sum(1 for p in papers if p.get("status", {}).get("verified")),
        "full_text": sum(1 for p in papers if p.get("status", {}).get("depth") == "full-text"),
        "families": len(families),
        "settings": len(settings),
        "problems": len(problems),
        "newest_paper": max((str(p.get("date", "")) for p in papers), default=None),
        "by_year": dict(sorted(Counter(str(p.get("date", ""))[:4] for p in papers).items())),
        "built_on": date.today().isoformat(),
    }
    doc = {
        "generated_from": "data/",
        "stats": stats,
        "paradigms": paradigms,
        "settings": settings,
        "families": families,
        "problems": problems,
        "papers": papers,
    }
    payload = json.dumps(doc, indent=1, ensure_ascii=False, default=str) + "\n"
    for out in (OUT, PUBLIC):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload)

    # Shields.io endpoint badges used by the README.
    badges = ROOT / "site" / "public" / "badges"
    badges.mkdir(parents=True, exist_ok=True)
    (badges / "papers.json").write_text(json.dumps(
        {"schemaVersion": 1, "label": "papers", "message": str(stats["papers"]), "color": "3d5a99"}))
    (badges / "updated.json").write_text(json.dumps(
        {"schemaVersion": 1, "label": "updated", "message": f"weekly · {stats['built_on']}", "color": "2f8f83"}))

    # Old paper ids (scripts/rename_id.py) -> redirect pages, read by site/astro.config.mjs.
    red = DATA / "redirects.yaml"
    shown_ids = {p["id"] for p in papers}
    redirects = {}
    if red.exists():
        for old, new in (yaml.safe_load(red.read_text()) or {}).items():
            if new in shown_ids:
                redirects[f"/papers/{old}"] = f"/papers/{new}"
    (OUT.parent / "redirects.json").write_text(json.dumps(redirects, indent=1) + "\n")
    print(f"Wrote {OUT.relative_to(ROOT)} and {PUBLIC.relative_to(ROOT)}: "
          f"{stats['papers']} papers, {stats['families']} families, {stats['settings']} settings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
