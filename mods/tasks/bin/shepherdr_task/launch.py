"""Starting agents: their argv, labels, brief, tab and coordinator.

The launch allow-list ("an agent's own shepherdr-task commands never ask": OWN, own_rules, own_argv,
cmd_allow) is the one place an agent's launch is given commands it may run without asking; allow
another command (shepherdr-secret's, say) there."""

import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys

from .base import ASK_HOME, ENTRY, Fail, git, hc_json, HOME, LIVE_ENTRY, now, run, SHARE, WORKTREES
from .settings import agent_key, ASSISTANT_TEMPLATES, cli_env, tier_args, CLAUDE_PROFILE, REVIEW_TOOLS, REVIEW_TEMPLATES_READ, TASK_TMP, codex_too_old, codex_update_words, bare, BRANCH_PATTERN, branch_pattern_problem, keep_review, notes, notes_part, review_limits, settings_block, settings_for, TEMPLATES
from .templates import instructions
from .agents import detail, EXITED_MARK, live_agents, ROW_MAX, SUMMARY_MAX
from .github import finish, remote_of
from .guard import guard_argv
from .browsers import browser_env, browser_line, browser_path, desktop_path
from . import channel_run, durable, github_ssh, issue_link, layout, review_sandbox, starts_without, task_tmp


# ---- an agent's own shepherdr-task commands never ask -------------------------------------------
# As Shepherdr: at each launch the agent is allowed exactly this shepherdr-task's path, verb by verb,
# without touching the person's CLI settings: Claude Code in the --settings it gets at launch,
# Codex through a PermissionRequest hook given with -c (`shepherdr-task _allow` answers it, and hands
# anything else to the chat's card: ask_card).

# How long Codex waits on the permission hook: as the chat's card waits (ask-hook.sh).
ASK_TIMEOUT = 1800
# dmalis/shepherdr#670: how long Claude Code waits on it: a day, as ask-hook.sh's own wait for Claude, so a worker's
# question asked while the person is away keeps its card (at 30 minutes only its terminal could answer it).
CLAUDE_ASK_TIMEOUT = 86400
OWN = ["ready", "reviewed", "status", "alert", "feedback", "show", "list", "where", "tell-assistant",
       "wait-for",  # dmalis/shepherdr#215: its wait on its own reviewer
       "ask",  # Stalls 2d: its typed question to its Assistant (asks.py)
       "vision"]  # dmalis/shepherdr#581: reads its project vision's kept copy again (vision.py), read only
# shepherdr-secret's agent commands (~/.config/herdr-app/bin/shepherdr-secret): asking for a secret and
# using one by name never ask either, as Shepherdr's secret commands. Written by its full path or
# its bare name. Reviewers get none (launch() skips own_argv for them; shepherdr-secret refuses them).
SECRET = ["ask", "cancel", "run", "env", "list"]
# shepherdr-artifact's verbs a worker uses for its proof (#866): Codex's sandbox can't write its store,
# so they run escalated and never ask either. Never --custom (a panel installs code in the window).
ARTIFACT = ["guide", "new", "publish", "update", "show", "list", "link", "preview", "where"]
# Committing as it goes (#866): Codex keeps every .git read-only in its sandbox, a worktree's
# (the main checkout's .git) too, so a Codex worker's `git add`/`git commit` run escalated. Only
# these, as one plain command with no git options before the verb (-c, -C, --git-dir...).
GIT = ["add", "commit"]


def secret_path():
    """shepherdr-secret on PATH (~/.local/bin, here or on another machine), else None."""
    return layout.own_command("shepherdr-secret")


def own_path():
    """This shepherdr-task as agents write it: the one on PATH when that is this file, else this file."""
    me = ENTRY
    found = layout.own_command("shepherdr-task")
    return found if found and os.path.realpath(found) == me else me


def own_rules(path):
    """Claude's allow rules for this exact path; a path a rule can't state literally gets none."""
    if not re.fullmatch(r"[\w@%+=:,./-]+", path):
        return []
    rules = [f"Bash({path} {verb}:*)" for verb in OWN]
    sp = secret_path()
    for p in [sp, "shepherdr-secret"] if sp and re.fullmatch(r"[\w@%+=:,./-]+", sp) else []:
        rules += [f"Bash({p} {verb}:*)" for verb in SECRET]
    # The task's browser (HERD-57): every shepherdr-browser command, as the brief writes it.
    bp = browser_path()
    for p in [bp, "shepherdr-browser"] if bp and re.fullmatch(r"[\w@%+=:,./-]+", bp) else []:
        rules += [f"Bash({p}:*)"]
    dp = desktop_path()  # its desktop, the same
    for p in [dp, "shepherdr-desktop"] if dp and re.fullmatch(r"[\w@%+=:,./-]+", dp) else []:
        rules += [f"Bash({p}:*)"]
    return rules


# dmalis/shepherdr#528: a path a Read or Edit rule states literally (a space too: an install of its own's
# SHEPHERDR_HOME may hold one; never a glob character, a parenthesis or a backslash), and the rules tmp_rules() writes
RULE_PATH = r"[\w@%+=:,./ -]+"
TMP_RULE = re.compile(rf"^(?:Read|Edit)\(/(/{RULE_PATH})/\*\*\)$")


def tmp_rules(tmp, folder=None):
    """dmalis/shepherdr#528: a Claude worker reads and writes its task's own temp folder (its proof page, its
    screenshots) without Claude Code's "Read outside the working directories" prompt, which held it for the person:
    documented allow rules for that one folder (//path is an absolute path, and Edit rules cover every tool that edits
    files: code.claude.com/docs/en/permissions). Not --add-dir: its trust screen ("Adding a new directory … Is this a
    directory you created or one you trust?") would hold every start, each task's folder being new, as it held
    reviewers (dmalis/shepherdr#212). Only a folder review_sandbox.writable() takes (Shepherdr's own, neither holding
    nor inside the task's folder); none for a path a rule can't state literally."""
    own = review_sandbox.writable(tmp, folder)
    if not own:
        return []
    return [f"{tool}(/{p}/**)" for p in dict.fromkeys([own, os.path.realpath(own)])
            if re.fullmatch(RULE_PATH, p) for tool in ("Read", "Edit")]


def _tmp_rule(rule):
    """Whether an allow rule is a task temp folder's from tmp_rules() (an earlier start's, carried in its --settings)."""
    m = TMP_RULE.match(rule) if isinstance(rule, str) else None
    return bool(m) and task_tmp.NAME.match(os.path.basename(m.group(1))) is not None and \
        os.path.realpath(os.path.dirname(m.group(1))) in {os.path.realpath(r) for r in task_tmp.roots()}


def _settings_in(out):
    """(its --settings as a dict, the index of the flag) for a Claude argv; ({}, None) when it has none, or one it
    can't read (that one is left as it is, and Shepherdr's go in a --settings of their own)."""
    if "--settings" not in out[:-1]:
        return {}, None
    i = out.index("--settings")
    try:
        cur = json.loads(out[i + 1])
    except ValueError:
        try:
            with open(os.path.expanduser(out[i + 1])) as f:
                cur = json.load(f)
        except (OSError, ValueError):
            cur = None
    return (cur, i) if isinstance(cur, dict) else ({}, None)


def _allowing(cur, rules):
    """Settings cur with rules allowed once each, and an earlier start's temp folder rule gone."""
    merged = dict(cur)
    old = list((cur.get("permissions") or {}).get("allow") or []) if isinstance(cur.get("permissions"), dict) else []
    kept = [r for r in old if not _tmp_rule(r)]  # an earlier start's temp folder never stays allowed
    if rules or kept != old:
        perms = dict(cur.get("permissions") or {})
        perms["allow"] = kept + [r for r in rules if r not in kept]
        merged["permissions"] = perms
    return merged


# dmalis/shepherdr#670: an Assistant's question hook with its day, in its own --settings: the same words as
# core/ask-wait.js ASK_WAIT_COMMAND (test_herdr_task pins them), which an install's own copy steps aside for
ASK_WAIT_COMMAND = 'SHEPHERDR_ASK_CHAINED=1 sh "$HOME/.local/share/shepherdr/hooks/ask-hook.sh"'
if layout.is_root():   # dmalis/shepherdr#848: a channel's own install's hook
    ASK_WAIT_COMMAND = f'SHEPHERDR_ASK_CHAINED=1 sh {shlex.quote(os.path.join(layout.places()["install"], "hooks", "ask-hook.sh"))}'


def _allow_hook(h):
    return isinstance(h, dict) and " _allow --command " in str(h.get("command", ""))


# dmalis/shepherdr#847 (layer 11): Full access (Settings › Agents; Claude's --dangerously-skip-permissions) starts with no
# PermissionRequest hook of Shepherdr's. Claude Code ignores CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS (the
# developer's own off switch for its "can't rule out a dangerous removal" prompt) while any PermissionRequest hook is set
# (code.claude.com/docs/en/permission-modes, "Why the critical-path removal prompt stays on"), so that choice never took
# effect. Its question tool keeps its card through a PreToolUse hook on that one tool, which leaves the variable on (both
# reproduced with Claude Code 2.1.336). Every other mode keeps the PermissionRequest hook. Turned down: dropping the hook
# for every launch (no card for any prompt), and --setting-sources or disableAllHooks to hide the person's settings
# file's copy (they drop the person's own CLAUDE.md, skills, plugins or hooks): that copy is no longer installed
# (bin/shepherdr HOOKS), each start carries its own. A reviewer carries none: don't-ask mode never runs one.
QUESTION_TOOL = "AskUserQuestion"


def full_access(argv):
    """Whether a Claude argv starts in Full access (bypass permissions), as Settings › Agents writes it."""
    from .settings import argv_perm
    return agent_key(argv) == "claude" and argv_perm(argv) == "bypassPermissions"


def _ours(entry):
    """Whether a hooks entry is Shepherdr's question hook: a worker's _allow, or a launch's own ask-hook.sh."""
    return isinstance(entry, dict) and isinstance(entry.get("hooks"), list) and any(
        _allow_hook(h) or (isinstance(h, dict) and "SHEPHERDR_ASK_CHAINED=1 " in str(h.get("command", ""))) for h in entry["hooks"])


def ask_hooks(hooks, argv, own):
    """A Claude launch's --settings hooks with Shepherdr's question hook as its mode wants it (#847, above): in Full access
    only a PreToolUse hook on its question tool; else `own`, the PermissionRequest entry it asks through (a worker's
    _allow, an Assistant's ASK_WAIT_COMMAND), added unless it has one (_waited gives it its day). Hooks of anyone else's
    are kept as they are. Full access's runs own's command too: a worker's _allow finds the card's hook where the
    machine has it (ask_hook: a machine that only runs tasks keeps a synced copy, never Shepherdr's install)."""
    hooks = dict(hooks) if isinstance(hooks, dict) else {}
    pre = [e for e in hooks.get("PreToolUse") or [] if not _ours(e)] if isinstance(hooks.get("PreToolUse"), list) else []
    asks = _waited(hooks.get("PermissionRequest"))
    if full_access(argv):
        asks = [e for e in asks if not _ours(e)]
        cmd = own["hooks"][0]["command"] if own else ASK_WAIT_COMMAND
        pre.append({"matcher": QUESTION_TOOL, "hooks": [{"type": "command", "command": cmd, "timeout": CLAUDE_ASK_TIMEOUT}]})
    elif own and not any(_ours(e) for e in asks):
        asks.append(own)
    for event, entries in (("PermissionRequest", asks), ("PreToolUse", pre)):
        if entries:
            hooks[event] = entries
        else:
            hooks.pop(event, None)
    return hooks


def _waited(entries):
    """PermissionRequest entries with a worker's own hook (_allow) given its day (an older launch's 30 minutes
    raised, a longer one kept) and the Assistant's launch hook (ASK_WAIT_COMMAND) taken out: a worker has its own."""
    out = []
    for e in entries if isinstance(entries, list) else []:
        if isinstance(e, dict) and isinstance(e.get("hooks"), list):
            if any(isinstance(h, dict) and "SHEPHERDR_ASK_CHAINED=1 " in str(h.get("command", "")) for h in e["hooks"]):
                continue
            e = {**e, "hooks": [{**h, "timeout": max(CLAUDE_ASK_TIMEOUT, h["timeout"]) if isinstance(h.get("timeout"), (int, float))
                                  else CLAUDE_ASK_TIMEOUT} if _allow_hook(h) else h for h in e["hooks"]]}
        out.append(e)
    return out


def held_news_hook():
    """dmalis/shepherdr#1143: an Assistant's UserPromptSubmit hook: the news that waited for this turn (news.py
    prompt_news). `|| true`: a hook that exits 2 would block the developer's prompt, and an older install's
    shepherdr-task, which doesn't know the command, exits 2."""
    command = f"{shlex.quote(LIVE_ENTRY)} _held-news 2>/dev/null || true"
    return {"hooks": [{"type": "command", "command": command, "timeout": 30}]}


def _with_held_news(hooks):
    """hooks with the one held-news entry (an earlier start's replaced), anyone else's kept."""
    entries = hooks.get("UserPromptSubmit") if isinstance(hooks.get("UserPromptSubmit"), list) else []
    ours = lambda e: isinstance(e, dict) and any(
        isinstance(h, dict) and " _held-news " in str(h.get("command", "")) for h in e.get("hooks") or [])
    return {**hooks, "UserPromptSubmit": [*(e for e in entries if not ours(e)), held_news_hook()]}


def with_ask_wait(out, assistant):
    """A Claude argv (from its claude word on), resumed by a carry-over as it was launched, with its question hook as
    its mode wants it (ask_hooks): it waits a day (a worker's own _allow raised from an older launch's 30 minutes, an
    Assistant's launch hook added once), and Full access asks only through its question tool's (#847)."""
    cur, i = _settings_in(list(out))
    if i is None and "--settings" in out[:-1]:
        return out  # a --settings it can't read stays as it is
    own = {"hooks": [{"type": "command", "command": ASK_WAIT_COMMAND if assistant else ask_command(own_path()),
                      "timeout": CLAUDE_ASK_TIMEOUT}]}
    hooks = ask_hooks(cur.get("hooks"), out, own)
    if assistant:
        hooks = _with_held_news(hooks)
    merged = {**cur, "hooks": hooks} if hooks else {k: v for k, v in cur.items() if k != "hooks"}
    return out if merged == cur else _with_settings(list(out), i, merged)


def assistant_ask_wait(argv):
    """An Assistant's argv with its question hook's day in its own --settings (with_ask_wait), from its claude word on
    (any words before it kept): every way an Assistant starts runs it, as it execs (shepherdr-task _assistant-vision) or
    as revive resumes it (dmalis/shepherdr#670's review). Codex and anything else: as it is. Never raises."""
    out = [str(a) for a in argv or []]
    try:
        at = next((i for i, a in enumerate(out) if (i == 0 or not a.startswith("-")) and os.path.basename(a) in ("claude", "codex")), -1)
        if at < 0 or os.path.basename(out[at]) != "claude":
            return out
        return [*out[:at], *with_ask_wait(out[at:], assistant=True)]
    except Exception:  # noqa: BLE001: the wait never stops an Assistant's start
        return out


def _with_settings(out, i, merged):
    if i is not None:
        out[i + 1] = json.dumps(merged)
        return out
    return out[:1] + ["--settings", json.dumps(merged)] + out[1:]


def with_tmp_rules(argv, tmp, folder=None):
    """A Claude worker's argv (from its claude word on) with its temp folder's rules (tmp_rules()) in its --settings:
    for a start that doesn't go through own_argv, carry_over.py's resume of a worker started before them (#528).
    Anything else, or nothing to add or drop, as it is."""
    out = list(argv)
    if agent_key(out) != "claude":
        return out
    cur, i = _settings_in(out)
    merged = _allowing(cur, tmp_rules(tmp, folder))
    return out if merged == cur else _with_settings(out, i, merged)


def ask_command(path):
    """Claude's PermissionRequest hook: allow its own commands, ask on the card for the rest."""
    return f"{shlex.quote(sys.executable)} {shlex.quote(ENTRY)} _allow --command {shlex.quote(path)}"


def codex_ask_command():
    """Keep the Codex declaration stable across upgrades and permission modes. Codex hashes
    this command and its timeout. The installed executable's shebang chooses the interpreter."""
    executable = shlex.quote(ENTRY)
    return f"{executable} _allow --command {executable} --sandboxed"


def codex_auto_review(argv):
    return any(a in ("--approve-for-me", "--not-so-yolo") for a in argv)


def artifact_path():
    """shepherdr-artifact on PATH, else None."""
    return layout.own_command("shepherdr-artifact")


def own_argv(argv, folder=None, tmp=None):
    """An agent's argv with its own shepherdr-task commands allowed and its asks on the chat's card
    (Claude Code and Codex). SHEP-139: a Claude worker gets the card's hook in its --settings too,
    so a machine whose ~/.claude/settings.json lacks Shepherdr's hook (one that only runs tasks)
    still asks on the card; ask-hook.sh's own copy steps aside for it. tmp: its task's temp folder,
    which a Claude worker reads and writes without asking (tmp_rules(); an earlier start's go).
    Codex needs none: workspace-write reads everywhere and writes $TMPDIR."""
    path, out = own_path(), list(argv)
    k = agent_key(out)
    if k == "claude":
        if dont_ask_default(out, folder):
            out = out[:1] + ["--permission-mode", "default"] + out[1:]
        rules = own_rules(path) + tmp_rules(tmp, folder)
        hook = {"hooks": [{"type": "command", "command": ask_command(path), "timeout": CLAUDE_ASK_TIMEOUT}]}
        cur, i = _settings_in(out)
        merged = _allowing(cur, rules)
        merged["hooks"] = ask_hooks(cur.get("hooks"), out, hook)   # #847: Full access asks only through its questions'
        # #1021: a Ready worker rests for hours; Claude Code's idle compaction would start a turn
        # nobody asked for about hourly, and each one flips the task back to Working.
        merged.setdefault("idleCompaction", False)
        return _with_settings(out, i, merged)
    if k == "codex":
        hook = codex_ask_command()
        # Codex gives the person the choice of trusting the folder and this hook, except in Full access (below).
        add = ["-c", f"hooks.PermissionRequest=[{{hooks=[{{type=\"command\",command={json.dumps(hook)},timeout={ASK_TIMEOUT}}}]}}]"]
        return out[:1] + add + codex_full_trust(out, folder) + out[1:]
    return out


def codex_full_trust(argv, folder):
    """SHEP-569: a Codex in Full access (the person said run without asking) never stops on its "Trust this folder?"
    or "Hooks need review" screen in a task's folder: the folder (and its repo's main folder, for a worktree) trusted
    for this run with -c projects (Codex's documented config key, never written to ~/.codex). dmalis/shepherdr#736:
    never --dangerously-bypass-hook-trust (Codex's docs keep it for automation that vets hook sources, and this
    vets nothing): "Hooks need review" stays for the person, as in every mode. Other modes keep both screens for
    the person. -> extra args."""
    from .settings import argv_perm
    if argv_perm(argv) != "full" or not folder:
        return []
    roots = [os.path.realpath(os.path.expanduser(folder))]
    try:
        common = subprocess.run(["git", "-C", roots[0], "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10)
        main = os.path.dirname(common.stdout.strip()) if common.returncode == 0 and common.stdout.strip() else ""
    except (OSError, subprocess.SubprocessError):
        main = ""
    if main and os.path.realpath(main) not in roots:
        roots.append(os.path.realpath(main))
    table = ",".join(f"{json.dumps(r)}={{trust_level=\"trusted\"}}" for r in roots)
    return ["-c", f"projects={{{table}}}"]


# One plain word: no expansion, redirect, separator or line break outside quotes, nor $ or ` inside.
WORD = re.compile(r"""(?:[\w@%+=:,./-]+|'[^']*'|"(?:[^"\\$`]|\\["\\])*")+""")
UNQUOTE = re.compile(r"""'([^']*)'|"((?:[^"\\]|\\.)*)\"""")


def own_command(path, text, sandboxed=False):
    """Whether a shell command is exactly one of this shepherdr-task's own verbs: one simple command,
    nothing that expands, redirects or chains (as Shepherdr's ownCommand). sandboxed (a Codex
    worker's): shepherdr-artifact's proof verbs and git add/commit too."""
    if not isinstance(text, str):
        return False
    task = os.environ.get("SHEPHERDR_BROWSER_TASK") or ""
    if sandboxed and re.fullmatch(r"[\w#.@-]+", task):
        # the reviewer's label as the brief writes it, its one variable: this worker's own task
        text = text.replace('"shepherdr.task=$SHEPHERDR_BROWSER_TASK"', f'"shepherdr.task={task}"')
    if sandboxed and "$" in text:
        # #1228: the reviewer's PATH as the brief writes it (its CLI's own folders, then $PATH), only exactly that;
        # #1131: a Claude reviewer's the worker's own CLAUDE_CONFIG_DIR too (CLAUDE_PROFILE); dmalis/shepherdr#216: the
        # task's temp folder too (TASK_TMP), and the line without it, as a brief written before it says
        for who in REVIEWERS:
            pre = cli_env(who)
            mine = (pre or "env ") + CLAUDE_PROFILE if who == "claude" else pre
            for env in ((pre or "env ") + (CLAUDE_PROFILE if who == "claude" else "") + TASK_TMP, mine):
                if env and f"-- {env}{who} " in text:
                    text = text.replace(f"-- {env}{who} ", f"-- env PATH=@shepherdr-reviewer {who} ", 1)
    words, at, text = [], 0, text.strip()
    while at < len(text):
        if text[at] in " \t":
            at += 1
            continue
        m = WORD.match(text, at)
        if not m:
            return False
        words.append(UNQUOTE.sub(lambda g: g.group(1) if g.group(1) is not None else re.sub(r"\\(.)", r"\1", g.group(2)), m.group(0)))
        at = m.end()
    if words:
        # #1098: a tool written by its full path (or the bare name of the one on PATH) is the same tool
        words[0] = tool_name(words[0], path)
    if len(words) >= 2 and words[0] == "@shepherdr-task" and words[1] in OWN:
        return True
    if len(words) >= 2 and words[0] == "@shepherdr-browser" and browser_path():
        return True
    if len(words) >= 2 and words[0] == "@shepherdr-desktop" and desktop_path():
        return True
    if sandboxed and len(words) >= 2 and words[0] == "@shepherdr-artifact" and words[1] in ARTIFACT and "--custom" not in words:
        return True
    if sandboxed and len(words) >= 2 and words[0] == "git" and words[1] in GIT:
        return True
    if sandboxed and words and words[0] == "@hc" and helper_hc(words):
        return True
    return bool(secret_path()) and len(words) >= 2 and words[0] == "@shepherdr-secret" and words[1] in SECRET


def tool_name(word, path):
    """The tool a command's first word runs, as "@<name>" when it is one own_command knows: this shepherdr-task (its path, or the bare
    name when PATH's is this one), shepherdr-browser, shepherdr-desktop, shepherdr-artifact, shepherdr-secret or hc by their path on PATH or their
    bare name (#1098: a Codex worker's full-path `/…/hc read` asked and hung, the bare one didn't); else the word."""
    real = lambda p: os.path.realpath(os.path.expanduser(p)) if p else None  # noqa: E731
    if word == path or (word == "shepherdr-task" and real(layout.own_command("shepherdr-task")) == real(path)):
        return "@shepherdr-task"
    if word in ("shepherdr-browser", "shepherdr-desktop", "shepherdr-artifact", "shepherdr-secret", "hc"):
        return "@" + word
    if os.sep not in word:
        return word
    for name, at in (("shepherdr-browser", browser_path()), ("shepherdr-desktop", desktop_path()), ("shepherdr-artifact", artifact_path()),
                     ("shepherdr-secret", secret_path()), ("hc", shutil.which("hc"))):
        if at and (word == at or real(word) == real(at)):
            return "@" + name
    return word


# A Codex worker's review (#866): its sandbox can't reach hc, so starting, waiting on, reading and
# ending its reviewer run escalated. Only a read-only reviewer as the brief's Reviewer line gives it,
# and only its own helpers (<task>-review, -helper) to wait on, read or end.
# fork #219: its speed exactly as reviewer_command writes it (settings.py tier_args: Standard, Fast, Ultrafast), as a
# Reviews pick saved in Settings › Agents always says one
TIERS = {who: "|".join(sorted({re.escape(tier_args(who, f)[1]) for f in (False, True, "ultrafast")})) for who in ("codex", "claude")}


class Either:
    """A flag's value check: any of the given regexes, or a check function (review_sandbox's), as .fullmatch."""

    def __init__(self, *ways):
        self.ways = ways

    def fullmatch(self, value):
        return any(w.fullmatch(value) if hasattr(w, "fullmatch") else w(value) for w in self.ways)



REVIEWERS = {"codex": (["codex", "--no-daemon", "--sandbox", "read-only", "--ask-for-approval", "never"],
                       {"--disable": re.compile(r"hooks"), "-m": re.compile(r"[\w.:-]+"),
                        # fork #219: its Compact at (settings.py compact_args) and its speed
                        "-c": re.compile(r'model_reasoning_effort="?\w+"?|model_auto_compact_token_limit=[1-9][0-9]{5,7}|'
                                         + TIERS["codex"], re.ASCII)}),
             "claude": (["claude", "--permission-mode", "dontAsk", "--tools=" + REVIEW_TOOLS, "--strict-mcp-config"],
                        {"--model": re.compile(r"[\w.:\[\]-]+"), "--effort": re.compile(r"\w+"), "--autocompact": re.compile(r"[1-9][0-9]{5,7}", re.ASCII),
                         # dmalis/shepherdr#252: its speed, or its speed and its sandbox, as reviewer_command writes them
                         "--settings": Either(re.compile(TIERS["claude"]), review_sandbox.claude_settings_ok),
                         # #1458: its templates folder, one word (a brief from before it has none)
                         "--add-dir=": re.compile(re.escape(TEMPLATES)),
                         # dmalis/shepherdr#212: or a read rule for only that folder, one word; #455: and its task's
                         # temp folder's
                         "--allowedTools=": Either(re.compile(re.escape(REVIEW_TEMPLATES_READ.partition("=")[2])),
                                                   review_sandbox.claude_read_ok)})}
HELPER = re.compile(r"[\w.-]+-(?:review|helper)(?:-[\w.-]+)?")


def helper_hc(words):
    """Whether `hc ...` is a worker's own reviewer: run as the brief says, or waited on, read, looked up (#1136), ended.
    Never `hc keys` on it: its trust or sign-in screen is the person's to answer (AGENTS.md "Nothing that risks a ban")."""
    if len(words) >= 3 and words[1] in ("wait", "read", "kill", "get"):
        return bool(HELPER.fullmatch(words[2])) and all(w.startswith("--") or re.fullmatch(r"\d+", w) for w in words[3:])
    if len(words) < 4 or words[1] != "run" or "--" not in words:
        return False
    i = words.index("--")
    opts, cmd = words[2:i], words[i + 1:]
    if cmd[:2] == ["env", "PATH=@shepherdr-reviewer"]:
        cmd = cmd[2:]
    # dmalis/shepherdr#250: a Codex reviewer that may write its task's temp folder is still the read-only reviewer
    cmd = review_sandbox.as_read_only(cmd)
    j = 0
    while j < len(opts):
        if opts[j] == "--bg":
            j += 1
        elif opts[j] == "--name" and j + 1 < len(opts) and HELPER.fullmatch(opts[j + 1]):
            j += 2
        elif opts[j] == "--label" and j + 1 < len(opts) and re.fullmatch(r"shepherdr\.(?:task=[\w#.@-]+|role=(?:reviewer|helper)|agent=(?:codex|claude))", opts[j + 1]):
            j += 2
        else:
            return False
    for base, flags in REVIEWERS.values():
        if cmd[:len(base)] != base:
            continue
        rest = cmd[len(base):]
        k = 0
        while k < len(rest) - 1:
            flag, _, value = rest[k].partition("=")
            if flag + "=" in flags and _:
                # --flag=value, one word
                if not flags[flag + "="].fullmatch(value):
                    return False
                k += 1
                continue
            if rest[k] not in flags or rest[k].endswith("="):
                break
            if not flags[rest[k]].fullmatch(rest[k + 1]):
                return False
            k += 2
        return len(rest) - k <= 1 and not (rest[k:] and rest[k].startswith("-"))
    return False


def ask_hook():
    """The chat's question-card hook: Shepherdr's own (<SHARE>/hooks/ask-hook.sh, beside this shepherdr-task's
    install; in a checkout the repo's), else the copy a sync left on a machine that only runs tasks (ASK_HOME);
    None when there's neither."""
    for p in (os.path.join(SHARE, "hooks", "ask-hook.sh"), os.path.join(os.path.expanduser("~"), ASK_HOME, "ask-hook.sh")):
        if os.path.isfile(p):
            return p
    return None


def ask_card(raw):
    """What the chat's card answers for a request (SHEP-91: a Codex worker's permission is answerable
    in its chat, on the web too), or "" (no decision: Codex asks in its terminal). Codex runs every
    hook it has and waits for all, so ask-hook.sh's own copy (~/.codex/hooks.json) steps aside for
    an agent with this hook, and this one runs it, marked SHEPHERDR_ASK_CHAINED."""
    hook = ask_hook()
    if not hook:
        return ""
    try:
        # Codex's request has its turn_id (ask-hook.sh tells them apart the same way)
        wait = ASK_TIMEOUT if b'"turn_id"' in raw else CLAUDE_ASK_TIMEOUT
        # dmalis/shepherdr#670: the hook ends its own wait 10 s before this one, so it closes its request and
        # records how it ended (a kill at the deadline left a live request and no end)
        r = subprocess.run(["sh", hook], input=raw, capture_output=True, timeout=wait - 10,
                           env={**os.environ, "SHEPHERDR_ASK_CHAINED": "1", "SHEPHERDR_ASK_LIMIT": str(wait - 20)})
    except (OSError, subprocess.SubprocessError):
        return ""
    out = r.stdout.decode("utf-8", "replace").strip()
    try:
        json.loads(out)
    except ValueError:
        return ""
    return out


def cmd_allow(args):
    """The PermissionRequest hook of a task worker (Claude Code and Codex, own_argv): allows this
    launch's own shepherdr-task commands; anything else goes to the chat's card (ask_card), and without
    one's answer the agent asks in its terminal. Approve for me is passed in the worker's
    environment, with the old --auto-review flag still accepted for workers already running."""
    raw = sys.stdin.buffer.read(1 << 20)
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        return
    if os.environ.get("SHEPHERDR_TASK_HOOK_LOG"):
        with open(os.environ["SHEPHERDR_TASK_HOOK_LOG"], "a") as f:
            f.write(json.dumps(data) + "\n")
    cmd = (data.get("tool_input") or {}).get("command") if isinstance(data.get("tool_input"), dict) else None
    if isinstance(cmd, list):
        # ["bash", "-lc", "<command>"] as some tools pass it.
        cmd = cmd[2] if len(cmd) == 3 and cmd[1] in ("-c", "-lc") else shlex.join(cmd)
    if own_command(args.command, cmd, getattr(args, "sandboxed", False)):
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}))
        return
    if getattr(args, "auto_review", False) or (
            getattr(args, "sandboxed", False) and os.environ.get("SHEPHERDR_TASK_CODEX_AUTO_REVIEW") == "1"):
        # #1464: Codex's Approve for me. No decision: its automatic review answers (a safe step runs, a risky one is
        # refused and the worker is told to ask the person), never a card waiting on the person first.
        return
    out = ask_card(raw)
    if out:
        print(out)


# ---- starting agents ------------------------------------------------------------------------


def claude_mode(argv, folder=None):
    """The permission mode a new Claude Code session would start in (#1056): argv's own flag, else the defaultMode of
    its --settings, the folder's .claude/settings.local.json and .claude/settings.json, then the person's
    (CLAUDE_CONFIG_DIR or ~/.claude), as Claude Code ranks them; "default" when none says. A task worker never takes
    a settings default of dontAsk (#1110: refused every edit and command, its question card too, with nobody to
    answer): "default" instead, which asks on the chat's card."""
    for i, a in enumerate(argv):
        if a == "--dangerously-skip-permissions":
            return None
        if a == "--permission-mode" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--permission-mode="):
            return a.split("=", 1)[1]
    mode = settings_mode(argv, folder)
    return "default" if mode == DONT_ASK else mode


DONT_ASK = "dontAsk"


def dont_ask_default(argv, folder=None):
    """Whether this Claude worker would start in don't-ask mode from the person's settings alone (#1110), argv saying
    no mode of its own: own_argv then starts it in the default mode, and its start says so."""
    if agent_key(argv) != "claude":
        return False
    if any(a in ("--dangerously-skip-permissions", "--permission-mode") or str(a).startswith("--permission-mode=") for a in argv):
        return False
    return settings_mode(argv, folder) == DONT_ASK


def settings_mode(argv, folder=None):
    """The defaultMode Claude Code takes from its settings (claude_mode's order), "default" when none says."""
    found = []
    for i, a in enumerate(argv[:-1]):
        if a == "--settings":
            found.append(argv[i + 1])
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    files = ([os.path.join(folder, ".claude", "settings.local.json"), os.path.join(folder, ".claude", "settings.json")] if folder else []) \
        + [os.path.join(home, "settings.json")]
    for src in found + files:
        try:
            if src.lstrip().startswith("{"):
                d = json.loads(src)
            else:
                with open(os.path.expanduser(src)) as f:
                    d = json.load(f)
        except (OSError, ValueError):
            continue
        mode = ((d.get("permissions") or {}) if isinstance(d, dict) else {}).get("defaultMode")
        if isinstance(mode, str) and mode:
            return mode
    return "default"


def resume_argv(argv, session, folder=None):
    """argv resuming `session`. Claude Code brings a resumed session back in the permission mode it ended in (#1056: a
    switch replacing a stuck agent came up in plan or ask mode, not the person's auto): the mode a new one would get
    is said, unless argv already says one."""
    k = agent_key(argv)
    if k == "claude":
        mode = claude_mode(argv, folder)
        has = mode is None or any(a == "--permission-mode" or a.startswith("--permission-mode=") for a in argv)
        return argv + ([] if has else ["--permission-mode", mode]) + ["--resume", session]
    if k == "codex":
        return [argv[0], "resume"] + argv[1:] + [session]
    return None


# ---- agents never inherit a parent Claude Code session (SHEP-86) ------------------------------
# herdr-core's holder keeps the environment of whatever started it, and every terminal gets it: a
# holder started from inside Claude Code hands each agent CLAUDECODE, CLAUDE_PID and
# CLAUDE_CODE_CHILD_SESSION, SESSION_ID, MESSAGING_*... Claude Code then saves no transcript (the
# web Chat can't find the conversation) and skips the folder-trust prompt. hc can only add
# variables, so the launch unsets them first: CLAUDECODE, CLAUDE_PID and CLAUDE_CODE_*, keeping the
# person's own Claude Code config (_USE_*, _SKIP_*, _DISABLE_*, _OAUTH_*..., #847: _EVEN_MORE_DANGEROUSLY_*,
# CLAUDE_CONFIG_DIR).
# The same line is core/clean-env.js CLEAN_ENV and mods/coordinator/restart.sh's (test_repo keeps
# them equal).
CLEAN_ENV = ("for v in $(env | sed -nE 's/^(CLAUDECODE|CLAUDE_PID|CLAUDE_CODE_[A-Za-z0-9_]+)=.*/\\1/p' | "
             "grep -vE '^CLAUDE_CODE_(USE|SKIP|DISABLE|ENABLE|MAX|OAUTH|CLIENT|API|EVEN_MORE_DANGEROUSLY)_'); do unset \"$v\"; done;")


def mcp_wrap(argv, folder):
    """MCP Apps (docs/mcp-apps.md): the agent's argv with each of its stdio MCP servers behind shepherdr-mcp, the folder's
    own .mcp.json or .codex/config.toml ones too, through the agent's documented launch flags (--mcp-config, -c), by
    `shepherdr-mcp --wrap --json` run in its folder on this machine (service/mcp/wrap.ts; it decides whether MCP Apps is on
    here, and takes out an earlier start's wrap). No shepherdr-mcp, or anything failing: argv as it was."""
    exe = os.environ.get("SHEPHERDR_MCP") or os.path.join(layout.places()["commands"], "shepherdr-mcp")
    if not argv or not os.access(exe, os.X_OK):
        return argv
    try:
        r = subprocess.run([exe, "--wrap", "--json", "--", *argv], cwd=folder or None, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30)
        out = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return argv
    return out if isinstance(out, list) and out and all(isinstance(a, str) for a in out) else argv


def clean_env(argv):
    """argv run without a parent Claude Code session's markers (CLEAN_ENV)."""
    return ["sh", "-c", CLEAN_ENV + ' exec "$@"', "shepherdr-clean", *argv]


# dmalis/shepherdr#560 (upstream 1663): the person's interactive shell reads their rc files first, and oh-my-zsh's
# "Would you like to update? [Y/n]" there held the agent before it ran. Its own setting for that, honoured from the
# environment when the person's .zshrc sets no update mode of its own: only in the agent's launch, never their files.
# A prompt this doesn't cover is caught by agents.not_begun and shown to the person, never answered.
SHELL_QUIET = ["DISABLE_AUTO_UPDATE=true"]


def in_shell(argv):
    """Runs the agent in the person's interactive shell, as Herdr does: their functions and
    aliases apply (claude() adding flags), and the shell stays when the agent exits (after EXITED_MARK)."""
    sh = os.environ.get("SHELL") or "/bin/sh"
    name = os.path.basename(sh)
    flag = "-lic" if sys.platform == "darwin" else "-ic"
    # dmalis/shepherdr#848: under a channel's root, its variables and its commands first on PATH, set after the
    # person's profile ran (a profile may put ~/.local/bin, Stable's, first again)
    put, _drop = layout.channel_env()
    cmds = layout.places()["commands"] if put else None
    if name in ("bash", "zsh", "sh", "ksh", "dash"):
        own = "".join(f"export {k}={shlex.quote(v)}; " for k, v in put.items())
        own += f'PATH={shlex.quote(cmds)}:"$PATH"; export PATH; ' if cmds else ""
        return [sh, flag, f'{own}"$@"; printf "\\n%s\\n" "{EXITED_MARK}"; exec "$0" -i', sh] + argv
    if name == "fish":
        own = "".join(f"set -gx {k} {shlex.quote(v)}; " for k, v in put.items())
        own += f"set -gx PATH {shlex.quote(cmds)} $PATH; " if cmds else ""
        return [sh, flag, own + " ".join(shlex.quote(a) for a in argv) + f"; printf '\\n%s\\n' '{EXITED_MARK}'; exec fish -i"]
    return argv


# ---- workers run at low priority (HERD-61) ---------------------------------------------------
# So agents never take the machine down: a task's worker and reviewer start below everything else
# (Settings > Machines "Workers run at low priority", on unless turned off): CPU nice 10, IO
# best-effort 7, and an OOM score of +500, so under memory pressure the kernel ends a worker
# first, never herdr-core's holder or an Assistant. Where systemd's user manager runs, each worker
# also gets its own scope (with the optional per-worker memory cap as MemoryHigh), so oomd, which
# ends whole cgroups, ends that worker rather than the holder that keeps every terminal. On a Mac:
# nice 10 alone. #1109: never the utility QoS clamp (taskpolicy -c utility): on a busy Mac it made a
# worker's lane echo keys 20 to 100 times slower for the person typing in it. Anything missing is
# skipped, never fatal.

LOW = ('{ echo 500 > /proc/self/oom_score_adj; } 2>/dev/null; '
       'command -v ionice >/dev/null 2>&1 && ionice -c2 -n7 -p $$ >/dev/null 2>&1; '
       'exec nice -n 10 "$@"')
_scope = {}


def scope_argv():
    """systemd-run's words for a scope of its own under the user manager, or None where there's
    none. systemd 254+ expands $ in the command unless told not to: checked once, by running."""
    if "argv" in _scope:
        return _scope["argv"]
    _scope["argv"] = None
    if sys.platform.startswith("linux") and shutil.which("systemd-run"):
        for extra in (["--expand-environment=no"], []):
            argv = ["systemd-run", "--user", "--scope", "--quiet", "--collect", *extra]
            try:
                r = subprocess.run(argv + ["--", "sh", "-c", 'echo "$0"', "shepherdr-ok"], stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                break
            if r.returncode == 0 and r.stdout.strip() == "shepherdr-ok":
                _scope["argv"] = argv
                break
    return _scope["argv"]


def low_priority(argv, name):
    """argv started low (LOW), in a scope of its own where there is one; as is when the person
    turned it off."""
    from .settings import machine_option
    if machine_option("low_priority", True) is False or sys.platform.startswith("win"):
        return argv
    out = ["sh", "-c", LOW, "shepherdr-low", *argv]
    scope = scope_argv()
    if scope:
        cap = machine_option("worker_memory")
        unit = re.sub(r"[^A-Za-z0-9_.-]+", "-", f"shepherdr-{name}-{secrets.token_hex(3)}")
        out = [*scope, f"--unit={unit}", *([f"--property=MemoryHigh={int(cap)}G"] if isinstance(cap, (int, float)) and cap > 0 else []),
               "--", *out]
    return out


# ---- the execution boundary (incident 2026-12-04, docs/boundary.md) ---------------------------------------------
# Where the machine requires it (boundary.policy: a root-owned /etc/shepherdr/boundary.json, else Settings > Machines'
# "boundary": "required"), every task agent, reviewer and after-accept command runs inside boundary.py's sandbox:
# only its own folder, its repo's git folder and the agent's own state are writable. Before each start the runner
# proves itself on canaries; when it can't, nothing starts (Fail), so scheduled work stays off too. "off" (the
# default for now) starts as before.

# The agent's own state it must write, beside its folder (under its HOME). With an agent user, HOME is that user's.
AGENT_STATE = (".claude", ".claude.json", ".codex", ".cache", ".npm", ".bun/install/cache", ".local/state/herdr-core")


def boundary_runner(pol, write=True):
    """[python, the runner] or Fail: the machine's root-owned copy when it names one, else this bundle's own.
    Inside the wall its owner can't be seen (boundary.owner_problem): only its mark is compared (again_problem)."""
    from . import boundary
    if pol.get("error"):
        raise Fail(f"Shepherdr won't start agents here: {pol['from']} can't be trusted ({pol['error']}).")
    if pol["runner"]:
        real = os.path.realpath(pol["runner"])   # once: the file trusted is the file marked and run
        why = boundary.owner_problem(real)
        if why:
            raise Fail(f"Shepherdr won't start agents here: the boundary's runner {pol['runner']} can't be trusted ({why}).")
        return [sys.executable, real]
    src = boundary.__file__
    if not os.path.isfile(src):   # inside the zipapp: write the one file out where the bundle keeps its own
        from .base import WHERE
        dest = os.path.join(WHERE.roots["state"], "boundary.py")
        # read from the zipapp itself (its entry's loader keeps only code, and the bundle has no folder entries)
        import zipfile
        archive, _, rel = src.rpartition(os.sep + "shepherdr_task" + os.sep)
        with zipfile.ZipFile(archive) as z:
            text = z.read("shepherdr_task/" + rel).decode()
        try:
            with open(dest) as f:
                same = f.read() == text
        except OSError:
            same = False
        if not same and write:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            durable.write(dest, text)
        src = dest
    return [sys.executable, src]


def boundary_paths(folder, more=(), extra=(), tmp=None):
    """(rw, tmp) for a start in folder. Writable: the folder, its repo's shared git folder, the agent's own state,
    Shepherdr's task store, artifacts and browser profiles, herdr-core's socket (stage 1: docs/boundary.md) and the
    policy's own extra paths; never Shepherdr's whole data or state folder, so never another task's worktree. tmp: a
    folder of its own (the Mac's TMPDIR inside; Linux has a private /tmp)."""
    from .base import STORE, WHERE, core_socket
    rw = [folder, *more]
    rw += _common(folder)
    rw += [os.path.join(HOME, rel) for rel in AGENT_STATE]
    rw += [STORE, WHERE.path("artifacts"), WHERE.path("browser"), core_socket(), *extra]
    if not tmp:
        tmp = os.path.join(WHERE.roots["cache"], "boundary-tmp", secrets.token_hex(4))
        os.makedirs(tmp, exist_ok=True)
    return [p for p in rw if p and os.path.exists(p)], tmp


def _common(folder):
    ok, common, _ = git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return [common] if ok and common else []


# dmalis/shepherdr#1069: a reviewer's view (and a read-only Codex's) inside the wall. Inside it Codex runs without its own
# sandbox (sandbox.walled), so the wall itself keeps it read-only: its task's worktree and git folder are bound
# read-only, Shepherdr's task store, artifacts and browser profiles aren't writable, and only its task's temp folder,
# its own CLI's state and ~/.cache are. Turned down: trusting the reviewer to stay read-only (its prompt says so) or
# Codex's deprecated Landlock mode. What stays as for its worker: the network, and herdr-core's socket behind the guard.
VIEW_STATE = {"codex": (".codex", ".cache"), "claude": (".claude", ".claude.json", ".cache")}


def view_paths(folder, more=(), extra=()):
    """(rw, ro) of a read-only view of folder per agent (VIEW_STATE's, "any" for another CLI: all of AGENT_STATE): what
    it may change (more, its CLI's state, herdr-core's socket, the policy's extras), never anything holding or inside
    its folder or git folder, which it reads (ro)."""
    from .base import core_socket
    locked = [folder, *_common(folder)]
    out = {}
    for who, state in [*VIEW_STATE.items(), ("any", AGENT_STATE)]:
        rw = [*more, *(os.path.join(HOME, rel) for rel in state), core_socket(), *extra]
        out[who] = [p for p in rw if p and os.path.exists(p) and not any(_inside(p, x) or _inside(x, p) for x in locked)]
    return out, locked


def here_paths(rw, locked):
    """What a task in the folder itself may change (#1175): its worker's grants (boundary_paths) without its folder, its
    repo's git folder or anything holding them, which it reads (locked, view_paths'). Its task store, artifacts, temp
    folder and agent state stay writable, so a research task publishes and says ready; a write to its folder gets
    "Read-only file system", and its brief says so first (closing_line). Fail when one of those grants lies inside its
    folder (a home-folder task holds the agent's own state): mounted writable over the read-only folder it would make
    part of it writable, and the agent can't run without it. Turned down: refusing --here where the wall is required
    (research would need a worktree, a branch and its setup for a task that changes nothing)."""
    inside = [p for p in rw if any(_inside(p, x) and not _inside(x, p) for x in locked)]
    if inside:
        raise Fail(f"Shepherdr won't start this task in {locked[0]} here: it works in the folder itself, which the "
                   "execution boundary keeps read-only, and the folder holds what its agent must write ("
                   + ", ".join(inside) + "). Start it in a worktree, or from a folder that doesn't hold them "
                   "(docs/boundary.md).")
    return [p for p in rw if not any(_inside(x, p) for x in locked)]


def view_of(again, who):
    """The again script of an agent's read-only view, written beside its worker's own (bounded)."""
    base = re.sub(r"(\.view-\w+)?\.again$", "", again)
    return f"{base}.view-{who if who in VIEW_STATE else 'any'}.again"


def wall_policy():
    """(policy, again, required) for a start from here: the one reading walled() and bounded() share. again: the
    script of the wall this process runs inside (bounded wrote it outside, after the policy's owner was checked
    there), or "" outside it. Inside, bwrap's user namespace shows root's files as nobody's, so the policy is read
    carried (boundary.carried(), the one rule): its owner isn't asked there, only its mark compared (again_problem),
    and the script's first step checks the owner outside again before anything starts (#1052; #1072 asked the owner
    inside and refused every reviewer). required: whether the start goes through the wall; inside, a root policy file
    read as "off" still does (its owner can't be checked there, so again_problem decides). Outside: as before."""
    from . import boundary
    from .settings import machine_option
    again = os.environ.get(boundary.AGAIN) or ""
    again = again if os.environ.get(boundary.INSIDE) and os.path.isfile(again) else ""
    pol = boundary.policy(machine_option)
    return pol, again, pol["boundary"] == "required" or bool(again and pol["from"] == boundary.POLICY)


def walled(argv, reviewer=None):
    """(argv, view) for a start through bounded() on this machine. Where the execution boundary is required, a Codex
    runs without its own sandbox, which can't start inside the wall (sandbox.walled); view: the agent whose read-only
    view of its task the wall gives it (a reviewer's, always; a read-only Codex's), else None. A worker started before
    the wall had views (its again script has none beside it) starts it as before: its Codex's own sandbox then fails
    and its reviewer says it couldn't run here, never with a writable worktree. Outside the wall: as it is."""
    from . import sandbox
    argv = list(argv)
    _, again, required = wall_policy()
    if not required:
        return argv, None
    new, read_only = sandbox.walled(argv)
    view = reviewer or ("codex" if read_only else None)
    if view and again and not os.path.isfile(view_of(again, view)):
        return argv, None
    return new, view


def workspace_problem(folder):
    """Why folder is no workspace of an agent's own, or "": it must be a git worktree of its own (a linked worktree:
    its git folder isn't the repo's shared one), and neither the home folder nor a folder above it. A repo's own
    checkout, a plain folder or the home would all be writable whole."""
    f = os.path.realpath(folder)
    home = os.path.realpath(HOME)
    if f == home or home.startswith(f.rstrip(os.sep) + os.sep):
        return "it is the home folder or holds it"
    ok, gd, _ = git(folder, "rev-parse", "--path-format=absolute", "--git-dir")
    ok2, common, _ = git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not (ok and ok2 and gd and common):
        return "it isn't a git worktree"
    if os.path.realpath(gd) == os.path.realpath(common):
        return "it is the repo's own checkout, not a worktree of it"
    roots = [os.path.realpath(r) for r in task_worktree_roots()]
    if not any(f.startswith(r.rstrip(os.sep) + os.sep) for r in roots):
        return "it isn't one of Shepherdr's task worktrees (" + ", ".join(roots) + ")"
    return ""


def task_worktree_roots():
    """Every folder Shepherdr makes task worktrees in: the layout's own, and each Worktree folder the settings name
    (Everywhere's or a space's)."""
    from .base import WHERE
    from .settings import read_settings
    named = []

    def walk(d):
        if isinstance(d, dict):
            for k, v in d.items():
                if k == "worktree_root" and isinstance(v, str) and v.strip():
                    named.append(os.path.expanduser(v.strip()))
                else:
                    walk(v)
    walk(read_settings())
    return list(dict.fromkeys([*WHERE.worktree_roots(), *named]))


def proof_verdict(pol, runner):
    """The runner's canary check, here and now: its answer, ok only when it exited 0 and said ok."""
    no = {"ok": False, "checks": [], "kind": None, "user": "", "refused": True}
    try:
        r = subprocess.run(
            [*runner, "check", "--json", *(["--user", pol["user"]] if pol["user"] else [])],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
            timeout=90)
    except (OSError, subprocess.SubprocessError) as e:
        return {**no, "error": f"the boundary's check didn't answer ({e})"}
    try:
        got = json.loads(r.stdout) if (r.stdout or "").strip() else None
    except ValueError:
        got = None
    if not isinstance(got, dict):   # no answer of its own: its exit status and the end of what it printed
        said = (r.stderr or r.stdout or "").strip()[-300:]
        return {**no, "refused": False, "error": f"the boundary's check exited {r.returncode} without an answer"
                                                 + (f": {said}" if said else "")}
    return {"checks": [], "kind": None, "user": "", **got, "ok": r.returncode == 0 and got.get("ok") is True}


def own_mark(path):
    """The task's own checkout, as the execution boundary knows it: {path, token}, the token also written into that
    checkout's own git admin folder (<common>/worktrees/<name>), which `git worktree remove` takes with it. So a
    checkout that later sits at the same path (a person's own) is never this one. None when it can't be written."""
    import secrets
    ok, gd, _ = git(path, "rev-parse", "--path-format=absolute", "--git-dir")
    token = secrets.token_hex(16)
    try:
        if not ok:
            raise OSError(gd)
        from .boundary import OWN_FILE
        durable.write(os.path.join(gd, OWN_FILE), token + "\n")
    except OSError:
        return None
    return {"path": path, "token": token}


def own_checkout(own, folder):
    """Whether folder is the checkout own_mark recorded: the same path, and its git admin folder still holds the
    token (an older string record, or a checkout made since at that path, never is)."""
    if not isinstance(own, dict) or not own.get("token"):
        return False
    if os.path.realpath(own.get("path") or "") != os.path.realpath(folder):
        return False
    from .boundary import own_problem
    return not own_problem(f"{folder}={own['token']}")


def boundary_proof(pol, runner):
    """proof_verdict, or Fail: before every start from outside, and before carry-over ends a terminal it would start
    again here."""
    from . import boundary
    got = proof_verdict(pol, runner)
    if got.get("error"):
        raise Fail(f"Shepherdr won't start agents here: {got['error']}.")
    if not got.get("ok"):
        raise Fail("Shepherdr won't start agents here: this machine requires the execution boundary and it doesn't "
                   "hold.\n" + boundary.words(got) + "\n(docs/boundary.md; `shepherdr-task boundary` checks it again)")


def bounded(argv, folder, rw=(), checkout=False, made=None, view=None, unwalled=False, here=False):
    """argv inside the execution boundary when this machine requires it, else argv as it is. rw: more it may change
    (the task's own temp folder). checkout: folder may be a repo's own checkout (the person's accept command; an
    agent's start never). view: the agent of a read-only start (walled()): its task's worktree read-only (view_paths).
    Fail when it is required and doesn't hold here (no sandbox, a failed canary check, an untrusted runner, an agent
    in a repo's own checkout). unwalled: the install step's own run (channel_run.install_run), outside the wall on
    purpose: argv as it is. Never set for a reviewer or any other task (docs/boundary.md, "The install run"). here: a
    task that works in the folder itself (mode "here", a research task's --here): it starts with that folder and its
    repo's git folder read-only (here_paths), never refused for not being a worktree (#1175)."""
    from . import boundary
    if unwalled:
        return argv
    pol, again, required = wall_policy()
    if not required:
        return argv
    if again:
        # a worker's reviewer: the worker's own boundary, once more (the guard sees it is), while the policy it was
        # written for still holds (a user added since, say, means the worker starts again first). Carried: its trust
        # was checked outside when the script was written, and the script's first step checks it there again
        why = again_problem(again)
        if why:
            raise Fail(f"This worker starts nothing more: {why} (docs/boundary.md).")
        if view:
            if not os.path.isfile(view_of(again, view)):   # walled() starts none: a worker from before views
                raise Fail("This worker's execution boundary has no read-only view for its reviewer: resume the task "
                           "to start it under the new one (docs/boundary.md).")
            return [view_of(again, view), *argv]
        return [again, *argv]
    # the task's own: the worktree Shepherdr made for it (worktree_own: written only at its `git worktree add`, or
    # by own_worktree's confirm of one its record says Shepherdr made; never by a reuse or an adopt), and a linked
    # worktree in Shepherdr's own folders
    own = own_checkout(made, folder)
    why = "" if checkout or here else (workspace_problem(folder) or ("" if own else "it isn't the worktree Shepherdr made for "
                                                                           "this task (one taken over with --branch, say)"))
    if why:
        raise Fail(f"Shepherdr won't start an agent in {folder} here: {why}, and this machine requires the execution "
                   "boundary, so the agent could change all of it. Start the task in a worktree (docs/boundary.md).")
    runner = boundary_runner(pol)
    # A worker starting its reviewer is inside already: its start ran the check, and a Mac can't nest sandbox-exec.
    # The wrap below still applies (herdr-core starts the reviewer outside), and `run` still refuses with no sandbox.
    if not os.environ.get(boundary.INSIDE):
        boundary_proof(pol, runner)
    more, extra = [p for p in rw if p], pol.get("rw") or []
    rw, tmp = boundary_paths(folder, more, extra)
    views, locked = view_paths(folder, more, extra)
    if here:
        rw = here_paths(rw, locked)

    def flags(rw, ro=()):
        return [*(w for p in rw for w in ("--rw", p)), *(w for p in ro for w in ("--ro", p)), "--ro", HOME,
                "--home", HOME, "--tmp", tmp, *(["--user", pol["user"]] if pol["user"] else []),
                # the runner checks it too, where it applies the grant: every hop and a moved terminal's replay
                *(["--own", f"{made['path']}={made['token']}"] if own and isinstance(made, dict) else [])]
    # What the guard's `hc run` inside starts its command with: herdr-core starts it outside this sandbox, as its
    # owner, so through the same boundary again (its cwd is hc run's), and with itself as the next hop's script. In
    # Shepherdr's state folder, which no start may write: nothing inside changes it.
    from .base import WHERE
    again = os.path.join(WHERE.roots["state"], "boundary", os.path.basename(tmp) + ".again")
    real = os.path.join(os.path.realpath(os.path.dirname(again)), os.path.basename(again))
    if any(real == p or real.startswith(p.rstrip(os.sep) + os.sep) for p in map(os.path.realpath, rw)):
        raise Fail(f"Shepherdr won't start agents here: the boundary's own script would be writable inside ({again}).")
    os.makedirs(os.path.dirname(again), exist_ok=True)
    mark = boundary.mark(pol, runner[-1])
    # its first step asks this machine's policy again: a helper, a reviewer or a moved terminal started after the
    # policy changed (a user added, say) starts nothing
    # and the checkout it may write (the task's own, by its token; "-" for the person's accept command, whose
    # folder is the repo's own checkout): a checkout put at that path since is never written by a later hop
    owned = "-" if checkout else json.dumps(made)

    def script(path, words):
        durable.write(path, f"#!/bin/sh\n# policy {mark}\n# own {owned}\n" +
                      shlex.join([sys.executable, ENTRY, "_boundary-again"]) + ' "$0" || exit 70\nexec ' +
                      shlex.join([*runner, "run", *words]) + ' --again "$0" -- "$@"\n')
        os.chmod(path, 0o755)
    script(again, flags(rw, locked if here else ()))
    # dmalis/shepherdr#1069: beside it, each agent's read-only view (view_paths), for the reviewer it starts from inside;
    # its own next hop keeps that view
    for who, vrw in views.items():
        script(view_of(again, who), flags(vrw, locked))
    if view:
        return [*runner, "run", *flags(views.get(view, views["any"]), locked), "--again", view_of(again, view),
                "--cwd", folder, "--", *argv]
    return [*runner, "run", *flags(rw, locked if here else ()), "--again", again, "--cwd", folder, "--", *argv]


def again_problem(script, write=True):
    """Why an again script may not start one more hop, or "": this machine's policy must still be the one it was
    written for (required, sound, its runner trusted now and the same mark), and the checkout it may write still the
    task's own (own_checkout: its token in that checkout's git admin folder). The one check for every hop: the
    guard's, a reviewer's, its read-only view's, a moved terminal's. write: False for a dry run (the zipapp's runner
    isn't written out). Inside the wall (boundary.carried(), never a caller's flag), where root's files show as
    nobody's, the policy and runner as read must give the very mark the script was written with outside, after their
    owner was checked there; outside, their owner is asked too."""
    from . import boundary
    from .settings import machine_option
    mark, own = boundary.marked(script), boundary.marked(script, "own")
    pol = boundary.policy(machine_option)
    try:
        runner = boundary_runner(pol, write=write)   # trusted now, resolved: the file it will start
    except Fail as e:
        return str(e).replace("Shepherdr won't start agents here: ", "").rstrip(".")
    if pol["boundary"] != "required" or not mark or boundary.mark(pol, runner[-1]) != mark:
        return (f"this machine's execution boundary ({pol['from']}) changed since this agent started: resume the "
                "task to start it under the new one")
    try:
        got = None if own == "-" else json.loads(own)
    except ValueError:
        got = {}
    if got is not None and not own_checkout(got, got.get("path") if isinstance(got, dict) else str(got)):   # never a plain path
        return "the checkout it may write is no longer the one Shepherdr made for its task"
    return ""


def cmd_boundary_again(args):
    """`shepherdr-task _boundary-again <script>`: an again script's first step (bounded), and carry-over's ask
    before it ends a terminal. 0 while this machine's policy is the one the script was written for, else 70 and why:
    nothing starts under grants the policy no longer gives. It runs outside, or inside a wall (a reviewer's view
    started from its worker's, #1083): again_problem reads carried there on its own."""
    from . import boundary
    why = again_problem(args.mark)
    if why:
        print(f"Refused, so it starts nothing more: {why} (docs/boundary.md). Nothing ran.", file=sys.stderr)
    return boundary.REFUSED if why else 0


def cmd_boundary(args):
    """`shepherdr-task boundary`: whether this machine requires the boundary, and the canary proof."""
    from . import boundary
    from .output import say
    pol, again, _ = wall_policy()
    if again:
        # inside the wall: its owner was checked outside when this agent started, and the canaries can't run nested
        # (a sandbox inside a sandbox): what holds here is whether this agent's own wall may start one more hop
        why = again_problem(again, write=False)
        head = (f"This terminal runs inside the execution boundary ({os.environ.get(boundary.INSIDE)}), started under "
                f"this machine's policy ({pol['from']})")
        text = f"{head}: {why}." if why else f"{head}, which still holds: what it starts goes through the same wall."
        say(args, {"ok": not why, "inside": os.environ.get(boundary.INSIDE), "policy": pol, "checks": [],
                   **({"error": why} if why else {})}, text)
        return 1 if why else 0
    try:
        runner = boundary_runner(pol)
    except Fail as e:
        say(args, {"ok": False, **pol, "error": str(e)}, str(e))
        return 1
    got = proof_verdict(pol, runner)
    head = (f"This machine requires the execution boundary ({pol['from']})." if pol["boundary"] == "required" else
            "The execution boundary is off on this machine: agents start as before (docs/boundary.md).")
    say(args, {**got, "policy": pol, "runner": runner}, head + "\n" + boundary.words(got))
    return 0 if got.get("ok") or pol["boundary"] != "required" else 1


def caller_labels():
    me = os.environ.get("HC_TERMINAL_ID")
    k = hc_json("get", me) if me else None
    return (k or {}).get("labels") or {}


def caller_space():
    """The caller's own space from its labels (a pane's, a coordinator's behind a chat, a task
    agent's), or None."""
    labels = caller_labels()
    return labels.get("shepherdr.space") or labels.get("shepherdr.coordinator.space") or labels.get("shepherdr.task.space") or None


def default_space():
    """The caller's space: its pane's, a coordinator's behind a chat, or a pane-less task agent's."""
    labels = caller_labels()
    sp = labels.get("shepherdr.space") or labels.get("shepherdr.coordinator.space") or labels.get("shepherdr.task.space")
    if sp:
        return sp
    raise Fail("Which space? Pass --space <space id>.")


def core_spaces():
    """This machine's spaces as Shepherdr keeps them: [{id, folder, ...}] from herdr-core's shared document in
    Shepherdr's own session (its docs.json, read as a file). 3.2 has no Herdr window to ask."""
    from .base import SESSION
    path = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"),
                        "herdr-core", SESSION, "docs.json")
    try:
        with open(path) as f:
            spaces = ((json.load(f).get("herdr-app") or {}).get("value") or {}).get("spaces") or []
    except (OSError, ValueError, AttributeError):
        return []
    return [x for x in spaces if isinstance(x, dict) and x.get("id") and "/" not in str(x["id"]) and not x.get("machine") and x.get("folder")]


def _at_home(folder):
    """In this channel's home folder, its Everything space's (layout.work_home: ~ on Stable, Insiders' test folder)."""
    return bool(folder) and os.path.realpath(os.path.expanduser(folder)) == os.path.realpath(layout.work_home())


def everything_of(spaces):
    """Everything's id among this machine's spaces ([{id, folder}], as core/spaces.js everythingOf): of those in the home
    folder, id "home", else the smallest. None: none there."""
    there = sorted(str(x["id"]) for x in spaces if _at_home(x.get("folder")))
    return "home" if "home" in there else (there[0] if there else None)


def tilde_of(spaces):
    """This machine's own ~ space beside Everything in the home folder (3.2.8; core/spaces.js tildeOf), or None."""
    every = everything_of(spaces)
    there = sorted(str(x["id"]) for x in spaces if _at_home(x.get("folder")) and str(x["id"]) != every)
    return "tilde" if "tilde" in there else (there[0] if there else None)


def told_in(space, spaces=None):
    """The space whose Assistant hears space's news and owns its waits (3.2.8): Everything beside this machine's own ~
    space for that ~ space, else the space itself. The one rule the news pass and show/list read (layer 10d part 6,
    Feedback 0cae0bc0ae: a ~ task's wait went to Everything's Assistant but counted as the person's; the app's twin is
    the place's `answeredBy`, service/compat.ts)."""
    spaces = core_spaces() if spaces is None else spaces
    tilde, every = tilde_of(spaces), everything_of(spaces)
    return every if tilde and every and space == tilde else space


def _inside(path, top):
    p, t = os.path.realpath(os.path.expanduser(path)), os.path.realpath(os.path.expanduser(top))
    return p == t or p.startswith(t.rstrip("/") + "/")


def space_for_folder(folder, caller=None):
    """The space a task in `folder` (its repo) belongs to when no --space says (GitHub #1209): the caller's when its
    folder is in that repo, else the one space on this machine whose folder is, so its news goes to that space's
    Assistant, not to the Assistant that happened to start it. None: no single space (core_spaces)."""
    if not folder:
        return None
    spaces = core_spaces()
    if caller and any(x["id"] == bare(caller) and _inside(x["folder"], folder) for x in spaces):
        return bare(caller)
    own = [x["id"] for x in spaces if _inside(x["folder"], folder)]
    return own[0] if len(own) == 1 else None


def tab_title(s, task):
    return " ".join(str(task.get("title") or "").split())


def name_tab(tab, title):
    """3.2: there is no Herdr window, so no tab to name here (an agent started by an older version may still
    carry a shepherdr.tab label): never named."""
    return False


def name_tabs(pairs):
    """Names tabs [(tab, name)]; returns the ones left for the machine with the window (a call
    through --on names them from there)."""
    return [{"tab": tab, "name": name} for tab, name in pairs if tab and not name_tab(tab, name)]


def task_tabs(s, task):
    """The tabs its live agents are in (hc ls leaves labels out: hc get has them)."""
    return sorted({(detail(k).get("labels") or {}).get("shepherdr.tab") for k in live_agents(s.key(task))} - {None})


def retag_tabs(s):
    """After the prefix changes: each running task's tab starts with its new id. A name someone
    gave the tab is kept, only its old id ("#4", "HAT-4") swapped; elsewhere the id goes in front."""
    names = {}  # 3.2: no window to ask for the tabs' names
    pairs = []
    for t in s.data["tasks"]:
        for tab in task_tabs(s, t):
            old = names.get(tab)
            if old is None or re.fullmatch(r"\d+", old):
                pairs.append((tab, tab_title(s, t)))
                continue
            rest = re.sub(r"^(#\d+|[A-Z]+\d*-\d+)\s*", "", old)
            pairs.append((tab, rest or tab_title(s, t)))
    return name_tabs(pairs)


def closing_line(s, task, parent=None, argv=None):
    """How the worker finishes: every task, worktree or in the folder, says ready with a summary.
    It names this shepherdr-task by its full path: only that form runs without asking (own_argv)."""
    done = "finished and committed" if task.get("mode") == "worktree" else "finished"
    ht = own_path()
    text = (f"When the work is {done}, run `{ht} ready {s.ref(task)} --folder {shlex.quote(s.loc['folder'])} "
            f"--summary \"<what the person now sees or can do, plain words, at most {SUMMARY_MAX} characters>\"` (optionally "
            f"`--details \"<a few short bullets in plain words, one per line: what changed for the person first, then how it was checked>\"`; with `--agents-md \"<one line>\"` when you learned something "
            f"about setting up or testing this repo that its AGENTS.md lacks). The person marks it as done from there; never mark it done yourself.")
    if task.get("mode") == "worktree":
        # SHEP-320: tasks run in parallel, also on the same files: catching up with its base is part of finishing
        base = task.get("base") or "main"
        text += (f" Other tasks run in parallel and may merge into {base} meanwhile: before ready, fetch and rebase your "
                 f"branch onto {base}'s newest (`git fetch`, then `git rebase {remote_of(s.loc['folder'])}/{base}`, or "
                 f"`git rebase {base}` without a remote) and resolve what collides; ready refuses a branch that conflicts "
                 f"with it. Your own branch may be force-pushed with lease, never {base}.")
        # dmalis/shepherdr#441: who opens the pull request, said once (a brief had the agent open it by hand)
        text += (" In a repo on GitHub, ready pushes your branch and opens its pull request itself: never `gh pr create` "
                 "it yourself.")
    elif wall_policy()[2]:
        # #1175: a task in the folder itself starts with that folder read-only inside the wall (here_paths): said first,
        # so a research task publishes its result instead of meeting "Read-only file system"
        text += (" This machine requires the execution boundary (docs/boundary.md): this task's folder and its repo's git "
                 "folder are read-only inside it, so change no files there. Your task's temp folder ($TMPDIR) and "
                 "Shepherdr's artifacts are writable: put your result in an artifact (`shepherdr-artifact`).")
    on, rounds = review_limits(s, task)
    if on:
        # dmalis/shepherdr#388: "--commit <sha> if you committed fixes since" was read two ways (the reviewed commit or
        # the fix): it names the commit the reviewer read, and plain `reviewed` right after the review is the usual way
        text += (f" Review is on: after each review round, before you commit any fix, record it with `{ht} reviewed {s.ref(task)} "
                 f"--folder {shlex.quote(s.loc['folder'])} --report \"<its findings in a line>\"`: it records your HEAD, the "
                 f"commit the reviewer read (already committed a fix? add `--commit <the commit the reviewer read>`, never your "
                 f"fix's: a fix is reviewed by the next round). At most {rounds} rounds, the number the person asked for: never "
                 f"more; while rounds are left, ready takes your HEAD only when a round is recorded on it. Once all {rounds} are "
                 f"used, fix the last round's must-fix findings and say ready without another round, writing in --details that "
                 f"the last fix wasn't reviewed again.")
        from .catch_up import review_words  # dmalis/shepherdr#475: catch up before the review; wait-for
        text += review_words(ht, task.get("base") or "main", rounds, task.get("mode") == "worktree")
        from .review_records import brief_words  # dmalis/shepherdr#4, #255: Herdr starts the reviewer, records its words
        from .review_records import lost_words  # #255: else the one command that gives its Reviewer command back
        text += (brief_words(s, task, ht, shlex.quote(s.loc["folder"]))
                 or lost_words(s, task, ht, shlex.quote(s.loc["folder"])))
        from .start_preflight import research
        if task.get("mode") != "worktree" or research(task):
            # dmalis/shepherdr#423, #464: a round on its artifact, not a commit; in a worktree too when its brief says it
            # commits nothing (Checks preflight before start: Herdr has no commit to start its reviewer on)
            from .catch_up import research_words
            text += research_words(ht, s.ref(task), shlex.quote(s.loc["folder"]), herdr_starts=bool(task.get("review_records")))
    text += (f" At the start, at each natural step and at least every 5 minutes while you work, say how it's going: `{ht} status {s.ref(task)} --folder {shlex.quote(s.loc['folder'])} "
             f"\"<what you're doing now, at most {ROW_MAX} characters, a few plain words>\" --done <percent of the whole task done, 0-100, never a count of steps> --left <your best guess of how long is left, like 20m>`: "
             f"always give `--left`, from your very first status on, from the clock, not a feeling: `date +%s` once at the start, again "
             f"at each status, then minutes worked x (100 - done) / done, in your own working minutes and hours, never a person's "
             f"days; revise it honestly each time by as much as you were off; a rough guess beats none.")
    # dmalis/shepherdr#334: a long background command (a release, a build) needs no hand-made heartbeat: its CLI's
    # background job is what Herdr reads (agents.background_jobs), and the status's own --left holds it (on_it)
    text += (" While you only wait on a command your CLI runs in the background (a build, a release, a watched CI run), one "
             "status saying so, with `--left` covering its time, is enough until it ends: Herdr sees the job running and keeps "
             "the task Working, so make no extra calls just to refresh it; say status again as soon as it ends or what you do "
             "changes.")
    text += issue_link.brief_words(s, task)  # dmalis/shepherdr#298: a repo whose pull requests must name their issue
    from .asks import ASK_MAX, CONTEXT_MAX  # #833 (Feedback 60): ask's limits named up front
    from .hand_up import CHOICE_MAX
    text += (f" Only for what truly can't wait, `{ht} alert \"<what, a few words>\" --body \"<why>\"` reaches the person at once "
             f"(a toast and a sound). A question for your Assistant (a choice you can't settle from the code, a go-ahead) is typed: "
             f"`{ht} ask {s.ref(task)} --folder {shlex.quote(s.loc['folder'])} \"<the question, one line>\" --choice \"<an answer>\"` "
             f"(one `--choice` per answer you offer, up to four, or none; the question one line of at most {ASK_MAX} "
             f"characters, each choice at most {CHOICE_MAX}; a decision's detail goes in `--context \"<the numbers, each "
             f"option's cost>\"` (at most {CONTEXT_MAX} characters), read under the question), then end your turn; its "
             f"answer comes as a "
             f"`<shepherdr-answer wait=\"…\">` message. A decision only the person can make "
             f"keeps your question tool.")
    from .who_decides import brief_words as decides_words  # dmalis/shepherdr#551: the Assistant decides, when set
    text += decides_words(s, task, ht, shlex.quote(s.loc["folder"]))
    from .feedback import feedback_on
    if feedback_on(task.get("space")):
        text += (f" A problem in Shepherdr itself, not this task's code: `{ht} feedback \"<one line>\" --details \"<goal, what was "
                 f"tried, what went wrong, expected>\" --fix \"<the fix for every Shepherdr user, one line>\"` returns at once, is kept "
                 f"for the person, and your Assistant offers the person to file it; carry on.")
    text += (f" Your shepherdr-task command is {ht}: write that full path each time (never the bare name), as one plain command; "
             f"then its {', '.join(OWN)} commands run without asking.")
    text += browser_line()
    if secret_path():
        text += (" Secrets (keys, tokens, passwords) are used by name, never seen: `shepherdr-secret ask NAME --why \"…\"` "
                 "(then end your turn), `shepherdr-secret cancel NAME` once you no longer need it, `shepherdr-secret run NAME -- <command>`, "
                 "`shepherdr-secret list`; these run without asking too.")
    if argv and agent_key(argv) == "codex":
        # #1136 #1142: run in the sandbox, hc can't open Herdr's core and the browser's socket folder is read-only
        text += (" Codex's sandbox can't reach Herdr nor write git's data, so give those commands, shepherdr-browser's (your task's "
                 "browser), shepherdr-desktop's (your desktop), shepherdr-artifact's (your proof), `git add`/`git commit` and your review's `hc run`/`shepherdr-task wait-for`/`hc read`/"
                 "`hc get`/`hc kill` (its prompt in single quotes), `git fetch`/`git rebase` "
                 "sandbox_permissions \"require_escalated\" from the first try, each as one plain command (no && chains, no $(…), "
                 "no git options before the verb): then they run without asking.")
    # dmalis/shepherdr#42: a hand-in asks nothing, or the task really waits on the person (reply_note.py)
    from .reply_note import HANDIN
    text += " " + HANDIN
    # No "report to your coordinator": Herdr tells the Assistant itself (news_pass).
    return text


def where_line(task):
    if not task.get("worktree"):
        return ""
    base = f", from {task['base']}, which it merges into" if task.get("base") else ""
    line = f"You work in {task['worktree']} on branch {task['branch']}{base}."
    pr = task.get("pr") or {}
    if pr.get("taken"):
        # --pr (#1155): never a second pull request; its agent should know where its work goes.
        on = f" (branch {pr['branch']})" if pr.get("branch") else ""
        line += (f" This task took pull request #{pr['number']}{on}, {pr.get('url') or ''}: ready pushes your commits there "
                 "and its checks and review come to you; don't open another.")
    return line


def brief(s, task, parent=None, space=None, argv=None):
    instructions("reviewer")  # the file its review's reviewer gets (WORKER_MD)
    # dmalis/shepherdr#216: its temp folder, made now (launch() keeps it): the Reviewer line names the one it gets
    task_tmp.ensure(s, task)
    keep_review(s, task, space)
    start = notes_part("Before you start", notes(s, task, "start", space))
    if start and task.get("worktree"):
        start += f"\n(The main folder is {s.loc['folder']}.)"
    body = "Your task, " + s.name(task) + ":\n" + ((task.get("prompt") or "").strip() or task["title"])
    finish = notes_part("Before you say ready", notes(s, task, "finish", space))
    from .ghbudget import brief_line  # dmalis/shepherdr#201
    from . import vision  # dmalis/shepherdr#581: the project's vision, read once from its checkout as it starts
    vision.take(s, task, space)
    seen = vision.brief_part(s, task, own_path(), shlex.quote(s.loc["folder"]))
    from .start_preflight import brief_words as missing  # the Start gate's preflight: what its checks lack here
    return "\n\n".join(x for x in [instructions("worker"), start, body, missing(s, task), seen, where_line(task), brief_line(s, task), finish, closing_line(s, task, parent, argv),
                                    settings_block(s, task, space, argv, live=True)] if x)


def handoff(s, task, prev, parent=None, argv=None):
    lines = [f"You are taking over the task {s.name(task)} from another agent.", instructions("worker")]
    lines.append(where_line(task))
    from .ghbudget import brief_line  # dmalis/shepherdr#201
    lines.append(brief_line(s, task))
    lines.append("The task:\n" + ((task.get("prompt") or "").strip() or task["title"]))
    from .vision import brief_part  # dmalis/shepherdr#581: the copy its start kept, never read again
    lines.append(brief_part(s, task, own_path(), shlex.quote(s.loc["folder"])))
    if prev and prev.get("log"):
        lines.append(f"The previous agent ({prev.get('agent') or 'agent'}) kept its session log at {prev['log']}: read the recent part to pick up where it left off.")
    elif prev:
        lines.append(f"The previous agent ({prev.get('agent') or 'agent'}) left no session log; check the folder's state (git status, git log) before you continue.")
    lines.append(notes_part("Before you continue, if it isn't done yet", notes(s, task, "start")))
    lines.append(notes_part("Before you say ready", notes(s, task, "finish")))
    lines.append(closing_line(s, task, parent, argv))
    lines.append(settings_block(s, task, None, argv, live=True))
    return "\n\n".join(x for x in lines if x)


DETACHED = ("{folder} is on a detached commit, so this task has no branch to start from and merge into. Check out a "
            "branch there, or give the task one with --base <branch>.")


def current_base(main):
    """The folder's base: the branch checked out in it (else its commit)."""
    ok, base, _ = git(main, "symbolic-ref", "--short", "HEAD")
    return base if ok else git(main, "rev-parse", "HEAD")[1]


def base_ref(main, base):
    """A task's own base branch (--base), ready to branch from: the local branch, else the remote's
    (fetched; a local branch is made to track it). Fails when neither has it."""
    if not re.fullmatch(r"[\w./@+-]+", base) or base.startswith("-"):
        raise Fail(f"{base!r} isn't a branch name.")
    if git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{base}")[0]:
        return base
    names = git(main, "remote")[1].split()
    remote = remote_of(main)
    if remote in names:
        git(main, "fetch", remote, base)
        if git(main, "show-ref", "--verify", "--quiet", f"refs/remotes/{remote}/{base}")[0]:
            ok, _, err = git(main, "branch", "--track", base, f"{remote}/{base}")
            if not ok:
                raise Fail(err or f"Couldn't make a local {base}.")
            return base
        raise Fail(f"There is no branch {base} here or on {remote}.")
    raise Fail(f"There is no branch {base} here.")


def git_quick(cwd, *args, timeout=15):
    """git that may reach the network (fetch, ls-remote): never asks for a password and gives up
    after `timeout` seconds, so an offline or slow remote costs a moment, not a hang."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND") or "ssh -o BatchMode=yes"}
    if not os.environ.get("GIT_SSH_COMMAND") and github_ssh.ssh_configured(cwd):
        env.pop("GIT_SSH_COMMAND")  # dmalis/shepherdr#376: the repo's own ssh command (a key for its account) stays

    def attempt(extra):
        try:
            r = subprocess.run(["git", "-C", cwd, *extra, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True, env=env, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            return False, "", "timed out"
        return r.returncode == 0, r.stdout.strip(), r.stderr.strip()

    return github_ssh.network(cwd, args, attempt)  # dmalis/shepherdr#376


def fresh_start(main, base):
    """Where a new worktree on `base` starts (#574): the base fetched from the remote first, so a
    task branches from the latest even when others merge on GitHub. The remote's when it holds
    everything the local branch has (the local one is only behind); else the local branch (it has
    work of its own, or the fetch failed: offline, no remote, no such branch there). The folder's
    own checkout is never moved."""
    remote = remote_of(main)
    if remote not in git(main, "remote")[1].split() or not git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{base}")[0]:
        return base
    git_quick(main, "fetch", "--quiet", "--no-tags", remote, f"+refs/heads/{base}:refs/remotes/{remote}/{base}")
    theirs = f"refs/remotes/{remote}/{base}"
    if git(main, "show-ref", "--verify", "--quiet", theirs)[0] and git(main, "merge-base", "--is-ancestor", f"refs/heads/{base}", theirs)[0]:
        return f"{remote}/{base}"
    return base


def branch_problem(main, name):
    """Why `name` can't be a branch (git check-ref-format's rules), or None."""
    if not name or name.startswith("-") or not git(main, "check-ref-format", "--branch", name)[0]:
        return f"{name!r} isn't a valid branch name."
    return None


def branch_taken(s, t, name):
    """Who has branch `name` already: another task here, this repo, or its remote (asked now when
    it answers within seconds, else as git last fetched it). None: it's free."""
    for o in s.data.get("tasks") or []:
        if o is not t and o.get("branch") == name:
            return f"the task {s.name(o)} already uses it"
    main = s.loc["folder"]
    if git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{name}")[0]:
        return "a branch by that name is already here"
    remote = remote_of(main)
    if remote in git(main, "remote")[1].split():
        ok, out, _ = git_quick(main, "ls-remote", "--heads", remote, f"refs/heads/{name}", timeout=10)
        if (ok and out) or (not ok and git(main, "show-ref", "--verify", "--quiet", f"refs/remotes/{remote}/{name}")[0]):
            return f"{remote} already has a branch by that name"
    return None


def names_taken(s, t, base):
    """branch_taken for `base` and every `base-<n>` at once (GitHub #378): the names other tasks here have, this repo's
    branches and its remote's (one ls-remote, else as git last fetched it). A schedule's runs each keep a name, so a
    pick after many runs asks the remote once, not once per name tried."""
    taken = {o.get("branch") for o in s.data.get("tasks") or [] if o is not t and o.get("branch")}
    main = s.loc["folder"]

    def names(out, prefix):
        return {ln.split()[-1][len(prefix):] for ln in out.splitlines() if ln.split() and ln.split()[-1].startswith(prefix)}
    taken |= names(git(main, "for-each-ref", "--format=%(refname)", f"refs/heads/{base}", f"refs/heads/{base}-*")[1],
                   "refs/heads/")
    remote = remote_of(main)
    if remote in git(main, "remote")[1].split():
        ok, out, _ = git_quick(main, "ls-remote", "--heads", remote, f"refs/heads/{base}", f"refs/heads/{base}-*", timeout=10)
        if not ok:
            prefix = f"refs/remotes/{remote}/"
            out = git(main, "for-each-ref", "--format=%(refname)", f"{prefix}{base}", f"{prefix}{base}-*")[1]
            taken |= names(out, prefix)
        else:
            taken |= names(out, "refs/heads/")
    return taken


def set_branch(s, t, name):
    """--branch: the task's exact branch name (#570), e.g. a ticket's ABC-2137, instead of its
    folder's pattern. Checked as git does, and refused when that branch exists already (here, on
    the remote, or another task's): never a silent suffix. "" goes back to the pattern. #1443: once the task has
    started, an existing branch its work is on is adopted (adopt_branch)."""
    if name is None:
        return
    name = name.strip()
    if name and t.get("state") not in ("todo", "scheduled", "queued", None):
        return adopt_branch(s, t, name)
    if t.get("worktree"):
        if name == t.get("branch"):
            return
        raise Fail(f"{s.name(t)} already has its worktree on {t.get('branch')}; its branch can't change now.")
    if not name:
        t.pop("branch", None)
        t.pop("branch_set", None)
        return
    if t.get("mode") != "worktree":
        raise Fail("--branch is for tasks in a worktree; this one works in the folder itself.")
    if name == t.get("branch"):
        return
    problem = branch_problem(s.loc["folder"], name)
    if problem:
        raise Fail(problem)
    taken = branch_taken(s, t, name)
    if taken:
        raise Fail(f"Branch {name}: {taken}. Pick another name.")
    t["branch"], t["branch_set"] = name, True


def branch_for(s, task):
    """A task's branch: its own (--branch), else its folder's pattern (Shepherdr settings > Tasks > Branch names:
    {slug} its title's words, {n} its number, {key} its key), else task/{slug}. SHEP-322: no number in it unless a
    pattern asks for one; a name without {n} or {key} that is taken (here, on the remote, by another task) gets -2,
    -3, ..., and is kept on the task from then on, so it never lands on another task's branch. GitHub #378: no cap on
    that count (a schedule past its 100th run once got -100 again, held by the run before it). A picked name that
    another task has too, on a task whose worktree was never made (a run that capped picker failed), is picked
    again: a retry would fail the same way, or start on the other run's commits. A chosen one (branch_set: --branch,
    or a started task's adopted branch) is always kept."""
    if task.get("branch"):
        shared = any(o is not task and o.get("branch") == task["branch"] for o in s.data.get("tasks") or [])
        if task.get("worktree") or task.get("branch_set") or not shared:
            return task["branch"]
        task.pop("branch")
    words = re.sub(r"[^a-z0-9]+", "-", task["title"].lower()).strip("-")[:40].strip("-") or "task"
    pattern = str(settings_for(s, task.get("space"))["tasks"].get("branch") or "").strip()
    if not pattern or branch_pattern_problem(pattern):
        pattern = BRANCH_PATTERN
    name = pattern.replace("{n}", str(task["id"])).replace("{key}", s.ref(task)).replace("{slug}", words)
    if branch_problem(s.loc["folder"], name):
        pattern = BRANCH_PATTERN
        name = BRANCH_PATTERN.replace("{slug}", words)
    # dmalis/shepherdr#848: a channel's tasks number from 1 in their own store, so under a root a numbered name ({n},
    # {key}) is checked against the repo's refs too: an Insiders task never takes a branch Stable's tasks have
    if ("{n}" in pattern or "{key}" in pattern) and not layout.is_root():
        return name
    base, n = name, 1
    taken = names_taken(s, task, base)
    while name in taken:
        n += 1
        name = f"{base}-{n}"
    task["branch"] = name
    return name


def folder_for(s, task, away=None):
    """The folder the task's agent works in, its worktree made when it has none. away: a worktree it must not take
    again (own_worktree's move): a new one beside it instead."""
    if task.get("mode") != "worktree":
        return s.loc["folder"]
    if task.get("worktree") and os.path.isdir(task["worktree"]):
        return task["worktree"]
    if s.loc["kind"] != "repo":
        raise Fail("Worktrees need a git repo. Use --here.")
    main = s.loc["folder"]
    branch = branch_for(s, task)
    # New worktrees under Shepherdr's data (Settings > Tasks > Worktree folder: another root, a bigger disk);
    # a task that has one keeps it wherever it is (git keeps its absolute path).
    root = os.path.expanduser(str(settings_for(s, task.get("space"))["tasks"].get("worktree_root") or "").strip()) or WORKTREES
    no = layout.worktree_root_problem(root)   # dmalis/shepherdr#848: a channel's worktrees stay under its root
    if no:
        raise Fail(no[:1].upper() + no[1:] + ".")
    path = os.path.join(root, os.path.basename(main), re.sub(r"[^A-Za-z0-9._-]+", "-", branch).strip("-"))
    # #1108: branches such as feature/a and feature-a make the same folder name: one another task has is never taken
    # over (#1023's reuse is for this task's own), this one gets its own beside it.
    if any(o is not task and o.get("worktree") and os.path.realpath(o["worktree"]) == os.path.realpath(path)
           for o in s.data.get("tasks") or []):
        path = f"{path}-{task['id']}"
    if away:   # #1061: a fresh one, never the refused checkout nor any folder already there
        first, n = path, 1
        while os.path.lexists(path) or os.path.realpath(path) == os.path.realpath(away):
            path = f"{first}-{task['id']}" + (f"-{n}" if n > 1 else "")
            n += 1
    fence_node(root)
    # Its own base (--base) branches from that branch; else from what the folder has checked out.
    own = task.get("base") if task.get("base_set") else None
    base = base_ref(main, own) if own else current_base(main)
    have = registered_worktree(main, path)
    if have:
        # #1023: its worktree is still there, registered with this repo, though the task no longer
        # names it (its agent may have switched it to another branch): it goes on there, on the branch
        # checked out now, never a failed "already exists".
        br = have.get("branch") or branch
        base = task.get("base") or base
        start = task.get("start") or git(main, "merge-base", base, have.get("head") or br)[1] or have.get("head")
        task.update(worktree=path, branch=br, base=base, start=start)
        # #784: still the one Shepherdr made for this task only if it said so before: a checkout that merely sits
        # where this task's would go (a person's own, on a branch of a like name) is never made its own here
        if os.path.realpath(task.get("worktree_made") or "") != os.path.realpath(path):
            task.pop("worktree_made", None)
        if not own_checkout(task.get("worktree_own"), path):
            task.pop("worktree_own", None)
        return path
    if not own and not task.get("base") and not (task.get("pr") or {}).get("taken") \
            and not git(main, "symbolic-ref", "--quiet", "HEAD")[0]:
        raise Fail(DETACHED.format(folder=main))  # #1533: no branch to merge into
    exists = git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}")[0]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    taken = (task.get("pr") or {}).get("branch") if (task.get("pr") or {}).get("taken") else None
    if exists:
        add = ["worktree", "add", path, branch]
    elif taken:
        # --pr (#1155): a pull request already open: its worktree starts from that pull request's branch.
        remote = remote_of(main)
        ok, _, err = git(main, "fetch", "--quiet", "--no-tags", remote, f"+refs/heads/{taken}:refs/remotes/{remote}/{taken}")
        if not ok:
            raise Fail(f"Couldn't fetch {taken}, pull request #{task['pr']['number']}'s branch: {err}")
        ref = f"refs/remotes/{remote}/{taken}"
        task["pr"]["lease"] = git(main, "rev-parse", ref)[1]
        add = ["worktree", "add", "--no-track", "-b", branch, path, ref]
    else:
        # From the base's latest (fetched first); a detached folder (base is a commit) from HEAD.
        branchy = git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{base}")[0]
        add = ["worktree", "add", "--no-track", "-b", branch, path, fresh_start(main, base) if branchy else (own or "HEAD")]
    ok, _, err = git(main, *add)
    if not ok:
        raise Fail(err or "git worktree add failed")
    # Where the branch starts: work past it that turns up in the base branch means merged.
    start = git(path, "rev-parse", "HEAD")[1] if not exists else task.get("start")
    if taken and not exists:
        # Its pull request's commits are its own work (ready, Accept): it starts where they leave its base.
        start = git(main, "merge-base", fresh_start(main, base), start)[1] or start
    task.update(worktree=path, branch=branch, base=task.get("base") or base, start=start,
                worktree_made=path,   # dmalis/shepherdr#784: made here, not adopted (codex_trust.py)
                worktree_own=own_mark(path))   # #1029: only here, at its `git worktree add`, or own_worktree's confirm
    return path


def made_here_problem(s, task, path):
    """Why path can't be confirmed as the worktree Shepherdr made for this task, or "": a linked worktree of the task's
    repo in one of Shepherdr's task worktree folders (which no agent inside the wall can write), with the task's
    branch checked out, that the task's record names as the one Shepherdr made for it (worktree_made, which Shepherdr
    alone writes: never on --branch's take-over, nor for a checkout it merely found where its worktree would go)."""
    why = workspace_problem(path)
    if why:
        return why
    # where folder_for puts one, <root>/<repo>/<name>: an agent may write inside its own worktree, never beside it
    where = os.path.dirname(os.path.realpath(path))
    if not any(where == os.path.realpath(os.path.join(r, os.path.basename(s.loc["folder"])))
               for r in task_worktree_roots()):
        return "it isn't where Shepherdr makes a task's worktree"
    if os.path.realpath(task.get("worktree_made") or "") != os.path.realpath(path):
        return "Shepherdr didn't make it for this task (one taken over with --branch, or a checkout found where its " \
               "worktree would go)"
    have = registered_worktree(s.loc["folder"], path)
    if not have:
        return "it isn't a worktree of this task's repository"
    if not task.get("branch") or have.get("branch") != task["branch"]:
        return f"it has {have.get('branch') or 'no branch'} checked out, not the task's {task.get('branch')}"
    return ""


def own_worktree(s, task):
    """#1061: before a worker starts, its worktree is its own for the execution boundary (worktree_own), with no card
    and no question. One Shepherdr made for this task before that check existed (made_here_problem) is confirmed at
    once, and the record says so (worktree_confirmed). Any other is never trusted: where this machine requires the
    boundary, the task moves to a fresh worktree of its branch (worktree_moved: from, to, why, and whether changes
    nobody committed stay behind); elsewhere nothing refuses it, and it stays. Returns the folder to start in."""
    path = folder_for(s, task)
    if task.get("mode") != "worktree" or s.loc["kind"] != "repo" or own_checkout(task.get("worktree_own"), path):
        return path
    why = made_here_problem(s, task, path)
    if not why:
        own = own_mark(path)
        if own:
            task.update(worktree_own=own, worktree_confirmed={"path": path, "at": now()})
            s.dirty = True
            return path
        why = "its git admin folder can't be written"
    if not wall_policy()[2]:   # the one reading of whether a start goes through the wall (inside it too)
        return path
    main = s.loc["folder"]
    branch = task.get("branch")
    there = checked_out(main, branch) if branch else None
    left = bool(git(path, "status", "--porcelain")[1]) if os.path.isdir(path) else False
    if there and os.path.realpath(there["path"]) != os.path.realpath(path):
        raise Fail(f"Shepherdr won't start an agent in {path} here: {why}, and its branch {branch} is checked out in "
                   f"{there['path']}, so it can't have a fresh worktree. Switch that folder to another branch.")
    if there:
        # git checks a branch out in one worktree only: the old one lets go of it, keeping its files as they are
        ok, _, err = git(there["path"], "checkout", "--quiet", "--detach")
        if not ok:
            raise Fail(f"Couldn't move the task off {there['path']} ({why}): {err}")
    for k in ("worktree", "worktree_made", "worktree_own", "worktree_confirmed"):
        task.pop(k, None)
    new = folder_for(s, task, away=path)
    task["worktree_moved"] = {"from": path, "to": new, "why": why, "at": now(), **({"left": True} if left else {})}
    s.dirty = True
    return new


NODE_FENCE = b'{"private": true, "description": "Shepherdr: keeps task worktrees off the package.json of a folder above"}\n'


def fence_node(root):
    """GitHub #1132: Node takes a script's module type (and a hook's require()) from the nearest package.json above
    it, and Shepherdr's own (type: module) sits above its default worktrees folder: a repo with none of its own
    would run as ESM in a worktree. A plain one at the worktrees root stops that search there. Only written when a
    package.json above the root would otherwise be found; a person's own file there stays as it is."""
    here = os.path.join(root, "package.json")
    if os.path.lexists(here):
        return
    up = os.path.dirname(os.path.abspath(root))
    while True:
        if os.path.isfile(os.path.join(up, "package.json")):
            break
        nxt = os.path.dirname(up)
        if nxt == up:
            return
        up = nxt
    try:
        os.makedirs(root, exist_ok=True)
        with open(here, "xb") as f:
            f.write(NODE_FENCE)
    except OSError:
        pass


def worktree_list(main):
    """Every worktree git has registered for the repo at main, the main checkout first: [{path, head, branch}]
    (branch None when detached); prunable ones (their folder gone) left out."""
    ok, out, _ = git(main, "worktree", "list", "--porcelain")
    trees = []
    for block in out.split("\n\n") if ok else []:
        rows = dict((ln.split(" ", 1) + [""])[:2] for ln in block.splitlines() if ln.strip())
        if rows.get("worktree") and "prunable" not in rows and "bare" not in rows:
            ref = rows.get("branch") or ""
            trees.append({"path": rows["worktree"], "head": rows.get("HEAD"),
                          "branch": ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else None})
    return trees


def registered_worktree(main, path):
    """The worktree git has registered at path for the repo at main ({path, head, branch}: branch
    None when detached), when its folder is there; else None."""
    if not os.path.isdir(path):
        return None
    want = os.path.realpath(path)
    for w in worktree_list(main):
        if os.path.realpath(w["path"]) == want:
            return {**w, "path": path}
    return None


def checked_out(main, branch):
    """#1443: the worktree (main checkout included) where branch is checked out, else None."""
    return next((w for w in worktree_list(main) if branch and w["branch"] == branch), None)


def default_branch(main):
    """The repo's main line: its remote's HEAD (origin/HEAD), else a local main or master; None when unknown."""
    remote = remote_of(main)
    ok, ref, _ = git(main, "symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD")
    if ok and ref.startswith(remote + "/"):
        return ref[len(remote) + 1:]
    for b in ("main", "master"):
        if git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{b}")[0]:
            return b
    return None


def adopt_branch(s, t, name):
    """#1443: a started task pointed at an existing branch, the one its work is really on (a worker that made its own
    worktree and branch, its task added to work in a shared folder on another branch). It becomes a worktree task on
    that branch: in the worktree the branch is checked out in, else a new one; reviewed and ready then check that
    branch, and ready pushes it and opens its pull request. Its earlier worktree, if any, is left as it is."""
    if t["state"] in ("ready", "done"):
        raise Fail(f"{s.name(t)} is {'in Ready' if t['state'] == 'ready' else 'done'}: its branch can change only while "
                   "it is worked on.")
    if s.loc["kind"] != "repo":
        raise Fail("Worktrees need a git repo.")
    main = s.loc["folder"]
    if t.get("mode") == "worktree" and name == t.get("branch") and t.get("worktree") and os.path.isdir(t["worktree"]):
        return
    problem = branch_problem(main, name)
    if problem:
        raise Fail(problem)
    for o in s.data.get("tasks") or []:
        if o is not t and o.get("branch") == name and o.get("state") != "done":
            raise Fail(f"Branch {name}: the task {s.name(o)} already uses it.")
    if not git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{name}")[0]:
        try:
            base_ref(main, name)  # only on the remote: fetched, with a local branch made to track it
        except Fail:
            raise Fail(f"{s.name(t)} has started, so --branch takes the existing branch its work is on, and there is no "
                       f"branch {name} here or on {remote_of(main)}. Check its name with git branch -a.")
    tree = checked_out(main, name)
    if tree and os.path.realpath(tree["path"]) == os.path.realpath(main):
        raise Fail(f"{name} is checked out in {main} itself, the folder the task list belongs to: a task can't own that "
                   f"checkout. Switch the folder to another branch (or make a worktree for {name}), then try again.")
    base = t.get("base") or default_branch(main) or current_base(main)
    t.update(mode="worktree", branch=name, branch_set=True, base=base)
    t.pop("folder_start", None)
    if tree:
        t["worktree"] = tree["path"]
    else:
        t.pop("worktree", None)
        folder_for(s, t)  # its branch exists: a worktree on it
    t["start"] = git(main, "merge-base", base, name)[1] or t.get("start") or git(main, "rev-parse", name)[1]
    s.dirty = True


# ---- Before the agent starts (#1197, SHEP-272) -------------------------------------------------
# Settings > Tasks > "Before the agent starts" (tasks.setup, Everywhere's or a space's): a shell command run in
# each new worktree before its agent, e.g. linking or installing dependencies an agent loads at startup. It runs
# in the agent's own terminal, ahead of the agent (never under the task list's lock: an install can take
# minutes), its output shown there and kept in a log. It fails: the agent doesn't start, and _setup-failed holds
# the task with why (Needs you); starting it again runs the setup again.

SETUP_SH = (
    'setup=$1 log=$2 ht=$3 ref=$4 folder=$5 by=$6 pressed=$7; shift 7; '
    'mkdir -p "${log%/*}" 2>/dev/null; rcf="$log.rc"; rm -f "$rcf"; '
    'printf \'%s\\n%s\\n\\n\' "Before the agent starts, this space runs:" "  $setup"; '
    '{ sh -c "$setup" </dev/null; echo $? > "$rcf"; } 2>&1 | tee "$log"; '
    'rc=$(cat "$rcf" 2>/dev/null); rm -f "$rcf"; [ -n "$rc" ] || rc=1; '
    # dmalis/shepherdr#754: the launch gate read again after the setup (launch_gate.recheck): held, or no way to
    # read it, and the agent doesn't start (fail closed), the task Stopped with why
    'if [ "$rc" = 0 ]; then '
    'gate=$([ -x "$ht" ] && "$ht" _launch-check "$ref" --folder "$folder" --by "$by" --pressed "$pressed" 2>&1) || { '
    '[ -n "$gate" ] || gate="The stop of its provider could not be read after the setup, so the agent was not started."; '
    'printf \'\\n%s\\n\' "$gate"; exit 1; }; '
    'printf \'\\n%s\\n\\n\' "Setup done. Starting the agent."; exec "$@"; fi; '
    'printf \'\\n%s\\n%s\\n\' "Setup failed (exit $rc), so the agent was not started." "Its output: $log"; '
    '"$ht" _setup-failed "$ref" --folder "$folder" --code "$rc" --log "$log" >/dev/null 2>&1; '
    'exit "$rc"')


def setup_log(s, task):
    """Where a task's setup output is kept: beside the task lists, one file per task."""
    from .base import STORE
    return os.path.join(STORE, ".setup", f"{s.slug}-{task['id']}.log")


def setup_for(s, task, space, had):
    """The setup command to run before this start's agent, or None: only in a worktree, when the space sets
    one, and the worktree is new (had: it was there before this start) or its last setup failed."""
    if task.get("mode") != "worktree" or not task.get("worktree"):
        return None
    cmd = str(settings_for(s, space)["tasks"].get("setup") or "").strip()
    failed = task.pop("setup_failed", None)
    if not cmd or (had and not failed):
        return None
    return cmd


def setup_argv(s, task, setup, cmd, by=None, pressed=None):
    """cmd run after the setup command, only when it succeeds and the launch gate, read again then, lets it (SETUP_SH;
    by, pressed: this launch's, launch_gate.recheck)."""
    return ["sh", "-c", SETUP_SH, "shepherdr-setup", setup, setup_log(s, task), own_path(), s.ref(task), s.loc["folder"],
            by or "", pressed or "", *cmd]


def launch(s, task, argv, space, message=None, parent=None, resume=None, role=None, setup=None, by=None, pressed=None):
    """Starts one agent for the task with no tab or pane of its own (a space can hold thousands
    of tasks): an hc child of `parent`, which parent_for() makes the space's coordinator, reached
    through the Tasks panel. Labels: shepherdr.task (its task), shepherdr.task.space (its space; never
    shepherdr.space, which Herdr gives a pane), shepherdr.agent, shepherdr.coordinator (its coordinator's tab,
    which keeps it under a restarted coordinator) and shepherdr.role=reviewer for a reviewer, kept
    apart from the task's agents. Returns its record. by, pressed: the person's own action that releases a provider's
    stop for this launch (launch_gate, which reads the stop right before hc run and raises Refused)."""
    key = s.key(task)
    cmd = list(resume or argv)
    auto_review = agent_key(argv) == "codex" and codex_auto_review(cmd)
    if agent_key(argv) == "codex" and "--no-daemon" in cmd:
        # #1190: an old Codex exits 2 on --no-daemon in a shell nobody watches: say so here instead
        old = codex_too_old()
        if old:
            raise Fail(codex_update_words(old))
    # TMPDIR, TMP and TEMP: the task's own temp folder, removed with the task, and locked while its agent and the
    # shell after it run (task_tmp.py, dmalis/shepherdr#216); a worker reads and writes it without asking (#528).
    tmp = task_tmp.ensure(s, task)
    if not role:
        cmd = own_argv(cmd, own_worktree(s, task), tmp)   # #1061: its own, confirmed or moved, before it starts
        # dmalis/shepherdr#1147: what Settings says a task's agent starts without (before mcp_wrap, which reads it)
        cmd = starts_without.apply(cmd, "task", s, space, own_worktree(s, task))
    from . import codex_trust  # dmalis/shepherdr#784: Trust task folders, the task's own worktree only
    cmd = codex_trust.trusted(s, task, cmd, folder_for(s, task), space)
    cmd = mcp_wrap(cmd, folder_for(s, task))
    # dmalis/shepherdr#1069: inside the execution boundary, a Codex runs without its own sandbox, and a reviewer (or a
    # read-only Codex) with a read-only view of its task (walled); elsewhere as it is
    install = not role and channel_run.install_run(s, task)   # the install step's own run: outside the wall (below)
    cmd, view = (cmd, None) if install else walled(cmd, agent_key(argv) if role else None)
    if message:
        cmd = cmd + [message]
    if setup and not role:
        cmd = setup_argv(s, task, setup, cmd, by=by, pressed=pressed)
    labels = ["--label", f"shepherdr.task={key}", "--label", f"shepherdr.task.space={bare(space)}",
              "--label", f"shepherdr.agent={agent_key(argv)}"]
    ctab = coordinator_tab(parent)
    if ctab:
        labels += ["--label", f"shepherdr.coordinator={ctab}"]
    if role:
        labels += ["--label", f"shepherdr.role={role}"]
    else:
        from .who_decides import labels as decides_labels  # dmalis/shepherdr#551: its session note says it again
        labels += decides_labels(s, task)
        from .launch_claim import labels as claim_labels  # layer 5 (#844): the launch its saved claim names
        labels += claim_labels(task)
    rel = ["--parent", parent, "--outlive-parent"] if parent else ["--no-parent"]
    name = agent_name(s, task, "review" if role else None)
    # SHEPHERDR_BROWSER_TASK and SHEPHERDR_BROWSER_SPACE: whose tab shepherdr-browser drives in which space's browser, and whose
    # desktop shepherdr-desktop uses (3.2; HERD-57), for it and its children. guard_argv: nothing it runs can take down
    # the live session it runs in (SHEP-323).
    env =[*browser_env(key, bare(space)), f"SHEPHERDR_TASK_CODEX_AUTO_REVIEW={int(auto_review)}", *task_tmp.env_for(tmp),
           *github_ssh.shell_env(folder_for(s, task)),  # dmalis/shepherdr#376: its own git fetch and push reach GitHub
           *SHELL_QUIET]
    # bounded: inside the execution boundary where the machine requires it (docs/boundary.md), or no start at all; the
    # install step's own run (never its reviewer) is outside it, on purpose (docs/boundary.md, "The install run")
    inner = bounded(clean_env(["env", *env, *task_tmp.take_argv(tmp, in_shell(guard_argv(cmd)))]), folder_for(s, task),
                    rw=[tmp], made=task.get("worktree_own"), view=view, unwalled=install,
                    here=task.get("mode") != "worktree")
    from . import launch_gate  # dmalis/shepherdr#754: the stop read right before its process starts
    r = launch_gate.task_start(s, task, ["run", "--bg", "--json", "--keep", "--cwd", folder_for(s, task), "--name", name, *labels, *rel, "--",
                               *low_priority(inner, name)],
                               by=by, pressed=pressed, run_with=run)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = {}
    if r.returncode != 0 or not out.get("address"):
        raise Fail((r.stderr or r.stdout).strip() or "hc run failed")
    a = {"address": out["address"], "agent": agent_key(argv), "argv": argv, "at": now()}
    if parent:
        a["parent"] = parent
    s.dirty = True
    if role:
        task.setdefault("reviewers", []).append(a)
        return a
    task["agents"].append(a)
    # A tab from before tasks had none stays with its old agent, not the task.
    task["space"] = bare(space)
    task.pop("tab", None)
    track(s, task, out["address"])
    return a


def is_coordinator(k):
    return (k.get("labels") or {}).get("shepherdr.role") == "coordinator" or k.get("template") in ASSISTANT_TEMPLATES


def coordinator_tab(addr):
    """The tab a coordinator lives in (a pane's shepherdr.tab, or behind a chat shepherdr.coordinator.tab),
    or None when addr isn't a coordinator."""
    k = hc_json("get", addr) if addr else None
    if not k or not is_coordinator(k):
        return None
    labels = k.get("labels") or {}
    return labels.get("shepherdr.tab") or labels.get("shepherdr.coordinator.tab")


def coordinators():
    """The live coordinators' addresses on this machine (without labels: hc get each)."""
    # Only coordinators get an hc get (labels): there can be thousands of terminals.
    found = [k for k in (hc_json("ls") or {}).get("terminals", []) if k.get("template") in ASSISTANT_TEMPLATES]
    found += (hc_json("ls", "--label", "shepherdr.role=coordinator") or {}).get("terminals", [])
    return list(dict.fromkeys(k["address"] for k in found if k.get("state") == "live" and "/" not in k["address"]))


def coordinator_in(space):
    """The space's live coordinator on this machine, or None."""
    if not space:
        return None
    for addr in coordinators():
        k = hc_json("get", addr) or {}
        labels = k.get("labels") or {}
        if k.get("state") == "live" and bare(space) in (labels.get("shepherdr.space"), labels.get("shepherdr.coordinator.space")):
            return addr
    return None


# #965: words that name no space. The Assistant's SPACE line (templates/assistant.md) printed "null" from a terminal with
# no space label, and `start --space null` kept it: that task's news went to a space no Assistant has, never sent.
NO_SPACE = frozenset({"", "null", "undefined", "none"})


def real_space(space):
    """The space as given, or None when it names none ("null", "undefined", "None", blank)."""
    return None if space is None or str(space).strip().lower() in NO_SPACE else space


def space_of_parent(t, get=None, tasks=()):
    """#965: a task kept with a space that names none: the space of the Assistant that started it (its agents'
    `parent`), by that terminal's own space label, live or ended (its labels outlast it), else by another task the same
    Assistant started that has a real space (tasks: the list's), else None. get(address): its hc get."""
    get = get or (lambda a: hc_json("get", a))
    parents = [a.get("parent") for a in reversed(t.get("agents") or []) if isinstance(a, dict) and a.get("parent")]
    for p in dict.fromkeys(parents):
        labels = (get(p) or {}).get("labels") or {}
        sp = real_space(labels.get("shepherdr.space") or labels.get("shepherdr.coordinator.space"))
        if sp:
            return bare(sp)
    for o in tasks:
        sp = real_space(o.get("space")) if o is not t else None
        if sp and any(isinstance(a, dict) and a.get("parent") in parents for a in o.get("agents") or []):
            return bare(sp)
    return None


def parent_for(parent, space):
    """A task agent's parent: `parent` while it's live, else the space's coordinator."""
    return live_parent(parent) or coordinator_in(space)


def agent_name(s, task, suffix=None):
    """The agent's hc name: its id and title as hc allows names (hat-4-fix-login, at most 32),
    with -2, -3 while another live terminal has it (an agent taking over beside the old one)."""
    base = re.sub(r"[^a-z0-9]+", "-", f"{s.ref(task)} {task['title']}".lower()).strip("-")[:32 - (len(suffix) + 1 if suffix else 0)].rstrip("-")
    if suffix:
        base += f"-{suffix}"
    for n in range(1, 20):
        name = base if n == 1 else f"{base[:32 - len(str(n)) - 1].rstrip('-')}-{n}"
        k = hc_json("get", name)
        if not k or k.get("state") != "live":
            return name
    return f"{base[:24].rstrip('-')}-{secrets.token_hex(3)}"


def track(s, task, address):
    """Watches the agent in the background and records its session as it changes, so a stopped
    task can be resumed later."""
    me = ENTRY
    subprocess.Popen([sys.executable, me, "_track", str(task["id"]), address, "--folder", s.loc["folder"]],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def live_parent(addr):
    """A coordinator to report to, if it's still there (one that restarted has a new address)."""
    k = hc_json("get", addr) if addr else None
    return addr if k and k.get("state") == "live" else None
