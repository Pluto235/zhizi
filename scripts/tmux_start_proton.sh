#!/usr/bin/env bash
set -euo pipefail

SESSION_NAME="${1:-zhizi}"
ROOT_DIR="/home/server/zhizi"
START_SCRIPT="$ROOT_DIR/scripts/start_proton.sh"

tmux has-session -t "$SESSION_NAME" 2>/dev/null || tmux new-session -d -s "$SESSION_NAME" -c "$ROOT_DIR"
tmux send-keys -t "$SESSION_NAME" C-c
tmux send-keys -t "$SESSION_NAME" "$START_SCRIPT" Enter
tmux display-message -p -t "$SESSION_NAME" "started proton in session #S"
