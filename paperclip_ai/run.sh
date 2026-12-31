#!/usr/bin/env bash
set -e

OPTIONS=/data/options.json

export ANTHROPIC_API_KEY="$(jq -r '.anthropic_api_key // empty' "$OPTIONS")"
export OPENAI_API_KEY="$(jq -r '.openai_api_key // empty' "$OPTIONS")"
export BETTER_AUTH_SECRET="$(jq -r '.better_auth_secret' "$OPTIONS")"
export PAPERCLIP_PUBLIC_URL="$(jq -r '.public_url // empty' "$OPTIONS")"
export TELEGRAM_BOT_TOKEN="$(jq -r '.telegram_bot_token // empty' "$OPTIONS")"
export TELEGRAM_CHAT_ID="$(jq -r '.telegram_chat_id // empty' "$OPTIONS")"
export TELEGRAM_TARGET_ISSUE_ID="$(jq -r '.telegram_target_issue_id // empty' "$OPTIONS")"
export TELEGRAM_API_KEY="$(jq -r '.telegram_api_key // empty' "$OPTIONS")"

# Static vars (PAPERCLIP_HOME, PAPERCLIP_CONFIG, deployment mode/exposure,
# HOST/PORT/SERVE_UI) are baked in as Dockerfile ENV instead of exported here,
# so they're consistent for `docker exec` sessions too, not just this process tree.
#
# HOME is deliberately NOT overridden -- it stays at the upstream image's own
# default (/paperclip). Pointing it at /data/paperclip (for claude login
# persistence) caused Claude Code to report "not logged in" specifically when
# invoked by the real server process, for reasons we couldn't pin down in
# Paperclip's source. Since /paperclip itself isn't in Supervisor's persisted
# /data volume, we instead shadow just Claude's login state (.claude/,
# .claude.json) into a backup dir under $PAPERCLIP_HOME (which is persisted),
# restore it on boot below, and keep it synced while running. See DOCS.md.

mkdir -p "$PAPERCLIP_HOME"

# docker-entrypoint.sh only chowns /paperclip when USER_UID/USER_GID differ
# from the node user's default (1000:1000), which they don't here -- and it
# never touches $PAPERCLIP_HOME at all. Fix both ourselves before dropping to
# the node user: /data is root-owned by Supervisor, and /paperclip needs to
# be writable/readable by node regardless of which user happened to create
# files there first (e.g. a `docker exec` for `claude login` run without
# `-u node`, which would otherwise leave root-owned credentials that the
# real (node-uid) server process can't read).
chown -R node:node "$PAPERCLIP_HOME"
mkdir -p /paperclip

CLAUDE_BACKUP="$PAPERCLIP_HOME/claude-home"

# Restore Claude's login state from the persisted backup, if we have one
# (e.g. after an add-on update rebuilt the container and wiped /paperclip).
if [ -d "$CLAUDE_BACKUP/.claude" ]; then
  rm -rf /paperclip/.claude
  cp -a "$CLAUDE_BACKUP/.claude" /paperclip/.claude
fi
if [ -f "$CLAUDE_BACKUP/.claude.json" ]; then
  cp -a "$CLAUDE_BACKUP/.claude.json" /paperclip/.claude.json
fi
chown -R node:node /paperclip

# Secrets set from the ingress login page (e.g. .secrets/azdo_pat) live in
# persisted storage. Link them into HOME too, so agents can use
# ~/.secrets/azdo_pat. No backup/sync needed, unlike Claude's login state.
gosu node mkdir -p -m 700 "$PAPERCLIP_HOME/.secrets"
if [ ! -e /paperclip/.secrets ] && [ ! -L /paperclip/.secrets ]; then
  gosu node ln -s "$PAPERCLIP_HOME/.secrets" /paperclip/.secrets
fi

# Keep the backup in sync with whatever's live at /paperclip/.claude while
# the server runs, so a `docker exec` login (or a token refresh) gets
# captured automatically instead of requiring a manual step. Logins from the
# ingress page (below) also save immediately. Runs as root in the
# background; ownership under $CLAUDE_BACKUP doesn't matter since only this
# script ever reads it (unlike /paperclip/.claude itself, which the node-uid
# server process needs to read directly).
(
  while true; do
    sleep 60
    /claude_backup.sh
  done
) &

# Login page (Claude, Azure DevOps PAT), served through Home Assistant
# ingress (the add-on's "Open Web UI" button / sidebar panel). ttyd is a web
# terminal; the only thing it runs is claude_login.sh's fixed menu, never a
# shell. Port 7681 isn't published in config.yaml, so it's reachable only
# via Supervisor's ingress proxy (which requires a logged-in HA admin) on
# the internal add-on network. Restarted if it ever exits.
(
  while true; do
    ttyd --port 7681 --writable \
      --client-option titleFixed="Paperclip logins" \
      --client-option disableLeaveAlert=true \
      /claude_login.sh
    sleep 5
  done
) &

# Optional Telegram inbound bridge (see telegram_poll.sh): only starts if all
# four fields are configured on the Configuration tab. Team members can then
# reply in that Telegram chat and have it show up as a comment on the fixed
# target issue. Disabled (skipped entirely) by default -- nothing here talks
# to Telegram unless explicitly opted into.
if [ -n "$TELEGRAM_BOT_TOKEN" ] && [ -n "$TELEGRAM_CHAT_ID" ] \
  && [ -n "$TELEGRAM_TARGET_ISSUE_ID" ] && [ -n "$TELEGRAM_API_KEY" ]; then
  echo "Starting Telegram inbound poller (target issue: $TELEGRAM_TARGET_ISSUE_ID)"
  /telegram_poll.sh &
else
  echo "Telegram bridge not configured (telegram_bot_token/telegram_chat_id/telegram_target_issue_id/telegram_api_key), skipping"
fi

exec docker-entrypoint.sh node --import ./server/node_modules/tsx/dist/loader.mjs server/dist/index.js
