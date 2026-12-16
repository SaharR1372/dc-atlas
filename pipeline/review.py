"""
The independent reviewer: GPT (through the Codex CLI) fact-checks the writer's entry against the
same paper text. Every issue must carry a `paper_says` quote.

If codex is not installed, signed out, or fails for a reason other than a usage limit, the review
runs on Claude Opus in a fresh call instead. A GPT usage limit stops curation cleanly (the paper
waits for next week's GPT review) unless GPT_LIMIT_FALLBACK=1, which falls back to Opus as well.

Every review records the model that actually produced it (`reviewer`), and the entry and the
weekly commit carry that record: a fallback is never reported as a GPT review.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import config, llm_cli

PROMPTS = Path(__file__).parent / "prompts"

REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "in_scope", "issues", "notes"],
    "properties": {
        "verdict": {"type": "string", "enum": ["approve", "revise", "reject"]},
        "in_scope": {"type": "boolean"},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["field", "problem", "paper_says"],
                "properties": {
                    "field": {"type": "string"},
                    "problem": {"type": "string"},
                    "paper_says": {"type": "string"},
                },
            },
        },
        "notes": {"type": "string"},
    },
}

_gpt_down: str | None = None   # why GPT was given up on in this process, if it was


def codex_model() -> str:
    """The model codex will use: OPENAI_MODEL, else `model = ...` in ~/.codex/config.toml."""
    if os.environ.get("OPENAI_MODEL"):
        return os.environ["OPENAI_MODEL"]
    try:
        m = re.search(r'^\s*model\s*=\s*"([^"]+)"', (Path.home() / ".codex/config.toml").read_text(), re.M)
        return m.group(1) if m else "default"
    except OSError:
        return "default"


def instructions() -> str:
    return (PROMPTS / "reviewer.md").read_text()


def review(paper_text: str, entry: dict, round_no: int) -> dict:
    payload = (f"{paper_text}\n\nReview round {round_no}. The draft entry:\n"
               f"<entry>\n{json.dumps(entry, indent=2, ensure_ascii=False)}\n</entry>")
    return second_opinion(instructions(), payload)


def second_opinion(instr: str, payload: str, schema: dict | None = None) -> dict:
    global _gpt_down
    schema = schema or REVIEW_SCHEMA
    if _gpt_down is None and not llm_cli.codex_bin():
        _gpt_down = "codex not installed"
    if _gpt_down is None:
        task = (instr + "\n\nEverything to review is in the text on stdin. Do not use any tools, files "
                "or the web; judge only from that text. Reply with the JSON review only.")
        try:
            result = llm_cli.codex_json(task, payload, schema)
            result["reviewer"] = f"GPT {codex_model()} (Codex CLI)"
            return result
        except llm_cli.UsageLimit as e:
            if os.environ.get("GPT_LIMIT_FALLBACK") != "1":
                raise
            _gpt_down = f"GPT usage limit: {str(e)[:120]}"
        except llm_cli.CLIError as e:
            _gpt_down = str(e)[:200]
        print(f"   GPT unavailable, reviewing with Claude {config.REVIEW_FALLBACK_MODEL}: {_gpt_down[:120]}")
    # A fresh Claude call; raises UsageLimit itself if Claude is out too, which stops the run cleanly.
    result = llm_cli.claude_json(instr, payload, "Review as instructed. Everything to review is on stdin. "
                                 "Reply with the JSON review only.", schema, model=config.REVIEW_FALLBACK_MODEL)
    result["reviewer"] = f"Claude {config.REVIEW_FALLBACK_MODEL} (fallback: Codex unavailable)"
    result["fallback_reason"] = _gpt_down
    return result
