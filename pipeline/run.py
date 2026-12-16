"""
Weekly update orchestrator: discover -> filter/score -> queue or watchlist -> curate.

    python -m pipeline.run --dry-run          # discovery + scoring; prints what would be curated.
                                              # Reads arXiv / OpenAlex / GitHub; writes nothing;
                                              # makes no model calls.
    python -m pipeline.run                    # discovery and queue update only
    python -m pipeline.run --curate           # ... then curate up to MAX_PER_RUN candidates
    python -m pipeline.run --days 30          # force the window (default: since the last run, 7-120 days)
    python -m pipeline.run --no-awesome --no-openalex
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone

from . import atlas, config, curate, discover, sources, store
from .score import assess


def recheck_watchlist(watch: dict, atlas_papers: dict, today: date, dry_run: bool) -> list[tuple[dict, dict]]:
    """Re-score stale watchlist candidates with fresh arXiv / OpenAlex data; return the ones that now
    meet the admission signals (published at a tier A/B venue, or a strong organization appeared)."""
    from . import sources
    cut = (today - timedelta(days=config.WATCHLIST_RECHECK_DAYS)).isoformat()
    old = (today - timedelta(days=config.WATCHLIST_MAX_AGE_DAYS)).isoformat()
    for aid in [a for a, w in watch.items() if w.get("first_seen", "") < old]:
        del watch[aid]
    stale = sorted((a for a, w in watch.items() if w.get("last_checked", "") < cut),
                   key=lambda a: watch[a].get("last_checked", ""))[:config.WATCHLIST_RECHECK_MAX]
    if not stale:
        return []
    fresh = sources.arxiv_meta(stale)
    promoted = []
    for aid in stale:
        rec = fresh.get(aid) or watch[aid]["record"]
        rec["found_by"] = watch[aid]["record"].get("found_by") or []
        rec["awesome"] = watch[aid]["record"].get("awesome")
        rec.pop("openalex", None)
        a = assess(rec, atlas_papers, today, openalex_lookup=discover.openalex_for_arxiv)
        watch[aid]["last_checked"] = today.isoformat()
        watch[aid]["score"] = a["score"]
        if a["excluded_by"]:
            del watch[aid]
        elif a["eligible"]:
            promoted.append((rec, a))
            del watch[aid]
    return promoted


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--curate", action="store_true", help="curate after discovery")
    ap.add_argument("--max", type=int, default=config.MAX_PER_RUN)
    ap.add_argument("--no-awesome", action="store_true")
    ap.add_argument("--no-openalex", action="store_true", help="skip citation discovery (also USE_OPENALEX=0)")
    args = ap.parse_args()

    started = datetime.now(timezone.utc)
    today = started.date()
    state = store.load_state()
    days = args.days or discover.lookback_days(state, started)
    queue = store.queue_items()
    watch = store.load_watchlist()
    queued = {i["arxiv"] for i in queue}
    print(f"Discovering papers from the last {days} days "
          f"({len(queued)} queued, {len(watch)} on the watchlist)...")

    recs, stats = discover.discover(days, state, queued, set(watch), args.dry_run,
                                    use_awesome=not args.no_awesome, use_openalex=config.USE_OPENALEX and not args.no_openalex)
    print(f"  arXiv search: {stats.get('arxiv', 0)}"
          f"{'' if stats.get('arxiv_reached_cutoff') else ' (did NOT reach the cutoff; partial)'}; "
          f"Awesome list not yet catalogued: {stats.get('awesome_missing', '-')}; "
          f"citing landmark papers on OpenAlex: {stats.get('openalex_citing', '-')}")
    print(f"  {len(recs)} new candidates after the dedupe")

    atlas_papers = atlas.papers()
    embargo = atlas.embargo_fragments()
    new_queue, new_watch, dropped, embargo_n = [], [], [], 0
    for rec in recs:
        a = assess(rec, atlas_papers, today, openalex_lookup=discover.openalex_for_arxiv, embargo=embargo)
        if a["excluded_by"] == "embargo":
            embargo_n += 1           # never recorded, not even its id
        elif a["excluded_by"]:
            dropped.append((rec, a))
        elif a["eligible"]:
            new_queue.append((rec, a))
        else:
            new_watch.append((rec, a))
    promoted = recheck_watchlist(watch, atlas_papers, today, args.dry_run)
    new_queue += promoted

    print(f"  {len(dropped)} off-topic, {len(new_watch)} to the watchlist (admission signals not met), "
          f"{len(new_queue)} to the curation queue ({len(promoted)} promoted from the watchlist)"
          + (f", {embargo_n} skipped (embargo)" if embargo_n else ""))
    for rec, a in sorted(new_queue, key=lambda t: -t[1]["score"]):
        print(f"  [{a['score']:4.1f}] {rec['arxiv']}  {rec['title'][:80]}")
        for r in a["reasons"]:
            print(f"         · {r}")

    if args.dry_run:
        for label, rows in (("Off-topic", dropped), ("Watchlist (not shown until an admission signal appears)", new_watch)):
            if rows:
                print(f"\n{label}:")
                for rec, a in sorted(rows, key=lambda t: -t[1]["score"]):
                    why = a["excluded_by"] or "; ".join(a["reasons"][-2:])
                    print(f"  [{a['score']:4.1f}] {rec['arxiv']}  {rec['title'][:78]}  ({why})")
        pending = store.curatable(queue, today)
        pending_ids = {i["arxiv"] for i in pending}
        ranked = [(float((i.get("assessment") or {}).get("score", 0)), i["arxiv"], i["meta"]["title"]) for i in pending]
        ranked += [(a["score"], r["arxiv"], r["title"]) for r, a in new_queue if r["arxiv"] not in pending_ids]
        ranked.sort(key=lambda t: -t[0])
        print(f"\nWould curate this run (at most {args.max}; no model calls in a dry run):")
        for s, aid, t in ranked[:args.max]:
            print(f"  [{s:4.1f}] {aid}  {t[:80]}")
        if not ranked:
            print("  nothing")
        print("\n(dry run: nothing written)")
        return 0

    for rec, a in new_queue:
        store.save_item(store.new_item(rec, a))
    for rec, a in new_watch:
        watch[rec["arxiv"]] = {"record": {k: rec.get(k) for k in ("arxiv", "title", "authors", "published",
                                                                    "abstract", "comment", "journal_ref",
                                                                    "found_by", "awesome")},
                               "score": a["score"], "reasons": a["reasons"],
                               "first_seen": today.isoformat(),
                               # assessed without OpenAlex (rate limit): re-check on the next run
                               "last_checked": "" if discover.OA_HOST in sources.limited else today.isoformat()}
    store.save_watchlist(watch)
    state["dropped"] = (state.get("dropped") or []) + [r["arxiv"] for r, _ in dropped]
    state["last_run"] = started.isoformat()
    state.setdefault("runs", []).append({"at": started.isoformat(timespec="seconds"), **stats,
                                         "queued": len(new_queue), "watchlist": len(new_watch),
                                         "off_topic": len(dropped)})
    store.save_state(state)

    if args.curate:
        curate.run(args.max)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
