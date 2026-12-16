"""
Stage 3: curation. Turns queued candidates into atlas entries, with models checking each other and
code checking the models.

Per candidate (at most MAX_PER_RUN per run, best score first):
  a. fetch the full text (pipeline.sources); abstract-only papers get depth: abstract, tier catalogued
  b. WRITE (Claude sonnet): a schema-constrained entry whose families, settings, kind and facets are
     the real enums; every classification value carries an exact quote from the paper
  c. QUOTE CHECK (code): every quote must occur in the fetched text (whitespace/punctuation
     normalized); failures go back to the writer once, then the candidate is held
  d. REVIEW (GPT via Codex; Claude Opus if GPT is unavailable): approve / revise / reject, each issue
     with a `paper_says` quote; up to two rounds with the writer revising in between
  e. JUDGE (Claude opus, a fresh call that cannot edit): approve / hold / reject
  f. write data/papers/<id>.yaml and the arXiv cache record, run the validator, and roll both back
     if the validator reports a new error
  g. HOLD: the candidate stays in the queue with its reason; one automatic retry a week later with
     the reason given to the writer; after that it waits for the curator (scripts/publish_held.py)

Unattended runs never assign landmark or core, never create families or settings, and never edit
essays or the taxonomy: such ideas go to data/monitor/suggestions.jsonl.

    python -m pipeline.curate                 # up to MAX_PER_RUN candidates
    python -m pipeline.curate --max 2
    python -m pipeline.curate --only 2601.12345
    python -m pipeline.curate --dry-run       # list what would be curated; no model calls
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

from . import atlas, config, llm_cli, review, sources, store
from .llm_cli import UsageLimit

PROMPTS = Path(__file__).parent / "prompts"

JUDGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["decision", "reason"],
    "properties": {
        "decision": {"type": "string", "enum": ["approve", "hold", "reject"]},
        "reason": {"type": "string"},
    },
}
FACETS_SINGLE = ["labels", "regime"]
FACETS_MULTI = ["prior", "parameterization", "scale"]


# =================================================================== schema and prompts

def _quoted(values: list[str]) -> dict:
    return {"type": "object", "additionalProperties": False, "required": ["value", "quote"],
            "properties": {"value": {"type": "string", "enum": values}, "quote": {"type": "string"}}}


def _quoted_list(values: list[str], max_items: int | None = None) -> dict:
    if not values:
        return {"type": "array", "maxItems": 0, "items": {"type": "object"}}
    s = {"type": "array", "items": _quoted(values)}
    if max_items is not None:
        s["maxItems"] = max_items
    return s


def writer_schema(family_ids: list[str], builds_on_ids: list[str], full_text: bool) -> dict:
    """The writer's output schema. Every enum comes from schema/*.json or data/families, so the
    writer cannot name a family, setting, kind, facet value or tier the atlas does not have."""
    facets = {f: _quoted_list(atlas.enum(f), 1) for f in FACETS_SINGLE}
    facets.update({f: _quoted_list(atlas.enum(f)) for f in FACETS_MULTI})
    props = {
        "decision": {"type": "string", "enum": ["include", "reject"]},
        "reason": {"type": "string"},
        "short": {"type": "string"},
        "kind": _quoted(atlas.enum("kind")),
        "settings": _quoted_list(atlas.enum("setting")),
        "families": _quoted_list(sorted(family_ids)),
        "studies": _quoted_list(sorted(family_ids)),
        "facets": {"type": "object", "additionalProperties": False, "required": list(facets),
                   "properties": facets},
        "applications": {"type": "array", "items": {"type": "string"}},
        "builds_on": _quoted_list(sorted(builds_on_ids)),
        "tier": {"type": "string", "enum": config.AUTO_TIERS if full_text else ["catalogued"]},
        "tier_reason": {"type": "string"},
        "summary": {"type": "string"},
        "suggestions": {"type": "array", "items": {"type": "string"}},
    }
    if full_text and config.WRITE_EXPLAINED:
        props["explained"] = {"type": "object", "additionalProperties": False,
                              "required": config.EXPLAINED_FIELDS,
                              "properties": {f: {"type": "string"} for f in config.EXPLAINED_FIELDS}}
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def writer_system(families: dict[str, dict], settings: dict[str, dict]) -> str:
    fam = "\n".join(
        f"- {f['id']} (paradigm {f.get('paradigm')}; regimes {', '.join(f.get('regimes') or []) or 'n/a'}): "
        f"{f.get('name', '')}. {(f.get('one_line') or '').strip()} Core bet: {' '.join((f.get('core_bet') or '').split())}"
        for f in families.values())
    sets = "\n".join(f"- {s['id']}: {s.get('name', '')}. {' '.join((s.get('one_line') or '').split())}"
                     for s in settings.values())
    tax_file = config.ROOT / "docs" / "taxonomy.md"
    tax = tax_file.read_text() if tax_file.exists() else ""
    return ((PROMPTS / "writer.md").read_text()
            .replace("{families}", fam).replace("{settings}", sets).replace("{taxonomy}", tax))


def paper_block(meta: dict, src: sources.Source) -> str:
    head = (f"Title: {meta['title']}\narXiv: {meta['arxiv']}\nAuthors: {', '.join(meta.get('authors') or [])}\n"
            f"Source: {src.origin} ({'FULL TEXT' if src.depth == 'full-text' else 'ABSTRACT ONLY'})\n\n")
    body = src.text if src.depth == "full-text" else f"Abstract: {meta.get('abstract', '')}"
    return f"<paper>\n{head}{body}\n</paper>"


def entry_view(draft: dict) -> dict:
    """The draft without the writer's working fields."""
    return {k: v for k, v in draft.items() if k not in ("decision", "reason", "suggestions")}


# =================================================================== model calls

def _claude(system: str, stdin: str, prompt: str, schema: dict, model: str) -> dict:
    return llm_cli.claude_json(system, stdin, prompt + " The paper text is on stdin.", schema, model=model)


def write(ctx: dict, block: str, held_reason: str | None = None) -> dict:
    prompt = "Write the atlas entry for this paper, or reject it."
    if held_reason:
        prompt += ("\n\nAn earlier review held this paper's entry for the reason below; make sure the new "
                   f"entry does not repeat the problem.\n<held_reason>\n{held_reason}\n</held_reason>")
    return _claude(ctx["system"], block, prompt, ctx["schema"], config.WRITER_MODEL)


def fix_quotes(ctx: dict, block: str, draft: dict, failures: list[dict]) -> dict:
    prompt = ("A program checked every quote in your entry against the paper text and could not find the "
              "ones listed below. Replace each with an exact, contiguous passage copied from the paper "
              "text that supports the value, or remove the value if no passage supports it. Return the "
              "full entry.\n\n"
              f"<entry>\n{json.dumps(draft, indent=2, ensure_ascii=False)}\n</entry>\n\n"
              f"<quotes_not_found>\n{json.dumps(failures, indent=2, ensure_ascii=False)}\n</quotes_not_found>")
    return _claude(ctx["system"], block, prompt, ctx["schema"], config.WRITER_MODEL)


def revise(ctx: dict, block: str, draft: dict, rev: dict) -> dict:
    prompt = ("Your entry was checked by an independent reviewer against the same paper text. Check each "
              "issue against the paper. Where the reviewer is right, fix it; where the paper supports your "
              "wording, keep it and say why in `reason`. Every quote must still be copied exactly from the "
              "paper. Return the full entry; reject only if the reviewer showed the paper is out of scope.\n\n"
              f"<entry>\n{json.dumps(draft, indent=2, ensure_ascii=False)}\n</entry>\n\n"
              f"<review>\n{json.dumps(rev.get('issues', []), indent=2, ensure_ascii=False)}\n"
              f"Reviewer notes: {rev.get('notes', '')}\n</review>")
    return _claude(ctx["system"], block, prompt, ctx["schema"], config.WRITER_MODEL)


def judge(block: str, draft: dict, rev: dict | None, confirm_reject: str | None = None,
          after_revision: bool = False) -> dict:
    if confirm_reject:
        task = ("Confirm a rejection. The writer (or the reviewer) proposes to reject this paper from the atlas "
                f"for this reason:\n<reason>\n{confirm_reject}\n</reason>\n")
    elif after_revision:
        task = ("Final approval of the entry below. The review was of the previous draft; the writer has since "
                "revised the entry to answer it, and every quote was re-checked against the paper text by code. "
                "Check whether each review issue that points to a real error is now fixed.\n")
    else:
        task = "Final approval of the entry below.\n"
    payload = (f"{block}\n\n{task}\n<entry>\n{json.dumps(entry_view(draft), indent=2, ensure_ascii=False)}\n"
               f"</entry>\n\n<review>\n{json.dumps(rev or {}, indent=2, ensure_ascii=False)}\n</review>")
    return llm_cli.claude_json((PROMPTS / "judge.md").read_text(), payload,
                               "Judge as instructed. Everything you need is on stdin.", JUDGE_SCHEMA,
                               model=config.JUDGE_MODEL)


# =================================================================== quote check (code, no model)

_LIGATURES = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}


def normalize(s: str) -> str:
    """Lower-case alphanumerics only: whitespace, punctuation, hyphenation and line breaks vanish."""
    s = unicodedata.normalize("NFKC", s or "")
    for k, v in _LIGATURES.items():
        s = s.replace(k, v)
    return re.sub(r"[^a-z0-9]", "", s.lower())


def iter_quotes(draft: dict):
    """(field, value, quote) for every quoted classification value in a draft."""
    if isinstance(draft.get("kind"), dict):
        yield "kind", draft["kind"].get("value"), draft["kind"].get("quote", "")
    for field in ("settings", "families", "studies", "builds_on"):
        for it in draft.get(field) or []:
            yield field, it.get("value"), it.get("quote", "")
    for f, items in (draft.get("facets") or {}).items():
        for it in items or []:
            yield f"facets.{f}", it.get("value"), it.get("quote", "")


def quote_failures(draft: dict, haystack: str) -> list[dict]:
    hay = normalize(haystack)
    out = []
    for field, value, quote in iter_quotes(draft):
        q = normalize(quote)
        if len(q) < config.MIN_QUOTE_CHARS:
            out.append({"field": field, "value": value, "quote": quote, "problem": "quote too short or empty"})
        elif q not in hay:
            out.append({"field": field, "value": value, "quote": quote, "problem": "not found in the paper text"})
    return out


# =================================================================== building and writing the entry

def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = s.lower().replace("²", "2").replace("+", "-plus")
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s)).strip("-")


def paper_id(short: str, title: str, year: str, taken: set[str]) -> str:
    base = slug(short)[:30].strip("-")
    if not base or len(base) < 2:
        base = "-".join(slug(title).split("-")[:4])
    base = f"{base}-{year}"
    pid, n = base, 2
    while pid in taken:
        pid, n = f"{base}-{n}", n + 1
    return pid


def clamp_tier(tier: str, venue: dict, depth: str) -> str:
    """Unattended runs give at most `notable`, and only to full-text papers at a major venue."""
    from atlas_lib import parse_venue
    if tier != "notable" or depth != "full-text" or venue.get("status") in ("preprint", "workshop"):
        return "catalogued"
    return "notable" if parse_venue(venue.get("name", ""))["series"] in config.NOTABLE_VENUES else "catalogued"


def _uniq(values) -> list:
    out = []
    for v in values:
        if v and v not in out:
            out.append(v)
    return out


def reviewers_of(log: dict) -> list[str]:
    return _uniq(r["output"].get("reviewer") for r in log.get("rounds", []) if r["step"].startswith("review-"))


def provenance(depth: str, reviewers: list[str], extra: str = "") -> str:
    return (f"Added {date.today().isoformat()} by the weekly pipeline from the {depth.replace('-', ' ')}: "
            f"written by Claude {config.WRITER_MODEL}, reviewed by {', '.join(reviewers) or 'nobody'}, "
            f"approved by Claude {config.JUDGE_MODEL}.{extra}")


def build_entry(item: dict, draft: dict, depth: str, reviewers: list[str], taken: set[str],
                atlas_papers: dict[str, dict], family_ids: set[str], note_extra: str = "") -> dict:
    meta = item["meta"]
    a = item.get("assessment") or {}
    year = (meta.get("published") or "")[:4] or str(date.today().year)
    venue = a.get("venue") or {"name": f"arXiv {year}", "status": "preprint"}
    short = (draft.get("short") or "").strip()
    entry: dict = {
        "id": paper_id(short, meta["title"], year, taken),
        "type": "paper",
        "title": meta["title"],
    }
    if short:
        entry["short"] = short
    entry.update({
        "arxiv": item["arxiv"],
        "url": None,
        "date": meta.get("published") or f"{year}-01",
        "venue": venue,
        "authors": meta.get("authors") or [],
        "kind": draft["kind"]["value"],
        "settings": _uniq(s["value"] for s in draft.get("settings") or []),
        "families": _uniq(f["value"] for f in draft.get("families") or [] if f["value"] in family_ids),
    })
    facets = {}
    for f in FACETS_SINGLE:
        vals = [x["value"] for x in (draft.get("facets") or {}).get(f) or []]
        if vals:
            facets[f] = vals[0]
    for f in FACETS_MULTI:
        vals = _uniq(x["value"] for x in (draft.get("facets") or {}).get(f) or [])
        if vals:
            facets[f] = vals
    if facets:
        entry["facets"] = facets
    apps = _uniq(slug(x) for x in draft.get("applications") or [])
    if apps:
        entry["applications"] = apps
    tier = clamp_tier(draft.get("tier", "catalogued"), venue, depth)
    entry["tier"] = tier
    if tier == "notable" and draft.get("tier_reason"):
        entry["tier_reason"] = draft["tier_reason"].strip()
    code = (item.get("awesome") or {}).get("code")
    if not code:
        m = re.search(r"https?://github\.com/[\w.\-]+/[\w.\-]+", meta.get("abstract") or "")
        code = m.group(0).rstrip(".") if m else None
    entry["links"] = {"code": code, "project": None, "pdf": f"https://arxiv.org/pdf/{item['arxiv']}"}
    entry["status"] = {"verified": True, "verified_on": date.today().isoformat(), "source": "arxiv-api",
                       "depth": depth}
    entry["summary"] = " ".join((draft.get("summary") or "").split())
    entry["abstract"] = meta.get("abstract") or None   # verbatim from the arXiv API (CC0), never a model
    if depth == "full-text" and draft.get("explained"):
        ex = {k: " ".join(draft["explained"].get(k, "").split()) for k in config.EXPLAINED_FIELDS}
        ex = {k: v for k, v in ex.items() if v}
        if ex:
            entry["explained"] = ex
    bo = _uniq(b["value"] for b in draft.get("builds_on") or [] if b["value"] in atlas_papers)
    if bo:
        entry["builds_on"] = bo
    st = _uniq(s["value"] for s in draft.get("studies") or [] if s["value"] in family_ids)
    if st and entry["kind"] != "method":
        entry["studies"] = st
    if item.get("affiliations") or a.get("affiliations"):
        entry["affiliations"] = item.get("affiliations") or a.get("affiliations")
    entry["venue_checked_on"] = date.today().isoformat()
    if short:
        shorts = {(p.get("short") or "").lower() for p in atlas_papers.values()}
        if short.lower() in shorts:
            entry["short_disambiguation"] = venue["name"]
    entry["notes"] = provenance(depth, reviewers, note_extra)
    # Belt and braces: the unattended pipeline can never publish these.
    assert entry["tier"] in config.AUTO_TIERS
    if depth != "full-text":
        assert "explained" not in entry and entry["tier"] == "catalogued"
    return entry


_validate_mod = None


def validation_errors() -> list[str]:
    """Errors from scripts/validate.py, run in-process on the current data/."""
    global _validate_mod
    if _validate_mod is None:
        spec = importlib.util.spec_from_file_location("atlas_validate", config.SCRIPTS / "validate.py")
        _validate_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_validate_mod)
    errors, _w, _s = _validate_mod.run(data_dir=config.DATA, root=config.ROOT)
    return errors


def dump_yaml(obj: dict) -> str:
    return yaml.safe_dump(obj, sort_keys=False, allow_unicode=True, width=110)


def publish(entry: dict, meta_record: dict, baseline: list[str]) -> tuple[bool, str]:
    """Write the entry and its arXiv cache record; keep them only if no new validator error appears."""
    target = config.DATA / "papers" / f"{entry['id']}.yaml"
    if target.exists():
        return False, f"{target.name} already exists"
    cache_before = config.ARXIV_CACHE.read_text() if config.ARXIV_CACHE.exists() else None
    cache = json.loads(cache_before) if cache_before else {}
    cache[entry["arxiv"]] = {k: meta_record.get(k) for k in ("arxiv", "latest_version", "title", "authors",
                                                             "published", "abstract", "comment", "journal_ref",
                                                             "fetched_on", "fetched_from")}
    config.ARXIV_CACHE.parent.mkdir(parents=True, exist_ok=True)
    config.ARXIV_CACHE.write_text(json.dumps(dict(sorted(cache.items())), indent=1, ensure_ascii=False) + "\n")
    target.write_text(dump_yaml(entry))
    try:
        new = sorted(set(validation_errors()) - set(baseline))
    except Exception as e:  # noqa: BLE001 - a crashing validator must not leave the file behind
        new = [f"validator crashed: {type(e).__name__}: {e}"]
    if new:
        target.unlink()
        if cache_before is None:
            config.ARXIV_CACHE.unlink()
        else:
            config.ARXIV_CACHE.write_text(cache_before)
        return False, "; ".join(new)[:800]
    return True, ""


def record_update(pid: str, reviewers: list[str]) -> None:
    ups = json.loads(config.UPDATES_FILE.read_text()) if config.UPDATES_FILE.exists() else []
    ups.append({"id": pid, "added_on": date.today().isoformat(),
                "reviewed_by": ", ".join(reviewers) or "none"})
    config.UPDATES_FILE.write_text(json.dumps(ups, indent=1, ensure_ascii=False) + "\n")


def record_rejection(item: dict, who: str, reason: str, taken: set[str]) -> str:
    """A short record in data/rejected/ so neither the pipeline nor the coverage diff proposes it again."""
    meta = item["meta"]
    year = (meta.get("published") or "")[:4] or str(date.today().year)
    rid = paper_id("", meta["title"], year, taken)
    doc = {"id": rid, "type": "paper", "title": meta["title"], "arxiv": item["arxiv"],
           "date": meta.get("published") or year, "authors": meta.get("authors") or [],
           "notes": f"Rejected {date.today().isoformat()} by the weekly pipeline ({who}): {' '.join(reason.split())[:400]}"}
    d = config.DATA / "rejected"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{rid}.yaml").write_text(dump_yaml(doc))
    return rid


# =================================================================== one candidate

def refresh(item: dict) -> None:
    """Re-read arXiv metadata (fresh comment / journal_ref) and OpenAlex, and recompute the venue."""
    from .discover import openalex_for_arxiv
    got = sources.arxiv_meta([item["arxiv"]]).get(item["arxiv"])
    if got:
        item["meta"].update({k: got[k] for k in ("title", "authors", "published", "abstract", "comment",
                                                 "journal_ref", "latest_version", "fetched_on")})
        item["meta"]["fetched_from"] = "arxiv-api"
    w = openalex_for_arxiv(item["arxiv"])
    if w:
        item["openalex"] = [w]
    works = item.get("openalex") or []
    affs = sorted({i for w in works for i in w.get("institutions") or []})
    venue, why = atlas.decide_venue(item["meta"].get("comment", ""), item["meta"].get("journal_ref", ""),
                                    works, (item.get("awesome") or {}).get("venue_listed", ""),
                                    (item["meta"].get("published") or "")[:4])
    item.setdefault("assessment", {}).update(venue=venue, venue_why=why, affiliations=affs)
    item["affiliations"] = affs


def _quotes_ok(ctx, block, hay, draft, log, label) -> tuple[dict, list[dict]]:
    """Quote check; one trip back to the writer on failure. Returns (draft, remaining failures)."""
    if draft.get("decision") != "include":
        return draft, []
    fails = quote_failures(draft, hay)
    log["rounds"].append({"step": f"quote-check-{label}", "output": {"failures": fails}})
    if not fails:
        return draft, []
    draft = fix_quotes(ctx, block, draft, fails)
    log["rounds"].append({"step": f"writer-fix-quotes-{label}", "output": draft})
    if draft.get("decision") != "include":
        return draft, []
    fails = quote_failures(draft, hay)
    log["rounds"].append({"step": f"quote-recheck-{label}", "output": {"failures": fails}})
    return draft, fails


def curate_one(item: dict, ctx: dict) -> dict:
    """Run the chain for one queued candidate and apply the outcome. Returns the log."""
    cid = item["id"]
    cur = item.get("curation") or {}
    retrying = cur.get("status") == "held"
    refresh(item)
    meta = item["meta"]
    meta["arxiv"] = item["arxiv"]

    if atlas.embargoed(meta["title"], ctx["embargo"]):
        # Work under review: drop it without writing its title or id anywhere that is pushed.
        store.remove_item(cid)
        ctx["state"].setdefault("dropped", []).append(item["arxiv"])
        return {"candidate": None, "outcome": "dropped", "reason": "embargo", "depth": "-"}

    log = {"candidate": cid, "arxiv": item["arxiv"], "title": meta["title"],
           "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "writer_model": config.WRITER_MODEL, "judge_model": config.JUDGE_MODEL, "rounds": []}
    if retrying:
        log["retry_of_hold"] = cur.get("reason", "")
    src = sources.fetch(item["arxiv"], meta.get("abstract") or "")
    log.update(source=src.origin, depth=src.depth, truncated=src.truncated)
    block = paper_block(meta, src)
    hay = f"{meta['title']}\n{meta.get('abstract', '')}\n{src.text if src.depth == 'full-text' else ''}"
    mentions = atlas.mentioned_papers(hay, ctx["papers"])
    wctx = {"system": ctx["system"],
            "schema": writer_schema(sorted(ctx["families"]), mentions, src.depth == "full-text")}

    draft = write(wctx, block, cur.get("reason") if retrying else None)
    log["rounds"].append({"step": "writer", "output": draft})
    outcome, reason, rev = "held", "reviewers did not agree within the round limit", None

    draft, fails = _quotes_ok(wctx, block, hay, draft, log, "draft")
    if fails:
        outcome, reason = "held", "quotes not found in the paper text: " + "; ".join(
            f"{f['field']}={f['value']}" for f in fails[:5])
    else:
        for rnd in range(1, config.REVIEW_ROUNDS + 1):
            if draft.get("decision") != "include":
                j = judge(block, draft, rev, confirm_reject=f"writer: {draft.get('reason', '')}")
                log["rounds"].append({"step": "judge-confirm-reject", "output": j})
                outcome, reason = (("rejected", f"writer: {draft.get('reason', '')}") if j["decision"] == "reject"
                                   else ("held", f"writer proposed rejection, judge disagreed: {j['reason']}"))
                break
            rev = review.review(block, entry_view(draft), rnd)
            log["rounds"].append({"step": f"review-{rnd}", "output": rev})
            if rev["verdict"] == "reject" or not rev["in_scope"]:
                j = judge(block, draft, rev, confirm_reject=f"reviewer: {rev.get('notes', '')}")
                log["rounds"].append({"step": "judge-confirm-reject", "output": j})
                outcome, reason = (("rejected", f"reviewer: {rev.get('notes', '')}") if j["decision"] == "reject"
                                   else ("held", f"reviewer proposed rejection, judge disagreed: {j['reason']}"))
                break
            if rev["verdict"] == "approve":
                j = judge(block, draft, rev)
                log["rounds"].append({"step": "judge", "output": j})
                outcome, reason = {"approve": ("approved", "approved by the reviewer, then by the judge"),
                                   "reject": ("rejected", f"judge: {j['reason']}"),
                                   "hold": ("held", f"judge: {j['reason']}")}[j["decision"]]
                break
            if rnd < config.REVIEW_ROUNDS:
                draft = revise(wctx, block, draft, rev)
                log["rounds"].append({"step": f"writer-revise-{rnd}", "output": draft})
                draft, fails = _quotes_ok(wctx, block, hay, draft, log, f"revision-{rnd}")
                if fails:
                    outcome, reason = "held", "quotes not found after revision: " + "; ".join(
                        f"{f['field']}={f['value']}" for f in fails[:5])
                    break
            else:
                # Last round: the writer answers the final review once more, the quotes are re-checked by code,
                # and the judge (Claude) decides on the revised entry with that review in view. The judge holds
                # only for real errors, not for which sentence is quoted as evidence of a correct value.
                draft = revise(wctx, block, draft, rev)
                log["rounds"].append({"step": f"writer-revise-{rnd}", "output": draft})
                draft, fails = _quotes_ok(wctx, block, hay, draft, log, f"revision-{rnd}")
                if fails:
                    outcome, reason = "held", "quotes not found after revision: " + "; ".join(
                        f"{f['field']}={f['value']}" for f in fails[:5])
                    break
                j = judge(block, draft, rev, after_revision=True)
                log["rounds"].append({"step": "judge", "output": j})
                outcome, reason = {"approve": ("approved", f"approved by the judge after {rnd} reviews and a final revision"),
                                   "reject": ("rejected", f"judge: {j['reason']}"),
                                   "hold": ("held", f"judge, after {rnd} reviews: {j['reason']}")}[j["decision"]]

    for s in draft.get("suggestions") or []:
        store.add_suggestion(cid, s, f"writer ({config.WRITER_MODEL})")

    reviewers = reviewers_of(log)
    log["reviewed_by"] = reviewers
    if outcome == "approved":
        entry = build_entry(item, draft, src.depth, reviewers, ctx["taken"], ctx["papers"], set(ctx["families"]))
        ok, why = publish(entry, meta, ctx["baseline"])
        if ok:
            outcome, reason = "published", reason
            log["paper_id"] = entry["id"]
            ctx["taken"].add(entry["id"])
            record_update(entry["id"], reviewers)
            store.remove_item(cid)
        else:
            outcome, reason = "held", f"entry failed validation and was rolled back: {why}"

    if outcome == "rejected":
        rid = record_rejection(item, "Claude " + config.JUDGE_MODEL + " confirmed", reason, ctx["taken"])
        ctx["taken"].add(rid)
        ctx["state"].setdefault("rejected", []).append(item["arxiv"])
        store.remove_item(cid)
    if outcome == "held":
        item["curation"] = {"status": "held", "reason": reason, "on": date.today().isoformat(),
                            "retried": retrying, "waiting_for_curator": retrying,
                            "attempts": int(cur.get("attempts", 0)) + 1}
        store.save_item(item)

    log.update(outcome=outcome, reason=reason,
               finished=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    store.write_log(cid, log)
    return log


# =================================================================== run

def context(state: dict) -> dict:
    fams, sets = atlas.families(), atlas.settings()
    return {"families": fams, "settings": sets, "papers": atlas.papers(), "system": writer_system(fams, sets),
            "taken": atlas.known_index()["ids"], "embargo": atlas.embargo_fragments(), "state": state,
            "baseline": validation_errors()}


def run(max_n: int, only: list[str] | None = None, dry_run: bool = False) -> dict:
    items = store.queue_items()
    todo = ([i for i in items if i["id"] in only] if only else store.curatable(items))[:max_n]
    summary = {"date": date.today().isoformat(), "published": [], "held": [], "rejected": [],
               "errors": [], "usage_limit": False, "reviewers": [], "attempted": 0}
    if dry_run:
        for i in todo:
            print(f"  would curate [{i['assessment'].get('score', 0):4.1f}] {i['arxiv']}  {i['meta']['title'][:80]}")
        return summary
    missing = llm_cli.available()
    if missing:
        print(f"Curation skipped: {', '.join(missing)} not installed. Candidates stay in the queue.")
        return summary
    state = store.load_state()
    ctx = context(state)
    if ctx["baseline"]:
        print(f"Note: the validator already reports {len(ctx['baseline'])} errors; only new ones block an entry.")
    for item in todo:
        print(f"\n== {item['meta']['title'][:90]} ({item['arxiv']})")
        summary["attempted"] += 1
        try:
            log = curate_one(item, ctx)
        except sources.SourceUnavailable as e:
            summary["source_unavailable"] = str(e)
            print(f"   stopped: {e}; this candidate and the rest wait for the next run.")
            break
        except UsageLimit as e:
            summary["usage_limit"] = True
            print(f"   stopped: usage limit reached; this candidate and the rest wait for the next run.\n   {str(e)[:200]}")
            break
        except Exception as e:  # noqa: BLE001 - one bad paper must not stop the run
            cur = item.setdefault("curation", {"status": "open"})
            cur["errors"] = int(cur.get("errors", 0)) + 1
            cur["last_error"] = f"{type(e).__name__}: {str(e)[:300]}"
            if cur["errors"] >= 2:
                cur.update(status="held", reason="failed twice", on=date.today().isoformat(),
                           retried=True, waiting_for_curator=True)
            store.save_item(item)
            summary["errors"].append(item["arxiv"])
            print(f"   error ({cur['errors']}): {cur['last_error']}")
            continue
        print(f"   {log['outcome']}: {log['reason'][:200]}  [{log['depth']}]")
        if log["outcome"] == "published":
            summary["published"].append({"id": log["paper_id"], "reviewed_by": log["reviewed_by"]})
            summary["reviewers"] = _uniq(summary["reviewers"] + log["reviewed_by"])
        elif log["outcome"] in ("held", "rejected"):
            summary[log["outcome"]].append(item["arxiv"])
    store.save_state(state)
    config.LAST_CURATE.parent.mkdir(parents=True, exist_ok=True)
    config.LAST_CURATE.write_text(json.dumps(summary, indent=1) + "\n")
    print(f"\nPublished {len(summary['published'])}: {', '.join(p['id'] for p in summary['published']) or 'none'}")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=config.MAX_PER_RUN)
    ap.add_argument("--only", action="append", default=[], metavar="ARXIV_ID",
                    help="curate only these queued candidates (held ones included)")
    ap.add_argument("--dry-run", action="store_true", help="list what would be curated; no model calls")
    args = ap.parse_args()
    run(args.max, args.only or None, args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
