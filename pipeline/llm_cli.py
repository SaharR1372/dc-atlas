"""
Run Claude and GPT through their command-line tools, so curation uses the owner's existing
subscriptions instead of pay-per-token API keys.

- Claude: `claude -p` (Claude Code), signed in with a claude.ai account. Models: sonnet, opus, haiku.
- GPT:    `codex exec` (OpenAI Codex CLI), signed in with a ChatGPT account.

Both run with no tools, in an empty temporary directory, so they can only work from the text they
are given (D004), and with API-key variables removed from their environment, so a stray key can
never switch them to paid API billing. Large inputs go through stdin, never argv.

`codex` is a Node script usually installed under ~/.nvm/versions/node/<v>/bin, which launchd's bare
PATH does not include; `codex_bin()` finds it there and puts its directory (and so `node`) on PATH.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

TIMEOUT = 1800  # seconds; a full paper at high effort can take several minutes


class CLIError(RuntimeError):
    pass


class UsageLimit(CLIError):
    """The subscription's usage limit is reached: not the paper's fault, so stop and retry later."""


_LIMIT_MARKERS = ("hit your", "usage limit", "out of usage", "rate limit", "rate_limit",
                  "429", "too many requests", "quota", "limit reached")


def _fail(msg: str) -> CLIError:
    low = msg.lower()
    return UsageLimit(msg) if any(m in low for m in _LIMIT_MARKERS) else CLIError(msg)


def _env(drop: tuple[str, ...], extra_path: str | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in drop}
    if extra_path:
        env["PATH"] = extra_path + os.pathsep + env.get("PATH", "")
    return env


_API_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY")


def claude_bin() -> str | None:
    return shutil.which("claude") or next(
        (p for p in (str(Path.home() / ".local/bin/claude"), "/opt/homebrew/bin/claude",
                     "/usr/local/bin/claude") if os.access(p, os.X_OK)), None)


def codex_bin() -> str | None:
    found = shutil.which("codex")
    if found:
        return found
    cands = sorted(glob.glob(str(Path.home() / ".nvm/versions/node/*/bin/codex")))
    return cands[-1] if cands else None


def available() -> list[str]:
    """Names of missing required tools. Only claude is required: without codex the review falls
    back to Claude Opus, and the entry records that it did."""
    return [] if claude_bin() else ["claude"]


def claude_json(system: str, stdin_text: str, prompt: str, schema: dict,
                model: str | None = None) -> dict:
    model = model or os.environ.get("CLAUDE_MODEL") or "sonnet"
    exe = claude_bin()
    if not exe:
        raise CLIError("claude CLI not found")
    cmd = [
        exe, "-p", prompt,
        "--output-format", "json",
        "--json-schema", json.dumps(schema),
        "--system-prompt", system,
        "--tools", "",
        "--no-session-persistence",
        "--model", model,
    ]
    effort = os.environ.get("CLAUDE_EFFORT") or ("" if model == "haiku" else "high")
    if effort:
        cmd += ["--effort", effort]
    with tempfile.TemporaryDirectory() as cwd:  # empty cwd: no project files or CLAUDE.md
        r = subprocess.run(cmd, input=stdin_text, capture_output=True, text=True,
                           timeout=TIMEOUT, cwd=cwd, env=_env(_API_KEYS))
    try:
        out = json.loads(r.stdout)
    except json.JSONDecodeError:
        raise _fail(f"claude exited {r.returncode}: {(r.stderr or r.stdout)[-500:]}")
    if out.get("is_error") or out.get("structured_output") is None:
        raise _fail(f"claude failed ({out.get('subtype')}): {str(out.get('result'))[-500:]}")
    return out["structured_output"]


def codex_json(instructions: str, stdin_text: str, schema: dict) -> dict:
    exe = codex_bin()
    if not exe:
        raise CLIError("codex CLI not found")
    with tempfile.TemporaryDirectory() as cwd:
        schema_path = os.path.join(cwd, "schema.json")
        out_path = os.path.join(cwd, "out.json")
        with open(schema_path, "w") as fh:
            json.dump(schema, fh)
        cmd = [exe, "exec", "--skip-git-repo-check", "--ephemeral",
               "--sandbox", "read-only", "--output-schema", schema_path, "-o", out_path]
        if os.environ.get("OPENAI_MODEL"):
            cmd += ["-m", os.environ["OPENAI_MODEL"]]
        if os.environ.get("CODEX_EFFORT"):
            cmd += ["-c", f"model_reasoning_effort={os.environ['CODEX_EFFORT']}"]
        cmd.append(instructions)
        r = subprocess.run(cmd, input=stdin_text, capture_output=True, text=True, timeout=TIMEOUT,
                           cwd=cwd, env=_env(_API_KEYS, extra_path=os.path.dirname(exe)))
        if r.returncode != 0 or not os.path.exists(out_path):
            tail = (r.stderr or r.stdout)[-600:]
            if "sign in again" in tail or "401" in tail or "not logged in" in tail.lower():
                raise CLIError("codex is signed out; run `codex login` on this machine")
            raise _fail(f"codex exited {r.returncode}: {tail}")
        with open(out_path) as fh:
            return json.load(fh)
