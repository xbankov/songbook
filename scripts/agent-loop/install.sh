#!/usr/bin/env bash
# Install (or reinstall) the Songbook agent loop as a systemd user service.
# Run from a checkout of the repository: scripts/agent-loop/install.sh
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(git -C "$SRC" rev-parse --show-toplevel)"
AGENT_HOME="$HOME/.local/share/songbook-agent"

for cmd in git gh jq python3 npm flock timeout; do
  command -v "$cmd" >/dev/null || { echo "missing: $cmd" >&2; exit 1; }
done
gh auth status >/dev/null 2>&1 || { echo "gh is not logged in (gh auth login)" >&2; exit 1; }

mkdir -p "$AGENT_HOME/state/logs"
rm -rf "$AGENT_HOME/bin"
cp -r "$SRC" "$AGENT_HOME/bin"
rm -rf "$AGENT_HOME/skills"
cp -r "$REPO/.claude/skills" "$AGENT_HOME/skills"
git -C "$REPO" rev-parse HEAD:scripts/agent-loop HEAD:.claude/skills | sha1sum | cut -c1-40 > "$AGENT_HOME/bin/.tree"

if [[ ! -f "$AGENT_HOME/config.env" ]]; then
  cat > "$AGENT_HOME/config.env" <<CONF
# Songbook agent loop settings (docs/agent-loop.md). Restart the service after editing.
AGENT_REPO=$REPO
AGENT_MODEL=claude-opus-5-5
AGENT_EFFORT=medium
AGENT_MAX_OPEN_PRS=5
AGENT_MAX_FIX_ROUNDS=3
AGENT_REVIEW_HUMAN_PRS=1
CONF
fi

mkdir -p "$HOME/.config/systemd/user"
cp "$SRC/songbook-agent.service" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
echo "Installed to $AGENT_HOME."
echo "Preview:  $AGENT_HOME/bin/agent-loop.sh plan"
echo "Start:    systemctl --user enable --now songbook-agent"
