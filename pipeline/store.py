"""
The pipeline's working state under data/monitor/ (never committed to main; the weekly script keeps
it in a local state folder outside the repository):

  queue/<arxiv>.json      a candidate awaiting curation, or held
  watchlist.json          candidates that did not meet the admission signals, re-checked later
  state.json              last run, ids already dropped or rejected, run history
  curation/<arxiv>.json   every model round for one candidate
  suggestions.jsonl       tier / family / setting ideas the pipeline is not allowed to act on
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

from . import config


def _read(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=False) + "\n")


# ------------------------------------------------------------------ state

def load_state() -> dict:
    return _read(config.STATE_FILE, {})


def save_state(state: dict) -> None:
    for k, cap in (("dropped", 6000), ("rejected", 3000)):
        if k in state:
            state[k] = sorted(set(state[k]))[-cap:]
    state["runs"] = (state.get("runs") or [])[-60:]
    _write(config.STATE_FILE, state)


# ------------------------------------------------------------------ queue

def queue_path(cid: str) -> Path:
    return config.QUEUE / f"{cid}.json"


def queue_items() -> list[dict]:
    if not config.QUEUE.exists():
        return []
    out = []
    for f in sorted(config.QUEUE.glob("*.json")):
        item = _read(f, None)
        if item:
            out.append(item)
    return out


def save_item(item: dict) -> None:
    _write(queue_path(item["id"]), item)


def remove_item(cid: str) -> None:
    p = queue_path(cid)
    if p.exists():
        p.unlink()


def new_item(rec: dict, assessment: dict) -> dict:
    return {
        "id": rec["arxiv"],
        "arxiv": rec["arxiv"],
        "meta": {k: rec.get(k) for k in ("title", "authors", "published", "abstract", "comment",
                                         "journal_ref", "categories", "latest_version", "fetched_on")},
        "found_by": rec.get("found_by") or [],
        "awesome": rec.get("awesome"),
        "openalex": rec.get("openalex") or [],
        "assessment": assessment,
        "discovered_on": date.today().isoformat(),
        "curation": {"status": "open"},
    }


def retry_due(cur: dict, today: date | None = None) -> bool:
    """A held candidate gets one automatic retry, a week later, with the hold reason given to the
    writer. After that (or after failing twice) it waits for the curator (scripts/publish_held.py)."""
    if cur.get("status") != "held" or cur.get("retried") or cur.get("waiting_for_curator") or not cur.get("on"):
        return False
    held_on = date.fromisoformat(str(cur["on"])[:10])
    return ((today or date.today()) - held_on).days >= config.HELD_RETRY_DAYS


def curatable(items: list[dict], today: date | None = None) -> list[dict]:
    """Open candidates and held ones due for their retry, best score first."""
    ok = [i for i in items if (i.get("curation") or {}).get("status", "open") == "open"
          or retry_due(i.get("curation") or {}, today)]
    return sorted(ok, key=lambda i: -float((i.get("assessment") or {}).get("score", 0)))


# ------------------------------------------------------------------ watchlist

def load_watchlist() -> dict:
    return _read(config.WATCHLIST, {})


def save_watchlist(w: dict) -> None:
    _write(config.WATCHLIST, dict(sorted(w.items())))


# ------------------------------------------------------------------ logs and suggestions

def write_log(cid: str, log: dict) -> None:
    _write(config.CURATION_LOG / f"{cid}.json", log)


def read_log(cid: str) -> dict | None:
    return _read(config.CURATION_LOG / f"{cid}.json", None)


def add_suggestion(cid: str, text: str, source: str) -> None:
    config.SUGGESTIONS.parent.mkdir(parents=True, exist_ok=True)
    with config.SUGGESTIONS.open("a") as fh:
        fh.write(json.dumps({"candidate": cid, "on": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "from": source, "suggestion": text}, ensure_ascii=False) + "\n")
