#!/usr/bin/env python3
"""
Resolve a held candidate of the weekly pipeline by hand.

    python scripts/publish_held.py --list
    python scripts/publish_held.py <arxiv-id> edits.json      # publish the last draft with edits
    python scripts/publish_held.py --reject <arxiv-id> --reason "why"

edits.json: {"reason": "what was fixed and why",
             "edits": [{"field": "summary", "old": "exact text", "new": "replacement"},
                       {"field": "explained.limitations", "old": "...", "new": "..."},
                       {"field": "families", "new": [{"value": "trajectory-matching", "quote": "..."}]}]}

A text edit's `old` must occur exactly once in its field; a list field is replaced whole. The edited
draft must still pass the quote check, the entry is built exactly as the pipeline builds it (tier at
most notable, abstract verbatim from arXiv), and it is kept only if the validator reports no new
error. The edits and the reason are appended to the candidate's curation log, and the entry's notes
say that a person resolved it after the reviewers.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline import atlas, config, curate, store  # noqa: E402


def last_draft(log: dict) -> dict:
    drafts = [r["output"] for r in log["rounds"] if r["step"].startswith("writer")]
    if not drafts:
        raise SystemExit("no writer draft in the curation log")
    return json.loads(json.dumps(drafts[-1]))


def apply(draft: dict, edits: list[dict]) -> dict:
    for e in edits:
        *path, key = e["field"].split(".")
        obj = draft
        for p in path:
            obj = obj[p]
        cur = obj.get(key)
        if isinstance(cur, list) or "old" not in e:
            obj[key] = e["new"]
            continue
        if cur.count(e["old"]) != 1:
            raise ValueError(f"{e['field']}: old text must occur exactly once: {e['old'][:80]!r}")
        obj[key] = cur.replace(e["old"], e["new"])
    return draft


def publish(cid: str, spec: dict) -> str:
    item = json.loads(store.queue_path(cid).read_text())
    log = store.read_log(cid) or {}
    draft = apply(last_draft(log), spec["edits"])
    draft["decision"] = "include"
    depth = log.get("depth", "abstract")
    meta = item["meta"]
    reviewers = curate.reviewers_of(log)
    fams = set(atlas.families())
    entry = curate.build_entry(item, draft, depth, reviewers, atlas.known_index()["ids"], atlas.papers(), fams,
                               note_extra=" Held by the reviewers, then resolved by hand.")
    baseline = curate.validation_errors()
    ok, why = curate.publish(entry, {**meta, "arxiv": item["arxiv"]}, baseline)
    if not ok:
        raise SystemExit(f"entry failed validation and was not kept: {why}")
    curate.record_update(entry["id"], reviewers + ["curator (resolved a hold)"])
    log.setdefault("rounds", []).append({"step": "curator-resolve", "output": spec,
                                         "on": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    log.update(outcome="published", reason="held; resolved by hand: " + spec.get("reason", ""), paper_id=entry["id"])
    store.write_log(cid, log)
    store.remove_item(cid)
    return entry["id"]


def check_quotes(cid: str, draft: dict) -> None:
    """Quotes are re-checked against the abstract/title at least (the full text is not cached)."""
    item = json.loads(store.queue_path(cid).read_text())
    hay = f"{item['meta']['title']}\n{item['meta'].get('abstract', '')}"
    from pipeline import sources
    log = store.read_log(cid) or {}
    if log.get("depth") == "full-text":
        hay += "\n" + sources.fetch(item["arxiv"], item["meta"].get("abstract", "")).text
    fails = curate.quote_failures(draft, hay)
    if fails:
        raise SystemExit("quotes not found in the paper text: " + json.dumps(fails, indent=1, ensure_ascii=False))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("candidate", nargs="?")
    ap.add_argument("edits", nargs="?", type=Path)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--reject")
    ap.add_argument("--reason", default="")
    args = ap.parse_args()

    if args.list:
        for i in store.queue_items():
            c = i.get("curation") or {}
            if c.get("status") == "held":
                wait = "waiting for the curator" if c.get("waiting_for_curator") else "retry due next week"
                print(f"{i['id']}  [{wait}, held {c.get('on')}]  {i['meta']['title'][:70]}\n    {c.get('reason', '')[:300]}")
        return 0
    if args.reject:
        item = json.loads(store.queue_path(args.reject).read_text())
        rid = curate.record_rejection(item, "curator", args.reason or "rejected by hand", atlas.known_index()["ids"])
        state = store.load_state()
        state.setdefault("rejected", []).append(item["arxiv"])
        store.save_state(state)
        store.remove_item(args.reject)
        print(f"rejected -> data/rejected/{rid}.yaml")
        return 0
    if not (args.candidate and args.edits):
        ap.error("give a candidate and an edits file, or --list / --reject")
    spec = json.loads(args.edits.read_text())
    log = store.read_log(args.candidate) or {}
    check_quotes(args.candidate, apply(last_draft(log), spec["edits"]))
    print(publish(args.candidate, spec))
    return 0


if __name__ == "__main__":
    sys.exit(main())
