#!/usr/bin/env bash
# One-time setup of the weekly update on a Mac. Run from a working copy of the repository:
#     scripts/setup_updater_mac.sh --check        # check everything, change nothing
#     scripts/setup_updater_mac.sh                # install the weekly job (Fridays 09:00 local time)
#     scripts/setup_updater_mac.sh --create-key   # also create a deploy key for unattended pushes
#
# Installs the launchd agent com.dc-atlas.weekly-update, which runs a launcher in ~/.local/bin.
# launchd jobs may not read ~/Documents (macOS privacy protection), where the working copy usually
# lives, so:
#   - the launcher fetches the current scripts/weekly_update.sh from origin/main into the updater's
#     own clone (~/.local/share/dc-atlas-updater) and runs that copy;
#   - the private embargo list is copied to ~/.config/dc-atlas/embargo.local.txt, and the job is
#     told to read it from there (DC_ATLAS_EMBARGO). Re-run this script after editing the list.
# launchd runs a missed job when the Mac wakes, so a closed laptop just runs late.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.dc-atlas.weekly-update"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
KEY="$HOME/.ssh/dc_atlas_deploy"
LOG_DIR="$HOME/.local/state/dc-atlas-updater"
EMBARGO_SRC="${DC_ATLAS_EMBARGO:-$REPO/embargo.local.txt}"
EMBARGO_COPY="$HOME/.config/dc-atlas/embargo.local.txt"
REPO_SLUG="SaharR1372/dc-atlas"
MODE="${1:-}"
problems=0

NVM_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -1 || true)"
export PATH="$HOME/.local/bin:${NVM_BIN:+$NVM_BIN:}/opt/homebrew/bin:/usr/local/bin:$PATH"

ok()  { printf "  ok    %s\n" "$1"; }
bad() { printf "  TODO  %s\n" "$1"; problems=$((problems + 1)); }

echo "Tools:"
for t in git node npm claude codex; do
  if command -v "$t" >/dev/null; then ok "$t ($(command -v "$t"))"; else bad "install $t"; fi
done
PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    PY="$(command -v "$c")"; break
  fi
done
if [ -n "$PY" ]; then ok "python ($PY; the job creates its own virtual environment)"; else bad "install Python 3.10+"; fi

echo "Logins (subscriptions, not API keys):"
if command -v claude >/dev/null && claude auth status 2>/dev/null | grep -q '"loggedIn": true'; then
  ok "claude signed in"
else
  bad "run: claude   (sign in with your claude.ai account)"
fi
if command -v codex >/dev/null && codex login status 2>&1 | grep -qi "logged in"; then
  ok "codex signed in"
else
  bad "run: codex login   (without it, reviews fall back to Claude Opus and say so)"
fi

echo "Embargo list (D006):"
if [ -s "$EMBARGO_SRC" ]; then ok "found $EMBARGO_SRC"; else bad "create $EMBARGO_SRC (one title fragment per line); the job refuses to run without it"; fi

echo "GitHub push access for the unattended job:"
if [ ! -f "$KEY" ] && [ "$MODE" = "--create-key" ]; then
  mkdir -p "$HOME/.ssh"
  ssh-keygen -q -t ed25519 -N "" -C "dc-atlas weekly update" -f "$KEY"
fi
if [ -f "$KEY" ]; then
  if GIT_SSH_COMMAND="ssh -i $KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new" \
     git ls-remote "git@github.com:$REPO_SLUG.git" HEAD >/dev/null 2>&1; then
    ok "deploy key works (write access is checked on the first push)"
  else
    bad "add this key at GitHub -> repo Settings -> Deploy keys, tick 'Allow write access':"
    echo "        $(cat "$KEY.pub")"
  fi
else
  echo "  info  no deploy key at $KEY; pushes will use your normal git credentials"
  echo "        (run with --create-key to create one)"
fi

if [ "$MODE" = "--check" ]; then
  echo; echo "$problems item(s) to fix."; exit 0
fi

mkdir -p "$HOME/.local/bin" "$HOME/Library/LaunchAgents" "$LOG_DIR" "$(dirname "$EMBARGO_COPY")"
if [ -s "$EMBARGO_SRC" ]; then
  cp "$EMBARGO_SRC" "$EMBARGO_COPY"; chmod 600 "$EMBARGO_COPY"
fi

LAUNCHER="$HOME/.local/bin/dc-atlas-update"
cat > "$LAUNCHER" <<LEOF
#!/bin/bash
# Launcher for the dc-atlas weekly update (written by scripts/setup_updater_mac.sh).
# Lives outside ~/Documents, which macOS does not let launchd jobs read. Runs the copy of
# scripts/weekly_update.sh that is on origin/main, so the job always runs the current script.
set -euo pipefail
UPDATER_DIR="\${UPDATER_DIR:-\$HOME/.local/share/dc-atlas-updater}"
KEY="\${DEPLOY_KEY:-\$HOME/.ssh/dc_atlas_deploy}"
if [ -f "\$KEY" ]; then
  export GIT_SSH_COMMAND="ssh -i \$KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
  URL="git@github.com:$REPO_SLUG.git"
else
  URL="https://github.com/$REPO_SLUG.git"
fi
[ -d "\$UPDATER_DIR/.git" ] || git clone -q "\$URL" "\$UPDATER_DIR"
git -C "\$UPDATER_DIR" fetch -q origin main
script="\$(mktemp -t dc-atlas-update)"
git -C "\$UPDATER_DIR" show origin/main:scripts/weekly_update.sh > "\$script"
exec /bin/bash "\$script" "\$@"
LEOF
chmod +x "$LAUNCHER"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$LAUNCHER</string></array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>DC_ATLAS_EMBARGO</key><string>$EMBARGO_COPY</string>
    <key>PATH</key><string>$HOME/.local/bin:${NVM_BIN:+$NVM_BIN:}/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Weekday</key><integer>5</integer>
    <key>Hour</key><integer>9</integer>
    <key>Minute</key><integer>0</integer>
  </dict>
  <key>StandardOutPath</key><string>$LOG_DIR/launchd.log</string>
  <key>StandardErrorPath</key><string>$LOG_DIR/launchd.log</string>
</dict>
</plist>
EOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo
echo "Installed $LABEL (Fridays 09:00). Logs and status: $LOG_DIR (last-status)"
echo "Run one now:     $LAUNCHER            (DRY_RUN=1 or NO_PUSH=1 to try it safely)"
echo "Uninstall:       launchctl bootout gui/\$(id -u)/$LABEL && rm $PLIST $LAUNCHER"
[ "$problems" -eq 0 ] || echo "Fix the $problems TODO item(s) above first, or the runs will fail."
