#!/bin/bash
# Capture a terminal scrollback buffer, optionally waiting until it settles.
#
# Usage:
#   terminal_buffer.sh [--app Terminal|iTerm2|tmux|auto] [--max-chars 20000]
#                      [--tmux-session NAME] [--history 200]
#                      [--wait] [--timeout 60] [--interval 2] [--quiet 2]
#                      [--require-prompt]
#
# Output (one JSON line):
#   {"status":"ok|stable|timeout|no_window|unsupported|error", "app":"...",
#    "backend":"...", "text":"...", "chars":N, "truncated":false,
#    "rounds":N, "settled":true|false, "prompt_detected":true|false,
#    "elapsed_sec":X, "note":"..."}
#
# --wait            poll until the buffer stops changing (text-level, faster and
#                   more precise than screenshot diffing for long text output)
# --require-prompt  also require a shell prompt at the end of the buffer
#
# Backends: tmux capture-pane, Terminal and iTerm2 AppleScript. The AppleScript
# backends need an open window and may require a one-time Automation grant; when
# unavailable, fall back to watch_window.py --once --ocr.

set -u

APP="auto"
MAX_CHARS=20000
TMUX_SESSION=""
HISTORY=200
WAIT=0
TIMEOUT=60
INTERVAL=2
QUIET_NEEDED=2
REQUIRE_PROMPT=0

while [ $# -gt 0 ]; do
  case "$1" in
    --app) APP="$2"; shift 2 ;;
    --max-chars) MAX_CHARS="$2"; shift 2 ;;
    --tmux-session) TMUX_SESSION="$2"; shift 2 ;;
    --history) HISTORY="$2"; shift 2 ;;
    --wait) WAIT=1; shift ;;
    --timeout) TIMEOUT="$2"; shift 2 ;;
    --interval) INTERVAL="$2"; shift 2 ;;
    --quiet) QUIET_NEEDED="$2"; shift 2 ;;
    --require-prompt) REQUIRE_PROMPT=1; shift ;;
    *) APP="$1"; shift ;;
  esac
done

is_running() { pgrep -xq "$1"; }

capture_once() {
  local backend="$1" out
  case "$backend" in
    tmux)
      command -v tmux >/dev/null 2>&1 || return 1
      tmux ls >/dev/null 2>&1 || return 1
      if [ -n "$TMUX_SESSION" ]; then
        out=$(tmux capture-pane -p -S "-$HISTORY" -t "$TMUX_SESSION" 2>/dev/null)
      else
        out=$(tmux capture-pane -p -S "-$HISTORY" 2>/dev/null)
      fi
      ;;
    Terminal)
      is_running Terminal || return 1
      out=$(osascript -e 'tell application "Terminal"' -e 'if (count of windows) is 0 then error "no_window"' -e 'return contents of selected tab of front window' -e 'end tell' 2>/dev/null)
      ;;
    iTerm2)
      is_running iTerm2 || return 1
      out=$(osascript -e 'tell application "iTerm2"' -e 'if (count of windows) is 0 then error "no_window"' -e 'tell current session of current tab of current window' -e 'try' -e 'return text' -e 'on error' -e 'return contents' -e 'end try' -e 'end tell' -e 'end tell' 2>/dev/null)
      ;;
    *) return 1 ;;
  esac
  case "$out" in
    *[![:space:]]*) printf '%s' "$out" ;;
    *) return 1 ;;
  esac
}

pick_backend() {
  if [ "$APP" != "auto" ]; then
    printf '%s' "$APP"
    return 0
  fi
  for b in tmux iTerm2 Terminal; do
    if capture_once "$b" >/dev/null 2>&1; then
      printf '%s' "$b"
      return 0
    fi
  done
  return 1
}

emit() {
  STATUS="$1" BACKEND="$2" NOTE="$3" ROUNDS="$4" SETTLED="$5" PROMPT="$6" STARTED="$7" \
  APP_NAME="$APP" MAX_CHARS="$MAX_CHARS" python3 -c '
import json, os, sys, time
text = sys.stdin.read()
max_chars = int(os.environ.get("MAX_CHARS", "20000"))
truncated = len(text) > max_chars
if truncated:
    text = text[-max_chars:]
print(json.dumps({
    "status": os.environ["STATUS"],
    "app": os.environ["APP_NAME"],
    "backend": os.environ["BACKEND"],
    "text": text,
    "chars": len(text),
    "truncated": truncated,
    "rounds": int(os.environ["ROUNDS"]),
    "settled": os.environ["SETTLED"] == "1",
    "prompt_detected": os.environ["PROMPT"] == "1",
    "elapsed_sec": round(time.time() - float(os.environ["STARTED"]), 2),
    "note": os.environ["NOTE"],
}, ensure_ascii=False))
'
}

has_prompt() {
  # Only the last non-empty line counts; a bare '%' needs a non-digit before
  # the space so progress output such as 'Building... 45%' is not a prompt.
  printf '%s' "$1" | grep -v '^[[:space:]]*$' | tail -n 1 \
    | grep -qE '([$#>❯]|[^0-9.%] %)[[:space:]]*$'
}

now_ts() { python3 -c 'import time;print(time.time())'; }
over_budget() { python3 -c "print(1 if ($1 - $2) > $3 else 0)"; }

STARTED=$(now_ts)
BACKEND=$(pick_backend) || {
  if [ "$APP" = "tmux" ]; then
    printf '' | emit unsupported "$APP" "tmux is not installed or has no running session" 0 0 0 "$STARTED"
  else
    printf '' | emit unsupported auto "no tmux session and no readable Terminal/iTerm2 buffer; fall back to watch_window.py --once --ocr" 0 0 0 "$STARTED"
  fi
  exit 1
}

PREV=$(capture_once "$BACKEND") || {
  printf '' | emit no_window "$BACKEND" "backend returned no text; fall back to watch_window.py --once --ocr" 0 0 0 "$STARTED"
  exit 1
}

if [ "$WAIT" -eq 0 ]; then
  PROMPT=0
  if has_prompt "$PREV"; then PROMPT=1; fi
  printf '%s' "$PREV" | emit ok "$BACKEND" "single capture from $BACKEND buffer" 1 0 "$PROMPT" "$STARTED"
  exit 0
fi

ROUNDS=1
QUIET=0
SETTLED=0
CUR="$PREV"
while :; do
  NOW=$(now_ts)
  if [ "$(over_budget "$NOW" "$STARTED" "$TIMEOUT")" = "1" ]; then break; fi
  sleep "$INTERVAL"
  ROUNDS=$((ROUNDS + 1))
  NEXT=$(capture_once "$BACKEND") || break
  if [ "$NEXT" = "$CUR" ]; then
    QUIET=$((QUIET + 1))
  else
    QUIET=0
    CUR="$NEXT"
  fi
  if [ "$QUIET" -ge "$QUIET_NEEDED" ]; then
    SETTLED=1
    if [ "$REQUIRE_PROMPT" -eq 1 ]; then
      if has_prompt "$CUR"; then break; fi
    else
      break
    fi
  fi
done

PROMPT=0
if has_prompt "$CUR"; then PROMPT=1; fi
if [ "$SETTLED" = "1" ]; then
  printf '%s' "$CUR" | emit stable "$BACKEND" "buffer settled after $ROUNDS rounds" "$ROUNDS" 1 "$PROMPT" "$STARTED"
else
  printf '%s' "$CUR" | emit timeout "$BACKEND" "buffer still changing or no prompt within the timeout; report as in progress" "$ROUNDS" 0 "$PROMPT" "$STARTED"
fi
exit 0
