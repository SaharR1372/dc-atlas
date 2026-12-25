#!/usr/bin/env python3
"""
Validate every YAML entity under data/ against its JSON Schema, then check referential
integrity and the atlas's evidence rules.

Usage:
    python scripts/validate.py            # errors fail (exit 1), warnings print
    python scripts/validate.py --strict   # warnings fail too
    python scripts/validate.py --quiet    # print counts only for warnings
"""
from __future__ import annotations

import json
import re
import sys
import warnings as _warnings
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_lib import admission, cited_as_evidence  # noqa: E402

_warnings.filterwarnings("ignore", category=DeprecationWarning, message=".*RefResolver.*")
from jsonschema import Draft202012Validator, RefResolver  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIR = ROOT / "schema"
DATA_DIR = ROOT / "data"
CACHE = DATA_DIR / "cache" / "arxiv.json"

DIRS = {
    "papers": "paper.schema.json",
    "families": "family.schema.json",
    "settings": "setting.schema.json",
    "problems": "problem.schema.json",
}

# Work under double-blind review must never appear. Distinctive title fragments live in an
# untracked file, one per line, so that the list itself does not reveal anything.
EMBARGO_FILE = ROOT / "private" / "embargo.txt"
VENUE_STALE_DAYS = 60


def embargo_fragments(path: Path = EMBARGO_FILE) -> list[str]:
    if not path.exists():
        return []
    return [l.strip().lower() for l in path.read_text().splitlines() if l.strip() and not l.startswith("#")]


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", t.lower())


def validators() -> dict[str, Draft202012Validator]:
    store = {}
    for f in SCHEMA_DIR.glob("*.schema.json"):
        s = json.loads(f.read_text())
        store[s.get("$id", f.name)] = s
        store[f.name] = s
    out = {}
    for d, fname in DIRS.items():
        resolver = RefResolver(base_uri=fname, referrer=store[fname], store=store)
        out[d] = Draft202012Validator(store[fname], resolver=resolver)
    return out


def run(data_dir: Path = DATA_DIR, root: Path = ROOT, embargo: list[str] | None = None,
        today: date | None = None) -> tuple[list[str], list[str], dict]:
    embargo = embargo_fragments() if embargo is None else embargo
    today = today or date.today()
    errors: list[str] = []
    warns: list[str] = []
    vals = validators()
    ent: dict[str, dict[str, dict]] = {d: {} for d in DIRS}
    files: dict[str, str] = {}

    for d, v in vals.items():
        for f in sorted((data_dir / d).glob("*.yaml")):
            rel = str(f.relative_to(root))
            try:
                obj = yaml.safe_load(f.read_text())
            except yaml.YAMLError as e:
                errors.append(f"{rel}: YAML parse error: {e}")
                continue
            if not isinstance(obj, dict):
                errors.append(f"{rel}: not a mapping")
                continue
            for err in v.iter_errors(obj):
                path = "/".join(str(p) for p in err.path)
                errors.append(f"{rel}: {err.message}" + (f" (at {path})" if path else ""))
            oid = obj.get("id")
            if oid and f.stem != oid:
                errors.append(f"{rel}: filename must equal id '{oid}'")
            if oid in files:
                errors.append(f"{rel}: duplicate id '{oid}' (also {files[oid]})")
            if oid:
                files[oid] = rel
                ent[d][oid] = obj

    papers, families, settings, problems = ent["papers"], ent["families"], ent["settings"], ent["problems"]
    paradigm_ids = {p["id"] for p in yaml.safe_load((data_dir / "paradigms.yaml").read_text())}
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}

    def need(kind: dict, ref: str, where: str, what: str) -> None:
        if ref not in kind:
            errors.append(f"{where}: unknown {what} '{ref}'")

    # ---- papers ----
    arxiv_seen: dict[str, str] = {}
    for pid, p in papers.items():
        where = files[pid]
        for fam in p.get("families", []):
            need(families, fam, where, "family")
        for b in p.get("builds_on", []):
            need(papers, b, where, "paper in builds_on")
        st = p.get("status", {})
        if p.get("explained") and st.get("depth") != "full-text":
            errors.append(f"{where}: 'explained' requires status.depth: full-text")
        if p.get("abstract") and not p.get("arxiv"):
            errors.append(f"{where}: verbatim abstracts may only come from arXiv (CC0)")
        if not st.get("verified"):
            warns.append(f"{where}: not verified against a primary source")
        fams = p.get("families", [])
        if p.get("kind") == "method" and not fams:
            warns.append(f"{where}: method paper with no family")
        elif p.get("kind") == "method" and all(families.get(f, {}).get("paradigm") == "orthogonal" for f in fams) \
                and not any(families.get(g, {}).get("paradigm") != "orthogonal"
                            for b in p.get("builds_on", []) for g in (papers.get(b) or {}).get("families", [])):
            # A plug-in for several host methods may list only design-choice families, if its builds_on names a host.
            warns.append(f"{where}: method paper with only design-choice families (add the paradigm family it uses)")
        for s_ in p.get("studies", []):
            need(families, s_, where, "family in studies")
        if p.get("kind") == "method":
            allowed = set().union(*[set(families.get(f, {}).get("regimes") or []) for f in fams]) if fams else set()
            rg = (p.get("facets") or {}).get("regime")
            if rg and allowed and rg not in allowed:
                warns.append(f"{where}: regime '{rg}' is not one of its families' regimes {sorted(allowed)}")
        if st.get("depth") == "metadata":
            warns.append(f"{where}: metadata-only paper (hidden from the site until a source is read)")
        if p["venue"]["status"] == "preprint":
            chk = p.get("venue_checked_on")
            if not chk or chk < (today - timedelta(days=VENUE_STALE_DAYS)).isoformat():
                warns.append(f"{where}: preprint venue not re-checked in {VENUE_STALE_DAYS} days (scripts/check_venues.py)")
        if any(frag in p["title"].lower() or (norm_title(frag) and norm_title(frag) in norm_title(p["title"])) for frag in embargo):
            errors.append(f"{where}: embargoed work under double-blind review")
        ax = p.get("arxiv")
        if ax:
            if ax in arxiv_seen:
                errors.append(f"{where}: arXiv {ax} already used by {arxiv_seen[ax]}")
            arxiv_seen[ax] = where
            c = cache.get(ax)
            if c is None:
                warns.append(f"{where}: arXiv {ax} not in cache (run scripts/fetch_arxiv.py --from-papers)")
            else:
                a, b = norm_title(c["title"]), norm_title(p["title"])
                if a != b and not (a.startswith(b) or b.startswith(a)):
                    errors.append(f"{where}: title does not match arXiv {ax}: '{c['title']}'")
                if p.get("abstract") and norm_title(p["abstract"]) != norm_title(c["abstract"]):
                    errors.append(f"{where}: abstract differs from the fetched arXiv abstract")
        if p.get("tier") in ("landmark", "core") and not p.get("explained") and p.get("kind") != "survey":
            warns.append(f"{where}: {p['tier']} paper without an 'explained' block")

    shorts = Counter((p.get("short") or "").lower() for p in papers.values() if p.get("short"))
    for pid, p in papers.items():
        if p.get("short") and shorts[p["short"].lower()] > 1 and not p.get("short_disambiguation"):
            warns.append(f"{files[pid]}: short name '{p['short']}' is shared; add short_disambiguation")

    # ---- families ----
    fam_members = Counter(f for p in papers.values() for f in p.get("families", []))
    for fid, f in families.items():
        where = files[fid]
        if f["paradigm"] not in paradigm_ids:
            errors.append(f"{where}: unknown paradigm '{f['paradigm']}'")
        for s in f.get("arc", []):
            need(papers, s["paper"], where, "paper in arc")
            sp = papers.get(s["paper"]) or {}
            if s["paper"] in papers and fid not in sp.get("families", []) + (sp.get("studies") or []):
                errors.append(f"{where}: arc paper '{s['paper']}' lists family '{fid}' in neither families nor studies")
        for br in f.get("branches", []):
            for bp in br.get("papers", []):
                need(papers, bp, where, f"paper in branch {br['id']}")
        for c in f.get("competes_with", []):
            need(families, c, where, "family in competes_with")
        for pr in f.get("open_problems", []):
            need(problems, pr, where, "problem")
        if f.get("explanation") and not (root / f["explanation"]).exists():
            errors.append(f"{where}: explanation file {f['explanation']} missing")
        if fam_members[fid] < 3:
            warns.append(f"{where}: only {fam_members[fid]} papers — coverage gap or family too narrow?")

    # ---- settings ----
    for sid, s in settings.items():
        for kp in s.get("key_papers", []):
            need(papers, kp, files[sid], "key paper")
        if s.get("explanation") and not (root / s["explanation"]).exists():
            errors.append(f"{files[sid]}: explanation file {s['explanation']} missing")

    # ---- problems ----
    for prid, pr in problems.items():
        for e in pr.get("evidence", []):
            need(papers, e["paper"], files[prid], "paper in evidence")
        for a in pr.get("attacked_by", []):
            need(papers, a, files[prid], "paper in attacked_by")

    evidence = cited_as_evidence(families, settings, problems)
    shown = {pid for pid, p in papers.items() if admission(p, evidence, today, data_dir)[0]}
    stats = {k: len(v) for k, v in ent.items()}
    stats["papers_shown"] = len(shown)
    return errors, warns, stats


def main() -> int:
    strict = "--strict" in sys.argv
    quiet = "--quiet" in sys.argv
    errors, warns, stats = run()
    for e in errors:
        print(f"ERROR {e}")
    if quiet:
        kinds = Counter(re.sub(r"^data/\S+: ", "", w).split(" '")[0].split(" — ")[0][:60] for w in warns)
        for k, n in kinds.most_common():
            print(f"WARN x{n}: {k}")
    else:
        for w in warns:
            print(f"WARN  {w}")
    print(f"\n{stats} · {len(errors)} errors · {len(warns)} warnings")
    return 1 if errors or (strict and warns) else 0


if __name__ == "__main__":
    sys.exit(main())
