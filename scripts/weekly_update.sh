#!/usr/bin/env bash
# The weekly update of the Dataset Condensation Atlas (docs/pipeline.md). Runs on the curator's
# machine so Claude and GPT use existing subscriptions through the `claude` and `codex` CLIs, never
# API keys. Scheduled by scripts/setup_updater_mac.sh (launchd, Fridays 09:00); run by hand any time:
#
#     scripts/weekly_update.sh                 # full run, pushes when the gate passes
#     NO_PUSH=1 scripts/weekly_update.sh       # full run, commits locally in the clone, pushes nothing
#     DRY_RUN=1 scripts/weekly_update.sh       # discovery report only: no model calls, no commit, no push
#
# Works in its own clone ($UPDATER_DIR), never in a working copy someone is editing. Each run:
#   1. reset the clone to origin/main; restore the queue (data/monitor) from $QUEUE_DIR;
#      copy the private embargo list in (refuses to run without it)
#   2. discover:  python -m pipeline.run       (arXiv, Awesome list diff, OpenAlex citations)
#   3. curate:    python -m pipeline.curate    (write -> quote check -> review -> judge -> validate)
#   4. maintain:  scripts/check_venues.py --stale-days 60 --apply  (venues, affiliations, citations;
#                 a watchlist preprint that got published at a tier A/B venue becomes visible)
#   5. gate:      scripts/validate.py, pytest, `npm ci && npm run build` in site/; any failure: no push
#   6. commit "Weekly update: N papers added" (naming the reviewers actually used), push to main
#   7. save data/monitor back to $QUEUE_DIR (local only: review logs and held papers are not published)
set -euo pipefail

UPDATER_DIR="${UPDATER_DIR:-$HOME/.local/share/dc-atlas-updater}"
DEPLOY_KEY="${DEPLOY_KEY:-$HOME/.ssh/dc_atlas_deploy}"
LOG_DIR="${LOG_DIR:-$HOME/.local/state/dc-atlas-updater}"
QUEUE_DIR="${QUEUE_DIR:-$LOG_DIR/monitor}"   # queue, watchlist, review logs: kept on this machine only
EMBARGO_SRC="${DC_ATLAS_EMBARGO:-$HOME/Documents/VScode-GenAI/dc-atlas/private/embargo.txt}"
REPO_SLUG="SaharR1372/dc-atlas"

# launchd starts with a bare PATH; claude, codex (a Node script under nvm), node and python live in
# user locations.
NVM_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -1 || true)"
export PATH="$HOME/.local/bin:${NVM_BIN:+$NVM_BIN:}/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN OPENAI_API_KEY CODEX_API_KEY   # never paid API billing

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
mkdir -p "$LOG_DIR"
RUN_LOG="$LOG_DIR/run-$(date +%Y-%m-%d).log"
exec > >(tee -a "$RUN_LOG") 2>&1
echo "=== weekly update $(now) ==="

# One run at a time (mkdir is atomic everywhere; flock is not on macOS).
LOCK="$LOG_DIR/lock.d"
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -n "$(find "$LOCK" -maxdepth 0 -mmin +720 2>/dev/null)" ]; then
    echo "removing a stale lock (older than 12 hours)"; rm -rf "$LOCK"; mkdir "$LOCK"
  else
    echo "another run is in progress; exiting"; exit 0
  fi
fi
STATUS_NOTE=""
on_exit() {
  rc=$?
  if declare -F save_queue >/dev/null; then save_queue || true; fi
  rm -rf "$LOCK"
  if [ "$rc" -eq 0 ]; then
    echo "ok $(now)${STATUS_NOTE:+ ($STATUS_NOTE)}" > "$LOG_DIR/last-status"
  else
    echo "FAILED (exit $rc) $(now); see $RUN_LOG" > "$LOG_DIR/last-status"
    command -v osascript >/dev/null && osascript -e \
      "display notification \"Run failed (exit $rc). See $LOG_DIR\" with title \"Dataset Condensation Atlas weekly update\"" || true
  fi
}
trap on_exit EXIT

# ---- the private embargo list: no run without it
if [ ! -s "$EMBARGO_SRC" ]; then
  echo "embargo list not found or empty at $EMBARGO_SRC (set DC_ATLAS_EMBARGO); refusing to run"
  exit 2
fi

# ---- the clone
if [ -f "$DEPLOY_KEY" ]; then
  REPO_URL="git@github.com:$REPO_SLUG.git"
  export GIT_SSH_COMMAND="ssh -i $DEPLOY_KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
else
  REPO_URL="https://github.com/$REPO_SLUG.git"
fi
if [ ! -d "$UPDATER_DIR/.git" ]; then
  git clone -q "$REPO_URL" "$UPDATER_DIR"
fi
cd "$UPDATER_DIR"
git remote set-url origin "$REPO_URL"
git config user.name "Atlas weekly update"
git config user.email "SaharR1372@users.noreply.github.com"
git fetch -q origin
git checkout -q -B main origin/main
git reset -q --hard origin/main
git clean -qfd                      # untracked files go; ignored caches (OpenAlex, venv) stay
rm -rf data/monitor
if [ -d "$QUEUE_DIR" ]; then cp -R "$QUEUE_DIR" data/monitor; fi   # ignored by git on main
save_queue() { if [ -d "$UPDATER_DIR/data/monitor" ]; then mkdir -p "$(dirname "$QUEUE_DIR")"; rm -rf "$QUEUE_DIR.tmp"; cp -R "$UPDATER_DIR/data/monitor" "$QUEUE_DIR.tmp"; rm -rf "$QUEUE_DIR"; mv "$QUEUE_DIR.tmp" "$QUEUE_DIR"; fi; }
mkdir -p private && cp "$EMBARGO_SRC" private/embargo.txt

# ---- Python environment inside the clone (ignored by git, kept between runs)
if [ ! -x .venv/bin/python ]; then
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
      "$c" -m venv .venv; break
    fi
  done
fi
PY="$UPDATER_DIR/.venv/bin/python"
[ -x "$PY" ] || { echo "no Python 3.10+ found to create the virtual environment"; exit 1; }
STAMP=".venv/.deps-$(shasum pyproject.toml | cut -c1-12)"
if [ ! -f "$STAMP" ]; then
  "$PY" -m pip install -q --upgrade pip
  "$PY" -m pip install -q 'PyYAML>=6' 'jsonschema>=4.20,<5' 'requests>=2.31' 'pypdf>=4' 'pytest>=8'
  touch "$STAMP"
fi
export PATH="$UPDATER_DIR/.venv/bin:$PATH"   # so `python3` in site's prebuild is this environment

# ---- 1. the data on main must validate before anything is added
"$PY" scripts/validate.py --quiet > "$LOG_DIR/validate-start.txt" 2>&1 \
  || { tail -5 "$LOG_DIR/validate-start.txt"; echo "origin/main does not validate; stopping"; exit 1; }

if [ "${DRY_RUN:-0}" = "1" ]; then
  "$PY" -m pipeline.run --dry-run
  STATUS_NOTE="dry run"
  exit 0
fi

# ---- 2-3. discover and curate
"$PY" -m pipeline.run
rm -f data/monitor/last-curate.json
"$PY" -m pipeline.curate ${CURATE_ARGS:-} | tee "$LOG_DIR/curate-last.txt"
if [ -f data/monitor/last-curate.json ] && "$PY" -c 'import json,sys; sys.exit(0 if json.load(open("data/monitor/last-curate.json"))["usage_limit"] else 1)'; then
  STATUS_NOTE="usage limit reached; curation stopped early"
  echo "$STATUS_NOTE"
fi

# ---- 4. maintenance: venue re-check (promotes published watchlist preprints), citation counts
"$PY" scripts/check_venues.py --stale-days 60 --apply | tee "$LOG_DIR/venues-last.txt" \
  || echo "venue re-check failed; continuing (the gate below still validates everything)"

[ -f data/updates.json ] || echo "[]" > data/updates.json

# ---- 5. gate: nothing is pushed unless all three pass
echo "--- gate"
GATE=ok
"$PY" scripts/validate.py --quiet > "$LOG_DIR/validate-last.txt" 2>&1 || { echo "gate: validate.py failed"; GATE=fail; }
tail -1 "$LOG_DIR/validate-last.txt"
"$PY" -m pytest -q > "$LOG_DIR/pytest-last.txt" 2>&1 || { echo "gate: pytest failed"; GATE=fail; }
tail -1 "$LOG_DIR/pytest-last.txt"
( cd site && npm ci --no-audit --no-fund && npm run build ) > "$LOG_DIR/build-last.txt" 2>&1 \
  || { echo "gate: site build failed (see $LOG_DIR/build-last.txt)"; GATE=fail; }
if [ "$GATE" != "ok" ]; then
  echo "gate failed: nothing pushed. The clone at $UPDATER_DIR keeps this run's files for inspection."
  exit 3
fi

# ---- 6. commit to main
PATHS="data/papers data/rejected data/cache/arxiv.json data/cache/awesome-candidates.json data/citations.json data/updates.json"
N=$(git status --porcelain -- data/papers | grep -c '^??' || true)
REVIEWERS="$("$PY" - <<'PYEOF'
import json
try:
    s = json.load(open("data/monitor/last-curate.json"))
except (OSError, ValueError):
    s = {}
print("; ".join(s.get("reviewers") or []) or "none (no paper was added)")
PYEOF
)"
git add -- $PATHS
if ! git diff --cached --quiet; then
  git commit -q -F - <<EOF
Weekly update: $N papers added

Written by Claude ${CLAUDE_MODEL:-sonnet}; reviewed by: $REVIEWERS; approved by Claude ${CLAUDE_JUDGE_MODEL:-opus}.
Maintenance: venue and affiliation re-check (scripts/check_venues.py --stale-days 60), citation counts.
Gate passed: scripts/validate.py, pytest, site build.
EOF
  if [ "${NO_PUSH:-0}" = "1" ]; then
    echo "NO_PUSH=1: committed in the clone, not pushed"
  else
    git push -q origin main || { git pull -q --rebase origin main && git push -q origin main; }
    echo "pushed to main: $N papers added (reviewed by: $REVIEWERS)"
  fi
else
  echo "nothing to commit on main"
fi

# ---- 7. the queue is saved to $QUEUE_DIR by on_exit (also after a failed gate)
echo "=== done $(now) ==="
