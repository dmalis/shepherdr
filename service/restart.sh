#!/usr/bin/env bash
# Restarts an agent in its own tab, optionally as another agent. The new one
# starts beside the old one (same tab labels), gets a short handoff, then the
# old one ends, so the tab keeps its name and place. A coordinator restarted
# without an argv runs the assistant template again (edited instructions apply).
# Its workers get shepherdr.coordinator=<tab> so they stay nested under the new one.
# Usage: restart.sh <old address> [argv as JSON array]
# Prints the new agent's address.
# For the chat mod (mods/chat), two optional environment variables:
#   SHEPHERDR_RESTART_CHAT=<chat pane>  the new agent starts parked behind that chat pane
#                                   (shepherdr.chat label) instead of getting a pane in the tab.
#   SHEPHERDR_RESTART_RESUME=1          argv resumes the same conversation: no handoff is sent.
#   SHEPHERDR_RESTART_WHEN_IDLE=1       a chat picker leaves an active agent alone.
#   SHEPHERDR_RESTART_FRESH=1           Reset: a new conversation, no handoff from the old one (its screen or log);
#                                   a coordinator still gets its template's words and its running workers.
set -u
old=$1 argv=${2:-}
# #1431: a herdr-core started outside a login shell (launchd, ssh) runs this, and each terminal it starts, with only
# /usr/bin:/bin: hc, jq and the agent CLIs are looked for where they install too, after its own PATH. The same line
# as core/clean-env.js AGENT_PATH (test_restart keeps them equal); the new agent's command gets it as well.
apath='PATH="${PATH:+$PATH:}$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"; export PATH;'
eval "$apath"
# Another machine's agent (<machine>/<address>): this script runs there (its logs, templates and hc are
# that machine's), carried over hc like any cross-machine command; the new address comes back as
# <machine>/<address>, as this side names it.
if [[ "$old" == */* ]]; then
  on=${old%/*} here=${old##*/}
  envs=()
  [ -n "${SHEPHERDR_RESTART_CHAT:-}" ] && envs+=(--env "SHEPHERDR_RESTART_CHAT=$SHEPHERDR_RESTART_CHAT")
  [ -n "${SHEPHERDR_RESTART_RESUME:-}" ] && envs+=(--env "SHEPHERDR_RESTART_RESUME=1")
  [ -n "${SHEPHERDR_RESTART_WHEN_IDLE:-}" ] && envs+=(--env "SHEPHERDR_RESTART_WHEN_IDLE=1")
  [ -n "${SHEPHERDR_RESTART_FRESH:-}" ] && envs+=(--env "SHEPHERDR_RESTART_FRESH=1")
  [ -n "${SHEPHERDR_RESTART_GATE:-}" ] && envs+=(--env "SHEPHERDR_RESTART_GATE=1" --env "SHEPHERDR_RESTART_GATE_KIND=${SHEPHERDR_RESTART_GATE_KIND:-}" --env "SHEPHERDR_RESTART_GATE_LOG=${SHEPHERDR_RESTART_GATE_LOG:-}")
  # its own say on why it didn't (#980: a silent exit there read only as "It didn't restart"), kept apart from hc's
  errf=$(mktemp "${TMPDIR:-/tmp}/shepherdr-restart.XXXXXX")
  out=$(hc exec --on "$on" --stdin --timeout 300 ${envs[@]+"${envs[@]}"} -- bash -s "$here" "$argv" <"$0" 2>"$errf")
  code=$?
  why=$(grep -v '^[[:space:]]*$' "$errf" 2>/dev/null | tail -n 1)
  rm -f "$errf"
  new=$(tail -n 1 <<<"$out")
  if [ "$code" -ne 0 ] || [ -z "$new" ]; then
    state=$(hc machine ls --json 2>/dev/null | jq -r --arg m "${on%%/*}" '.machines[]? | select(.name == $m) | .state' 2>/dev/null)
    if [ -n "$state" ] && [ "$state" != connected ]; then echo "$on is offline. Try again once it's back." >&2
    elif [ -n "$why" ]; then echo "It didn't restart on $on: $why" >&2
    else echo "It didn't restart on $on." >&2; fi
    exit 1
  fi
  echo "$on/$new"
  exit 0
fi
info=$(hc get "$old" --json) || { echo "$old isn't running here any more." >&2; exit 1; }
get() { jq -r "$1 // empty" <<<"$info"; }
if [ -n "${SHEPHERDR_RESTART_WHEN_IDLE:-}" ]; then
  case $(get '.status.state') in
    working|blocked) echo "Wait for this turn to finish, then update." >&2; exit 1 ;;
  esac
fi
space=$(get '.labels["shepherdr.space"]') tab=$(get '.labels["shepherdr.tab"]') role=$(get '.labels["shepherdr.role"]')
# Assistants start from the assistant template (earlier ones from "coordinator").
case $(get .template) in assistant|coordinator) role=coordinator ;; esac
cwd=$(get .cwd) app=$(get .status.app) pid=$(get .foreground.pid) created=$(get .created_ms)
# A parked agent (behind a chat) has no tab labels: the chat names where it goes instead.
# A coordinator in Chat mode says where it lives in its own labels (its workers name that tab).
[ -n "$tab" ] || tab=$(get '.labels["shepherdr.coordinator.tab"]')
# Somewhere to start the new one: a tab, a chat, or (#980) a space alone: the service's own Assistant on a machine
# without the window (service/spaces.ts) has a space but no tab or chat, and restarts in the background there too.
if [ -z "$space" ] && [ -z "${SHEPHERDR_RESTART_CHAT:-}" ] && [ -z "$(get '.labels["shepherdr.chat"]')" ]; then
  echo "$old has no space, tab or chat to restart into." >&2
  exit 1
fi

# What the previous agent did: its screen, and its session log when we can find it (a reset carries none of it).
dir=${HERDR_APP_HOME:-$HOME/.config/herdr-app}/data/coordinator/handoff
[ -z "${SHEPHERDR_RESTART_FRESH:-}" ] && mkdir -p "$dir"
screen="$dir/$old-$(date +%s).txt"
[ -z "${SHEPHERDR_RESTART_FRESH:-}" ] && hc read "$old" --lines 400 >"$screen" 2>/dev/null
log=""
if [ -z "${SHEPHERDR_RESTART_FRESH:-}" ] && [ "$app" = claude-code ] && [ -n "$pid" ]; then
  # Its config folder: ~/.claude, or the CLAUDE_CONFIG_DIR it ran with (#1120: a profile, a dev container's).
  cfg="$HOME/.claude"
  if [ ! -f "$cfg/sessions/$pid.json" ]; then
    own=$({ if [ -r "/proc/$pid/environ" ]; then tr '\000' '\n' < "/proc/$pid/environ"; elif [ ! -d /proc/self ]; then ps -wwE -o command= -p "$pid" | tr ' ' '\n'; fi; } 2>/dev/null | sed -n 's/^CLAUDE_CONFIG_DIR=//p' | head -n 1)
    [ -n "$own" ] && cfg=$own
  fi
  sid=$(jq -r '.sessionId // empty' "$cfg/sessions/$pid.json" 2>/dev/null)
  [ -n "$sid" ] && log=$(find "$cfg/projects" -name "$sid.jsonl" 2>/dev/null | head -1)
fi
if [ -z "${SHEPHERDR_RESTART_FRESH:-}" ] && [ -z "$log" ] && [ -n "$created" ]; then
  log=$(find "$HOME/.claude/projects" "$HOME/.codex/sessions" "$HOME/.pi/agent/sessions" "$HOME/.local/share/opencode" \
      -type f \( -name '*.jsonl' -o -name '*.json' \) -newermt "@$((created / 1000))" 2>/dev/null \
    | xargs -r grep -l -F "\"$cwd\"" 2>/dev/null | xargs -r ls -t 2>/dev/null | head -1)
fi
was=${app:-the previous agent}
handoff="You are taking over this tab from $was ($old), which was restarted."
[ -n "$log" ] && handoff+=" Its session log is $log: read the recent part to pick up where it left off."
handoff+=" Its last screen is saved in $screen."
[ -n "${SHEPHERDR_RESTART_FRESH:-}" ] && handoff=""

if [ "$role" = coordinator ]; then
  workers=$( { hc ls --json | jq -r --arg c "$old" '.terminals[] | select(.parent == $c) | .address'
    hc ls --json --label "shepherdr.coordinator=$tab" | jq -r --arg c "$old" '.terminals[] | select(.address != $c) | .address'; } | sort -u)
  if [ -n "$workers" ]; then
    list=""
    for w in $workers; do
      hc label "$w" "shepherdr.coordinator=$tab" >/dev/null 2>&1
      list+=" $w ($(hc get "$w" --json | jq -r '.name // .labels.where // ""'))"
    done
    # dmalis/shepherdr#211: herdr-core sets a terminal's parent only as it starts, so these keep $old (or, for one an
    # earlier coordinator started, that one) as their parent, and the new one's hc wait --children any returns at
    # once without them. Say so, and how to watch them instead.
    handoff+="${handoff:+ }Workers the previous coordinator started, still running:$list. herdr-core keeps the coordinator that started each as its parent, so hc wait --children any doesn't cover them: watch each by its address with hc wait <t>, and tell each to report to you from now on."
  fi
fi

if [ -n "$tab" ]; then
  labels=(--label "shepherdr.space=$space" --label "shepherdr.tab=$tab")
else
  # #980: no tab (an Assistant the service started without the window): kept in the background under its space,
  # as the service starts it, so its space's chat finds the new one
  labels=(--keep --label "shepherdr.space=$space")
  v=$(get '.labels["shepherdr.coordinator.space"]'); [ -n "$v" ] && labels+=(--label "shepherdr.coordinator.space=$v")
fi
[ "$role" = coordinator ] && labels+=(--label shepherdr.role=coordinator)
# An agent in Chat mode (parked behind a chat pane) restarts parked behind the same chat.
chat=${SHEPHERDR_RESTART_CHAT:-$(get '.labels["shepherdr.chat"]')}
# The label holds the pane as its own machine names it, never a window's "<machine>/<pane>" (#761).
chat=${chat##*/}
if [ -n "$chat" ]; then
  origin=$(get '.labels["shepherdr.chat.origin"]'); origin=${origin:-$old}
  labels=(--keep --label "shepherdr.chat=$chat" --label "shepherdr.chat.origin=$origin")
  # What a coordinator chat finds its agent by (mods/chat), and where the coordinator lives.
  for k in shepherdr.chat.slot shepherdr.coordinator.space shepherdr.coordinator.tab; do
    v=$(get ".labels[\"$k\"]"); [ -n "$v" ] && labels+=(--label "$k=$v")
  done
  [ "$role" = coordinator ] && labels+=(--label shepherdr.role=coordinator)
fi
# The new agent never inherits a parent Claude Code session's markers the holder may carry (SHEP-86):
# the same line as core/clean-env.js CLEAN_ENV (test_repo keeps them equal).
clean='for v in $(env | sed -nE '"'"'s/^(CLAUDECODE|CLAUDE_PID|CLAUDE_CODE_[A-Za-z0-9_]+)=.*/\1/p'"'"' | grep -vE '"'"'^CLAUDE_CODE_(USE|SKIP|DISABLE|ENABLE|MAX|OAUTH|CLIENT|API|EVEN_MORE_DANGEROUSLY)_'"'"'); do unset "$v"; done;'
# dmalis/shepherdr#247: and it starts with Shepherdr's guard first on its PATH, as a fresh one does (core/clean-env.js
# GUARD, the same line; test_guard keeps them equal).
guard='g=$(shepherdr-task _guard-dir 2>/dev/null) && [ -d "$g" ] && export PATH="$g:$PATH" SHEPHERDR_GUARD_LIVE="${HC_SESSION:-default}";'
# The role templates' folder herdr-core reads (#1182; core/paths.js TEMPLATES_SH).
case "${XDG_CONFIG_HOME:-}" in /*) tdir="${XDG_CONFIG_HOME%/}/herdr-core/templates" ;; *) tdir="$HOME/.config/herdr-core/templates" ;; esac
tpl=$tdir/assistant.md
# MCP Apps: the agent's stdio MCP servers behind shepherdr-mcp, the folder's own too (core/clean-env.js MCP_WRAP, the same
# line; test_repo keeps them equal). shepherdr-mcp decides whether MCP Apps is on here; without it, the command as it was.
mcpwrap='w=$(shepherdr-mcp --wrap -- "$@" 2>/dev/null) && [ -n "$w" ] && eval "set -- $w";'
# dmalis/shepherdr#620: then an Assistant (Claude Code) gets a fresh copy of its project's vision by its documented
# system prompt flag, on a resume too (core/vision-start.js VISION_START, the same line; test_vision_start keeps them
# equal). shepherdr-task there decides; without it, the command as it was.
[ "$role" = coordinator ] && mcpwrap+=' v=$(shepherdr-task _assistant-vision -- "$@" 2>/dev/null) && [ -n "$v" ] && eval "set -- $v";'
# A coordinator restarted without an argv: the assistant template's own command and words.
own=""
[ -z "$argv" ] && [ "$role" = coordinator ] && own=$(awk '/^---[[:space:]]*$/ {f++; next} f == 1 && sub(/^command:[ \t]*/, "") {print; exit}' "$tpl" 2>/dev/null)
# argv's words into cmd. A read loop, not mapfile: macOS's /bin/bash is 3.2, which has no mapfile (#736).
argv_cmd() { local a; cmd=(); while IFS= read -r a; do cmd+=("$a"); done < <(jq -r '.[]' <<<"$argv"); }
# dmalis/shepherdr#754: a gated restart (SHEPHERDR_RESTART_GATE, rename's: not the person's own) reads its agent's
# provider stop again right here, before its start; one there, or no way to read it, and nothing starts (fail
# closed): the old one runs on, and the words say why
if [ -n "${SHEPHERDR_RESTART_GATE:-}" ]; then
  st=$(command -v shepherdr-task 2>/dev/null) || st="$HOME/.local/bin/shepherdr-task"
  gate=$([ -x "$st" ] && "$st" _log-stop --kind "${SHEPHERDR_RESTART_GATE_KIND:-}" --log "${SHEPHERDR_RESTART_GATE_LOG:-}" 2>&1) || {
    [ -n "$gate" ] || gate="The stop of its provider could not be read, so it was not started."
    echo "$gate" | tail -n 1 | sed "s/^shepherdr-task: //" >&2; exit 1; }
fi
if [ -n "${SHEPHERDR_RESTART_RESUME:-}" ] && [ -n "$argv" ]; then
  argv_cmd
  [ ${#cmd[@]} -gt 0 ] || exit 1
  new=$(hc run --bg --json --no-parent --cwd "$cwd" "${labels[@]}" --label "shepherdr.agent=$(basename "${cmd[0]}")" -- sh -c "$clean $apath $guard $mcpwrap"' exec "$@"' shepherdr-clean "${cmd[@]}" | jq -r '.address // empty')
elif [ -z "$argv" ] && [ "$role" = coordinator ] && [ -z "$own" ]; then
  new=$(hc run --bg --json --no-parent --cwd "$cwd" "${labels[@]}" assistant ${handoff:+"$handoff"} | jq -r .address)
else
  if [ -n "$own" ]; then
    own=${own#exec }
    line=$own key=$(basename "${own%% *}")
  else
    argv_cmd
    [ ${#cmd[@]} -gt 0 ] || exit 1
    key=$(basename "${cmd[0]}")
    # Codex runs its commands outside hc without --no-daemon.
    [ "$key" = codex ] && [[ " ${cmd[*]} " != *" --no-daemon "* ]] && cmd+=(--no-daemon)
    line=$(printf '%q ' "${cmd[@]}")
  fi
  msg=$handoff
  if [ "$role" = coordinator ]; then
    body=$(awk 'f>=2 {print} /^---[[:space:]]*$/ {f++}' "$tpl")
    msg=$body
    [ -n "$handoff" ] && msg+=$'\n\n'"$handoff"
  fi
  # hc delivers a template's first message once the agent is ready, so the
  # handoff goes in a one-off template, removed once it has started.
  one=shepherdr-handoff-$$
  # a reset's is no handoff: its chat says "New session" (core/chat-view.js briefLabel)
  [ -n "${SHEPHERDR_RESTART_FRESH:-}" ] && one=shepherdr-reset-$$
  file=$tdir/$one.md
  case $key in claude|codex) start="$clean $apath $guard set -- $line; $mcpwrap exec \"\$@\"" ;; *) start="$clean $apath $guard exec $line" ;; esac
  { printf -- '---\nname: %s\ndescription: A one-off Shepherdr handoff, removed after use.\ncommand: %s\n---\n' "$one" "$start"
    printf '%s\n' "$msg"; } >"$file"
  out=$(hc run --bg --json --no-parent --cwd "$cwd" "${labels[@]}" --label "shepherdr.agent=$key" "$one")
  rm -f "$file"
  new=$(jq -r '.address // empty' <<<"$out")
  # Some agents (Codex's animated start) never settle for hc: send once it reports a status.
  if [ -n "$new" ] && [ "$(jq -r '.first_message.sent' <<<"$out")" = false ]; then
    hc wait "$new" --timeout 90 >/dev/null 2>&1
    # SHEP-324: only into the agent itself, never a plain shell left where it was (it would run the words)
    fg=$(hc get "$new" --json 2>/dev/null | jq -r '.foreground.name // empty')
    # dmalis/shepherdr#495's review: nor into the agent's own menu (Codex's rate-limit switch, whose highlighted
    # choice the send's Enter would pick). Typed only once `shepherdr-task _on-menu` read its screen and found none (1);
    # on a menu, a screen it couldn't read, a shepherdr-task too old to say, or one hc refused (a start screen still open),
    # it waits for the person as every other send does: held (`_hold`, kept for days while the menu waits: --long),
    # and shepherdr-task's scheduler sends it once the menu is answered.
    case "${fg##*/}" in
      bash|zsh|fish|sh|dash|ksh|tcsh|csh|nu|xonsh|pwsh|powershell|elvish|"") ;;
      *) shepherdr-task _on-menu "$new" </dev/null >/dev/null 2>&1
         if [ $? -ne 1 ] || ! hc send "$new" "$msg" >/dev/null 2>&1; then
           printf '%s\n' "$msg" | shepherdr-task _hold "$new" --long >/dev/null 2>&1 ||
             printf '%s\n' "$msg" | shepherdr-task _hold "$new" >/dev/null 2>&1 ||
             echo "$new didn't get its handoff (its own menu may be open): its last screen is in $screen." >&2
         fi ;;
    esac
  fi
fi
[ -n "$new" ] || exit 1
hc kill "$old" >/dev/null 2>&1
hc rm "$old" >/dev/null 2>&1
echo "$new"
exit 0
