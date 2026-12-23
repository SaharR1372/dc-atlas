"""Tests for the weekly update pipeline. Every model call and network request is stubbed
(tests/conftest.py refuses real ones)."""
from __future__ import annotations

import importlib.util
import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import jsonschema
import pytest
import yaml

from pipeline import atlas, config, curate, llm_cli, review, score, sources, store

ROOT = Path(__file__).resolve().parent.parent

PAPER_TEXT = (
    "Dataset distillation synthesizes a small training set. We propose FooDD, which matches feature "
    "distributions of randomly initialized networks between the synthetic and real images. "
    "We evaluate on CIFAR-10 and ImageNet-1K. With soft labels from a pretrained teacher, FooDD reaches "
    "60.8% on CIFAR-10 at 10 images per class. Our method builds on the distribution matching of DM. "
    "We use hard labels for the small benchmarks. " * 20
)


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A temporary data/ tree with the real families, settings and two atlas papers."""
    data = tmp_path / "data"
    for d in ("families", "settings", "problems"):
        shutil.copytree(ROOT / "data" / d, data / d)
    (data / "papers").mkdir()
    (data / "rejected").mkdir()
    (data / "cache").mkdir()
    for f in ("paradigms.yaml", "venues.yaml", "orgs.yaml"):
        shutil.copy(ROOT / "data" / f, data / f)
    for pid in ("dm-2023", "mtt-2022"):
        shutil.copy(ROOT / "data" / "papers" / f"{pid}.yaml", data / "papers")
    mon = data / "monitor"
    for name, val in {
        "DATA": data, "MONITOR": mon, "QUEUE": mon / "queue", "WATCHLIST": mon / "watchlist.json",
        "STATE_FILE": mon / "state.json", "CURATION_LOG": mon / "curation",
        "SUGGESTIONS": mon / "suggestions.jsonl", "LAST_CURATE": mon / "last-curate.json",
        "OPENALEX_IDS": mon / "openalex-ids.json", "UPDATES_FILE": data / "updates.json",
        "ARXIV_CACHE": data / "cache" / "arxiv.json", "AWESOME_CACHE": data / "cache" / "awesome.json",
        "OPENALEX_CACHE": data / "cache" / "openalex.json", "EMBARGO_FILE": tmp_path / "embargo.local.txt",
    }.items():
        monkeypatch.setattr(config, name, val)
    (tmp_path / "embargo.local.txt").write_text("# private\nsecret condensation under review\n")
    (data / "cache" / "arxiv.json").write_text("{}\n")
    monkeypatch.setattr(review, "_gpt_down", None)
    return data


def make_item(title="FooDD: Feature Distribution Distillation", arxiv="2612.00001", comment="Accepted to CVPR 2026",
              score_=8.0) -> dict:
    rec = {"arxiv": arxiv, "title": title, "authors": ["A. Author", "B. Author"], "published": "2026-12-01",
           "abstract": "Dataset distillation synthesizes a small training set. We propose FooDD.",
           "comment": comment, "journal_ref": "", "found_by": ["arxiv-search"]}
    a = {"score": score_, "venue": {"name": "CVPR 2026", "status": "conference"}, "affiliations": []}
    item = store.new_item(rec, a)
    return item


def good_draft(**over) -> dict:
    d = {
        "decision": "include", "reason": "", "short": "FooDD",
        "kind": {"value": "method", "quote": "We propose FooDD, which matches feature distributions"},
        "settings": [{"value": "image-classification", "quote": "We evaluate on CIFAR-10 and ImageNet-1K"}],
        "families": [{"value": "distribution-matching",
                      "quote": "matches feature distributions of randomly initialized networks"}],
        "studies": [],
        "facets": {"labels": [{"value": "soft-static", "quote": "With soft labels from a pretrained teacher"}],
                   "regime": [{"value": "single-level", "quote": "matches feature distributions of randomly initialized networks"}],
                   "prior": [{"value": "random-networks", "quote": "randomly initialized networks between the synthetic"}],
                   "parameterization": [], "scale": [{"value": "imagenet-1k", "quote": "We evaluate on CIFAR-10 and ImageNet-1K"}]},
        "applications": [],
        "builds_on": [{"value": "dm-2023", "quote": "Our method builds on the distribution matching of DM"}],
        "tier": "notable", "tier_reason": "clear step inside distribution matching",
        "summary": "Matches feature distributions of random networks; reports 60.8% on CIFAR-10 at 10 IPC with soft labels.",
        "explained": {f: f"{f} text from the paper." for f in config.EXPLAINED_FIELDS},
        "suggestions": [],
    }
    d.update(over)
    return d


APPROVE = {"verdict": "approve", "in_scope": True, "issues": [], "notes": ""}
REVISE = {"verdict": "revise", "in_scope": True,
          "issues": [{"field": "summary", "problem": "number lacks protocol", "paper_says": "at 10 images per class"}],
          "notes": ""}


class Models:
    """Scripted stand-ins for claude_json / codex_json that record every call."""

    def __init__(self, monkeypatch, writer=None, reviews=None, judge="approve", codex_error=None):
        self.calls = []
        self.writer = list(writer or [good_draft()])
        self.reviews = list(reviews or [APPROVE])
        self.judge = judge
        self.codex_error = codex_error
        monkeypatch.setattr(llm_cli, "claude_json", self.claude)
        monkeypatch.setattr(llm_cli, "codex_json", self.codex)
        monkeypatch.setattr(llm_cli, "codex_bin", lambda: "/bin/codex")
        monkeypatch.setattr(llm_cli, "available", lambda: [])

    def claude(self, system, stdin, prompt, schema, model=None):
        self.calls.append(("claude", model, prompt))
        if schema is curate.JUDGE_SCHEMA:
            return {"decision": self.judge, "reason": "judge reason"}
        if schema is review.REVIEW_SCHEMA:
            return dict(self.reviews.pop(0) if len(self.reviews) > 1 else self.reviews[0])
        return json.loads(json.dumps(self.writer.pop(0) if len(self.writer) > 1 else self.writer[0]))

    def codex(self, instr, stdin, schema):
        self.calls.append(("codex", None, instr[:40]))
        if self.codex_error:
            raise self.codex_error
        return dict(self.reviews.pop(0) if len(self.reviews) > 1 else self.reviews[0])


@pytest.fixture
def offline(monkeypatch):
    """Full text comes from PAPER_TEXT; arXiv/OpenAlex refresh is a no-op; validation passes."""
    monkeypatch.setattr(curate, "refresh", lambda item: None)
    monkeypatch.setattr(sources, "fetch", lambda aid, abstract: sources.Source(
        text=PAPER_TEXT, depth="full-text", origin=f"https://arxiv.org/html/{aid}"))
    monkeypatch.setattr(curate, "validation_errors", lambda: [])


def ctx_for(state=None):
    return curate.context(state if state is not None else {})


# ------------------------------------------------------------------ quote check

def test_quote_check_normalizes_whitespace_punctuation_and_hyphenation():
    text = "We pro-\npose  FooDD,\nwhich matches ﬁne feature   distributions."
    d = {"kind": {"value": "method", "quote": "We propose FooDD which matches fine feature distributions"}}
    assert curate.quote_failures(d, text) == []


def test_quote_check_flags_paraphrase_and_short_quotes():
    d = {"kind": {"value": "method", "quote": "We introduce FooDD to match features"},
         "settings": [{"value": "graph", "quote": "graph"}]}
    fails = curate.quote_failures(d, PAPER_TEXT)
    assert {f["field"] for f in fails} == {"kind", "settings"}
    assert any(f["problem"].startswith("quote too short") for f in fails)


def test_failed_quotes_go_back_once_then_hold(tree, offline, monkeypatch):
    bad = good_draft(kind={"value": "method", "quote": "a sentence the paper never says at all"})
    m = Models(monkeypatch, writer=[bad, bad])
    item = make_item()
    store.save_item(item)
    log = curate.curate_one(item, ctx_for())
    assert log["outcome"] == "held" and "quotes not found" in log["reason"]
    writer_calls = [c for c in m.calls if c[1] == config.WRITER_MODEL]
    assert len(writer_calls) == 2                      # draft + one fix, then hold
    assert not any(c[0] == "codex" for c in m.calls)   # never reached review
    assert json.loads(store.queue_path(item["id"]).read_text())["curation"]["status"] == "held"


# ------------------------------------------------------------------ schema-constrained enums

def test_writer_schema_uses_real_enums(tree):
    fams = sorted(atlas.families())
    s = curate.writer_schema(fams, ["dm-2023"], full_text=True)
    p = s["properties"]
    assert p["families"]["items"]["properties"]["value"]["enum"] == fams
    assert set(p["settings"]["items"]["properties"]["value"]["enum"]) == set(
        json.loads((ROOT / "schema/common.schema.json").read_text())["$defs"]["setting"]["enum"])
    paper = json.loads((ROOT / "schema/paper.schema.json").read_text())["properties"]["facets"]["properties"]
    assert p["facets"]["properties"]["regime"]["items"]["properties"]["value"]["enum"] == paper["regime"]["enum"]
    assert p["facets"]["properties"]["prior"]["items"]["properties"]["value"]["enum"] == paper["prior"]["items"]["enum"]
    assert p["tier"]["enum"] == ["notable", "catalogued"]
    jsonschema.validate(good_draft(), s)
    for bad in (good_draft(tier="landmark"), good_draft(tier="core"),
                good_draft(families=[{"value": "new-family", "quote": "x" * 20}]),
                good_draft(settings=[{"value": "audio", "quote": "x" * 20}])):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, s)


def test_abstract_only_schema_forbids_explained_and_notable(tree):
    s = curate.writer_schema(sorted(atlas.families()), [], full_text=False)
    assert s["properties"]["tier"]["enum"] == ["catalogued"]
    assert "explained" not in s["properties"]
    assert s["properties"]["builds_on"]["maxItems"] == 0


# ------------------------------------------------------------------ admission-based filter

def rec(**over):
    r = {"arxiv": "2612.00002", "title": "Better Dataset Distillation by Feature Matching",
         "abstract": "We study dataset distillation.", "authors": ["X"], "published": "2026-12-01",
         "comment": "", "journal_ref": "", "found_by": ["arxiv-search"]}
    r.update(over)
    return r


def no_oa(_aid):
    return None


def test_filter_admits_tier_a_venue_and_strong_org(tree):
    today = date(2026, 12, 15)
    a = score.assess(rec(comment="Accepted to CVPR 2026"), {}, today, no_oa, embargo=[])
    assert a["eligible"] and a["venue"]["name"] == "CVPR 2026" and a["score"] >= config.SCORE_WEIGHTS["venue_A"]
    oa = {"type": "preprint", "year": 2026, "sources": ["arXiv"], "institutions": ["Google (United States)"]}
    b = score.assess(rec(), {}, today, lambda _a: oa, embargo=[])
    assert b["eligible"] and b["strong_org"]


def test_filter_sends_submitted_and_unaffiliated_preprints_to_the_watchlist(tree):
    today = date(2026, 12, 15)
    a = score.assess(rec(comment="Submitted to ICLR 2027"), {}, today, no_oa, embargo=[])
    assert a["excluded_by"] is None and not a["eligible"] and a["venue"]["status"] == "preprint"
    w = score.assess(rec(comment="Accepted at a CVPR 2026 workshop"), {}, today, no_oa, embargo=[])
    assert not w["eligible"]


def test_filter_drops_off_topic(tree):
    a = score.assess(rec(title="Faster Diffusion via Step Distillation", abstract="Consistency distillation of a diffusion model."),
                     {}, date(2026, 12, 15), no_oa, embargo=[])
    assert a["excluded_by"] == "no dataset-condensation term"
    b = score.assess(rec(title="Reasoning traces for small models",
                         abstract="We build a distilled dataset of reasoning traces for instruction tuning data."),
                     {}, date(2026, 12, 15), no_oa, embargo=[])
    assert b["excluded_by"].startswith("off-topic")


# ------------------------------------------------------------------ embargo

def test_embargoed_title_is_dropped_by_the_filter():
    a = score.assess(rec(title="Secret Condensation Under Review for Pairs"), {}, date(2026, 12, 15), no_oa,
                     embargo=["secret condensation under review"])
    assert a["excluded_by"] == "embargo" and "venue" not in a


def test_curation_rejects_embargoed_candidates_without_any_model_call(tree, offline, monkeypatch):
    m = Models(monkeypatch)
    item = make_item(title="Secret Condensation Under Review: A Method")
    store.save_item(item)
    ctx = ctx_for()
    log = curate.curate_one(item, ctx)
    assert log["outcome"] == "dropped" and m.calls == []
    assert not store.queue_path(item["id"]).exists()
    assert not (config.CURATION_LOG / f"{item['id']}.json").exists()
    assert not list((config.DATA / "papers").glob("secret*"))


# ------------------------------------------------------------------ publish, provenance, tiers

def test_approved_entry_is_published_valid_and_records_its_real_reviewer(tree, offline, monkeypatch):
    Models(monkeypatch)
    monkeypatch.setattr(review, "codex_model", lambda: "gpt-test")
    item = make_item()
    store.save_item(item)
    ctx = ctx_for()
    log = curate.curate_one(item, ctx)
    assert log["outcome"] == "published", log["reason"]
    pid = log["paper_id"]
    assert pid == "foodd-2026"
    entry = yaml.safe_load((config.DATA / "papers" / f"{pid}.yaml").read_text())
    spec = importlib.util.spec_from_file_location("v", ROOT / "scripts" / "validate.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    assert list(v.validators()["papers"].iter_errors(entry)) == []
    assert entry["tier"] == "notable" and entry["status"]["depth"] == "full-text"
    assert entry["abstract"] == item["meta"]["abstract"] and entry["builds_on"] == ["dm-2023"]
    assert "weekly update" in entry["notes"] and "GPT" not in entry["notes"]  # model names stay in the run log
    ups = json.loads(config.UPDATES_FILE.read_text())
    assert ups[-1]["id"] == pid and ups[-1]["reviewed_by"] == "GPT gpt-test (Codex CLI)"
    assert item["arxiv"] in json.loads(config.ARXIV_CACHE.read_text())
    assert not store.queue_path(item["id"]).exists()


def test_fallback_reviewer_is_recorded_as_claude_not_gpt(tree, offline, monkeypatch):
    Models(monkeypatch, codex_error=llm_cli.CLIError("codex exited 1: boom"))
    item = make_item()
    store.save_item(item)
    log = curate.curate_one(item, ctx_for())
    assert log["outcome"] == "published"
    entry = yaml.safe_load((config.DATA / "papers" / f"{log['paper_id']}.yaml").read_text())
    assert "GPT" not in entry["notes"] and "Claude" not in entry["notes"]
    assert json.loads(config.UPDATES_FILE.read_text())[-1]["reviewed_by"].startswith("Claude opus (fallback")


def test_gpt_usage_limit_stops_unless_fallback_is_allowed(tree, monkeypatch):
    Models(monkeypatch, codex_error=llm_cli.UsageLimit("You've hit your usage limit"))
    monkeypatch.delenv("GPT_LIMIT_FALLBACK", raising=False)
    with pytest.raises(llm_cli.UsageLimit):
        review.review("paper", {}, 1)
    monkeypatch.setenv("GPT_LIMIT_FALLBACK", "1")
    monkeypatch.setattr(review, "_gpt_down", None)
    assert review.review("paper", {}, 1)["reviewer"].startswith("Claude opus (fallback")


@pytest.mark.parametrize("asked,venue,depth,expected", [
    ("landmark", {"name": "CVPR 2026", "status": "conference"}, "full-text", "catalogued"),
    ("core", {"name": "NeurIPS 2025", "status": "conference"}, "full-text", "catalogued"),
    ("notable", {"name": "arXiv 2026", "status": "preprint"}, "full-text", "catalogued"),
    ("notable", {"name": "WACV 2026", "status": "conference"}, "full-text", "catalogued"),
    ("notable", {"name": "CVPR 2026", "status": "conference"}, "abstract", "catalogued"),
    ("notable", {"name": "ICLR 2026", "status": "conference"}, "full-text", "notable"),
])
def test_unattended_tiers_never_exceed_notable(asked, venue, depth, expected):
    assert curate.clamp_tier(asked, venue, depth) == expected


def test_built_entry_never_landmark_or_core_even_if_the_model_says_so(tree):
    item = make_item()
    e = curate.build_entry(item, good_draft(tier="landmark"), "full-text", ["GPT x"], set(), atlas.papers(),
                           set(atlas.families()))
    assert e["tier"] == "catalogued"
    e2 = curate.build_entry(item, good_draft(), "abstract", ["GPT x"], set(), atlas.papers(), set(atlas.families()))
    assert e2["tier"] == "catalogued" and "explained" not in e2 and e2["status"]["depth"] == "abstract"


# ------------------------------------------------------------------ rollback

def test_validation_failure_rolls_back_the_file_and_cache(tree, offline, monkeypatch):
    Models(monkeypatch)
    calls = {"n": 0}

    def errors():
        calls["n"] += 1
        return [] if calls["n"] == 1 else ["data/papers/foodd-2026.yaml: something is wrong"]
    monkeypatch.setattr(curate, "validation_errors", errors)
    item = make_item()
    store.save_item(item)
    cache_before = config.ARXIV_CACHE.read_text()
    log = curate.curate_one(item, ctx_for())          # baseline computed in ctx_for -> first call
    assert log["outcome"] == "held" and "rolled back" in log["reason"]
    assert not (config.DATA / "papers" / "foodd-2026.yaml").exists()
    assert config.ARXIV_CACHE.read_text() == cache_before
    assert not config.UPDATES_FILE.exists()
    assert json.loads(store.queue_path(item["id"]).read_text())["curation"]["status"] == "held"


# ------------------------------------------------------------------ hold and retry

def test_retry_due_once_after_a_week():
    today = date(2026, 12, 18)
    held = {"status": "held", "reason": "x", "on": (today - timedelta(days=7)).isoformat(), "retried": False}
    assert store.retry_due(held, today)
    assert not store.retry_due({**held, "on": (today - timedelta(days=2)).isoformat()}, today)
    assert not store.retry_due({**held, "retried": True}, today)
    assert not store.retry_due({**held, "waiting_for_curator": True}, today)
    assert not store.retry_due({"status": "open"}, today)


def test_hold_then_one_retry_with_reason_then_waits_for_curator(tree, offline, monkeypatch):
    m = Models(monkeypatch, reviews=[REVISE], judge="hold")   # reviewer never approves; judge holds after the last revision
    item = make_item()
    store.save_item(item)
    log = curate.curate_one(item, ctx_for())
    assert log["outcome"] == "held" and "judge, after" in log["reason"]
    held = json.loads(store.queue_path(item["id"]).read_text())
    assert held["curation"]["retried"] is False and not held["curation"]["waiting_for_curator"]
    assert store.curatable([held], date.today()) == []                       # not this week
    later = date.today() + timedelta(days=config.HELD_RETRY_DAYS)
    assert store.curatable([held], later) == [held]                          # next week

    m.calls.clear()
    log2 = curate.curate_one(held, ctx_for())
    first_writer_prompt = next(c[2] for c in m.calls if c[1] == config.WRITER_MODEL)
    assert "<held_reason>" in first_writer_prompt and "judge, after" in first_writer_prompt
    assert log2["outcome"] == "held"
    final = json.loads(store.queue_path(item["id"]).read_text())
    assert final["curation"]["retried"] is True and final["curation"]["waiting_for_curator"] is True
    assert store.curatable([final], later + timedelta(days=30)) == []


def test_writer_rejection_needs_the_judge_and_is_recorded(tree, offline, monkeypatch):
    Models(monkeypatch, writer=[good_draft(decision="reject", reason="about LLM instruction data")], judge="reject")
    item = make_item(title="Not Really About Condensation")
    store.save_item(item)
    state: dict = {}
    log = curate.curate_one(item, ctx_for(state))
    assert log["outcome"] == "rejected"
    assert item["arxiv"] in state["rejected"]
    rej = list((config.DATA / "rejected").glob("*.yaml"))
    assert len(rej) == 1 and "weekly pipeline" in yaml.safe_load(rej[0].read_text())["notes"]


def test_usage_limit_stops_the_run_and_leaves_the_queue(tree, offline, monkeypatch):
    def limit(*a, **k):
        raise llm_cli.UsageLimit("usage limit")
    monkeypatch.setattr(llm_cli, "claude_json", limit)
    monkeypatch.setattr(llm_cli, "available", lambda: [])
    for n in (1, 2):
        store.save_item(make_item(arxiv=f"2612.0000{n}"))
    s = curate.run(10)
    assert s["usage_limit"] and s["attempted"] == 1
    assert all(i["curation"]["status"] == "open" for i in store.queue_items())


# ------------------------------------------------------------------ discovery helpers

def test_lookback_window_bounds():
    from datetime import datetime, timezone
    from pipeline import discover
    now = datetime(2026, 12, 18, tzinfo=timezone.utc)
    assert discover.lookback_days({}, now) == 7
    assert discover.lookback_days({"last_run": "2026-12-15T09:00:00+00:00"}, now) == 7
    assert discover.lookback_days({"last_run": "2026-10-01T09:00:00+00:00"}, now) == 78
    assert discover.lookback_days({"last_run": "2025-01-01T09:00:00+00:00"}, now) == 120


def test_openalex_arxiv_id_extraction():
    from pipeline import discover
    w = {"ids": {"doi": "https://doi.org/10.48550/arxiv.2601.01234"}, "locations": []}
    assert discover.arxiv_id_of(w) == "2601.01234"
    w2 = {"ids": {}, "locations": [{"landing_page_url": "http://arxiv.org/abs/2512.00042v2"}]}
    assert discover.arxiv_id_of(w2) == "2512.00042"


def test_parse_atom_reads_comment_and_journal_ref():
    xml = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
    <entry><id>http://arxiv.org/abs/2601.00001v2</id><title>A  Title</title><summary> An abstract. </summary>
    <published>2026-01-02T00:00:00Z</published><author><name>A B</name></author>
    <arxiv:comment>Accepted to ICLR 2026</arxiv:comment></entry></feed>"""
    r = sources.parse_atom(xml)[0]
    assert r["arxiv"] == "2601.00001" and r["title"] == "A Title" and r["comment"] == "Accepted to ICLR 2026"


def test_check_venues_ignores_submitted_comments():
    spec = importlib.util.spec_from_file_location("cv", ROOT / "scripts" / "check_venues.py")
    cv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cv)
    assert cv.from_arxiv_comment("Submitted to ICML 2026") is None
    assert cv.from_arxiv_comment("Under review at ICLR 2027") is None
    assert cv.from_arxiv_comment("Accepted to CVPR 2026") == ("CVPR", 2026)


# ------------------------------------------------------------------ rate limits: no retry loops

class _Resp:
    def __init__(self, code, payload=None, text=""):
        self.status_code, self._p, self.text, self.content = code, payload, text, b""

    def json(self):
        return self._p


@pytest.fixture
def fresh_limits(monkeypatch):
    from pipeline import discover
    monkeypatch.setattr(sources, "limited", set())
    monkeypatch.setattr(discover, "_oa_list_used", {"n": 0})
    monkeypatch.setattr(sources, "MIN_INTERVAL", 0)
    import time
    monkeypatch.setattr(time, "sleep", lambda s: (_ for _ in ()).throw(AssertionError(f"slept {s}s")) if s > 3 else None)


def test_a_429_is_not_retried_and_marks_the_source_unavailable(fresh_limits, monkeypatch):
    import requests
    calls = []
    monkeypatch.setattr(requests, "get", lambda url, **k: calls.append(url) or _Resp(429))
    assert sources.get("https://export.arxiv.org/api/query", {}) is None
    assert sources.get("https://export.arxiv.org/api/query", {}) is None
    assert len(calls) == 1 and "export.arxiv.org" in sources.limited


def test_fulltext_rate_limit_raises_instead_of_falling_back_to_the_abstract(fresh_limits, monkeypatch):
    import requests
    monkeypatch.setattr(requests, "get", lambda url, **k: _Resp(429))
    with pytest.raises(sources.SourceUnavailable):
        sources.fetch("2601.00001", "abstract")


def test_openalex_citations_stop_at_first_429(tree, fresh_limits, monkeypatch):
    import requests
    from pipeline import discover
    monkeypatch.setattr(discover, "landmark_work_ids", lambda dry: {"dm-2023": ["W1"], "mtt-2022": ["W2"]})
    calls = []
    monkeypatch.setattr(requests, "get", lambda url, **k: calls.append(url) or _Resp(429))
    out, status = discover.from_openalex(7, dry_run=True)
    assert out == {} and status.startswith("skipped") and len(calls) == 1
    assert discover.openalex_for_arxiv("2601.00001") is None and len(calls) == 1   # no further calls


def test_openalex_list_queries_are_capped(tree, fresh_limits, monkeypatch):
    import requests
    from pipeline import discover
    monkeypatch.setattr(discover, "landmark_work_ids", lambda dry: {"dm-2023": ["W1"]})
    page = {"results": [{"id": "https://openalex.org/W9", "ids": {"doi": "https://doi.org/10.48550/arxiv.2601.00009"},
                         "locations": [], "authorships": [], "referenced_works": ["https://openalex.org/W1"]}],
            "meta": {"next_cursor": "more"}}
    calls = []
    monkeypatch.setattr(requests, "get", lambda url, **k: calls.append(url) or _Resp(200, page))
    out, status = discover.from_openalex(7, dry_run=True)
    assert len(calls) == config.OPENALEX_MAX_LIST_QUERIES and status.startswith("partial")
    assert out["2601.00009"]["cites"] == ["dm-2023"]


def test_arxiv_rate_limit_stops_curation_and_keeps_the_queue(tree, monkeypatch):
    Models(monkeypatch)
    monkeypatch.setattr(curate, "refresh", lambda item: None)
    monkeypatch.setattr(curate, "validation_errors", lambda: [])

    def busy(aid, abstract):
        raise sources.SourceUnavailable("arxiv.org rate limit")
    monkeypatch.setattr(sources, "fetch", busy)
    for n in (1, 2):
        store.save_item(make_item(arxiv=f"2612.0000{n}"))
    s = curate.run(10)
    assert s["attempted"] == 1 and "rate limit" in s["source_unavailable"]
    assert all(i["curation"] == {"status": "open"} for i in store.queue_items())


def test_last_round_revision_goes_to_the_judge(tree, offline, monkeypatch):
    m = Models(monkeypatch, reviews=[REVISE], judge="approve")   # reviewer still has issues; judge approves the revision
    item = make_item()
    store.save_item(item)
    log = curate.curate_one(item, ctx_for())
    steps = [r["step"] for r in log["rounds"]]
    assert steps[-1] == "judge" and f"writer-revise-{config.REVIEW_ROUNDS}" in steps
    assert log["outcome"] == "published"
