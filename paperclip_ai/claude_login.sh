#!/usr/bin/env bash
# The only program the ingress web terminal (ttyd, started by run.sh) runs:
# a small fixed menu around `claude auth` and the Azure DevOps PAT file, so
# opening the add-on's web UI from Home Assistant gives you those logins and
# nothing else -- no shell, no Claude session. ttyd runs as root so this can refresh the
# persisted backup right after a login; every `claude` call itself drops to
# the node user with HOME=/paperclip, exactly how the Paperclip server
# invokes it (see the Dockerfile comment for why HOME must stay there).

AZDO_PAT_FILE="$PAPERCLIP_HOME/.secrets/azdo_pat"

as_node() {
  gosu node env HOME=/paperclip "$@"
}

show_status() {
  echo
  if as_node claude auth status --text; then
    :
  else
    echo "Not logged in."
  fi
  if [ -n "$ANTHROPIC_API_KEY" ]; then
    echo
    echo "Note: anthropic_api_key is set on the Configuration tab. Agents will"
    echo "bill against that API key instead of this login until you clear it."
  fi
  echo
  if [ -s "$AZDO_PAT_FILE" ]; then
    echo "Azure DevOps PAT: saved $(date -r "$AZDO_PAT_FILE" '+%Y-%m-%d %H:%M')"
  else
    echo "Azure DevOps PAT: not set"
  fi
  echo
}

save_login() {
  /claude_backup.sh && echo "Login state saved to persistent storage."
}

while true; do
  clear
  echo "=== Paperclip AI: logins ==="
  show_status
  echo "  1) Claude: log in with a Claude subscription (Pro/Max)"
  echo "  2) Claude: log in with an Anthropic Console account (API billing)"
  echo "  3) Claude: log out"
  echo "  4) Azure DevOps: set or replace PAT"
  echo "  5) Azure DevOps: remove PAT"
  echo "  6) Refresh status"
  echo
  read -r -p "Choose an option: " choice
  echo
  case "$choice" in
    1)
      echo "Open the URL below in your browser, authorize, then paste the code back here."
      echo
      /claude_auth_login.py
      save_login
      ;;
    2)
      echo "Open the URL below in your browser, authorize, then paste the code back here."
      echo
      /claude_auth_login.py --console
      save_login
      ;;
    3)
      as_node claude auth logout
      save_login
      ;;
    4)
      as_node /azdo_pat_set.py
      ;;
    5)
      as_node rm -f "$AZDO_PAT_FILE" && echo "Azure DevOps PAT removed from this add-on."
      echo "To revoke the PAT itself, use Azure DevOps > User settings > Personal access tokens."
      ;;
    *)
      continue
      ;;
  esac
  echo
  read -r -p "Press Enter to continue..." _
done
