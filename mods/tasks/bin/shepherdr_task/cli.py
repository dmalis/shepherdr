"""The command line, and running shepherdr-task on another machine (--on)."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

from . import analytics, durable, kept_writes, layout, link, logs, overrides, urgent
from .base import bundle, ENTRY, Fail, guard, run, STORE, sync_held, VERSION
from .agents import LINE_MAX, ROW_MAX, SUMMARY_MAX
from .launch import cmd_allow, cmd_boundary, name_tabs
from .commands import (
    cmd_accept, cmd_add, cmd_archive, cmd_config, cmd_edit, cmd_fix, cmd_list, cmd_merge, cmd_ready, cmd_reply,
    cmd_resume, cmd_review, cmd_review_more, cmd_reviewed, cmd_rm, cmd_show, cmd_start, cmd_state, cmd_status,
    cmd_setup_failed, cmd_stop, cmd_switch, cmd_unarchive, cmd_where,
)
from .tick import cmd_tick
from .automations import auto_list, cmd_auto, cmd_scheduler, cmd_track, EVENTS, HOW
from .machines import cmd_assistants, cmd_machines, cmd_outbox, cmd_sync_auto, cmd_tell
from .own_call import cmd_own_call
from .flags import cmd_flags
from .home import cmd_home
from .assistant_settings import cmd_session_note
from .news import cmd_held_news
from .feedback import KINDS as FEEDBACK_KINDS, cmd_feedback
from .wait_record import WAITS_ON
from .sandbox import cmd_sandbox
from .after_merge import cmd_follow_up
from .queue_owed import cmd_queue_checked
from .person_ask import cmd_ask_answer

# SHEP-370: a title a phone's task row shows uncut (only asked, never refused)
TITLE_HELP = (f"at most {ROW_MAX} characters, so a phone's task row shows it uncut: the thing and the change in a few plain "
              f"words, no colon-and-list, no \"and\" (\"Call button in the message box\"); details go in the prompt")

# #1169 (docs/specs/cli-output.md): what --json promises, in the help of the commands that keep it (add, start, show,
# list). zsh's echo rewrites every JSON escape, so no encoding survives it: the help says how to read it instead.
JSON_HELP = ("only JSON on stdout: one value, its strings escaped as JSON escapes them; warnings go to stderr. Pipe it "
             "straight to jq (or printf '%%s'), never through echo: zsh's echo turns each \\n back into a raw newline")

# dmalis/shepherdr#616, #754: what an agent's terminal sends on as a job (--detach) or to another machine (--on), where
# its terminal can't be read, carries --by-agent (main): never the person's Accept, Merge, close or launch
BY_AGENT = link.ACTIONS | {"auto", "review"}


# ---- another machine ------------------------------------------------------------------------

# Run there (sh -c): whether that machine holds shepherdr-task's source (machines.py INSTALL has the same rule).
HAS_SOURCE = ('test -d "$HOME/.local/share/shepherdr/mods/tasks/bin/shepherdr_task" || '
              'test -d "$HOME/.config/herdr-app/mods/tasks/bin/shepherdr_task"')

def install_secret(machine):
    """shepherdr-secret goes along to another machine (its `install --on`: no values, only the
    command), so agents there can ask for and use secrets. Best effort, again when it changed."""
    path = layout.own_command("shepherdr-secret")
    if not path or sync_held():
        return
    with open(os.path.realpath(path), "rb") as f:
        digest = hashlib.sha1(f.read()).hexdigest()
    mark = os.path.join(STORE, ".remote", f"{machine}.secret")
    try:
        with open(mark) as f:
            if f.read().strip() == digest:
                return
    except OSError:
        pass
    r = subprocess.run([path, "install", "--on", machine], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode == 0:
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        with open(mark, "w") as f:
            f.write(digest)


def remote_run(machine, argv, timeout=None):
    """shepherdr-task on another machine (installed there first when it isn't this one): its run,
    output kept. timeout: seconds before herdr-core gives up on it."""
    body = bundle()
    digest = hashlib.sha1(body).hexdigest()
    mark = os.path.join(STORE, ".remote", machine)
    target = ".local/bin/shepherdr-task"
    try:
        with open(mark) as f:
            # "source": it holds shepherdr-task's source, and runs its own
            installed = f.read().strip() in (digest, "source")
    except OSError:
        installed = False

    def install():
        held = sync_held()
        if held:
            raise Fail(f"shepherdr-task isn't current on {machine}, and copies to other machines wait: {held}. "
                       "Run `shepherdr doctor` once the install is whole.")
        guard(["hc"])
        # 3.2: its link must lead to Shepherdr's own session there (hc machine add --session), or agents started
        # there by shepherdr-task couldn't be reached through it. Asked once per install.
        from .base import SESSION
        try:
            links = json.loads(run(["hc", "machine", "ls", "--json"]).stdout or "{}").get("machines") or []
        except (ValueError, AttributeError):
            links = []
        linked = next((m for m in links if isinstance(m, dict) and m.get("name") == machine), None)
        if linked and (linked.get("session") or "default") != SESSION:
            raise Fail(f"{machine} is linked to herdr-core session {linked.get('session') or 'default'!r} there, not Shepherdr's own "
                       f"({SESSION}): add it again with `hc machine add {linked.get('target') or machine} --name {machine} --session {SESSION}` "
                       "(shepherdr-task machines adopt does it for the default session's machines).")
        # A machine with Shepherdr's own install (before 3.2: in Herdr's app folder) holds shepherdr-task's source: copies
        # come from there, it's never written to (machines.py, the same rule). Its link ~/.local/bin/shepherdr-task leads
        # into that install.
        there = run(["hc", "exec", "--on", machine, "--", "sh", "-c", HAS_SOURCE])
        if link.lost(there):
            raise Fail(f"Can't reach {machine}: its link is down, and nothing was run there. Try again once it's back.")
        if there.returncode == 0:
            os.makedirs(os.path.dirname(mark), exist_ok=True)
            with open(mark, "w") as f:
                f.write("source")
            return
        # Written beside its place, then swapped in with one rename (SHEP-259): a shepherdr-task running there keeps
        # its whole old file, never a half-written one.
        tmp = f"{target}.shepherdr-new.{os.getpid()}"
        r = subprocess.run(["hc", "file", "write", "--on", machine, tmp], input=body, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0:
            raise Fail(f"Couldn't install shepherdr-task on {machine}: {r.stderr.decode().strip()}")
        run(["hc", "exec", "--on", machine, "--", "sh", "-c", 'chmod +x "$1" && mv -f "$1" "$2"', "sh", tmp, target], check=True)
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        with open(mark, "w") as f:
            f.write(digest)

    # Held (base.sync_held): no copy goes; the copy already there runs.
    if not installed and not sync_held():
        install()
    install_secret(machine)
    if argv[:1] == ["_job"]:
        # an action that was still running there (link.PENDING): its result, waiting again
        return link.follow(machine, argv[1] if len(argv) > 1 else "", argv, time.monotonic() + link.wait_s())
    if argv[:1] and argv[0] in link.ACTIONS:
        # the person's action: runs there whole even when the link drops, its result read back (SHEP-227, #1055)
        return link.action(machine, argv, install)
    wait = ["--timeout", str(timeout)] if timeout else []
    call = ["hc", "exec", "--on", machine, *wait, "--", "sh", "-c", 'exec "$HOME/.local/bin/shepherdr-task" "$@"', "shepherdr-task", *argv]
    r = link.again(machine, argv, lambda: run(call)) if argv[:1] and argv[0] in link.READS else run(call)
    if r.returncode == 127 or "not found" in r.stderr and not r.stdout:
        install()
        r = run(call)
    return r


def percent(text):
    """status --done: a percent of the whole task, "40" or "40%"; steps as a fraction ("3/8") become one. A count alone
    can't be told from a percent, so its words say percent everywhere (the flag's help, the brief's status line)."""
    s = str(text).strip().rstrip("%").strip()
    try:
        if "/" in s:
            n, of = (int(x) for x in s.split("/"))
            if of <= 0 or not 0 <= n <= of:
                raise ValueError
            return n * 100 // of
        return int(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} isn't a percent: give how far through the whole task, 0 to 100 (40, or 3/8 "
                                         "for 3 of 8 steps)")


def person_flags(argv):
    """The person's own feedback calls (#94) in an argument list, as argparse reads them: an abbreviation of --person,
    --later or --undo counts (argparse takes "--lat" for --later); the line after "--" doesn't."""
    for a in argv:
        if a == "--":
            return False
        f = a.split("=")[0]
        if len(f) > 2 and f.startswith("--") and any(full.startswith(f) for full in ("--person", "--later", "--undo", "--expect", "--follow", "--approve", "--works", "--broken")):
            return True
    return False


def remote(machine, argv):
    """Runs shepherdr-task on the machine that holds the folder (installing it there first), then
    names a new tab from here, where the window is."""
    if argv[:1] == ["tick"]:
        # Its start limits live in Settings here, where the window is (HERD-40).
        from .settings import machine_limits
        argv = [*argv, "--machine", machine, "--hold", json.dumps(machine_limits(machine))]
    r = remote_run(machine, argv)
    from .remote_old import words as too_old
    old = too_old(machine, argv, r)  # dmalis/shepherdr#331: its own older install refused a command this one knows
    if old:
        print(f"shepherdr-task: {old}", file=sys.stderr)
        return r.returncode
    sys.stderr.write(r.stderr)
    out = r.stdout
    if r.returncode == 0 and "--json" in argv:
        try:
            d = json.loads(out)
        except ValueError:
            d = None
        if isinstance(d, dict):
            left = name_tabs([(f"{machine}/{x['tab']}", x["name"]) for x in d.get("rename") or []])
            if d.get("rename"):
                d["rename"], d["named"] = left, not left
            for k in ("tab", "terminal"):
                if isinstance(d.get(k), str) and "/" not in d[k]:
                    d[k] = f"{machine}/{d[k]}"
            out = json.dumps(d) + "\n"
        if argv[:1] == ["list"]:
            # #1169: each listed task's worker terminal named as show's is, with that machine first (list --all: a list)
            for g in d if isinstance(d, list) else [d] if isinstance(d, dict) else []:
                for t in (g.get("tasks") or []) if isinstance(g, dict) else []:
                    if isinstance(t, dict) and isinstance(t.get("terminal"), str) and "/" not in t["terminal"]:
                        t["terminal"] = f"{machine}/{t['terminal']}"
            out = json.dumps(d) + "\n" if d is not None else out
        # An automation's view (auto list, show, add...) is that machine's: it says so (SHEP-43).
        if argv[:1] == ["auto"] and argv[1:2] != ["feed"]:
            views = d if isinstance(d, list) else [d] if isinstance(d, dict) else []
            for v in views:
                if isinstance(v, dict) and "ref" in v and v.get("machine") is None:
                    v["machine"] = machine
            if views:
                out = json.dumps(d) + "\n"
    sys.stdout.write(out)
    return r.returncode


# ---- cli ------------------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    """SD-576: no shortened options, in every command (add_subparsers makes its parsers of this class): a guarded
    option is checked by its whole name (--go-ahead, --by-agent), so a shortened one ("--go") never gets past it."""

    def __init__(self, *a, **k):
        k.setdefault("allow_abbrev", False)
        super().__init__(*a, **k)


def given_space(args):
    """#965: a --space that names no space ("null" from an Assistant's SPACE line with no label) is read as not given,
    so every command takes the caller's own space, or asks which, never keeps a space no Assistant has."""
    from .launch import real_space
    if getattr(args, "space", None) is not None and real_space(args.space) is None:
        args.space = None


@logs.crashes
def main():
    argv = sys.argv[1:]
    # dmalis/shepherdr#119: only the person marks a task urgent; a task's own agent is refused before anything goes
    # to another machine or runs as a job
    no = urgent.refusal(argv) or overrides.refusal(argv)   # dmalis/shepherdr#617: the same for a task's switches
    if no:
        return _refused(argparse.Namespace(json="--json" in argv), no)
    # Stalls 2d: who asks or answers is checked by the calling terminal's labels, which neither another machine (hc
    # exec) nor a detached job carries: ask and answer run only in their caller's own terminal
    lead, verb = [], None
    for i, a in enumerate(argv):
        if a == "--detach":
            lead.append(a)
        elif a == "--on":
            lead.append(a)
        elif lead and lead[-1] == "--on" and argv[i - 1] == "--on":
            continue  # the machine's name
        else:
            verb = a
            break
    # dmalis/shepherdr#617: only a task card's own choice (answer --review-more, --final-check or #730's --land, as the app sends
    # them), from no herdr-core terminal (Shepherdr's app, the person's shell), may go there: a used-up review's
    # decision on another machine's task. Any other answer stays where it is, as before
    from .feedback_page import in_agent_terminal
    rest = argv[argv.index(verb) + 1:] if verb in argv else []
    card = any(a in ("--review-more", "--final-check", "--land") or a.startswith(("--final-check=", "--land=")) for a in rest)
    if verb in ("ask", "answer") and lead and (verb == "ask" or not card or in_agent_terminal()):
        print(f"shepherdr-task: {verb} runs on the machine that has the task, from its own agent's terminal: nothing sent.",
              file=sys.stderr)
        return 1
    if verb == "chat-mark" and in_agent_terminal():
        # a chat yes: only the service records a message as the developer's (page_send.py), never an agent's terminal,
        # here or sent on to another machine
        return _refused(argparse.Namespace(json="--json" in argv), "Only Shepherdr's service records the developer's own "
                        "chat messages: nothing recorded from an agent's terminal.")
    if verb == "ask-answer" and in_agent_terminal():
        # dmalis/shepherdr#756: only the person answers an Assistant's card: refused here, before
        # it goes to another machine or runs as a job, where the terminal that asked can't be read any more
        from .person_ask import AGENT_REFUSED
        return _refused(argparse.Namespace(json="--json" in argv), AGENT_REFUSED)
    # SD-576: in any spelling: argparse took a shortened one ("--go", "--go-a") for it before _Parser turned that off
    if verb == "reviewed" and lead and any(len(a.split("=")[0]) > 2 and "--go-ahead".startswith(a.split("=")[0])
                                           for a in rest):
        # dmalis/shepherdr#750: there no caller's terminal can be read, so it would count as the person's: only the
        # person's own go-ahead goes, from their own shell; an agent's is refused here, before anything is sent
        from .vision_hold import by_person
        if not by_person():
            print("shepherdr-task: a refused reviewer's go-ahead is the person's own command, in their own terminal: "
                  "nothing sent.", file=sys.stderr)
            return 1
    if verb == "reconcile" and lead:
        # the incident's recovery runs on that machine itself, all of it (layer 5b: a call over --on, or a job, is never
        # the developer's); there, recovery._person asks caller.caller
        return _refused(argparse.Namespace(json="--json" in argv), "The recovery runs in a terminal of the person's "
                        "own on that machine, never sent on. Nothing was sent.")
    if verb == "alert" and lead and in_agent_terminal():
        # layer 11b (review round 1): a held command's row (prompt:…) is the developer's alone (may_settle): there no
        # terminal can be read, so an agent's clear would count as theirs: refused here, before it goes anywhere
        from .needs import clear_refusal
        no = clear_refusal(rest)
        if no:
            return _refused(argparse.Namespace(json="--json" in argv), f"{no} Nothing was sent.")
    if verb == "review-retry" and in_agent_terminal():
        # dmalis/shepherdr#775: only the person tries a held reviewer again: refused here, before it goes to another
        # machine or runs as a job, where the terminal that asked can't be read any more
        from .review_records import RETRY_AGENT
        return _refused(argparse.Namespace(json="--json" in argv), RETRY_AGENT)
    if verb in BY_AGENT and lead and in_agent_terminal() and "--by-agent" not in rest:
        # dmalis/shepherdr#616 (#730: its Merge too): an agent's accept sent to another machine or run as a job says so
        # there, where its terminal can't be read: a vision hold is the person's own Accept (vision_hold.refused), and an
        # On hold task's close theirs too (landing.close_refused). dmalis/shepherdr#754: every action too, so its start,
        # resume, switch, reply or a schedule's Run now or Resume never passes the launch gate as the person's
        argv.append("--by-agent")
    if argv[:1] == ["--detach"]:
        # #1211: the window's way to run an action that may outlast its 30 s (an Accept waiting on GitHub's merge)
        argv = argv[1:]
        if argv[:1] and argv[0] in link.ACTIONS:
            r = link.local_action(argv, ENTRY)
            sys.stdout.write(r.stdout or "")
            sys.stderr.write(r.stderr or "")
            return r.returncode
    if argv[:1] == ["_hold"] and (len(argv) == 2 or (len(argv) == 4 and argv[2] == "--mark" and argv[3])):
        # shepherdr-artifact's note to an agent on a question (#1213): kept, held_pass sends it once that's answered. Its
        # mark (dmalis/shepherdr#535): what the page that sent it asks after it by (_held-state)
        from .news import hold
        text = sys.stdin.read()
        if not text.strip():
            return 2
        hold(argv[1], text, "send", mark=argv[3][:64] if len(argv) == 4 else None)
        return 0
    if argv[:1] == ["_held-state"]:
        # where each held message with one of these marks is now: {mark: held | sent | lost} (held_marks.state)
        from .held_marks import state
        print(json.dumps(state([m[:64] for m in argv[1:65] if m])))
        return 0
    if argv[:1] == ["_on-menu"] and len(argv) == 2:
        # never-stalls 4a: whether terminal argv[1] shows its agent's own menu open now (agent_menu.py): exit 0 and its
        # id, 1 when its screen was read and shows none, 3 when it can't be read. The guard's `hc send`/`hc keys` and
        # shepherdr-artifact's note ask it (only 0 stops them); restart.sh's late handoff types only on 1.
        from .helper_wait import menu_shown
        m = menu_shown(argv[1])
        if m is False:
            return 3
        if m:
            print(m["id"])
        return 0 if m else 1
    if argv[:1] == ["_guard"] and len(argv) >= 2:
        # layer 11: the guard's one decision for a stand-in's call (guard_intent.py): 0 run, 77 refused or held, 3 none
        from .guard_intent import cmd_guard
        return cmd_guard(argv[1:])
    if argv[:1] == ["_may-wait"] and len(argv) == 2:
        # dmalis/shepherdr#584: whether the caller may wait on terminal argv[1] with wait-for (its own checks): exit 0
        # when it may, 1 when not. The guard's refusals name wait-for only then.
        from .helper_wait import refusal
        return 1 if refusal(argv[1]) else 0
    if argv == ["_merge-author"]:
        # the no-reply author the guard's `gh pr merge` names (merge_guard.no_reply, the one rule): printed, exit 0;
        # none found: exit 1 and why
        from .merge_guard import cmd_merge_author
        return cmd_merge_author(None)
    if argv[:1] == ["_hold"] and len(argv) == 3 and argv[2] == "--long":
        # restart.sh's late handoff to an agent on its own menu: kept while the person takes their time (TASK_KEEP_MS)
        from .news import TASK_KEEP_MS, hold
        text = sys.stdin.read()
        if not text.strip():
            return 2
        hold(argv[1], text, "send", keep_ms=TASK_KEEP_MS)
        return 0
    if argv[:1] == ["_kept"] and len(argv) == 2:
        # layer 5: an ask, answer or alert kept while its task list was busy, done now (kept_writes.replay)
        return 1 if kept_writes.replay(argv[1]) in (kept_writes.REFUSED, kept_writes.LEFT) else 0
    if argv[:1] == ["_job"]:
        # an action here that was still running (link.PENDING, machine ""): its result, waiting again
        r = link.local_follow(argv[1] if len(argv) > 1 else "", argv, time.monotonic() + link.wait_s(), started=False)
        sys.stdout.write(r.stdout or "")
        sys.stderr.write(r.stderr or "")
        return r.returncode
    if argv[:1] == ["--on"] and len(argv) > 1:
        no = __import__("shepherdr_task.machines", fromlist=["x"]).channel_refuses()
        if no:
            print(f"shepherdr-task: {no}", file=sys.stderr)
            return 1
        if "feedback" in argv[2:] and person_flags(argv[2:]):
            # the person's own calls (#94) are made on that machine's Feedback page, never sent there from here
            print("shepherdr-task: The person decides feedback on that machine's own Feedback page: nothing sent.", file=sys.stderr)
            return 1
        if argv[2:4] == ["triage", "set"] or ("triage" in argv[2:] and "set" in argv[2:]):
            # the other machine can't tell who sent it (hc exec carries no terminal): switched there, never from here
            print("shepherdr-task: Triage is switched on that machine itself: its Settings › Triage, or a terminal outside "
                  "Shepherdr there. Nothing sent.", file=sys.stderr)
            return 1
        try:
            from .pr_body_file import forward   # dmalis/shepherdr#692: a path here as --pr-body, refused before it goes
            forward(argv[1], argv[2:])
            return remote(argv[1], argv[2:])
        except Fail as e:
            if "--json" in argv:
                print(json.dumps({"error": str(e)}))
            else:
                print(f"shepherdr-task: {e}", file=sys.stderr)
            return 1
    if argv[:1] == ["--version"]:
        print(VERSION)
        return 0

    p = _Parser(prog="shepherdr-task", description="Shepherdr's tasks: add, start and finish work for a folder.",
                epilog="Run on another machine's folder: shepherdr-task --on <machine> <command> ...")
    sub = p.add_subparsers(dest="cmd")

    def cmd(name, fn, help, id=True, json_help=None):
        c = sub.add_parser(name, help=help)
        if id:
            c.add_argument("id", help="task id (4, #4 or its key)")
        c.add_argument("--folder", help="the task folder (default: here)")
        c.add_argument("--json", action="store_true", help=None if json_help is None else JSON_HELP + json_help)
        # from an agent's terminal, sent on as a job or to another machine (main): never the person's (vision_hold.by_person)
        c.add_argument("--by-agent", action="store_true", help=argparse.SUPPRESS)
        c.set_defaults(fn=fn)
        return c

    def notes_opts(c):
        c.add_argument("--start-notes", help="this task's own \"When a task starts\" notes, replacing the folder's (\"\": the folder's)")
        c.add_argument("--finish-notes", help="this task's own \"When a task finishes\" notes, replacing the folder's (\"\": the folder's)")

    def task_opts(c):
        c.add_argument("--agent", help="the CLI its agent runs (claude, codex, ...; default: Settings' Workers)")
        c.add_argument("--model", help="its agent's model, an id or alias (default: Settings'; \"default\": the CLI's own)")
        c.add_argument("--effort", help="its agent's effort: low, medium, high, xhigh, max... (default: Settings')")
        pick_opts(c)
        c.add_argument("--flags", help="extra flags for its agent's CLI, as you'd type them, e.g. --flags=\"--advisor opus\": only real Claude Code or "
                                       "Codex flags, none Shepherdr sets itself (default: its space's Settings › Tasks; \"none\": none; \"default\": the space's again)")
        c.add_argument("--reviewer", help="the CLI its agent's review uses, or several at once in parallel: claude,codex (default: Settings' Reviewer, else the other CLI)")
        c.add_argument("--reviewer-model", help="the reviewer's model")
        c.add_argument("--reviewer-effort", help="the reviewer's effort")
        c.add_argument("--reviewer-speed", help="the reviewer's service tier: standard, fast or ultrafast, where supported")
        c.add_argument("--set", action="append", metavar="KEY=VALUE",
                       help="one task's setting, a line of its brief's Settings block: review=on|off, review.rounds=1..10, "
                            "review.mustFix=blocker|major|minor, proof=on|off, flags=\"--advisor opus\", merge=\"your assistant decides\"|\"on its own when checks pass\"|\"ask the developer first\" (\"\": Settings' again)")
        c.add_argument("--base", help="the branch its worktree branches from and merges into (default: its space's Base branch "
                                      "setting, else the folder's current branch); on a started task, edit moves it there: its pull request "
                                      "retargeted and its own commits rebased (a task on another task's branch moves by itself once that merges)")
        c.add_argument("--branch", help="its branch's exact name, e.g. a ticket's ABC-2137 (default: the folder's Branch names "
                                        "setting, else task/<n>-<title words>); refused when that branch exists already (\"\": the pattern's). "
                                        "Once started, edit takes the existing branch its work is on (in the worktree it's checked out in)")
        c.add_argument("--pr", help="take a pull request already open, by its number (#1155): its review, checks and Accept go there "
                                "instead of a new one, and ready pushes to its branch (\"\" lets go)")

    def pick_opts(c):
        c.add_argument("--speed", help="its agent's service tier: standard, fast or ultrafast, where supported (default: Settings')")
        # fork #219
        c.add_argument("--compact", help="the size its agent's conversation compacts at, e.g. 300k (Claude Code's --autocompact, "
                                         "Codex's model_auto_compact_token_limit; \"\": Settings' again)")
        c.add_argument("--permission", help="its agent's permission mode, in its CLI's words: Claude Code's default, acceptEdits, plan, "
                                            "auto, bypassPermissions; Codex's read-only, auto, approve (Approve for me), full (\"\": Settings' again)")

    def agent_opts(c):
        c.add_argument("--agent", help="agent key (claude, codex, ...)")
        c.add_argument("--argv", help="how to start it, as a JSON list (default from --agent)")

    def when_opts(c, edit=False):
        # SHEP-38: Scheduled, a one-off start at a time (a repeating one is an automation: auto add --every).
        g = c.add_mutually_exclusive_group()
        g.add_argument("--at", help="start it by itself at this time, this machine's time zone: \"2026-11-06 09:00\", "
                                    "\"tomorrow 9:00\", \"fri 8:15\", \"18:00\"" + (" (\"\" unschedules: back to To do)" if edit else ""))
        g.add_argument("--in", dest="in_", metavar="SPAN", help="start it by itself this long from now: \"6h\", \"90m\", \"2 days\"")

    cmd("where", cmd_where, "the task folder and store for a folder", id=False)
    c = cmd("list", cmd_list, "list tasks", id=False,
            json_help=". Its shape: an object {folder, name, kind, tasks: [...], archived, not_shown} (archived: how many "
                      "archived tasks it leaves out; not_shown, only then: that in words; each task as show --json gives "
                      "it); with --all, a list of those, one per folder; with --archived, tasks are the archived ones, "
                      "without archived and not_shown")
    c.add_argument("--all", action="store_true", help="every folder's tasks on this machine")
    c.add_argument("--archived", action="store_true", help="the archived tasks instead (Done ones archive themselves after Archive after (days), 3 by default), latest first")
    from . import applied_once  # layer 9d: --re, applied once per operation of its message
    c = cmd("add", applied_once.wrap("add", lambda a: a.title, cmd_add), "add a task; prints its id", id=False,
            json_help=". The task, as show --json gives it (its key in ref)")
    applied_once.options(c)
    c.add_argument("--why", help="an agent's reason for a change to Review, Review rounds, Final check, Merge or Who decides, kept with its request, in shepherdr-task show (dmalis/shepherdr#617)")
    c.add_argument("title", help=TITLE_HELP)
    c.add_argument("--prompt")
    c.add_argument("--prompt-file")
    task_opts(c)
    notes_opts(c)
    g = c.add_mutually_exclusive_group()
    g.add_argument("--here", action="store_true", help="work in the folder itself")
    g.add_argument("--worktree", action="store_true", help="work in a git worktree (default in repos)")
    c.add_argument("--after", action="append", help="start only once these tasks are done: titles or keys, comma-separated or "
                                   "one --after each (every one counts); another folder's by its key (WEB-2), another "
                                   "machine's with the machine first (vm-b:HAT-12). Only for a task that needs their result "
                                   "(or a release): with worktrees, tasks on the same files still run in parallel")
    c.add_argument("--space", help="the space it's for, whose settings it takes (default: yours)")
    c.add_argument("--start", action="store_true", help="Start: add it and start it in one command (as start); without it, "
                   "it is added for later and nothing starts it until a start")
    c.add_argument("--parent", help="with --start: a coordinator's terminal, the agent's hc parent (as start --parent)")
    urgent.flag(c)
    when_opts(c)
    c = cmd("show", cmd_show, "one task",
            json_help='. An object; its "terminal" is its worker\'s terminal (the last one started, as start --json '
                      'names it), null before a start; "live" lists the agents running now')
    c.add_argument("--evidence", action="store_true", help="with what its Accept card shows: commits, changed files, checks and its proof")
    c = cmd("start", applied_once.wrap("start", lambda a: a.id, cmd_start),
            "start a task's agent (no tab: an hc child of the space's coordinator)",
            json_help='. The task as show --json gives it; once its agent started, its "terminal" is that agent (queued '
                      'or scheduled instead, no agent started: queued, or its state, says so)')
    applied_once.options(c)
    agent_opts(c)
    c.add_argument("--space")
    c.add_argument("--parent", help="a coordinator's terminal: the agent's hc parent (default: the space's coordinator)")
    c.add_argument("--now", action="store_true", help="skip the queue (a scheduled task: start it now)")
    c.add_argument("--model", help="its agent's model for this start and after (as edit --model)")
    c.add_argument("--effort", help="its agent's effort (as edit --effort)")
    pick_opts(c)
    c.add_argument("--branch", help="its branch's exact name (as add --branch), before its worktree is made")
    c.add_argument("--pr", help="take a pull request already open, by its number (#1155): its review, checks and Accept go there "
                                "instead of a new one, and ready pushes to its branch (\"\" lets go)")
    g = c.add_mutually_exclusive_group()
    g.add_argument("--here", action="store_true")
    g.add_argument("--worktree", action="store_true")
    when_opts(c)
    c = cmd("ready", cmd_ready, "a worker's task is finished (worktree tasks: committed): it waits in Ready for the person's Accept (opens a pull request on GitHub)")
    c.add_argument("--summary", help=f"what the person now sees or can do, in plain words, at most {SUMMARY_MAX} characters "
                                     "(no file names, flags or jargon; a link doesn't count); longer is refused")
    c.add_argument("--details", help="optional: a few short bullets in plain words (one \"- \" per line): what changed for the "
                                     "person first, then how it was checked; file names only where they help; never one dense "
                                     "paragraph. Folded under Details in the Accept card")
    c.add_argument("--proof", help="its proof artifact's id (shepherdr-artifact publish prints it); default: its newest artifact titled \"... · Proof\"")
    c.add_argument("--agents-md", help="\"For AGENTS.md\": one line about setting up or testing this repo that the next agent "
                                       "would need and AGENTS.md lacks; the Assistant decides whether to add it")
    c.add_argument("--pr", help="take a pull request already open, by its number (#1155): its review, checks and Accept go there "
                                "instead of a new one, and ready pushes to its branch (\"\" lets go)")
    c.add_argument("--pr-title", help="the pull request's title, when the repo wants its own form (#1087; default: "
                                      "\"<task ref>: <task title>\"); a later ready with it renames the open one")
    c.add_argument("--pr-body", help="the pull request's description, as written (#1087; default: Shepherdr's summary, "
                                     "details and proof); a later ready with it replaces the open one's")
    # dmalis/shepherdr#692: the description from a file, as gh's --body-file
    c.add_argument("--pr-body-file", dest="pr_body_file", metavar="FILE",
                   help="as --pr-body, read from this file (UTF-8); a --pr-body that is only a file's path is refused")
    c.add_argument("--issue", action="append", help="an issue this work is part of, by its number (repeat it, or 12,13): its "
                                                    "pull request says Part of #n; replaces its brief's Issues line (\"\" names none)")
    c.add_argument("--draft", action="store_true", help="open its pull request as a draft (#1155); Accept marks it ready "
                                                        "for review before merging")
    c.add_argument("--vision", help="your answers to the project vision's \"Before ready\" questions, one line each (else one "
                                    "line on how the change fits it); required while your brief has a project vision "
                                    "(dmalis/shepherdr#581)")
    c.add_argument("--nothing", action="store_true", help="a schedule's run that found nothing to do: Done at once, no review, "
                                                          "no alert, no message (refused when it changed anything)")
    c.add_argument("--told", metavar="TEXT", help="a schedule's run that only has something to say (a brief, a reminder): the "
                                                  "text goes to its space's chat as written and the task is Done, no review "
                                                  "(refused when it changed anything)")
    c = cmd("reviewed", cmd_reviewed, "a task's agent records one review round of its current commit (Review: on): ready then "
                                      "accepts that commit; uses one of its Review rounds")
    c.add_argument("--report", help="the round's findings, its lines kept (levels, what was fixed); where Herdr starts the "
                                    "reviewer (its brief says so): only your own note, never the round's findings")
    # dmalis/shepherdr#4: what the worker's own checks showed (those its reviewer's sandbox can't run), for its prompt
    c.add_argument("--context", metavar="FILE", help="where Herdr starts the reviewer: a file of what your own checks "
                                                     "showed, for its prompt")
    # dmalis/shepherdr#578: the worker's answer to the last round's findings, for the next round's reviewer
    c.add_argument("--answer", help="where Herdr starts the reviewer: what you changed for each finding of the last "
                                    "round, or why not, for the next round's reviewer to read beside them")
    # dmalis/shepherdr#578: the person's word to try a refused reviewer again (never --report's or --answer's words)
    c.add_argument("--go-ahead", dest="go_ahead", metavar="WORDS",
                   help="only after your reviewer ended in an error (maybe its provider refusing it): the person runs "
                        "it themselves, in their own terminal, with their own words; refused from an agent's terminal, "
                        "and nothing else starts it again")
    # dmalis/shepherdr#548: the person's word to hand it in without review, after its reviewer's provider refused it
    # dmalis/shepherdr#730: several reviewers: the one the person's --go-ahead or --without is for, never guessed
    c.add_argument("--reviewer", action="append", metavar="CLI",
                   help="with several reviewers: the reviewer (codex or claude) the person's --go-ahead or --without is "
                        "for: one reviewer a command")
    c.add_argument("--without", metavar="WORDS", help="only after your reviewer ended in an error (maybe its provider "
                                                      "refusing it): the person's own words saying to hand it in without "
                                                      "review; ready then takes it, saying no review ran and why")
    # dmalis/shepherdr#623: a round the worker records itself names the vision answers its reviewer checked
    c.add_argument("--vision", help="a round you record yourself (--report): the project vision answers your reviewer "
                                    "checked, one line each, so the hand-in can say they were checked; where Herdr starts "
                                    "the reviewer it reads them from your planned description itself")
    # dmalis/shepherdr#543: the pull request description its reviewer checks (as ready's --pr-body)
    c.add_argument("--pr-body", dest="pr_body", help="where Herdr starts the reviewer: the pull request description you "
                                                     "plan (kept, as ready's --pr-body), for your reviewer to check")
    # dmalis/shepherdr#692: the description from a file, as gh's --body-file
    c.add_argument("--pr-body-file", dest="pr_body_file", metavar="FILE",
                   help="as --pr-body, read from this file (UTF-8); a --pr-body that is only a file's path is refused")
    # feedback c9ffcc8272: a design round before building
    c.add_argument("--design", metavar="FILE", help="where Herdr starts the reviewer: have a design reviewed before you "
                                                    "build it (a design round, none of your review rounds); run it again "
                                                    "once its reviewer is done to record its verdict")
    c.add_argument("--commit", help="the commit the reviewer read, never a fix committed after it; only needed when you "
                                    "committed since (default: HEAD, the newest commit of the task's branch, wherever it is "
                                    "checked out)")
    # dmalis/shepherdr#423, #464: a task with no commit of its own (a research task) has its artifact reviewed
    c.add_argument("--proof", metavar="ID", help="a task with no commit of its own (a research task): the artifact the "
                                                 "reviewer read; the round is recorded on its newest version")
    # dmalis/shepherdr#215: hc wait, waiting again through an agent's startup idle at turn 0
    c = cmd("wait-for", lambda a: __import__("shepherdr_task.helper_wait", fromlist=["cmd_wait_for"]).cmd_wait_for(a),
            "a task's agent waits on its own reviewer or helper until it really stops (hc wait, again through its startup)",
            id=False)
    c.add_argument("name", help="its reviewer or helper's terminal name (<your task's key, lower case>-review), or any "
                                "reviewer or helper your task started; or your own question's wait id (shepherdr-task "
                                "ask printed it): it says when it is queued and delivered, and returns its answer; or "
                                "another task's key (SHOP-4): it returns once that task lands or closes")
    from .wait_words import WAIT_S  # #584: the one wait, in the same words everywhere
    c.add_argument("--timeout", type=int, default=WAIT_S, help=f"seconds to wait at most (default {WAIT_S}, 9 minutes: it fits "
                                                              "the 10 minutes a command may take, so give the command a 10-minute "
                                                              "time limit; run it again on exit 3)")
    # dmalis/shepherdr#562: it never returns in silence; helper_wait.WHY holds these codes
    c.formatter_class = argparse.RawDescriptionHelpFormatter
    c.epilog = ("It prints hc's last answer as JSON (its \"why\" says why), and on stderr a line as it starts and one plain\n"
                "line saying why it returned. Run it in the foreground, and again on each exit 3 until it says done, with a 10-minute\n"
                "time limit on the command (Claude Code's Bash `timeout` 600000: the wait lasts up to 9 minutes).\n"
                "A message to you (the person's words, an answer, news) ends it at once, as why \"message\", exit 3: nothing it\n"
                "waits on has ended, so read the message and wait again. Its last line gives the words Shepherdr\n"
                "recorded, with their sender, and for one only herdr-core saw, where to read it (#833). A prompt or its\n"
                "own menu (a rate-limit switch) doesn't end it: it goes on once the person answers. Its screen is read\n"
                "once as it returns, at most 10 s past the time. Before a reviewer's first turn ends, the line says what\n"
                "its agent word says: working since a time (wait again), on its start screen (the person's to answer),\n"
                "starting (wait again) or stopped (`hc read` it).\n\n"
                "Exit codes:\n"
                "  0    done: its turn ended (read its answer)\n"
                "  3    timeout: the time ran out while it still works or starts (wait again)\n"
                "  3    message: a message to you ended the wait first; nothing it waits on has ended (read it,\n"
                "       then wait again)\n"
                "  4    gone: it exited or was ended\n"
                "  5    stopped: it stopped mid-turn on an error it reported: `hc read` it\n"
                "  6    blocked: the time ran out while it waits mid-turn on a prompt or its own menu, the\n"
                "       person's to answer: tell them (its screen is in the JSON's \"screen\"), then wait again\n"
                "  1    refused (not your reviewer or helper, hc failed)\n"
                "  130  wait-for itself was ended by Ctrl-C (SIGINT) before the turn ended\n"
                "  143  wait-for itself was ended by its caller (SIGTERM, a time limit) before the turn ended\n"
                "  129  wait-for itself was ended by a hangup (SIGHUP) before the turn ended\n"
                "  On 129, 130 or 143, wait again in the foreground, with a time limit past --timeout.\n\n"
                "Your own question's wait id: it says on stderr when the question is queued (your Assistant can't take\n"
                "it yet) and when it is delivered, and prints the question's state as JSON (\"answer\": its words).\n"
                "Exit 0: answered or settled; 3: no answer yet (wait again, or end your turn: the answer comes as a\n"
                "<shepherdr-answer> message); 4: it closed unanswered, or no task list has it; 1: not your task's.\n\n"
                "Another task's key (SHOP-4, on this machine): it reads that task's list, never GitHub, and prints its\n"
                "state as JSON. Exit 0: it landed (its pull request merged): rebase now; 3: not yet (wait again, or end\n"
                "your turn); 4: it closed without landing, or no task list here has it.")
    c = cmd("review-more", cmd_review_more, "the Assistant gives a task one more review round, once all are used (never its own agent)")
    # dmalis/shepherdr#617: past the Assistant's allowance the decision goes to the person, this first in its words
    c.add_argument("--why", help="your recommendation in a line: the person reads it if the settings allow you no more rounds")
    # dmalis/shepherdr#775: the person's Try again on a reviewer that waits for them (never an agent's terminal)
    from .review_records import cmd_review_retry
    c = cmd("review-retry", cmd_review_retry, "the person starts a reviewer that waits for them again (refused, ended "
            "without a verdict or couldn't run): the card's Try again, never from an agent's terminal")
    c.add_argument("--reviewer", metavar="CLI", help="with several reviewers: the one to try again (codex or claude)")
    c = cmd("override", overrides.cmd_override, "the person's answer, on a task's card, to an agent's request to change "
            "its Review, Review rounds, Final check, Merge or Who decides (never from an agent's terminal)")
    c.add_argument("--request", required=True, help="the request's id, as its card has it")
    c.add_argument("--yes", action="store_true", help="apply exactly that change")
    c.add_argument("--no", action="store_true", help="drop the request: the settings stay")
    # One ask for a setting change: the developer's yes in chat applies it, checked as Accept's (chat_yes.py)
    c.add_argument("--chat-yes", metavar="MESSAGE", nargs="?", const="",
                   help="its Assistant: the id of the developer's own message, in its chat or the task's, that said yes "
                        "to this request since it was made: applied as theirs, with their words (no id: lists them)")
    c.add_argument("--withdraw", action="store_true", help="the agent that asked takes its own request back (from its "
                                                           "terminal too): its card closes, the settings stay")
    c = cmd("status", cmd_status, "a task's agent says what it's doing now, at the start, each natural step and at least every 5 minutes: status 4 \"Fixing the two failing tests\" --done 40 --left 5m")
    c.add_argument("text", help=f"what it is doing, at most {ROW_MAX} characters to show uncut on a phone, a few plain words "
                                    f"(longer than {LINE_MAX} is cut at a word)")
    c.add_argument("--done", type=percent, metavar="PERCENT", help="how far through the whole task, as a percent from 0 to 100 "
                                                                     "(40 or 40%%), never a count of steps: 3 of 8 steps done is --done 37 "
                                                                     "(or --done 3/8)")
    c.add_argument("--left", help="your best guess of how long is left: 5m, 90s, 1h30m; on every status, the first too (a rough guess beats none)")
    c = cmd("alert", lambda a: kept_writes.run("alert", a), "tell the person something that can't wait: a toast and a sound. A task's agent's, or one "
            "--task names (a hand-up: that task's wait is the person's now), reaches them; any other stays in the bell: "
            "alert \"Deploy is down\" --body \"why\". From no agent's terminal (a systemd or cron timer), it is this "
            "machine's own alert, in the bell only: the same title again updates it, --settled with its title clears it. "
            "It runs as the machine's user: a root timer calls it via runuser -u <user> -- ~<user>/.local/bin/shepherdr-task alert … (its full path: a timer's PATH is short)", id=False)
    c.add_argument("title", nargs="?", default="", help="what can't wait, a few words (for a hand-up: the one-line ask)")
    c.add_argument("--body", help="why, a line or two")
    c.add_argument("--task", action="append", help="the task it's about: hands its wait up to the person (repeat it for one "
                                                   "question that holds several tasks: one card, one alert)")
    # dmalis/shepherdr "Needs you 6b: hand-up" (shepherdr_task/hand_up.py)
    c.add_argument("--wait", action="append", help="with --task: the wait it is about, as its news line gave it (wait=\"…\"; "
                                  "one per task); a wait over by now sends nothing")
    c.add_argument("--choice", action="append", help="with --task or --ask: an answer its card offers as a button (up to 4, 40 "
                                                     "characters each; with --ask, your recommendation first)")
    c.add_argument("--settled", action="store_true", help="with --task: take the hand-up back (you have the answer); with "
                                                          "--ask <id>: withdraw that question; from no agent's terminal, "
                                                          "with a title: clear this machine's alert of that title")
    # layer 7 (shepherdr_task/need_rows.py): an alert over, by its id
    c.add_argument("--clear", metavar="ID", help="the alert with this id is over (alert --json says its id): it leaves the "
                                                 "bell's open alerts, kept as cleared")
    c.add_argument("--ran", action="store_true", help="with --clear: the developer ran that held command themselves (its "
                                                      "card's I ran it): kept as answered")
    # dmalis/shepherdr#756 (shepherdr_task/person_ask.py): the Assistant's own question, a card that never holds its turn
    c.add_argument("--ask", nargs="?", const="", metavar="ID",
                   help="Assistant: ask the person your own question as a card under Needs you; returns at once, their answer "
                        "comes as a <shepherdr-news event=\"answer\"> line. With its id: ask that one again (same card)")
    # #928 (person_ask.py): the card asks the developer to change one project setting, showing its value now
    c.add_argument("--setting", metavar="KEY=VALUE",
                   help="with --ask: a project setting only the developer changes and the value you recommend "
                        "(review_rounds=2, must_fix=blocker, merge=checks, decides, proof, review_not_green, ban_risk); "
                        "its card shows the value now and closes when they answer or the setting changes")
    # layer 10d part 6 (Feedback ba8f231713): one tap on the card accepts a Ready task, bound to what the card showed
    c.add_argument("--accept", dest="accept_task", metavar="TASK",
                   help="with --ask: a Ready task of this list its card offers to accept in one tap (its Accept merges "
                        "only the commit and branch the task's own card shows now, refused once either changed)")
    c = cmd("ask-answer", cmd_ask_answer, "the person: answer an Assistant's question card (alert --ask): ask-answer <id> "
            "\"<the answer>\", or --accept on a card that offers a task's Accept. Never from an agent's terminal", id=False)
    c.add_argument("ask_id", help="the question's id")
    c.add_argument("text", nargs="?", default="", help="the answer, sent to the space's Assistant")
    c.add_argument("--text", dest="text_opt", metavar="WORDS",
                   help="the answer as one option (--text=<words>: words that start with - are never read as a flag)")
    c.add_argument("--rev", type=int, help="the card's revision as it showed (asked again at, else asked at): a "
                                          "question asked again since is refused, to be read again")
    # #928's follow-up: a setting request's Set claims its card, writes the setting through the settings file's writer
    # with the value it was asked over checked under that file's lock, then answers with its claim (or frees the card)
    c.add_argument("--claim", action="store_true",
                   help="a setting request's Set: claim the card as it showed (open, --rev, its setting still at the "
                        "value it was asked over, no other Set under way); answers nothing; prints the claim")
    c.add_argument("--claimed", metavar="CLAIM", help="the Set's own answer, for the card its claim holds")
    c.add_argument("--release", metavar="CLAIM", help="the Set's write was refused: free the card its claim holds")
    c.add_argument("--accept", action="store_true",
                   help="a card that offers a task's Accept: accept it (with --rev), only as the card showed it")
    # Stalls 2d (docs/specs/typed-asks.md): a worker's typed question and its Assistant's typed answer
    c = cmd("ask", lambda a: kept_writes.run("ask", a), "worker: ask your Assistant, typed: ask <task> \"Rename the flag or keep it?\" [--choice Rename "
            "--choice Keep], then end your turn; the answer comes as a <shepherdr-answer> line with the same wait id")
    # #833 (Feedback 60): its limits up front, never found only by a refusal; the detail goes in --context
    from .asks import ASK_MAX, CONTEXT_MAX
    from .hand_up import CHOICE_MAX, MAX_CHOICES
    c.add_argument("question", nargs="?", default="", help=f"the question, one line, at most {ASK_MAX} characters")
    c.add_argument("--choice", action="append",
                   help=f"an answer to offer (up to {MAX_CHOICES}, at most {CHOICE_MAX} characters each)")
    c.add_argument("--context", help=f"what your Assistant needs to decide (the numbers, each option's cost), at most "
                                     f"{CONTEXT_MAX} characters: it reads it under the question")
    c.add_argument("--until", help="what you wait for, which Shepherdr re-checks and wakes you on once it holds: "
                                   "install:<commit> (Shepherdr at or after it installed), task:<key> (that task done) or "
                                   "request:<space>/<id> (that project answers that request)")
    c = cmd("answer", lambda a: kept_writes.run("answer", a), "Assistant: answer a task's reply wait by its id (its waiting news line's wait=\"…\"): "
            "answer <task> --wait <id> \"<the answer>\", or --settled when nothing more is needed")
    c.add_argument("text", nargs="?", default="", help="the answer, sent to its worker as typed news")
    c.add_argument("--wait", required=True, help="the wait it answers, as its news line gave it (wait=\"…\"); one over by now sends nothing")
    c.add_argument("--settled", action="store_true", help="nothing more is needed: the wait is settled, its worker told only if it asked")
    c.add_argument("--follow-up", dest="follow_up", metavar="ISSUE",
                   help="its reviewer's must-fix moves to this follow-up issue (548, '#548' quoted in a shell, "
                        "owner/repo#548 or its link): ready then takes the task's commit now as it is, and its card and "
                        "pull request name the issue")
    c.add_argument("--review-more", dest="review_more", action="store_true",
                   help="adds one review round (as review-more) with this answer: its worker gets the answer first, the "
                        "round's notice right after it, in one message")
    c.add_argument("--final-check", dest="final_check", choices=("on", "off"),
                   help="turns the task's Final check on or off (as edit --set final_check=…) with this answer, which says so")
    c.add_argument("--waits-on", dest="waits_on", choices=WAITS_ON,
                   help="whose step the task now waits on, the words saying what: developer (a step only the person can "
                        "take: it is theirs, under Needs you), task or project (another task's or project's change), or "
                        "shepherdr (a Shepherdr fix being installed), or parked (the person parked it on purpose: the words say "
                        "what resumes it). Tasks › Now groups it so. It settles the wait (with or without --settled) and sends its worker "
                        "nothing: it rests until --until holds or someone writes to it")
    c.add_argument("--until", help="with --waits-on shepherdr, task or project: what it waits for, which Shepherdr re-checks "
                                   "and wakes its worker on once it holds: install:<commit> (Shepherdr at or after it "
                                   "installed), task:<key> (that task done) or request:<space>/<id> (that project answers "
                                   "that request)")
    c.add_argument("--land", choices=("merge", "follow-up", "fix", "hold"),
                   help="decides a handed-in task's landing when review isn't fully green (its decision wait): merge it; "
                        "merge it and file a follow-up (the words: the finding); one targeted fix (the words: the fix); "
                        "or put it on hold for the person (the words: why)")
    c = cmd("feedback", cmd_feedback, "a problem in Shepherdr itself (not the project's): feedback \"<one line>\" --details \"goal, what "
            "was tried, what went wrong, expected, suggested fix\" returns at once and your Assistant offers the person to file it "
            "on GitHub; an Assistant gets whether to offer, and files it only on the person's yes (--file)", id=False)
    c.add_argument("line", nargs="?", default="", help="the problem in one line")
    c.add_argument("--details", help="goal, what was tried, what went wrong, expected, suggested fix (no secrets, no logs whole)")
    c.add_argument("--key", help="the problem's key, as its news line or an earlier answer gave it")
    g = c.add_mutually_exclusive_group()
    g.add_argument("--file", action="store_true", help="Assistant: write the draft, posting nothing (open issues like it named); with --rev N, post the draft the person said yes to, once")
    g.add_argument("--no", action="store_true", help="Assistant: the person said no; never offered again")
    g.add_argument("--list", action="store_true", help="what waits to be offered in this space")
    g.add_argument("--show", metavar="KEY", help="one problem in full, read only: its line, fix and each report's details "
                                                 "(an agent's --key with no other flag shows it too, never sends it again)")
    g.add_argument("--later", choices=["tomorrow", "week", "again"], help="the person's Not now, from the Feedback page (never an agent)")
    c.add_argument("--expect", choices=["later", "declined", "following"], help="with --undo: only if that is still the decision (the page's Undo, never an agent)")
    g.add_argument("--shape", action="store_true", help="Assistant, when free: keep --fix and --search on the problem (--key), then check GitHub")
    g.add_argument("--check", action="store_true", help="look for the problem (--key) on GitHub, read only, with its --search words")
    g.add_argument("--follow", metavar="URL", help="the person's Follow this one, from the Feedback page (never an agent): nothing posted")
    g.add_argument("--undo", action="store_true", help="the person's Undo or Restore of a Not now or a No, from the Feedback page (never an agent)")
    g.add_argument("--approve", type=int, metavar="REV", help="the person's yes to draft REV, from the Feedback page's Post it (never an agent); --by chat: an Assistant's record of a yes said to a card that showed it")
    g.add_argument("--reconcile", action="store_true", help="a post whose answer was lost: look for it on GitHub by its hidden marker, read only")
    g.add_argument("--track", action="store_true", help="each filed or followed problem's issue on GitHub, read only: open, closed as fixed, declined there or a duplicate (each at most once an hour; with --key, that one now)")
    g.add_argument("--works", action="store_true", help="the person's Works, from the Feedback page (never an agent): its fix works on this machine (--key)")
    g.add_argument("--broken", action="store_true", help="the person's Still broken, from the Feedback page (never an agent): back under Found, a comment on its issue as a draft")
    # dmalis/shepherdr#370: a row tied to the work that fixes it leaves Found
    g.add_argument("--fixed-by", dest="fixed_by", metavar="WORK", help="Assistant or task: the problem (--key) is fixed by this "
                   "issue, or a task's pull request (#n, owner/name#n or its URL), or task (its key): it leaves Found "
                   "and shows under Filed with its state; none unties it. Posts nothing")
    g.add_argument("--installed", metavar="BUILD", help="an install's own: the build installed here (ignored unless it's the recorded one) carries --issues")
    c.add_argument("--issues", nargs="*", metavar="URL", help="--installed: every issue that build fixes (it replaces the last list: one left out loses On this machine)")
    c.add_argument("--try-it", nargs=2, action="append", metavar=("URL", "WORDS"), help="--installed: what the person does to try that issue's fix, and what they should see")
    c.add_argument("--by", choices=["page", "chat"], help="--approve: where the person said yes (default page)")
    c.add_argument("--rev", type=int, metavar="N", help="--file: post draft N, the one the person said yes to (without it, --file writes the draft and posts nothing)")
    for f, words in (("goal", "what they were trying to do"), ("happened", "what went wrong"), ("tried", "what was tried"),
                     ("expected", "what should have happened"), ("fix", "a suggested fix"), ("repro", "minimal steps to reproduce")):
        c.add_argument(f"--{f}", help=(f"--file: {words}" if f != "fix" else "a suggested fix in one line, for every Shepherdr user: kept with the report; --file puts it in the issue"))
    c.add_argument("--kind", choices=FEEDBACK_KINDS, help="what kind of problem it is")
    c.add_argument("--search", help="--shape: public words a GitHub search may use (Shepherdr's own names, never the person's project)")
    c.add_argument("--all", action="store_true", help="--list: every problem kept, in every space and state (read only)")
    c.add_argument("--space", help="the space a report comes from, for a caller outside any space (the web app)")
    c.add_argument("--person", action="store_true", help="the person's own report or No, from the Feedback page (never an agent)")
    c.add_argument("--action", metavar="LABEL", help="--person: the label of the app's action that failed (\"Mark as done\"), from its error's Report")
    c.add_argument("--title", help="--file: the issue's title (default: the one line)")
    c.add_argument("--surface", choices=["web", "window", "both"], help="--file: where the person used Shepherdr")
    c.add_argument("--repo", help=argparse.SUPPRESS)  # a test's throwaway repo; Settings' otherwise
    h = c.add_mutually_exclusive_group()
    h.add_argument("--new", action="store_true", help="--file: file it even though duplicates are open")
    h.add_argument("--comment", metavar="N", help="--file: a comment on issue N (or owner/name#N) in the feedback repo instead of a new issue")
    c.add_argument("--dry-run", action="store_true", help="--file: show the redacted draft and duplicates, keep and file nothing")
    c = cmd("done", lambda a: cmd_state(a, "done"), "mark done without merging (the person's call: only when they ask; agents finish "
                                                    "with ready): a task on its own branch is closed unmerged, its branch and pull request left as they are")
    c = cmd("stop", cmd_stop, "the person's Stop: pause its agent like pressing Esc (it drops what it was doing and waits); the next "
                              "message to it carries on")
    c.add_argument("--untrusted", action="store_true", help="the person said No to its CLI's folder-trust screen (its agent "
                                                            "exited): stopped, saying so; the next message starts it again")
    c = cmd("reply", cmd_reply, "the person's message to a task: to its agent, or (none left, or the task is Done) its agent starts "
                                "again on its own session with it")
    c.add_argument("text", nargs="?", help="the message (default: what is piped in)")
    agent_opts(c)
    c.add_argument("--space")
    cmd("archive", cmd_archive, "take a task out of its list without deleting it (the person's call; unarchive brings it back)")
    c = cmd("accept", cmd_accept, "the person's Accept on a Ready task: merges first when there is something to merge, then done")
    # dmalis/shepherdr#616: the pair (head and base commit) its card showed held for a vision change: merged only at it
    c.add_argument("--head", help="the head commit its card showed held (with --base): merged only while GitHub shows that pair")
    c.add_argument("--base", help="the base commit its card showed held (with --head)")
    # dmalis/shepherdr#730: an On hold card's Merge anyway: accepted only while it is On hold at the commit the card showed
    c.add_argument("--on-hold", metavar="COMMIT", help="the commit its On hold card showed: accepted only while it is On hold at that commit")
    c.add_argument("--on-hold-at", metavar="MS", type=int, help="when the hold its On hold card showed was placed: accepted only while it is that hold (the app's card always sends it)")
    # dmalis/shepherdr#882: the approval record its card showed (landing.card): accepted only while it is the task's now
    c.add_argument("--commit", metavar="COMMIT", help="the commit its card showed: accepted only while it is the task's now")
    c.add_argument("--into", metavar="BRANCH", help="the branch its card showed it merging into: accepted only while it is that one now")
    c.add_argument("--card", action="store_true", help="sent from a card (the app): accepted only with its --commit and --into")
    # a chat yes: the developer's own chat message answering it with a yes is their Accept (chat_yes.py); no id: refused,
    # listing their messages since it said Ready, each with its id
    c.add_argument("--chat-yes", metavar="MESSAGE", nargs="?", const="", help="the id of the developer's own message in its Assistant's chat that said yes to it: accepted as theirs, with their words (its Assistant's command)")
    c.add_argument("--red-main", metavar="COMMIT", help="the commit a red base's Accept offered: accepted only for that commit and branch, while nothing else holds it, and it passes only that red base")
    agent_opts(c)
    c.add_argument("--space")
    cmd("reopen", lambda a: cmd_state(a, "reopen"), "undo done or ready; a queued or scheduled task goes back to to do")
    # dmalis/shepherdr#48: a merged task's commits after its merge, as a task of their own
    cmd("follow-up", cmd_follow_up, "a merged task's commits after its merge (ready refuses a second pull request): adds and "
                                  "starts a follow-up task from its base with them cherry-picked on top, titled from them")
    # dmalis/shepherdr#576: an older record's earlier merge queue entry (it names no pull request), checked by the person
    cmd("queue-checked", cmd_queue_checked, "the person checked GitHub for the earlier merge queue entry an older record "
                                          "couldn't name: its task's notice is cleared")
    cmd("unarchive", cmd_unarchive, "bring an archived task back into its list (only when the person asks; writing to it does too)")
    # layer 5b: the task store's daily backups, and putting one back
    from .task_records import cmd_restore
    c = cmd("restore", cmd_restore, "put every task list back as a backup kept it (only when the person asks); the lists "
                                    "as they are now are kept as a backup first. With no name: the backups kept", id=False)
    c.add_argument("name", nargs="?", help="the backup's name, as shepherdr-task restore lists them")
    c = cmd("edit", cmd_edit, "change a task")
    c.add_argument("--why", help="an agent's reason for a change to Review, Review rounds, Final check, Merge or Who decides, kept with its request, in shepherdr-task show (dmalis/shepherdr#617)")
    c.add_argument("--title", help=TITLE_HELP)
    c.add_argument("--space", help="move it to another space, by its id (only before it has started)")
    c.add_argument("--move-to", metavar="FOLDER", help="with --space, when that space is another folder on this machine: the task "
                                                       "moves to that folder's list and gets a new id there (only before it has started)")
    c.add_argument("--prompt")
    c.add_argument("--prompt-file")
    task_opts(c)
    notes_opts(c)
    c.add_argument("--after", action="append", help="start only once these tasks are done, instead of what it waited for: "
                                                    "titles or keys, comma-separated or one --after each, WEB-2, vm-b:HAT-12 "
                                                    "(\"\" clears)")
    c.add_argument("--add-after", action="append", metavar="TASKS",
                   help="start only once these tasks are done too, keeping what it already waits for (as --after)")
    g = c.add_mutually_exclusive_group()
    g.add_argument("--here", action="store_true")
    g.add_argument("--worktree", action="store_true")
    urgent.flag(c, edit=True)
    when_opts(c, edit=True)
    cmd("rm", cmd_rm, "remove a task")
    c = cmd("config", cmd_config, "this folder's settings", id=False)
    c.add_argument("--prefix", help=argparse.SUPPRESS)  # SHEP-322: tasks are named by title; taken and left alone
    # layer 3c: the service's reader, a request on stdin, every table as JSON (effective_settings.answer)
    c.add_argument("--table", action="store_true", help=argparse.SUPPRESS)
    c = cmd("tick", cmd_tick, "start queued tasks that can go; mark merged ones done (Herdr runs this)", id=False)
    c.add_argument("--machine", help=argparse.SUPPRESS)  # this machine's name, from Herdr's window (HERD-40)
    c.add_argument("--hold", help=argparse.SUPPRESS)  # its start limits as JSON, from Settings > Machines
    c = sub.add_parser("review")  # reviewers shepherdr-task started before agents reviewed their own work
    c.add_argument("id")
    c.add_argument("--folder")
    c.add_argument("--json", action="store_true")
    c.add_argument("--by-agent", action="store_true", help=argparse.SUPPRESS)  # from an agent's terminal (main)
    c.set_defaults(fn=cmd_review)
    c.add_argument("--pass", dest="passed", action="store_true", help="nothing that must be fixed")
    c.add_argument("--changes", help="what must be fixed, for the worker")
    c.add_argument("--changes-file")
    c.add_argument("--notes", help="suggestions with a pass")
    c = cmd("scheduler", cmd_scheduler, "run automations and the queue (herdr-core keeps one as shepherdr-automations)", id=False)
    c.add_argument("--ensure", action="store_true", help="start it if automations need it and it isn't running")
    c.add_argument("--once", action="store_true", help="one round, then exit")
    au = sub.add_parser("auto", help="automations: a saved task that a time or an event adds again").add_subparsers(dest="auto")

    def auto_cmd(name, help, id=True, fields=False):
        c = au.add_parser(name, help=help)
        if id == "maybe":
            c.add_argument("id", nargs="?", help="automation id (HAT-A1, A1 or 1); or --space <id> --all")
            c.add_argument("--space", help="with --all: every schedule of this space on this machine")
            c.add_argument("--all", action="store_true", help="with --space: all of that space's schedules (an archived space's stop)")
            c.add_argument("--close", help="pause --space --all: the service's id for this Archive or Remove (<run>:<n>)")
            c.add_argument("--saved", action="store_true", help="pause --space --all --close <id> --saved: that Archive or Remove is saved (or gave up)")
            c.add_argument("--busy", help="resume --space --all: the service's closes still under way, comma-separated (with --issued)")
            c.add_argument("--issued", help="resume --space --all --busy: the newest close id the service had opened then (<run>:<n>): "
                                            "a close of an earlier run, or of this one up to it and not busy, is over")
        elif id:
            c.add_argument("id", help="automation id (HAT-A1, A1 or 1)")
        c.add_argument("--folder")
        c.add_argument("--json", action="store_true")
        c.add_argument("--by-agent", action="store_true", help=argparse.SUPPRESS)  # from an agent's terminal (main)
        c.set_defaults(fn=cmd_auto)
        if fields:
            c.add_argument("--prompt")
            c.add_argument("--prompt-file")
            c.add_argument("--when", help="when it runs, in one line of plain words: a time (\"Mondays 9:00\", \"every 30 minutes\", "
                                          "\"once fri 9:00\"), an event (\"when a task is merged\", \"when checks fail\") or both; "
                                          "replaces --every and --on")
            c.add_argument("--every", help=HOW)
            c.add_argument("--on", help="events, comma-separated: " + ", ".join(EVENTS))
            c.add_argument("--match", help="only tasks whose title has these words, or branch:<glob>")
            c.add_argument("--from", dest="from_", help="hear another folder's task events instead of this one's: "
                           "vm-b:~/dev/app (another machine linked to this one) or a folder here (\"\" clears)")
            c.add_argument("--check", metavar="COMMAND",
                           help="run first, in its folder (120 s at most): exit 0 starts the run with its output, 1-125 is "
                                "nothing to do (no task); a failed check is said (\"\" takes it away)")
            c.add_argument("--fold", action="store_const", const=True, default=None,
                           help="one run at a time: what sets it off while its run is open is one run after it")
            c.add_argument("--no-fold", dest="fold", action="store_const", const=False, help="each reason its own run again")
            c.add_argument("--gap", metavar="MINUTES",
                           help="at most one run in that many minutes: what sets it off sooner waits and goes as one run "
                                "(0 takes it away)")
            c.add_argument("--agent")
            c.add_argument("--space", help="the space its tasks start in (default: yours)")
            c.add_argument("--parent", help="its tasks' agents' parent (default: you)")
            c.add_argument("--may-update-shepherdr", dest="may_update", metavar="on|off",
                           help="its runs may update Shepherdr here (`shepherdr-task update-shepherdr`): only the person sets it, "
                                "never from a task's terminal")
            c.add_argument("--set", action="append", metavar="KEY=VALUE",
                           help="a setting for each task it adds, as add --set: review=on|off, review.rounds=1..10, proof=on|off, "
                                "merge=..., ... (\"\": Settings' again)")
            g = c.add_mutually_exclusive_group()
            g.add_argument("--here", action="store_true")
            g.add_argument("--worktree", action="store_true")
        return c
    c = auto_cmd("add", "add an automation", id=False, fields=True)
    c.add_argument("title", help=TITLE_HELP)
    c = auto_cmd("edit", "change an automation", fields=True)
    c.add_argument("--title", help=TITLE_HELP)
    c = auto_cmd("list", "this folder's automations", id=False)
    c.add_argument("--all", action="store_true", help="every folder's on this machine")
    c.set_defaults(fn=auto_list)
    auto_cmd("show", "one automation: when, what, space, agent, next and last run, its last 50 runs and how each ended")
    auto_cmd("feed", "this folder's tasks as events read them, as JSON (asked by another machine's --from)", id=False)
    auto_cmd("pause", "stop it firing (--space <id> --all: every schedule of a space, as when the space is archived)", id="maybe")
    auto_cmd("resume", "let it fire again (--space <id> --all: every schedule of a space)", id="maybe")
    c = sub.add_parser("flags", help="check extra flags for a task's agent (#1222) and print them as Shepherdr keeps them: "
                       "only real Claude Code or Codex flags, none Shepherdr sets itself")
    c.add_argument("--agent", default="claude", choices=["claude", "codex"], help="the CLI they're for (default: claude)")
    c.add_argument("--json", action="store_true")
    c.add_argument("words", nargs=argparse.REMAINDER, help="the flags, after -- (e.g. -- --advisor opus), or as one quoted line")
    c.set_defaults(fn=cmd_flags)
    # dmalis/shepherdr#536: the stall history news_pass keeps (stall_history.py), read only
    c = sub.add_parser("stalls", help="which stalls happened (read only): counts by kind and by how they ended, the median "
                                      "and longest time to resolve, and the five longest")
    c.add_argument("--since", default="7d", help="how far back: 7d (default), 24h, 90m, 2w")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.stall_history", fromlist=["cmd_stalls"]).cmd_stalls(a))
    # dmalis/shepherdr#597: every overdue wait, past the app's bounded list (overdue.py), read only
    c = sub.add_parser("overdue", help="every wait on this machine past its limit, oldest first, with since when and its cause "
                                       "(the app's list shows the oldest and counts the rest)")
    c.add_argument("--space", help="only this space's")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.overdue", fromlist=["cmd_overdue"]).cmd_overdue(a))
    auto_cmd("rm", "remove it")
    auto_cmd("run-now", "add and start its task now")
    from .triage import add_parser as triage_parser
    triage_parser(sub)
    ma = sub.add_parser("machines", help="other machines: keep the task tools in step there (sync), and what each machine reaches (reach)").add_subparsers(dest="machines")
    c = ma.add_parser("sync", help="install or update shepherdr-task, its helpers and the role templates on every connected machine (current ones are skipped)")
    c.add_argument("machine", nargs="*", help="only these machines (default: every connected one)")
    c.add_argument("--check", action="store_true", help="only report each machine: current, out of date (and what), or can't reach; exits 1 unless all are current")
    c.add_argument("--force", action="store_true", help="also replace a template someone changed there, or a newer copy")
    c.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=lambda a: cmd_sync_auto(a.machine) if a.auto else cmd_machines(a))
    c = ma.add_parser("adopt", help="3.2: add the machines the default herdr-core session (the Herdr app's) links to to Shepherdr's "
                                    "own session, each leading to Shepherdr's session there; the default session is only read")
    c.add_argument("--dry-run", action="store_true", help="only say which would be added")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_machines)
    c = sub.add_parser("move-project", help="move a project to the other channel (Stable or Insiders): says what moves; "
                                            "with --go, the developer's yes from a terminal of their own, it drains and moves, and run "
                                            "again it carries on after a crash. Back is the same move the other way")
    c.add_argument("folder", nargs="?", help="the project's folder (a subfolder or worktree names its repo; default: here)")
    c.add_argument("--to", required=True, choices=["stable", "insiders"])
    c.add_argument("--go", action="store_true", help="move it (only from the developer's own terminal)")
    c.add_argument("--wait", type=int, default=0, help="seconds to wait for its work to come to rest (default 0: say what it "
                                                       "waits for and stop, exit 3)")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.project_move", fromlist=["cmd_move_project"]).cmd_move_project(a))
    c = sub.add_parser("carry-over", help="3.2's switch, safe to run again: what Shepherdr kept in the default herdr-core session (its documents, "
                                          "its machines, its idle agents) into its own session, and 3.1's scheduler there removed")
    c.add_argument("--dry-run", action="store_true", help="only say what it would do")
    c.add_argument("--wait", type=int, default=20, help="seconds to wait for the machines just added to connect (default 20)")
    c.add_argument("--agents", action="store_true", help="only Shepherdr's agents still in the default session (with --dry-run: which are left, as doctor asks)")
    c.add_argument("--records", action="store_true", help="only the records naming a machine by id (who keeps the secrets, Serve from): one naming an id "
                                                          "from the default session is changed to that machine's id now (with --dry-run: which, as doctor asks)")
    c.add_argument("--links", action="store_true", help="only the links another herdr-core answers on now (\"a different core answers there\"): each "
                                                        "linked again where that is safe, and the records naming it follow (with --dry-run: which)")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.carry_over", fromlist=["cmd_carry_over"]).cmd_carry_over(a))
    c = ma.add_parser("reach", help="the reach map: the machines this one links to over herdr-core, and through each, what that one links to (contacts nothing else)")
    c.add_argument("--refresh", action="store_true", help="check every link now, and make each unreachable one try to connect again first (default: the scheduler's map, at most 10 minutes old)")
    c.add_argument("--quiet", action="store_true", help=argparse.SUPPRESS)
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_machines)
    c = ma.add_parser("find", help="Find machines: list the ssh config's hosts and online Tailscale peers not linked yet (contacts none); --go tries each once")
    c.add_argument("--go", action="store_true", help="try each listed host once now (ssh, batch mode); at most once every 10 minutes")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_machines)
    ho = sub.add_parser("home", help="a machine's home Assistant: show (default) says whether you are one and how the machine is now")
    ho.set_defaults(fn=cmd_home, home=None, json=False)
    hs = ho.add_subparsers(dest="home")
    c = hs.add_parser("show", help="whether you are this machine's home Assistant (or the main machine's), its health, stuck processes and leftover worktrees")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_home)
    c = hs.add_parser("report")  # the main machine's round reads another machine with it
    c.add_argument("--spaces")
    c.add_argument("--since", type=int)
    c.add_argument("--news-only", action="store_true")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_home)
    c = hs.add_parser("pass", help="one home round now (the scheduler runs one every minute)")
    c.add_argument("--only", help="just this machine (local or its name)")
    c.add_argument("--to", help="send everything to this Assistant instead (a test's own)")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_home)
    c = sub.add_parser("assistants", help="every live Assistant on every machine reachable from here: its address (machine/terminal), space and folder")
    c.add_argument("--refresh", action="store_true", help="look again now")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_assistants)
    c = sub.add_parser("tell-assistant", help="message an Assistant or reply to a task terminal: tell-assistant vm-demo/t3 \"...\" (or name an Assistant's space)")
    c.add_argument("target", help="an Assistant's space or address, or a task message's from address (t3, vm-demo/t3, laptop>vm-x/t3)")
    c.add_argument("text")
    c.add_argument("--answers", metavar="ID", help="this message answers that project's request (its id): a task there "
                   "waiting with --until request:<this space>/<id> wakes on it")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_tell)
    # Assistant keeps its own calls: the service's one note per chat ask that is the Assistant's own call
    c = sub.add_parser("own-call", help=argparse.SUPPRESS)
    c.add_argument("--space", required=True)
    c.add_argument("--key", required=True)
    c.add_argument("--about", required=True)
    c.add_argument("words")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_own_call)
    c = cmd("fix", cmd_fix, "ask the task's agent to fix what keeps its pull request from merging")
    agent_opts(c)
    c.add_argument("--space")
    c.add_argument("--reason", help="what to fix (default: what Herdr found)")
    c.add_argument("--withdraw", action="store_true", help="take back a fix request that no longer applies (its agent stood "
                   "down, or it was fixed elsewhere): the task goes back to Ready and that problem isn't raised again at the same commit")
    c = cmd("merge", cmd_merge, "ask the task's agent to merge it (the Merge button)")
    # SD-576: the fast-forward its agent was asked for, after its rebase: the caller and the holds checked again
    c.add_argument("--rebased", action="store_true", help="its agent, after the rebase its merge message asked for: "
                                                          "fast-forward the base to its branch, if the holds still allow it")
    agent_opts(c)
    c.add_argument("--space")
    c = cmd("resume", cmd_resume, "continue a stopped task")
    agent_opts(c)
    c.add_argument("--space")
    c.add_argument("--parent")
    # dmalis/shepherdr#1148: the person's chat yes lifts a provider's stop, as it answers accept and override (chat_yes.py)
    c.add_argument("--chat-yes", metavar="MESSAGE", nargs="?", const="", help="its Assistant: the id of the developer's own message in "
                   "its chat that said yes to starting it again after a stop (a plan limit's too): done as theirs, with their words "
                   "(no id: lists their messages since it stopped)")
    c = cmd("switch", cmd_switch, "replace the task's agent (no --agent: restart it)")
    agent_opts(c)
    c.add_argument("--space")
    c.add_argument("--parent")
    c.add_argument("--keep", action="store_true", help="add the agent beside the old one")
    c.add_argument("--when-idle", action="store_true", help="leave an active turn alone and resume without a new message")
    c.add_argument("--note", help="the restarted agent's first message (Shepherdr's own, e.g. after an update renamed its tools)")
    # dmalis/shepherdr#1148: the person's chat yes lifts a provider's stop, as it answers accept and override (chat_yes.py)
    c.add_argument("--chat-yes", metavar="MESSAGE", nargs="?", const="", help="its Assistant: the id of the developer's own message in "
                   "its chat that said yes to starting it again after a stop (a plan limit's too): done as theirs, with their words "
                   "(no id: lists their messages since it stopped)")
    c = sub.add_parser("_allow")  # Codex's PermissionRequest hook (own_argv)
    c.add_argument("--command", required=True)
    c.add_argument("--sandboxed", action="store_true")  # Codex's: its proof and commits run escalated (#866)
    c.add_argument("--auto-review", action="store_true")  # Codex's Approve for me: its own review answers the rest (#1464)
    c.set_defaults(fn=cmd_allow, json=False)
    c = sub.add_parser("_outbox")  # another machine fetching the Assistants' answers left here for it (machines.replies_pass)
    c.add_argument("--for", dest="for_", required=True)
    c.set_defaults(fn=cmd_outbox, json=False)
    c = sub.add_parser("_receive")  # another machine's tell-assistant: sent or held here (held_there.py, dmalis/shepherdr#80)
    c.add_argument("address")
    c.add_argument("text")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.held_there", fromlist=["cmd_receive"]).cmd_receive(a), json=False)
    c = sub.add_parser("_settings-save")  # the service's settings save through the authority boundary (authority.py, layer 10b)
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.authority", fromlist=["cmd_save"]).cmd_save(a), json=False)
    c = sub.add_parser("_held-done")  # the service as it starts: held commands its start or install shows done (need_rows.settle_held)
    c.add_argument("--started", type=int, default=0, help="when the service started, in ms")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.need_rows", fromlist=["cmd_held_done"]).cmd_held_done(a), json=False)
    c = sub.add_parser("_settlement-migrate")  # every open wait recorded in the store as its question (settlement.py, 10c)
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.settlement", fromlist=["cmd_migrate"]).cmd_migrate(a), json=False)
    c = sub.add_parser("_session-note")  # the chat's SessionStart hook (mods/chat/session-note.sh): an Assistant's extra words
    c.add_argument("terminal")
    c.add_argument("--source")  # the hook's: startup, resume, clear, compact or fork
    c.set_defaults(fn=cmd_session_note, json=False)
    c = sub.add_parser("_held-news")  # an Assistant's UserPromptSubmit hook: the news that waited for its next turn
    c.set_defaults(fn=cmd_held_news, json=False)
    c = sub.add_parser("_hold-news")  # feedback's report, queued for its Assistant in the background (feedback.queue_news)
    c.add_argument("to")
    c.add_argument("text")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.feedback", fromlist=["hold_news"]).hold_news(a.to, a.text), json=False)
    c = cmd("sandbox", cmd_sandbox, "whether Codex's sandbox (bwrap) can start on this machine, and the fix for it when it can't "
            "(asked once and kept; --check asks again)", id=False)
    c.add_argument("--check", action="store_true", help="ask again now")
    cmd("boundary", cmd_boundary, "whether this machine requires the execution boundary for agents, and its canary "
        "proof here (docs/boundary.md)", id=False)
    c = cmd("reconcile", lambda a: __import__("shepherdr_task.recovery", fromlist=["cmd_reconcile"]).cmd_reconcile(a),
            "the 2026-12-04 incident's recovery: plan, show, apply, tell the Assistants, done (Jobs on) "
            "(docs/recovery.md)", id=False)
    c.add_argument("action", choices=["plan", "show", "apply", "tell", "done"])
    c.add_argument("file", help="plan: the spec (JSON); else the plan plan wrote")
    c.add_argument("--out", help="plan: where to write the plan (default plan.json)")
    c.add_argument("--yes", action="store_true", help="apply: write it")
    c.add_argument("--port", type=int, default=7788, help="tell: the service's port (7788 Stable, 7789 Insiders)")
    c.add_argument("--token", help="tell: the service's token file")
    c.add_argument("--home", default="home", help="tell: the space whose Assistant gets the whole list")
    c = sub.add_parser("_setup-failed")  # a task's setup before its agent failed in its terminal (launch.SETUP_SH)
    c.add_argument("id")
    c.add_argument("--folder")
    c.add_argument("--code", type=int, default=1)
    c.add_argument("--log", default="")
    c.set_defaults(fn=cmd_setup_failed, json=False)
    c = sub.add_parser("_after-accept")  # a Done task's "When a task is accepted" command, run in the background (after_accept.py)
    c.add_argument("id")
    c.add_argument("--folder")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.after_accept", fromlist=["cmd_after_accept"]).cmd_after_accept(a), json=False)
    c = cmd("update-shepherdr", lambda a: __import__("shepherdr_task.channel_run" if a.channel else "shepherdr_task.self_update",
                                                     fromlist=["x"]).__dict__["cmd_update" if a.channel else "cmd_update_shepherdr"](a),
            "a schedule's run updates Shepherdr on this machine, outside its terminal, if the person let that schedule; "
            "waits and says how it went (exit 0: updated, 1: failed, 75: still running)")
    c.add_argument("--status", action="store_true", help="only how its last update went")
    c.add_argument("--no-wait", action="store_true", help="start it and don't wait")
    c.add_argument("--root", help=argparse.SUPPRESS)
    c.add_argument("--channel", help="install that channel (insiders) from --source, the candidate's own runner (#848)")
    c.add_argument("--source", help="with --channel: the checkout to install")
    c.add_argument("--check", action="store_true", help="with --channel: only whether this run may ask; nothing is written")
    c = sub.add_parser("_channel-install")  # a channel's install a schedule's run asked for, in its own process session (channel_run.py)
    c.add_argument("--channel", required=True)
    c.add_argument("--source", required=True)
    c.add_argument("--run", required=True)
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.channel_run", fromlist=["x"]).cmd_child(a), json=False)
    c = sub.add_parser("_update-shepherdr")  # the update a schedule's run asked for, in its own process session (self_update.py)
    c.add_argument("id")
    c.add_argument("--folder")
    c.add_argument("--root")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.self_update", fromlist=["x"]).cmd_run(a), json=False)
    c = sub.add_parser("_boundary-again")  # an again script's first step: the policy it was written for still holds
    c.add_argument("mark")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.launch", fromlist=["cmd_boundary_again"]).cmd_boundary_again(a),
                   json=False)
    c = sub.add_parser("_guard-dir")  # this machine's guard folder, written and printed, for an Assistant's start (guard.py GUARD_SH)
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.guard", fromlist=["cmd_guard_dir"]).cmd_guard_dir(a), json=False)
    c = sub.add_parser("_launch-check")  # the launch gate read again after a worktree's setup (launch.SETUP_SH, #754)
    c.add_argument("id")
    c.add_argument("--folder")
    c.add_argument("--by", default="")
    c.add_argument("--pressed", default="")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.launch_gate", fromlist=["x"]).cmd_launch_check(a), json=False)
    c = sub.add_parser("_log-stop")  # restart.sh's check right before a gated resumed start (launch_gate.cmd_log_stop, #754)
    c.add_argument("--kind")
    c.add_argument("--log")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.launch_gate", fromlist=["x"]).cmd_log_stop(a), json=False)
    c = sub.add_parser("_assistant-vision")  # an Assistant's argv with its project's vision file (vision_start.ASSISTANT_SH, #620)
    c.add_argument("words", nargs=argparse.REMAINDER)
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.vision_start", fromlist=["x"]).cmd_assistant_vision(a), json=False)
    c = cmd("keep", lambda a: __import__("shepherdr_task.leftovers", fromlist=["x"]).cmd_keep(a),
            "keep a process (or every process in a folder) running for the person after its task is finished; it shows in "
            "Settings › Machines with a Stop button. Without one: what is kept here", id=False)
    c.add_argument("--pid", type=int, help="the process (what it started goes with it)")
    c.add_argument("--dir", help="every process working in this folder")
    c.add_argument("--why", help="what the person uses it for, a few words")
    c.add_argument("--what", help="its name, a few words (default: its command)")
    c.add_argument("--stop", metavar="ID", help="stop a kept one now and stop keeping it")
    c.add_argument("--drop", metavar="ID", help="stop keeping it (it stops once its task is finished)")
    c = sub.add_parser("rename", help="moves this machine from the old herdr- names to shepherdr- (an update does it by "
                       "itself); --check lists any old name left, --dry-run says what it would change")
    c.add_argument("--check", action="store_true")
    c.add_argument("--dry-run", action="store_true")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.rename", fromlist=["cmd_rename"]).cmd_rename(a), json=False)
    c = sub.add_parser("_disk-top")  # what fills a disk that holds new tasks, found in the background (queues.disk_top)
    c.add_argument("path")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.queues", fromlist=["cmd_disk_top"]).cmd_disk_top(a), json=False)
    c = sub.add_parser("analytics", help="personal analytics, kept only on your own machines: how you use Shepherdr, as numbers "
                       "(show: a summary; raw: every event; export: all of it as one JSON; delete: everything, on every machine; on/off)")
    c.add_argument("what", nargs="?", choices=["show", "raw", "export", "delete", "on", "off"], default="show")
    c.add_argument("--period", choices=["day", "week", "month"], help="the last day, week or month (default: week)")
    c.add_argument("--days", type=int, help="the last N days instead")
    c.add_argument("--here", action="store_true", help="this machine only, not your other machines too")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=analytics.cmd_analytics)
    # layer 12b: the page's read of this machine's conversation store (outbox.page_read), for the service; read only
    c = sub.add_parser("messages", help="every conversation in this machine's message store, with each recipient's "
                                        "delivery mark, as JSON (the web app's read)")
    c.add_argument("--after", type=int, default=0, help="the cursor a last read gave: says only whether anything moved")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.outbox", fromlist=["cmd_messages"]).cmd_messages(a))
    # layer 12c: the developer's own chat message from the page, recorded and its mark moved as the service sends it
    c = sub.add_parser("chat-mark", help="the web app's send of your chat message in the message store: record it "
                                         "(its words on stdin) before it is typed, then move its mark (the service's)")
    c.add_argument("how", choices=["record", "held", "typed", "taken", "failed", "unknown"])   # page_send.RECORD and its MOVES
    c.add_argument("cid", help="the page's own id for the message")
    c.add_argument("--to", help="its recipient: assistant:<space> or worker:<task> (record; a move: its one recipient)")
    c.add_argument("--cause", help="held: why (a held cause)")
    c.add_argument("--why", help="failed or unknown: why, in words")
    c.add_argument("--started", action="store_true", help="typed: herdr-core's answer said it began a turn")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.page_send", fromlist=["cmd_chat_mark"]).cmd_chat_mark(a))
    # dmalis/shepherdr#581: the Project vision plugin (vision.py)
    c = sub.add_parser("vision", help="a project's vision file: its path, where that comes from and its state, with its text "
                                      "when used; with a task, the copy it kept from its start")
    c.add_argument("id", nargs="?", help="a task (4, #4 or its key): the vision it started with")
    c.add_argument("--folder", help="the project's folder (default: here)")
    c.add_argument("--space", help="the space whose settings apply (default: the one on the folder)")
    c.add_argument("--json", action="store_true")
    c.add_argument("--text", action="store_true", help="with --json: its text too")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.vision", fromlist=["cmd_vision"]).cmd_vision(a))
    # dmalis/shepherdr#794: Build to last's full words for the Assistant, by the repo's own setting
    c = sub.add_parser("build-to-last", help="Build to last's advice for splitting an ask into tasks, for a repo: the "
                                             "full text while it's on there, else that it's off")
    c.add_argument("--folder", help="the repo the work is in (default: here)")
    c.add_argument("--space", help="the space whose settings apply (default: none)")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.build_to_last", fromlist=["cmd_build_to_last"])
                   .cmd_build_to_last(a))
    c = sub.add_parser("_task-tmp")  # a task's temp folder, made for the web app's terminal opened before its agent (task_tmp.py)
    c.add_argument("id")
    c.add_argument("--folder")
    c.set_defaults(fn=lambda a: __import__("shepherdr_task.task_tmp", fromlist=["cmd_task_tmp"]).cmd_task_tmp(a), json=False)
    c = sub.add_parser("_track")
    c.add_argument("id")
    c.add_argument("address")
    c.add_argument("--folder")
    c.set_defaults(fn=cmd_track, json=False)

    args = p.parse_args(argv)
    given_space(args)
    if not getattr(args, "fn", None):
        p.print_help()
        return 1
    try:
        rc = args.fn(args)
    except durable.SaveError as e:
        # dmalis/shepherdr#599: the task list not saved, or saved but not confirmed on disk: the command's one answer
        return _refused(args, str(e), e.details())
    except applied_once.NotRecorded as e:
        # #1169: done, its --re record not saved: one JSON answer, the error and the task as saved
        return _refused(args, str(e), e.details())
    except Fail as e:
        return _refused(args, str(e))
    except OSError as e:
        # #1057: a program it runs (hc, git, gh) that couldn't be started (the system refusing a new process
        # under memory pressure, hc missing or broken) ended Accept with a traceback at its first hc call
        # (busy_again's). Said plainly instead (a store open when it failed is left as it was).
        what = os.path.basename(str(e.filename)) if e.filename else "a program it needs"
        return _refused(args, f"couldn't start {what} ({e.strerror or e}). Try again in a moment.")
    return rc if type(rc) is int else 0


def _refused(args, why, more=None):
    if getattr(args, "json", False):
        print(json.dumps({"error": why, **(more or {})}))
    else:
        print(f"shepherdr-task: {why}", file=sys.stderr)
    return 1
