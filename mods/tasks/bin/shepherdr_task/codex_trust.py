"""Trust task folders (dmalis/shepherdr#784): a Codex worker or reviewer started in a task's own worktree doesn't stop
on Codex's "Trust this folder?" screen, when the person's switch is on (Settings › Agents, agents.codex_trust_tasks,
off by default; Everywhere's or a space's).

Codex's own documented way: `-c projects={"<folder>"={trust_level="trusted"}}`, its `projects.<path>.trust_level` key
given for this one run (learn.chatgpt.com/docs/config-file/config-reference, docs/cli/reference). Nothing is written to
Codex's config and no key is pressed on its screens. Only the task's own worktree, by its real path: never its parent,
the repo's main folder, the worktree root, an Assistant's folder or a --here task's folder."""

import json
import os

KEY = "codex_trust_tasks"


def on(s, space=None):
    """The switch for tasks started by `space` in this folder (settings_for's layers: Everywhere, then the space's)."""
    from .settings import settings_for
    return (settings_for(s, space).get("agents") or {}).get(KEY) is True


def own_folder(task, folder):
    """The task's own worktree, by its real path, when `folder` is it; else None (a --here task, or another folder)."""
    wt = task.get("worktree") if isinstance(task, dict) and task.get("mode") == "worktree" else None
    if not wt or not folder or not os.path.isdir(wt):
        return None
    real = os.path.realpath(wt)
    return real if os.path.realpath(folder) == real else None


def codex_at(argv):
    """The index of the codex word in argv (after an `env PATH=...` prefix, as revive.base_argv finds it), or None."""
    return next((i for i, a in enumerate(argv)
                 if (i == 0 or not str(a).startswith("-")) and os.path.basename(str(a)) == "codex"), None)


def has_projects(argv):
    """argv already gives Codex a projects table (Full access's codex_full_trust): a second one would replace it."""
    return any(a == "-c" and i + 1 < len(argv) and str(argv[i + 1]).replace(" ", "").startswith("projects=")
               for i, a in enumerate(argv)) or any(str(a).replace(" ", "").startswith("--config=projects=") for a in argv)


def argv_for(argv, task, folder, enabled):
    """argv with the task's own worktree trusted for this run, right after the codex word; argv as it is when the
    switch is off, it isn't Codex, `folder` isn't the task's own worktree or a projects table is there already."""
    argv = list(argv)
    at = codex_at(argv)
    real = own_folder(task, folder) if enabled and at is not None else None
    if not real or has_projects(argv):
        return argv
    return argv[:at + 1] + ["-c", f"projects={{{json.dumps(real)}={{trust_level=\"trusted\"}}}}"] + argv[at + 1:]


def trusted(s, task, argv, folder, space=None):
    """argv_for with the person's switch (`space`: the space that started the task)."""
    if codex_at(list(argv)) is None or own_folder(task, folder) is None:
        return list(argv)
    return argv_for(argv, task, folder, on(s, space if space is not None else task.get("space")))
