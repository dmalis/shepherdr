#!/bin/sh
# The PermissionRequest hook of Claude Code (each agent Shepherdr starts, in its launch --settings: dmalis/shepherdr#847;
# a Full access one's PreToolUse hook on its question tool) and Codex (~/.codex/hooks.json,
# and a task worker's own `shepherdr-task _allow`, which hands it what it doesn't allow itself, also on a
# machine that only runs tasks, where a sync keeps a copy in ~/.local/share/shepherdr-tools/ask/): lets
# the person answer a permission, a question (AskUserQuestion) or a plan (ExitPlanMode) on the
# agent's chat card, wherever they read it: the window, the web app, a phone.
#
# In a Herdr terminal ($HC_TERMINAL_ID), it leaves the request in data/chat-asks/req/ and waits for
# the chat's answer in data/chat-asks/ans/, which it prints as it is: the hook's decision, or
# nothing (answer in the terminal). Any error, or no answer in time, also means no decision. It
# never decides by itself. It waits whether or not a chat shows the agent right now (SHEP-91: a
# person away from the window still gets the card on the web); only without hc and jq, when it
# can't tell the terminal answered, does it wait just while a chat's flag is fresh (the window's
# chat touches data/chat-asks/open/<terminal> every few seconds while it shows the agent).
#
# The terminal stays a way to answer. Claude shows its own prompt while this waits, and keeps
# the hook running when the prompt is answered there (typed in the terminal, by another agent's
# `hc send`), so the hook watches for that itself: once Claude's own status (OSC 7501, `hc get`)
# has been blocked and isn't any more, or the terminal ended, Claude no longer waits on it. It
# leaves what happened in data/chat-asks/end/<id> ("Answered in the terminal", from Claude's log
# when it can tell) for the chat's card, then goes, so every copy (the card, Needs you, the
# counts) closes at once. Codex shows its prompt only once the hook is done: the card's "Answer
# in terminal" (or the window showing the terminal) hands it back. Codex shows nothing while it waits
# (just "Running hook", its task Working): so a Codex ask nothing picked up within a few seconds (the
# window's inbox and the web service mark each one they read in seen/<id>) goes back to Codex's own
# prompt at once (#1078, #1137, #1141, #1145, #1146), never a silent 30-minute wait.

t="${HC_TERMINAL_ID:-}"
[ -n "$t" ] || exit 0
case "$t" in */*|*..*) exit 0 ;; esac
d="${HERDR_APP_HOME:-$HOME/.config/herdr-app}/data/chat-asks"
flag="$d/open/$t"

# The chat's flag was touched in the last 15 seconds.
fresh() {
  m=$(stat -c %Y "$flag" 2>/dev/null || stat -f %m "$flag" 2>/dev/null) || return 1
  [ $(( $(date +%s) - m )) -le 15 ]
}
watch=0
command -v hc >/dev/null 2>&1 && command -v jq >/dev/null 2>&1 && watch=1
# Without hc and jq it can't see the terminal answered: only while a chat shows the agent.
[ "$watch" = 1 ] || fresh || exit 0
# A task worker runs its own hook too (shepherdr-task _allow: Codex's in its argv, Claude's in its
# --settings, SHEP-139), which hands this what it doesn't allow itself ($SHEPHERDR_ASK_CHAINED): the
# agent waits for both, so this copy steps aside. So does it for an Assistant started with this hook in its own
# --settings ("SHEPHERDR_ASK_CHAINED=1 sh …", core/ask-wait.js: its day-long wait, dmalis/shepherdr#670). Codex's is inside a -c value (hooks.PermissionRequest=...),
# never a word of its own: matching only a bare "_allow" put two cards up for each ask (#866).
# dmalis/shepherdr#670's review: an Assistant's launch --settings can be added only as it starts (core/vision-start.js
# eval, shepherdr-task _assistant-vision) or sit inside its start's sh -c line, where hc's record of its argv doesn't show
# them as words: its own process does. The processes this runs under, up to the agent's own (the first that names
# claude), are read for the launch's copy of this hook.
own_hook() {
  p=$PPID n=0
  while [ "$n" -lt 5 ] && [ "${p:-0}" -gt 1 ] 2>/dev/null; do
    if [ -r "/proc/$p/cmdline" ]; then
      a=$(tr '\000' ' ' < "/proc/$p/cmdline" 2>/dev/null)
      p=$(sed 's/.*) //' "/proc/$p/stat" 2>/dev/null | cut -d' ' -f2)
    else
      a=$(ps -ww -o args= -p "$p" 2>/dev/null) || return 1
      p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')
    fi
    case "$a" in *'"SHEPHERDR_ASK_CHAINED=1 sh '*) return 0 ;; *ask-hook.sh*) ;; *claude*) return 1 ;; esac
    n=$((n + 1))
  done
  return 1
}
[ -z "${SHEPHERDR_ASK_CHAINED:-}" ] && own_hook && exit 0
if [ -z "${SHEPHERDR_ASK_CHAINED:-}" ] && [ "$watch" = 1 ] \
  && hc get "$t" --json 2>/dev/null | jq -e '(.argv // []) as $a | ($a | index("_allow")) != null
       or any($a[]; tostring | startswith("hooks.PermissionRequest=") and contains(" _allow --command "))
       or (($a | index("--settings")) as $i | $i != null and (($a[$i + 1] // "") | tostring | (contains(" _allow --command ") or contains("SHEPHERDR_ASK_CHAINED=1 "))))' >/dev/null 2>&1; then
  exit 0
fi
# Codex's Approve for me (#1464): Codex runs this before its own automatic review, which answers the request (a
# risky one is refused and the agent told to ask the person), so a card here would only wait on the person.
if [ "$watch" = 1 ] && hc get "$t" --json 2>/dev/null | jq -e '(.argv // []) | index("--approve-for-me") != null or index("--not-so-yolo") != null' >/dev/null 2>&1; then
  exit 0
fi

began=$(date +%s)
id="$t.$began.$$"
req="$d/req/$id.json"
ans="$d/ans/$id.json"
end="$d/end/$id"
seen="$d/seen/$id"
# An answer it didn't take stays (dmalis/shepherdr#670's review): the app that wrote it sees it wasn't delivered and
# takes it back. One it takes, it renames first, and leaves its receipt once written, so the app knows it went.
done_() { rm -f "$req" "$req.tmp" "$ans.got" "$seen"; exit 0; }
# Over without a decision from here: why, for the card's quiet line, then go.
ended() { printf '%s\n' "$1" > "$end.tmp" 2>/dev/null && mv "$end.tmp" "$end" 2>/dev/null; done_; }
# Claude stops the hook itself when its prompt is refused or interrupted in the terminal.
trap 'ended "$(how declined)"' TERM INT HUP
mkdir -p "$d/req" "$d/ans" "$d/end" 2>/dev/null || exit 0
find "$d/end" "$d/seen" "$d/ans" -type f -mmin +1440 -delete 2>/dev/null
cat > "$req.tmp" 2>/dev/null && mv "$req.tmp" "$req" 2>/dev/null || done_
# dmalis/shepherdr#847: a Claude in Full access asks only its questions here, through a PreToolUse hook on its question
# tool (a PermissionRequest hook would switch off the developer's CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS:
# shepherdr-task's launch.py ask_hooks). Claude shows no prompt of its own while it runs, so nothing is answered in the
# terminal meanwhile; the card's answer (a PermissionRequest decision, core/asks.js) goes back in PreToolUse's words, and
# no decision (Answer in terminal) lets Claude ask in its terminal.
pre=0
grep -q '"hook_event_name" *: *"PreToolUse"' "$req" 2>/dev/null && pre=1
as_pre() {
  if command -v jq >/dev/null 2>&1; then
    jq -c '.hookSpecificOutput.decision // empty | select(.behavior == "allow" or .behavior == "deny")
      | {hookSpecificOutput: ({hookEventName: "PreToolUse", permissionDecision: .behavior}
        + (if .behavior == "allow" then (if .updatedInput then {updatedInput: .updatedInput} else {} end)
           else {permissionDecisionReason: (.message // "")} end))}'
  else
    python3 -c 'import json, sys
try:
    d = json.load(sys.stdin)["hookSpecificOutput"]["decision"]
except Exception:
    sys.exit(0)
o = {"hookEventName": "PreToolUse", "permissionDecision": d.get("behavior")}
if o["permissionDecision"] == "allow" and d.get("updatedInput"):
    o["updatedInput"] = d["updatedInput"]
elif o["permissionDecision"] == "deny":
    o["permissionDecisionReason"] = d.get("message") or ""
if o["permissionDecision"] in ("allow", "deny"):
    print(json.dumps({"hookSpecificOutput": o}))'
  fi
}
# Codex's request (its turn_id): how long a card may go unread before Codex asks in its terminal.
unseen=-1
# dmalis/shepherdr#670: how long the card waits, in seconds, as the hook's timeout in the CLI's settings: Claude
# Code's a day (bin/shepherdr HOOKS, shepherdr-task's launch.py CLAUDE_ASK_TIMEOUT), so a question asked while the person
# is away still has its card when they come back; Codex's 30 minutes (its hook's timeout, kept so Codex never asks to
# trust it again). SHEPHERDR_ASK_LIMIT: a shorter one, for tests.
limit=86400
if grep -q '"turn_id"' "$req" 2>/dev/null; then
  w="${SHEPHERDR_ASK_SEEN_WAIT:-20}"
  case "$w" in ''|*[!0-9]*) w=20 ;; esac
  unseen=$((w * 10 / 3))
  limit=1800
fi
case "${SHEPHERDR_ASK_LIMIT:-}" in ''|*[!0-9]*) ;; *) limit=$SHEPHERDR_ASK_LIMIT ;; esac
# "24 hours", "30 minutes": a wait as the card's line says it
# (to the nearest hour or minute: a worker's hook ends its wait seconds before its launch's own limit)
span() {
  if [ "$1" -ge 5400 ]; then echo "$(( ($1 + 1800) / 3600 )) hours"
  elif [ "$1" -ge 3300 ]; then echo "an hour"
  elif [ "$1" -ge 90 ]; then echo "$(( ($1 + 30) / 60 )) minutes"
  else echo "$1 seconds"; fi
}
# The words when the wait ran out (the CLI's timeout stopped this hook, or its own limit): the CLI still asks, in its
# terminal only. core/only-terminal.js reads them ("No answer in the app in …"), for the card that opens its terminal.
ranout() { echo "No answer in the app in $(span "$(( $(date +%s) - began ))"), so it waits in its terminal"; }

# Claude's own status now: blocked, working, idle, done; "gone" once the terminal ended.
status() {
  hc get "$t" --json 2>/dev/null | jq -r 'if .state == "live" then (.status | if type == "object" then .state else . end) // "" else "gone" end' 2>/dev/null
}
# How the prompt went, from Claude's log: the tool call this asks about and its result there
# (a refusal's result is written at once; an allowed call's only once it has run). $1: what
# no result there yet means.
how() {
  sleep 0.5
  r=$(python3 "$(dirname "$0")/ask-end.py" "$req" 2>/dev/null)
  [ "$r" = answered ] && { echo "Allowed in the terminal"; return; }  # dmalis/shepherdr#45: Claude's log shows it ran
  # dmalis/shepherdr#670: stopped with nothing in its log while it still asks on its screen, after at least the
  # shortest timeout Shepherdr gives this hook (30 minutes): the CLI's timeout, not a No or an Esc in the terminal
  if [ -z "$r" ] && [ "$1" = declined ] && [ "$watch" = 1 ] && [ "$(( $(date +%s) - began ))" -ge 1790 ] \
    && [ "$(status)" = blocked ]; then
    ranout
    return
  fi
  case "${r:-$1}" in
    declined) echo "Declined or interrupted in the terminal" ;;
    *) echo "Answered in the terminal" ;;
  esac
}
armed=0

# Up to its limit (the hook's timeout in the CLI's settings is the same).
i=0
while [ "$(( $(date +%s) - began ))" -lt "$limit" ]; do
  if [ -f "$ans" ] && mv "$ans" "$ans.got" 2>/dev/null; then
    # its receipt (ans/<id>.json.sent) only once the answer is written to the CLI: what the app counts as delivered
    if [ "$pre" = 1 ]; then as_pre < "$ans.got"; else cat "$ans.got"; fi 2>/dev/null && mv "$ans.got" "$ans.sent" 2>/dev/null
    done_
  fi
  if [ "$unseen" -ge 0 ] && [ ! -f "$seen" ] && [ "$i" -ge "$unseen" ]; then
    ended "No Shepherdr window or web page showed this card, so Codex asks in its terminal"
  fi
  if [ "$watch" = 1 ]; then
    case "$(status)" in
      blocked) [ "$pre" = 1 ] || armed=1 ;;   # a PreToolUse hook's agent shows no prompt of its own to answer
      gone) ended "Agent stopped" ;;
      working|idle|done) [ "$armed" = 1 ] && ended "$(how answered)" ;;
    esac
  else
    fresh || done_
  fi
  sleep 0.3
  i=$((i + 1))
done
ended "$(ranout)"
