"""An agent can't take down the session it runs in (SHEP-323; every agent's terminal since dmalis/shepherdr#247).

On 2026-11-23 a task's agent tried a throwaway herdr-core with `export HC_SESSION=<test>` in one shell call and a
bare `hc server stop` in the next. Each call is a new shell, so the export was gone: the terminal's own
HC_SESSION=shepherdr was back, and the stop took down Shepherdr's live core with every Assistant and task agent in it.

So every agent Shepherdr starts has a folder of small stand-ins first on its PATH: hc, herdr-core, systemctl,
launchctl, pkill, killall, kill, shepherdr, and cp, mv, install and ln. Each runs the real one, except for what would
stop, restart, replace or reconfigure the live session: `hc server stop|restart` aimed at a protected session,
`hc update`, systemctl or launchctl stopping or restarting herdr-core's or Shepherdr's units, pkill/killall naming
herdr-core or Shepherdr, kill aimed at their processes by number, `shepherdr install|update|uninstall|migrate|web|
secrets` on the real home, and copying, moving or linking over the live commands (~/.local/bin) or the live install
(~/.local/share/shepherdr's code). Those are refused with why and how to do it right (a throwaway session named on
the same command). Protected sessions: the one the agent runs in (SHEPHERDR_GUARD_SESSION for a task, SHEPHERDR_GUARD_LIVE
for any other agent, set at launch), Shepherdr's ("shepherdr") and the Herdr app's ("default").

Who gets it, all through this module:
- a task's agent and its reviewer (launch.py: guard_argv). SHEPHERDR_GUARD_SESSION also marks a task's terminal for
  what only the person may do (self_update.py, base.py, tools/sync/state.py), and nothing there can say yes for them;
- each space's Assistant, however it starts (assistant_argv; GUARD_SH in core/clean-env.js and service/restart.sh,
  run on the Assistant's own machine through `shepherdr-task _guard-dir`). Unlike a task, an Assistant may still do one
  of these when the person asked for exactly that: it puts SHEPHERDR_GUARD_ASKED=1 on that one command;
- the reviewers and helpers an agent starts itself (`hc run … --label shepherdr.role=reviewer|helper … -- <command>` on a
  protected session, or --on another machine): hc runs a child in herdr-core's environment, not its caller's, so the
  stand-in hc starts the command after `--` through shepherdr-guard, which also puts the guard first inside a leading
  `env "PATH=…"` (a reviewer's command, settings.py) (SHEPHERDR_GUARD_SESSION: no yes word, it never speaks for the person).
The person's own terminals (the web app's Terminal, their shell) are never guarded.

dmalis/shepherdr#889: nor does its `gh pr merge` publish a personal email as the merge commit's author. Without
`--author-email`, the stand-in gh adds the no-reply address Shepherdr's own merges name (merge_guard.no_reply, through
`shepherdr-task _merge-author`), or refuses the merge saying why when there is none. Every other gh call runs as typed.

dmalis/shepherdr#212: nor can it press keys in a reviewer's or helper's screen (`hc keys` on a terminal labelled
shepherdr.role=reviewer or helper, by name or t-id, on a protected session; the real hc's `get` says): their trust, sign-in and start screens are the person's to answer (AGENTS.md "Nothing that risks a
ban").

It fails open: a guard folder that can't be written, or a shepherdr-task too old to say where it is, starts the agent
without it, and a check that can't look (no ps, an unreadable folder) lets the command through. A broken seatbelt
must never stop agents from starting or hc from working.

It's a guard against mistakes, not against an agent set on getting round it: a full path to the real command, the
shell's own `kill` builtin, an rc file or command that puts the real folder first on PATH again, `hc run` of a
template (an Assistant revived or restarted from the stock one), and writing a file with `>` or tee all get round it
(docs/guard.md).
"""
import os
import shlex
import time

from . import durable
from .boundary import INSIDE, UNREACHABLE, UNREACHABLE_NEXT
from .base import SESSION, plugin_on
from .guard_intent import SWITCH as INTENT, risky_sh
from .wait_words import wait_line

GUARDED = ("hc", "herdr-core", "systemctl", "launchctl", "pkill", "killall", "kill", "shepherdr", "cp", "mv", "install", "ln",
           "gh")

# One POSIX sh script for every name: it looks at $0's name, then runs the next one of that name on PATH after its
# own folder. Exit 77 when it refuses.
SCRIPT = r'''#!/bin/sh
# Shepherdr's guard (SHEP-323, dmalis/shepherdr#247): an agent can't take down the live session it runs in. Written
# by shepherdr-task (shepherdr_task/guard.py); edits here are overwritten.
me=${0##*/}
here=$(cd "${0%/*}" 2>/dev/null && pwd -P)
task=${SHEPHERDR_GUARD_SESSION:-}
own=${SHEPHERDR_GUARD_SESSION:-${SHEPHERDR_GUARD_LIVE:-shepherdr}}

refuse() {
  # an Assistant (never a task) does it when the person asked for exactly that: SHEPHERDR_GUARD_ASKED=1 on the command
  if [ -z "$task" ] && [ "${SHEPHERDR_GUARD_ASKED:-}" = 1 ]; then
    echo "Shepherdr's guard let \`$me\` through: the person asked for it (SHEPHERDR_GUARD_ASKED=1)." >&2
    return 0
  fi
  echo "Shepherdr refused: $1" >&2
  echo "An agent's terminal can't stop, restart, update or reconfigure the live session it runs in ($own), nor" >&2
  echo "Shepherdr's own services. Tests use a throwaway session named on the same command, every time:" >&2
  echo "  HC_SESSION=<throwaway> hc server stop     (an export from an earlier shell call is gone)" >&2
  if [ -n "$task" ]; then
    echo "If the person wants the live one changed, they do it from their own terminal." >&2
  else
    echo "Only if the person asked you for exactly this, in their own words, run it again marked as theirs:" >&2
    echo "  SHEPHERDR_GUARD_ASKED=1 $me ...     (never for a test, and never on your own)" >&2
  fi
  exit 77
}

protected() {
  # dmalis/shepherdr#848: Insiders' session is live too, whichever channel's agent asks
  case "$1" in "$own"|shepherdr|default|shepherdr-insiders) return 0 ;; esac
  return 1
}

if [ "$me" = shepherdr-guard ]; then
  # `shepherdr-guard <session> <command>`: how the stand-in hc starts a reviewer's or helper's command (below). Its
  # command often begins `env "PATH=<the CLI's folders>:$PATH" ...` (settings.py), which would put the real hc first
  # again: this folder goes first inside that PATH too.
  # (and its mark, which an `env -i` would drop, goes in again just before the command)
  s=${1:-shepherdr}
  export PATH="$here:$PATH" SHEPHERDR_GUARD_SESSION="$s"
  shift
  case "${1:-}" in
    env|*/env)
      n=$# i=0 pre=1 skip= clean= haspath=
      for a in "$@"; do
        i=$((i + 1))
        if [ "$i" -gt 1 ] && [ -n "$pre" ]; then
          if [ -n "$skip" ]; then skip=
          else
            case "$a" in
              PATH=*) a="PATH=$here:${a#PATH=}" haspath=1 ;;
              -i|--ignore-environment|-) clean=1 ;;
              -u|-C|-S|--unset|--chdir|--split-string) skip=1 ;;
              -*|*=*) ;;
              *) pre=
                 # an emptied environment with no PATH of its own: this guard's own (itself first, then the
                 # install's own places, where the real hc is)
                 [ -n "$clean" ] && [ -z "$haspath" ] && set -- "$@" "PATH=$PATH:$HOME/.local/bin:/usr/local/bin"
                 set -- "$@" "SHEPHERDR_GUARD_SESSION=$s" \
                   ${SHEPHERDR_BOUNDARY_AGAIN:+"SHEPHERDR_BOUNDARY_AGAIN=$SHEPHERDR_BOUNDARY_AGAIN"} \
                   ${SHEPHERDR_BOUNDARY:+"SHEPHERDR_BOUNDARY=$SHEPHERDR_BOUNDARY"} ;;
            esac
          fi
        fi
        set -- "$@" "$a"
      done
      shift "$n" ;;
  esac
  exec "$@"
fi

task_cli() {
  # 0, and $ht: this machine's shepherdr-task (on PATH, else where the install puts it)
  ht=$(command -v shepherdr-task 2>/dev/null) || ht=$HOME/.local/bin/shepherdr-task
  [ -x "$ht" ]
}

on_menu() {
  # 0: terminal $1 shows its agent's own menu open now (shepherdr-task _on-menu, shepherdr_task/agent_menu.py). Asked
  # even after the decision (guard_intent.py) let the call through: a run there may only mean it couldn't read the
  # terminal (review round 1 of layer 11)
  task_cli || return 1
  "$ht" _on-menu "$1" </dev/null >/dev/null 2>&1
}

may_wait() {
  # 0: the caller may wait on terminal $1 with wait-for, its own reviewer or helper (shepherdr-task _may-wait, wait-for's
  # own checks, dmalis/shepherdr#584). An older shepherdr-task, or none, says no: the refusal names no wait it can't run.
  task_cli || return 1
  "$ht" _may-wait "$1" </dev/null >/dev/null 2>&1
}

talk_to() {
  # The terminal `hc send|keys` types into ($1: send or keys, then its words): the first word after the command that
  # is neither an option nor an option's value (send: --if <status> and --timeout <s>, also as --if=idle; --force,
  # --json, --wait and -h take none; keys: --json), in any order, and after `--` every word is one. An option hc
  # doesn't know may take a value, so then the next word is checked too (first, second). A "help" or --help word is no
  # way through either: the menu check runs all the same (dmalis/shepherdr#495's review: `hc send --if idle t9 msg`
  # checked "idle", `hc send t9 help` skipped the check, and both reached the core).
  first= second=
  t_seen= t_end= t_val= t_odd=
  for a in "$@"; do
    if [ -z "$t_seen" ]; then
      case "$a" in -*) ;; *) t_seen=1 ;; esac   # hc's own options, then the command's name
      continue
    fi
    if [ -n "$t_val" ]; then t_val=; continue; fi
    if [ -z "$t_end" ]; then
      case "$a" in
        --) t_end=1; continue ;;
        --if|--timeout) t_val=1; continue ;;
        --if=*|--timeout=*|--force|--json|--wait|-h|--help) continue ;;
        -*) [ -n "$first" ] || t_odd=1; continue ;;
      esac
    fi
    if [ -z "$first" ]; then
      first=$a
      [ -n "$t_odd" ] || return 0
    else
      second=$a
      return 0
    fi
  done
  return 0
}

hc_check() {
  cmd= sub= on= kid= dash= help=
  for a in "$@"; do
    if [ -n "$dash" ]; then continue; fi
    case "$a" in
      --) dash=1 ;;
      -h|--help) help=1 ;;
      --on|--on=*) on=1 ;;
      shepherdr.role=reviewer|shepherdr.role=helper|--label=shepherdr.role=reviewer|--label=shepherdr.role=helper) kid=1 ;;
      -*) ;;
      *) if [ -z "$cmd" ]; then cmd=$a; elif [ -z "$sub" ]; then sub=$a; fi ;;
    esac
  done
  # `hc help …` is help (it matches nothing below); a later "help" word is a name, a key or text
  target=${HC_SESSION:-default}
  case "$cmd" in send|keys)
    # never-stalls 4a: nor type or press keys into any agent's own menu open on its screen (Codex's rate-limit switch:
    # the send's Enter would answer it). shepherdr-task reads its screen (`_on-menu`); none here, or no read, lets it go.
    talk_to "$@"
    sub=$first
    if [ -z "$on" ] && protected "$target"; then
      for t in "$first" "$second"; do
        [ -n "$t" ] && on_menu "$t" || continue
        echo "Shepherdr refused: \`$me $cmd $t\` would answer the agent's own menu open on that screen." >&2
        echo "That menu is the person's to answer in its terminal (Shepherdr shows them where it waits under Needs you)," >&2
        echo "never an agent's: don't send it messages or press keys in it." >&2
        # dmalis/shepherdr#584: your own reviewer or helper is waited on as the briefs say (wait_words.py)
        if may_wait "$t"; then
          echo "Wait for it (@WAIT_T@)." >&2
        else
          echo "Leave it until they have answered it." >&2
        fi
        exit 77
      done
    fi ;;
  esac
  # -h/--help prints hc's help and does nothing else
  [ -n "$help" ] && return 0
  case "$cmd" in
    server)
      case "$sub" in stop|restart)
        protected "$target" && refuse "\`$me server $sub\` here would $sub the live session \"$target\"" ;;
      esac ;;
    update) refuse "\`$me update\` replaces the herdr-core every live session runs on" ;;
    keys)
      # dmalis/shepherdr#212: a worker pressed keys on its reviewer's folder-trust screen. Known by its role label,
      # whichever address names it (its name or its t-id), by either name (an older one until rename.py relabels it).
      if protected "$target" && [ -n "$sub" ] && [ -n "$real" ] &&
         "$real" get "$sub" </dev/null 2>/dev/null | grep -Eq '"(shepherdr|herdr)\.role": ?"(reviewer|helper)"'; then
        echo "Shepherdr refused: \`$me keys $sub\` would press keys in your reviewer's or helper's own screen." >&2
        echo "Its trust, sign-in and start screens are the person's to answer: tell them \"Your reviewer is waiting on a" >&2
        if may_wait "$sub"; then
          echo "startup screen; answer it in its terminal\", then wait for it (@WAIT_SUB@)." >&2
        else
          echo "startup screen; answer it in its terminal\", then leave it to them." >&2
        fi
        exit 77
      fi ;;
    run)
      # dmalis/shepherdr#247: a reviewer or helper it starts runs in herdr-core's environment, not this one: it gets
      # the guard the same way (wrapped below). On another machine (--on), that machine's own guard folder, from its
      # own shepherdr-task, and the session it runs in.
      if [ -n "$dash" ] && [ -n "$kid" ]; then
        if [ -n "$on" ]; then wrap=on; elif protected "$target"; then wrap=1; fi
      fi
      # Inside the execution boundary (docs/boundary.md, stage 1): herdr-core starts the command outside this
      # sandbox, as its owner, so it starts through the boundary's runner again. It stops a slip, not an agent set on
      # leaving: hc by its full path, or without this variable, gets past it (stage 2 closes that).
      if [ -z "$on" ] && [ -n "${SHEPHERDR_BOUNDARY_AGAIN:-}" ]; then
        [ -n "$dash" ] || refuse "inside the execution boundary, \`$me run\` needs \`--\` before its command, so that starts inside it too"
        again=1
        # and with this guard first on its PATH, labelled or not, so its own next hc run is seen here too
        [ -n "$wrap" ] || wrap=1
      fi ;;
    serve|hold)
      protected "$target" && refuse "\`$me $cmd\` here would start a second core on the live session \"$target\"" ;;
  esac
  return 0
}

systemctl_check() {
  verb= hit=
  for a in "$@"; do
    case "$a" in
      stop|restart|try-restart|reload-or-restart|try-reload-or-restart|kill|disable|mask|isolate|reload|edit|revert|link|set-property)
        [ -z "$verb" ] && verb=$a ;;
      -*) ;;
      hc-serve*|hc-hold*|hc-shutdown*|herdr-core*|shepherdr*|shepherdr-*) hit=$a ;;
    esac
  done
  [ -n "$verb" ] && [ -n "$hit" ] && refuse "\`systemctl $verb $hit\` would touch the live herdr-core or Shepherdr"
  return 0
}

launchctl_check() {
  # macOS: Shepherdr's service is dev.shepherdr.service (launchd)
  verb= hit=
  for a in "$@"; do
    case "$a" in
      stop|kill|kickstart|bootout|unload|remove|disable) [ -z "$verb" ] && verb=$a ;;
      -*) ;;
      *shepherdr*|*herdr*) hit=$a ;;
    esac
  done
  [ -n "$verb" ] && [ -n "$hit" ] && refuse "\`launchctl $verb $hit\` would touch the live herdr-core or Shepherdr"
  return 0
}

kill_check() {
  for a in "$@"; do
    case "$a" in
      hc|*herdr-core*|*shepherdr*|*hc-serve*|*hc-hold*|*"service/main.ts"*)
        refuse "\`$me $a\` would end the live herdr-core or Shepherdr" ;;
    esac
  done
  return 0
}

pid_check() {
  # kill by number (not the shell's own builtin: `env kill`, `xargs kill`): what that process is, by ps
  # signal 0 only asks whether the process is there
  prev=
  for a in "$@"; do
    case "$a" in -0|-s0|-SIG0|--signal=0) return 0 ;; 0) case "$prev" in -s|-n|--signal) return 0 ;; esac ;; esac
    prev=$a
  done
  for a in "$@"; do
    p=${a#-}
    case "$p" in ''|*[!0-9]*) continue ;; esac
    [ "$p" -gt 1 ] 2>/dev/null || continue
    c=$(ps -o comm= -p "$p" 2>/dev/null) || continue
    l=$(ps -ww -o args= -p "$p" 2>/dev/null)
    case "${c##*/}" in herdr-core|hc) refuse "\`kill $a\` would end the live herdr-core (process $p)" ;; esac
    # the live service is the install's own (bin/shepherdr's unit runs <home>/.local/share/shepherdr/service/main.ts);
    # a throwaway one runs from a checkout
    case "$l" in *"shepherdr-task scheduler"*|*/.local/share/shepherdr/service/main.ts*|*/.local/share/shepherdr-insiders/*service/main.ts*) refuse "\`kill $a\` would end Shepherdr's own service (process $p)" ;; esac
  done
  return 0
}

shepherdr_check() {
  cmd= root= dry= next=
  for a in "$@"; do
    if [ -n "$next" ]; then root=$a next=; continue; fi
    case "$a" in
      -h|--help) return 0 ;;
      --root) next=1 ;;
      --root=*) root=${a#--root=} ;;
      --dry-run) dry=1 ;;
      -*) ;;
      *) [ -z "$cmd" ] && cmd=$a ;;
    esac
  done
  # a --root that is the real home is the live install all the same
  if [ -n "$root" ]; then
    rr=$(cd "$root" 2>/dev/null && pwd -P)
    [ -n "$rr" ] && [ "$rr" = "$(cd "$HOME" 2>/dev/null && pwd -P)" ] && root=
  fi
  case "$cmd" in
    install|update|uninstall|migrate)
      if [ -z "$root$dry" ]; then
        [ "$cmd" = update ] && [ -n "$task" ] && echo "A schedule the person let update Shepherdr asks for it with \`shepherdr-task update-shepherdr <its task>\`." >&2
        refuse "\`shepherdr $cmd\` would change the live install (use --root <scratch> for a try)"
      fi ;;
    web|secrets)
      case " $* " in *" status "*|*" where "*) ;; *) refuse "\`shepherdr $cmd\` would reconfigure the live Shepherdr" ;; esac ;;
  esac
  return 0
}

gh_check() {
  # dmalis/shepherdr#889: `gh pr merge` without --author-email gets the no-reply address merge_guard.no_reply() names
  # (author=, put in after `pr merge` below); none found: it stops, as Shepherdr's own merges wait (a leak is worse),
  # with the words merge_guard decided (this only relays them)
  [ "${1:-}" = pr ] && [ "${2:-}" = merge ] || return 0
  for a in "$@"; do
    case "$a" in -A*|--author-email|--author-email=*|-h|--help|--disable-auto) return 0 ;; esac
  done
  out=
  if task_cli; then
    out=$("$ht" _merge-author </dev/null 2>/dev/null) && [ -n "$out" ] && { author=$out; return 0; }
  fi
  [ -n "$out" ] || out="\`gh pr merge\` needs --author-email here: shepherdr-task couldn't be asked for a GitHub no-reply address to name as the merge's author."
  printf '%s\n' "$out" >&2
  exit 77
}

# the live commands (in ~/.local/bin) and the live install's code (in ~/.local/share/shepherdr)
NAMES=" hc herdr-core herdr shepherdr-task shepherdr-artifact shepherdr-secret shepherdr-browser shepherdr-desktop shepherdr "
live_bin= live_share=
live() {
  # $1: a path something would be written to, moved from or linked at. 0: it is one of the live ones
  p=$1
  case "$p" in */) p=${p%/}; [ -n "$p" ] || p=/ ;; esac
  case "$p" in */*) d=${p%/*} b=${p##*/}; [ -n "$d" ] || d=/ ;; *) d=. b=$p ;; esac
  rd=$(cd "$d" 2>/dev/null && pwd -P) || return 1
  if [ -z "$live_bin$live_share" ]; then
    live_bin=$(cd "$HOME/.local/bin" 2>/dev/null && pwd -P) || live_bin=-
    live_share=$(cd "$HOME/.local/share/shepherdr" 2>/dev/null && pwd -P) || live_share=-
  fi
  case "$NAMES" in *" $b "*)
    [ "$rd" = "$live_bin" ] && return 0
    # or another folder on PATH that has it (an install whose hc is elsewhere on PATH)
    lp=$PATH
    while [ -n "$lp" ]; do
      e=${lp%%:*}
      case "$lp" in *:*) lp=${lp#*:} ;; *) lp= ;; esac
      [ -n "$e" ] && [ -f "$e/$b" ] || continue
      [ "$rd" != "$here" ] && [ "$(cd "$e" 2>/dev/null && pwd -P)" = "$rd" ] && return 0
    done ;;
  esac
  [ "$live_share" = - ] && return 1
  case "$rd/$b/" in
    "$live_share"/bin/*|"$live_share"/core/*|"$live_share"/herdr/*|"$live_share"/hooks/*|"$live_share"/mods/*|\
    "$live_share"/service/*|"$live_share"/web/*|"$live_share"/templates/*|"$live_share"/install.sh/*|"$live_share"/package.json/*)
      return 0 ;;
  esac
  return 1
}

opt() {
  # one option word of cp, mv, install or ln: sets t (a -t folder), no_t, dirs (install -d), and skip when the next
  # word is its value (skip=t: the -t folder). Short ones may be grouped: -ft <dir>, -ft<dir>, -Dm755
  case "$1" in
    --target-directory) skip=t ;;
    --target-directory=*) t=${1#*=} ;;
    --no-target-directory) no_t=1 ;;
    --directory) [ "$me" = install ] && dirs=1 ;;
    --suffix) skip=1 ;;
    --mode|--owner|--group) [ "$me" = install ] && skip=1 ;;
    --*) ;;
    -?*)
      o=${1#-}
      while [ -n "$o" ]; do
        c=${o%"${o#?}"}; o=${o#?}
        case "$c" in
          t) if [ -n "$o" ]; then t=$o; else skip=t; fi; return 0 ;;
          S) [ -n "$o" ] || skip=1; return 0 ;;
          T) no_t=1 ;;
          d) [ "$me" = install ] && dirs=1 ;;
          m|o|g) if [ "$me" = install ]; then [ -n "$o" ] || skip=1; return 0; fi ;;
        esac
      done ;;
  esac
  return 0
}

copy_check() {
  # cp, mv, install, ln: where each would land (a -t folder, else the last word: a folder takes each source's name)
  n=0 t= skip= no_t= end= last= dirs=
  for a in "$@"; do
    if [ -n "$skip" ]; then
      [ "$skip" = t ] && t=$a
      skip=; continue
    fi
    if [ -z "$end" ]; then
      case "$a" in
        --) end=1; continue ;;
        -?*) opt "$a"; continue ;;
      esac
    fi
    n=$((n + 1))
    [ "$me" = mv ] && live "$a" && refuse "\`mv $a\` would move one of the live commands or the live install's files"
    last=$a
  done
  [ "$n" -gt 0 ] || return 0
  if [ -n "$dirs" ]; then
    for a in "$@"; do case "$a" in -*) ;; *) live "$a" && refuse "\`install -d $a\` would change the live install" ;; esac; done
    return 0
  fi
  if [ -z "$t" ] && [ "$n" -eq 1 ]; then
    [ "$me" = ln ] && t=. || return 0
  fi
  if [ -z "$t" ]; then
    if [ -z "$no_t" ] && [ -d "$last" ]; then t=$last; else
      live "$last" && refuse "\`$me ... $last\` would write over one of the live commands or the live install"
      return 0
    fi
  fi
  end= i=0 skip= tt=$t
  for a in "$@"; do
    if [ -n "$skip" ]; then skip=; continue; fi
    if [ -z "$end" ]; then
      case "$a" in
        --) end=1; continue ;;
        -?*) opt "$a"; t=$tt; continue ;;
      esac
    fi
    i=$((i + 1))
    [ "$i" -eq "$n" ] && [ "$t" = "$last" ] && continue
    s=${a%/}
    live "$t/${s##*/}" && refuse "\`$me ... $t\` would write over the live ${s##*/}"
  done
  return 0
}

# the real one: the first of that name on PATH that isn't in this folder (found first: a check may ask it). Only a
# folder that has one is looked at twice (pwd -P), so this costs little for cp and the rest.
real=
rest=$PATH
while [ -n "$rest" ]; do
  d=${rest%%:*}
  case "$rest" in *:*) rest=${rest#*:} ;; *) rest= ;; esac
  [ -n "$d" ] || d=.
  [ -f "$d/$me" ] && [ -x "$d/$me" ] || continue
  # any guard folder, not only this one (dmalis/shepherdr#324): with two on PATH (a test's beside the task's own),
  # each would take the other's stand-in for the real one and hand the call back and forth forever
  [ -f "$d/guard.sh" ] && [ -L "$d/shepherdr-guard" ] && continue
  [ "$(cd "$d" 2>/dev/null && pwd -P)" = "$here" ] && continue
  real=$d/$me; break
done

# #1175: inside a task's sandbox (the execution boundary), a program that needs what the wall keeps out (Docker's
# socket, the person's cloud sign-ins, a nested sandbox) runs as asked and, when it fails, says what the wall keeps out
# and what to do (boundary.UNREACHABLE). Outside the wall it runs as before.
if [ -n "${@INSIDE@:-}" ] && [ -n "$real" ]; then
  case "$me" in
@WALLED@
  esac
fi

# Layer 11 (docs/specs/layers/11-guards-and-prompts.md): with the switch guard-intent on (this folder's `intent` file,
# guard_dir), a call whose words could match a rule asks the one decision (shepherdr_task/guard_intent.py) first: 77
# stops it with its words, 0 lets it on to the sh rules below, which still run until the layer's contract part
# deletes them; any other answer (an older shepherdr-task, a crash) leaves the sh rules to decide alone.
# 11f: an Assistant's call is asked even with the switch off, then only whether its space's switch "Assistant may
# install and restart Shepherdr" lets it through (--switch-only, which never refuses). 78: it does, and it was
# recorded: it runs as it is, past the sh rules, marked SHEPHERDR_GUARD_LET=1 for the installer's own check.
@RISKY@
rc= let=
if risky "$@" && task_cli; then
  if [ -f "$here/intent" ]; then
    "$ht" _guard "$me" "$@" </dev/null >/dev/null; rc=$?
  elif [ -z "$task" ]; then
    # only the programs the switch covers: an Assistant's `hc send` costs no Python start
    case "$me" in shepherdr|systemctl|launchctl) "$ht" _guard --switch-only "$me" "$@" </dev/null >/dev/null; rc=$? ;; esac
  fi
  [ "$rc" = 77 ] && exit 77
  [ "$rc" = 78 ] && let=1
fi

wrap= again= author=
[ -n "$let" ] || case "$me" in
  hc|herdr-core) hc_check "$@" ;;
  systemctl) systemctl_check "$@" ;;
  launchctl) launchctl_check "$@" ;;
  pkill|killall) kill_check "$@" ;;
  kill) pid_check "$@" ;;
  shepherdr) shepherdr_check "$@" ;;
  cp|mv|install|ln) copy_check "$@" ;;
  gh) gh_check "$@" ;;
esac
if [ -n "$author" ]; then
  shift 2
  set -- pr merge --author-email "$author" "$@"
fi
[ -n "$let" ] && export SHEPHERDR_GUARD_LET=1

[ -n "$real" ] || { echo "$me: command not found" >&2; exit 127; }
if [ -n "$wrap" ] || [ -n "$again" ]; then
  # `hc run … -- <command>`: <command> starts through shepherdr-guard (above), with this folder first on its PATH and the
  # session it protects, as a task's agent does (no yes word: a reviewer or helper never speaks for the person). On
  # another machine: that machine's shepherdr-task says where its own folder is; an older one, or none, runs it as asked.
  # Inside the boundary its runner comes first (once: a command that already starts with it is left so).
  n=$# seen= pend= drop=
  for a in "$@"; do
    if [ -n "$pend" ]; then
      pend=
      if [ -n "$again" ]; then
        # the runner first, so this guard runs inside it and sees the command's own environment. A worker's reviewer
        # starts through its read-only view (launch.view_of, beside the worker's script): that view is its runner, in
        # its place, never inside the worker's own writable wall (#1083). Only from a worker's script, never a view's.
        hop=$SHEPHERDR_BOUNDARY_AGAIN
        case "$hop" in
          *.view-*) ;;
          *.again)
            case "$a" in
              "${hop%.again}.view-codex.again"|"${hop%.again}.view-claude.again"|"${hop%.again}.view-any.again") hop=$a ;;
            esac ;;
        esac
        set -- "$@" "$hop"
        [ "$a" = "$hop" ] && drop=1
      fi
      if [ "$wrap" = on ]; then
        set -- "$@" sh -c 'g=$(shepherdr-task _guard-dir 2>/dev/null || "$HOME/.local/bin/shepherdr-task" _guard-dir 2>/dev/null) && [ -x "$g/shepherdr-guard" ] && exec "$g/shepherdr-guard" "${HC_SESSION:-default}" "$@"; exec "$@"' shepherdr-guard
      elif [ -n "$wrap" ]; then
        set -- "$@" "$here/shepherdr-guard" "$own"
      fi
    fi
    if [ -n "$drop" ]; then drop=; continue; fi
    set -- "$@" "$a"
    if [ -z "$seen" ] && [ "$a" = -- ]; then
      seen=1 pend=1
    fi
  done
  shift "$n"
fi
exec "$real" "$@"
'''
# dmalis/shepherdr#584: its refusals name the one wait on a reviewer or helper, the briefs' words (wait_words.py),
# inside an echo's double quotes
SCRIPT = SCRIPT.replace("@WAIT_T@", wait_line("$t").replace("`", "\\`")).replace(
    "@WAIT_SUB@", wait_line("$sub").replace("`", "\\`"))
# #1175: one case per program the wall keeps something from (boundary.UNREACHABLE), its words quoted for sh
SCRIPT = SCRIPT.replace("@INSIDE@", INSIDE).replace("@WALLED@", "\n".join(
    f'    {name}) "$real" "$@"; rc=$?\n'
    f'      [ "$rc" = 0 ] || printf \'%s\\n\' {shlex.quote("Shepherdr: " + words + ".")} {shlex.quote(UNREACHABLE_NEXT)} >&2\n'
    f'      exit "$rc" ;;' for name, words in UNREACHABLE.items()))
# layer 11: the words a call must hold before the decision is asked come from its rule table (guard_intent.RISKY)
SCRIPT = SCRIPT.replace("@RISKY@", risky_sh())


def _installed(name, guard, path=None):
    """Whether name is a program on path (this process's PATH) outside any guard folder."""
    for d in (os.environ.get("PATH", "") if path is None else path).split(os.pathsep):
        p = os.path.join(d or ".", name)
        if os.path.isfile(os.path.join(d or ".", "guard.sh")) or os.path.realpath(d or ".") == os.path.realpath(guard):
            continue
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return True
    return False


def guard_dir(store=None, path=None):
    """The guard's folder (written when missing or changed): beside the task lists, so every machine's shepherdr-task
    has its own. path: where to look for the programs boundary.UNREACHABLE names (this process's PATH)."""
    if store is None:
        from .base import STORE as store
    d = os.path.join(store, ".guard", "bin")
    os.makedirs(d, exist_ok=True)
    main = os.path.join(d, "guard.sh")
    try:
        with open(main) as f:
            same = f.read() == SCRIPT
    except OSError:
        same = False
    if not same:
        tmp = f"{main}.{os.getpid()}"
        with open(tmp, "w") as f:
            f.write(SCRIPT)
        os.chmod(tmp, 0o755)
        durable.move(tmp, main)
    _intent(os.path.join(d, "intent"))
    # #1175: a stand-in for a program the wall keeps something from only where that program is installed, so
    # `command -v bwrap` (a repo's check choosing its path) finds none where there is none; a stale one goes
    there = [n for n in UNREACHABLE if _installed(n, d, path)]
    for name in UNREACHABLE:
        p = os.path.join(d, name)
        if name not in there and os.path.islink(p) and os.readlink(p) == "guard.sh":
            os.remove(p)
    for name in (*GUARDED, *there, "shepherdr-guard"):
        p = os.path.join(d, name)
        if os.path.islink(p) and os.readlink(p) == "guard.sh":
            continue
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
        os.symlink("guard.sh", p)
    return d


def intent_state():
    """Where each start says whether this machine's guard took the switch (11b): beside the leftover pass's state,
    which machine.py sends with the machine's health for Settings › Plugins."""
    from .base import WHERE
    return os.path.join(WHERE.roots["state"], "guard-intent.json")


def _intent(flag):
    """The switch guard-intent (Settings › Plugins, off) as the stand-in reads it: its `intent` file here, written or
    removed at each agent's start on this machine. One that can't be changed leaves the folder as it was, and says
    why in intent_state(), so Settings shows it rather than the switch as saved."""
    want, failed = plugin_on(INTENT), None
    try:
        open(flag, "a").close() if want else os.remove(flag) if os.path.exists(flag) else None
    except OSError as e:
        failed = e.strerror or str(e)
    try:
        os.makedirs(os.path.dirname(intent_state()), exist_ok=True)
        durable.write_json(intent_state(), {"want": want, "on": os.path.isfile(flag), "at": int(time.time()),
                                            **({"failed": failed} if failed else {})})
    except OSError:
        pass


# Run after the person's interactive shell (in_shell) has read its rc files, which put ~/.local/bin (the real hc)
# first: the guard goes first again, and the agent and every shell it opens inherit it.
def guard_argv(argv, session=None, store=None):
    """argv run with the guard first on PATH and the live session it protects (see the module's words)."""
    try:
        d = guard_dir(store)
    except OSError:
        return argv   # a guard that can't be written never stops a task from starting
    return ["sh", "-c", 'export PATH="$0:$PATH" SHEPHERDR_GUARD_SESSION="$1"; shift; exec "$@"', d, session or SESSION, *argv]


def assistant_argv(argv, session=None, store=None):
    """An Assistant's argv (any agent that isn't a task's), guarded as guard_argv's but not marked as a task's
    terminal: SHEPHERDR_GUARD_LIVE, not SHEPHERDR_GUARD_SESSION, so the person's own asks still work there."""
    try:
        d = guard_dir(store)
    except OSError:
        return argv
    return ["sh", "-c", 'export PATH="$0:$PATH" SHEPHERDR_GUARD_LIVE="$1"; shift; exec "$@"', d, session or SESSION, *argv]


# The same for a start that is one sh line (a template's `command:`, run on the agent's own machine): GUARD_SH in
# core/clean-env.js and service/restart.sh, kept equal by test_guard.py. shepherdr-task there writes its folder and says
# where; an older shepherdr-task, or none, leaves the agent unguarded rather than not started.
GUARD_SH = ('g=$(shepherdr-task _guard-dir 2>/dev/null) && [ -d "$g" ] && '
            'export PATH="$g:$PATH" SHEPHERDR_GUARD_LIVE="${HC_SESSION:-default}";')


def cmd_guard_dir(_args):
    """`shepherdr-task _guard-dir`: writes this machine's guard folder and prints it (GUARD_SH)."""
    print(guard_dir())
