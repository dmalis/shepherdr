"""dmalis/shepherdr "Briefs that work as written" (#306, #380, #441, part of "Work never stalls unseen", #438, L7): the
shepherdr-task commands a brief names run as written. add, edit and a schedule's add and edit read the brief the Assistant
wrote:
- refused: a hand-in its task can't do, so nothing is added or changed: `ready --told` or `--nothing` in a task no
  schedule starts (ready refuses them there), and, in a worktree task's brief, its own pull request opened by hand
  (`ready --pr`, `gh pr create`: ready pushes the branch and opens it itself);
- a heads-up: a shepherdr-task command or flag this shepherdr-task doesn't have (a brief for Shepherdr's own work may name one it
  builds, so never refused).
Read from every task and schedule kept on one machine (811 briefs): each refusal was a real clash."""

import contextlib
import io
import os
import re
import shlex

from .base import Fail

# a placeholder stands for one word: "<its name>", <n>
PLACEHOLDER = re.compile(r'"<[^>]*>"|\'<[^>]*>\'|<[^>]*>')
# a line cut short ("ready … --nothing") can't be checked: it isn't a command as written
ELLIPSIS = ("…", "...")
# what argparse says of a command or flag it doesn't have (a missing value is a brief's shorthand: `alert --task`)
UNKNOWN = ("invalid choice", "unrecognized arguments")
QUOTED = ("A line only quoted, not to run (a repro, an example): write it without backticks.")
# The Assistant's session note (assistant_settings.session_note; our words, never templates/assistant.md), #275, #442
ASSISTANT_NOTE = ("A brief works as written: its agent runs each line as it reads it. Name only commands and flags that "
                  "exist (an unfamiliar one: its own --help first; bq has no --account, CLOUDSDK_CORE_ACCOUNT=<account> "
                  "before it names one). Leave the hand-in out: the brief already ends with the task's exact ready "
                  "command, and ready pushes a worktree task's branch and opens its pull request itself, so never "
                  "ready --told or --nothing outside a schedule, ready --pr or gh pr create; add refuses those. Before "
                  "you add it, read its done-when against its don'ts: a check that needs what a rule forbids (a dry run "
                  "that needs sudo under \"no sudo\") is settled in the brief, by allowing that one read-only command by "
                  "name or by saying what stands in for it.")
# where Shepherdr's own words start in a schedule run's brief (automations.run_rules): only what comes before is checked
RUN_RULES_START = "This task is one run of a schedule. How it ends:"


def code(text):
    """The code a brief shows: each `backticked` span, and each line of a ``` block."""
    blocks = re.findall(r"```[^\n]*\n(.*?)```", text or "", re.S)
    rest = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    return [ln.strip() for block in blocks for ln in block.split("\n")] + re.findall(r"`([^`\n]+)`", rest)


def commands_in(span):
    """The shell commands in one span of code, split at && || ; and | (a rough cut: never inside quotes)."""
    return [c.strip() for c in re.split(r"&&|\|\||;|\|", span) if c.strip()]


def command_lines(text):
    """Every shepherdr-task command named in text: a `backticked` one, or a line of a ``` block, by its bare name or a path
    ending in it, after an optional `--on <machine>`."""
    return [ln for ln in code(text) if ln and os.path.basename(ln.split(None, 1)[0]) == "shepherdr-task"]


def argv_of(line):
    """The line's argv after shepherdr-task (its placeholders one word each, `[optional parts]` and a cut's bare … left
    out, a shell comment too), or None when it can't be read as written."""
    line = re.sub(r"\s\[[^\]]*\]", "", re.sub(r'"(…|\.\.\.)"', '"1"', line))  # "…" is some text; [--choice "…"] optional
    try:
        argv = shlex.split(PLACEHOLDER.sub("1", line), comments=True)[1:]
    except ValueError:
        return None
    argv = [a for a in argv if a not in ELLIPSIS]
    if argv[:1] == ["--on"]:
        argv = argv[2:]
    return argv or None


class _Parsed(Exception):
    pass


# what cli.main answers before its parser (another machine, a job, a held note, the version): never passed to it
BEFORE_PARSER = ("--on", "--detach", "_hold", "_held-state", "_on-menu", "_may-wait", "_guard", "_job", "--version")


def parsed(argv, retry=True):
    """shepherdr-task's own parser on argv: (its Namespace, None), or (None, what it said). Only parses: cli.main builds its
    parser as upstream has it, and a spy on parse_args stops it there, before any command runs (as test_prompts does)."""
    import argparse
    import sys
    from unittest import mock
    from . import cli
    if not argv or argv[0] in BEFORE_PARSER:
        return None, ""
    real = argparse.ArgumentParser.parse_args

    def spy(self, args=None, namespace=None):
        raise _Parsed(real(self, args, namespace))

    err, old = io.StringIO(), sys.argv
    sys.argv = ["shepherdr-task", *argv]
    try:
        with mock.patch.object(argparse.ArgumentParser, "parse_args", spy), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(io.StringIO()):
            cli.main()
        return None, ""  # refused before its parser (urgent.refusal): not a line to judge here
    except _Parsed as p:
        return p.args[0], None
    except SystemExit:
        said = err.getvalue().strip().split("\n")[-1]
    finally:
        sys.argv = old
    said = re.sub(r"^shepherdr-task[^:]*: error: ", "", said) or "it doesn't parse"
    if retry and said.startswith("the following arguments are required: id") and not argv[0].startswith("-"):
        # a brief's shorthand without the task ("shepherdr-task ready --told …", "auto edit"): its own ready line names it;
        # the flags are what is checked. The task goes after the command's words.
        n = next((i for i, a in enumerate(argv) if a.startswith("-")), len(argv))
        return parsed([*argv[:n], "1", *argv[n:]], retry=False)
    return None, said


def check(text, schedule=False, worktree=False, taken_pr=False, own=()):
    """(refused, heads_up): what in a brief wouldn't work as written, one line each. schedule: its runs are a
    schedule's (--told and --nothing are theirs); worktree: the task gets a branch whose pull request ready opens;
    taken_pr: it takes a pull request already open (add --pr); own: the task's own keys ("SHEP-12"). A ready line is
    this task's when it names no task, a placeholder ("<task>") or one of own: another task's ready is its own."""
    refused, heads = [], []
    own = {str(k).upper() for k in own} | {"1"}
    for line in command_lines(text):
        argv = argv_of(line)
        if not argv or argv == ["--version"]:  # --version: answered before the parser (cli.main)
            continue
        ns, said = parsed(argv)
        if ns is None:
            if any(u in said for u in UNKNOWN):
                heads.append(f"`{line}` isn't a shepherdr-task command as written ({said}).")
            continue
        if getattr(ns, "cmd", None) != "ready" or str(getattr(ns, "id", "1")).upper() not in own:
            continue
        if not schedule and (getattr(ns, "told", None) is not None or getattr(ns, "nothing", False)):
            refused.append(f"`{line}`: --told and --nothing are only for a schedule's run, and ready refuses them in any "
                           "other task. Leave the hand-in to the ready command the brief ends with (--summary, and "
                           "--details for the rest), or make it a schedule (auto add).")
        if worktree and not taken_pr and getattr(ns, "pr", None):
            refused.append(f"`{line}`: ready pushes this task's branch and opens its pull request itself; --pr <n> only "
                           "takes one already open, which add --pr <n> gives the task. Leave the hand-in to the ready "
                           "command the brief ends with.")
    if worktree and not taken_pr and any(re.match(r"gh\s+pr\s+create\b", c) for span in code(text)
                                         for c in commands_in(span)):
        refused.append("`gh pr create`: ready pushes this task's branch and opens its pull request itself. Leave it out, "
                       "or give the task a pull request already open with add --pr <n>.")
    return refused, heads


SHARED_MIN = 200  # a brief this long or more is read for words of its own: a short one ("Fix the login") may well be part of another


def paragraphs(text):
    """A brief's paragraphs (split at blank lines), each with its spaces made one."""
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def shared_only(text, tasks):
    """dmalis/shepherdr#1176: a brief with no words of its own (a script's mistake: the rules several briefs share, and
    no task text): every paragraph of it is in one other task's brief, which has more. That task's title, or None.
    A brief the same as another's (a schedule's runs, a task added twice) is never this."""
    own = paragraphs(text)
    if len(" ".join(own)) < SHARED_MIN:
        return None
    for t in tasks:
        other = paragraphs(t.get("prompt"))
        if len(other) > len(own) and all(p in other for p in own):
            return t.get("title") or "another task"
    return None


def refuse(text, what, **kw):
    """Fails with every hand-in a brief gets wrong (what: "This brief" or "This schedule's brief"); else returns the
    heads-up words for the rest ("" when none)."""
    refused, heads = check(text, **kw)
    if refused:
        raise Fail(f"{what} names commands that wouldn't work as written, so nothing was changed. Fix them and try "
                   "again:\n- " + "\n- ".join(refused) + "\n" + QUOTED)
    if heads:
        return (f"{what} names shepherdr-task lines this shepherdr-task doesn't have; if they are to run, fix the brief before it "
                "starts: " + " ".join(heads))
    return ""
