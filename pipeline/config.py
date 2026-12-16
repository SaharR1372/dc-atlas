"""
Configuration for the weekly update: where to look, what counts as on-topic, how candidates are
ranked, and where the working state lives. Data, not logic: tune this file, not the stages.

Every path is read at call time (`config.X`), so tests can point the pipeline at a temporary tree.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SCHEMA = ROOT / "schema"
SCRIPTS = ROOT / "scripts"
EMBARGO_FILE = ROOT / "embargo.local.txt"

# scripts/ is not a package; the admission rule and venue parsing live there (atlas_lib.py).
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

# ---------------------------------------------------------------- working state (never on main)
MONITOR = DATA / "monitor"
QUEUE = MONITOR / "queue"                 # one JSON file per candidate awaiting curation
WATCHLIST = MONITOR / "watchlist.json"    # candidates that did not meet the admission signals
STATE_FILE = MONITOR / "state.json"       # last run, seen ids
CURATION_LOG = MONITOR / "curation"       # one JSON log per candidate, every model round
SUGGESTIONS = MONITOR / "suggestions.jsonl"  # tier/family/setting ideas the pipeline may not act on
LAST_CURATE = MONITOR / "last-curate.json"   # summary of the last curation run (read by the shell script)
OPENALEX_IDS = MONITOR / "openalex-ids.json"  # landmark paper -> OpenAlex work ids

# ---------------------------------------------------------------- outputs that go to main
UPDATES_FILE = DATA / "updates.json"      # [{id, added_on, reviewed_by}] for "New this week"
ARXIV_CACHE = DATA / "cache" / "arxiv.json"
AWESOME_CACHE = DATA / "cache" / "awesome-candidates.json"
OPENALEX_CACHE = DATA / "cache" / "openalex.json"

# ---------------------------------------------------------------- discovery
ARXIV_CATEGORIES = ["cs.CV", "cs.LG", "cs.AI", "cs.CL"]
# Phrases searched server-side in arXiv titles and abstracts.
ARXIV_PHRASES = [
    "dataset distillation", "dataset condensation", "distilled dataset", "condensed dataset",
    "data condensation", "graph condensation",
]
MIN_LOOKBACK_DAYS = 7
MAX_LOOKBACK_DAYS = 120
OPENALEX_SLACK_DAYS = 14          # OpenAlex indexes with a lag; the dedupe absorbs the overlap
OPENALEX_MAX_LIST_QUERIES = 10      # anonymous list queries cost ~10 credits of ~100/day
USE_OPENALEX = os.environ.get("USE_OPENALEX", "1") != "0"
WATCHLIST_RECHECK_DAYS = 28       # re-check a watchlist candidate's venue/affiliations this often
WATCHLIST_RECHECK_MAX = 60        # per run
WATCHLIST_MAX_AGE_DAYS = 540      # forget watchlist candidates after ~18 months

# ---------------------------------------------------------------- relevance gate (no LLM)
# A candidate must contain at least one of these in its title or abstract (case-insensitive).
CORE_TERMS = [
    "dataset distillation", "dataset condensation", "data distillation", "data condensation",
    "distilled dataset", "distilled data", "condensed dataset", "condensed data", "condensed graph",
    "graph condensation", "graph distillation", "distilled images", "synthetic dataset distillation",
    "distilling datasets", "distilling a dataset", "condensing datasets", "condensing a dataset",
    "dataset compression",
]
# A candidate whose title has no core term and whose title or abstract hits one of these is about
# something else that shares the vocabulary (LLM data synthesis, model compression, ...).
OFF_TOPIC_TERMS = [
    "knowledge distillation for large language", "reasoning traces", "chain-of-thought distillation",
    "instruction tuning data", "instruction data synthesis", "synthetic instruction",
    "model compression", "quantization-aware", "network pruning", "speculative decoding",
    "policy distillation", "score distillation", "diffusion distillation", "consistency distillation",
    "few-step generation", "step distillation", "context distillation", "self-distillation",
]

# ---------------------------------------------------------------- ranking (no LLM)
SCORE_WEIGHTS = {
    "venue_A": 6.0,
    "venue_B": 4.0,
    "strong_org": 4.0,
    "core_in_title": 2.0,
    "has_code": 1.0,
    "mentions_atlas_paper": 2.0,
    "awesome_listed": 2.0,
    "cites_landmark": 1.0,
}

# ---------------------------------------------------------------- curation
MAX_PER_RUN = int(os.environ.get("MAX_PER_RUN") or 10)
WRITER_MODEL = os.environ.get("CLAUDE_MODEL") or "sonnet"
JUDGE_MODEL = os.environ.get("CLAUDE_JUDGE_MODEL") or "opus"
REVIEW_FALLBACK_MODEL = os.environ.get("REVIEW_FALLBACK_MODEL") or "opus"
REVIEW_ROUNDS = 2
HELD_RETRY_DAYS = 6               # a held candidate is retried once, the following week
WRITE_EXPLAINED = os.environ.get("WRITE_EXPLAINED", "1") != "0"
MIN_QUOTE_CHARS = 12              # normalized characters; shorter quotes prove nothing

# Unattended runs may assign only these tiers. landmark/core stay with the curator (D008).
AUTO_TIERS = ["notable", "catalogued"]
# `notable` needs a major venue (docs/classification-guide.md §2) and full text.
NOTABLE_VENUES = {"CVPR", "ICCV", "ECCV", "NeurIPS", "ICML", "ICLR", "TPAMI", "AAAI"}
JOURNAL_SERIES = {"TPAMI", "IJCV", "JMLR", "TMLR", "TIP", "TKDE", "PR", "NN", "VLDB"}
EXPLAINED_FIELDS = ["before", "problem", "idea", "method", "evidence", "limitations"]
