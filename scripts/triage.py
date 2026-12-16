#!/usr/bin/env python3
"""
Turn harvested candidates into *draft* paper YAML files under data/drafts/, pre-filled with
metadata fetched from arXiv and a first-guess classification derived from where the Awesome list
filed the paper.

The guess is only a starting point: the list's headings mix objectives, representations, label
handling and data types (docs/taxonomy.md), so every draft must be reviewed — family, settings,
facets, tier, and the summary — before it is promoted to data/papers/. Drafts carry
`status.verified: true` only when the arXiv title matched; non-arXiv entries stay unverified until
their proceedings page is fetched.

Usage:
    python scripts/triage.py                  # all candidates not already in data/papers
    python scripts/triage.py --jsonl FILE     # candidates from a recon JSONL file instead
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CANDS = ROOT / "data" / "cache" / "awesome-candidates.json"
CACHE = ROOT / "data" / "cache" / "arxiv.json"
PAPERS = ROOT / "data" / "papers"
DRAFTS = ROOT / "data" / "drafts"

# Awesome-list heading -> (settings, families, kind). First match wins; headings are matched on the
# most specific component.
SECTION_MAP = [
    ("Early Work", (["image-classification"], [], "analysis-theory")),
    ("Gradient/Trajectory Matching", (["image-classification"], ["trajectory-matching"], "method")),
    ("Distribution/Feature Matching", (["image-classification"], ["distribution-matching"], "method")),
    ("Kernel-Based", (["image-classification"], ["kernel-closed-form"], "method")),
    ("Distilled Dataset Parametrization", (["image-classification"], ["parameterization"], "method")),
    ("Generative Distillation / GAN", (["image-classification"], ["generative-latent-optimization"], "method")),
    ("Generative Distillation / Diffusion", (["image-classification"], ["diffusion-guided-synthesis"], "method")),
    ("Generative Distillation / VAR", (["image-classification"], ["autoregressive-flow-synthesis"], "method")),
    ("Generative Distillation / Flow", (["image-classification"], ["autoregressive-flow-synthesis"], "method")),
    ("Better Optimization", (["image-classification"], ["optimization-recipes"], "method")),
    ("Better Understanding", (["image-classification"], [], "analysis-theory")),
    ("Label Distillation", (["image-classification"], ["label-distillation"], "method")),
    ("Dataset Quantization", (["image-classification"], ["dataset-quantization"], "method")),
    ("Decoupled Distillation", (["image-classification"], ["decoupled-synthesis"], "method")),
    ("Multimodal Distillation", (["vision-language"], [], "method")),
    ("Self-Supervised Distillation", (["self-supervised"], [], "method")),
    ("Benchmark", (["image-classification"], [], "evaluation-benchmark")),
    ("Survey", (["image-classification"], [], "survey")),
    ("Continual Learning", (["image-classification"], [], "application")),
    ("Privacy", (["image-classification"], [], "trustworthy")),
    ("Medical", (["image-classification"], [], "application")),
    ("Federated Learning", (["image-classification"], [], "application")),
    ("Graph Neural Network", (["graph"], [], "method")),
    ("Neural Architecture Search", (["image-classification"], [], "application")),
    ("Fashion, Art, and Design", (["image-classification"], [], "application")),
    ("Recommender Systems", (["other-data"], [], "method")),
    ("Blackbox Optimization", (["other-data"], [], "application")),
    ("Robustness", (["image-classification"], [], "trustworthy")),
    ("Fairness", (["image-classification"], [], "trustworthy")),
    ("Text", (["text"], [], "method")),
    ("Video", (["video"], [], "method")),
    ("Tabular", (["other-data"], [], "method")),
    ("Retrieval", (["image-classification"], [], "application")),
    ("Domain Adaptation", (["image-classification"], [], "application")),
    ("Super Resolution", (["dense-prediction"], [], "method")),
    ("Time Series", (["time-series"], [], "method")),
    ("Speech", (["other-data"], [], "method")),
    ("Machine Unlearning", (["image-classification"], [], "application")),
    ("Reinforcement Learning", (["other-data"], [], "method")),
    ("Long-Tail", (["image-classification"], [], "method")),
    ("Learning with Noisy Labels", (["image-classification"], [], "trustworthy")),
    ("Object Detection", (["dense-prediction"], [], "method")),
    ("Point Cloud", (["other-data"], [], "method")),
    ("Universal Distillation", (["image-classification"], ["diffusion-guided-synthesis"], "method")),
    ("Spiking Neural Network", (["other-data"], [], "method")),
    ("EEG", (["other-data"], [], "method")),
    ("Finance", (["other-data"], [], "application")),
    ("Music", (["other-data"], [], "application")),
    ("Remote Sensing", (["image-classification"], ["diffusion-guided-synthesis"], "application")),
    ("Deraining", (["dense-prediction"], [], "method")),
    ("Fine-grained", (["image-classification"], [], "method")),
    ("Test-Time Adaptation", (["image-classification"], [], "application")),
    ("Semantic Segmentation", (["dense-prediction"], [], "method")),
    ("Main", (["image-classification"], ["meta-learning-bptt"], "method")),
]

VENUE_STATUS = [
    (re.compile(r"workshop", re.I), "workshop"),
    (re.compile(r"\b(TPAMI|TMLR|TIP|TKDE|PR|NN|CMPB|IJCV|JMLR|TNNLS|Neural Networks|VLDB)\b"), "journal"),
    (re.compile(r"\b(CVPR|ICCV|ECCV|NeurIPS|ICML|ICLR|AAAI|IJCAI|WACV|KDD|WWW|NAACL|ACL|EMNLP|MM|AISTATS|"
                r"NDSS|ICDM|ICME|ICASSP|ICIP|MICCAI|Interspeech|IJCNN|ECAI|RecSys|DASFAA|ICDE|AIST|ICC|"
                r"Bioimaging|ICAIFW|SIGIR|CIKM|BMVC|ACCV)\b"), "conference"),
]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def short_name(title: str) -> str | None:
    m = re.match(r"^([A-Za-z0-9\-\^+²³]{2,14}(?:\s?[+²³]|\s?v\d)?)\s*:", title)
    return m.group(1).strip() if m else None


def classify(sections: list[str]) -> tuple[list[str], list[str], str]:
    for key, val in SECTION_MAP:
        for s in sections:
            if key in s:
                return val
    return (["image-classification"], [], "method")


def venue_of(listed: str, year: int | None) -> dict:
    name = listed.strip() or (f"arXiv {year}" if year else "preprint")
    if re.fullmatch(r"(19|20)\d{2}", name) or name.lower().startswith("arxiv"):
        return {"name": f"arXiv {year}" if year else "preprint", "status": "preprint"}
    for rx, status in VENUE_STATUS:
        if rx.search(name):
            return {"name": name, "status": status}
    return {"name": name, "status": "preprint"}


def make_id(title: str, year: int | None, taken: set[str]) -> str:
    base = short_name(title) or " ".join(re.findall(r"[A-Za-z0-9]+", title)[:4])
    pid = f"{slug(base)}-{year or 'nd'}"
    k, out = 2, pid
    while out in taken:
        out, k = f"{pid}-{k}", k + 1
    taken.add(out)
    return out


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", t.lower())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jsonl", type=Path)
    args = ap.parse_args()

    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    overrides = yaml.safe_load((ROOT / "data" / "id_overrides.yaml").read_text())
    existing = []
    for f in PAPERS.glob("*.yaml"):
        try:
            existing.append(yaml.safe_load(f.read_text()) or {})
        except yaml.YAMLError:
            # Another writer may be mid-edit; validate.py reports genuinely broken files.
            print(f"  skipping unparsable {f.name}", file=sys.stderr)
    existing = [p for p in existing if p.get("id")]
    have_arxiv = {p.get("arxiv") for p in existing if p.get("arxiv")}
    have_titles = {norm(p["title"]) for p in existing}
    taken = {p["id"] for p in existing} | {f.stem for f in DRAFTS.glob("*.yaml")}

    if args.jsonl:
        cands = []
        for line in args.jsonl.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                cands.append({"title": r["title"], "url": r.get("url"), "arxiv": r.get("arxiv"),
                              "authors_listed": ", ".join(r.get("authors", [])), "venue_listed": r.get("venue", ""),
                              "year_listed": r.get("year"), "code": r.get("code"), "project": None,
                              "sections": [f"recon:{r.get('topic', '')}"]})
    else:
        cands = json.loads(CANDS.read_text())

    DRAFTS.mkdir(parents=True, exist_ok=True)
    written = mismatched = 0
    for c in cands:
        if (c.get("arxiv") and c["arxiv"] in have_arxiv) or norm(c["title"]) in have_titles:
            continue
        meta = cache.get(c.get("arxiv") or "")
        title_ok = bool(meta) and (norm(meta["title"]) == norm(c["title"])
                                   or norm(meta["title"]).startswith(norm(c["title"])[:40]))
        if meta and not title_ok:
            mismatched += 1
        year = c.get("year_listed") or (int(meta["published"][:4]) if meta else None)
        settings, families, kind = classify(c["sections"])
        ov = overrides["arxiv"].get(c.get("arxiv") or "") or next(
            (v for frag, v in overrides["url"].items() if frag in (c.get("url") or "")), None)
        if ov:
            pid = ov[0]
            taken.add(pid)
        else:
            pid = make_id(meta["title"] if meta else c["title"], year, taken)
        doc = {
            "id": pid,
            "type": "paper",
            "title": meta["title"] if meta else c["title"],
            "short": ov[1] if ov else short_name(meta["title"] if meta else c["title"]),
            "arxiv": c.get("arxiv") if meta else None,
            "url": None if meta else c.get("url"),
            "date": meta["published"] if meta else f"{year}-01",
            "venue": venue_of(c.get("venue_listed", ""), year),
            "authors": meta["authors"] if meta else [a.strip() for a in re.split(r"&|,", c["authors_listed"].replace(" et al.", "")) if a.strip()],
            "kind": kind,
            "settings": settings,
            "families": families,
            "tier": "catalogued",
            "links": {"code": c.get("code"), "project": c.get("project")},
            "status": {
                "verified": bool(title_ok),
                "verified_on": meta["fetched_on"] if title_ok else None,
                "source": "arxiv-api" if title_ok else "other",
                "depth": "abstract" if title_ok else "metadata",
            },
            "summary": "TODO",
            "abstract": meta["abstract"] if title_ok else None,
            "awesome_sections": c["sections"],
            "notes": "" if title_ok or not meta else f"TITLE MISMATCH with arXiv: {meta['title']}",
        }
        if doc["short"] is None:
            del doc["short"]
        (DRAFTS / f"{pid}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100))
        written += 1
    print(f"wrote {written} drafts to {DRAFTS.relative_to(ROOT)} ({mismatched} arXiv title mismatches to check)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
