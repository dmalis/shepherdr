"""Trust task folders (dmalis/shepherdr#784): a Codex worker or reviewer started in a task's own worktree doesn't stop
on Codex's "Trust this folder?" screen, when the person's switch is on (Settings › Agents, agents.codex_trust_tasks,
off by default; Everywhere's or a space's).

Codex's own documented way: `-c projects={"<folder>"={trust_level="trusted"}}`, its `projects.<path>.trust_level` key
given for this one run (learn.chatgpt.com/docs/config-file/config-reference, docs/cli/reference). Nothing is written to
Codex's config and no key is pressed on its screens. Only a worktree Herdr made for the task (launch.folder_for records
it as worktree_made), by its real path: never one adopted with --branch, its parent, the repo's main folder, the
worktree root, an Assistant's folder or a --here task's folder."""

import os

KEY = "codex_trust_tasks"


def on(space=None):
    """The switch as Settings › Agents shows it for `space`, the space that started the task: that space's own value
    when it set one, else Everywhere's; off when neither did. No other layer: a space without its own value never
    borrows another space's (one on the same folder), which its page would show as "Same as Everything"."""
    from .settings import bare, read_settings
    d = read_settings()
    spaces = d.get("spaces") if isinstance(d.get("spaces"), dict) else {}
    sp = spaces.get(bare(space)) if space else None
    for layer in (sp, d.get("everywhere")):
        agents = layer.get("agents") if isinstance(layer, dict) else None
        if isinstance(agents, dict) and isinstance(agents.get(KEY), bool):
            return agents[KEY]
    return False


def own_folder(task, folder):
    """The worktree Herdr made for the task, by its real path, when `folder` is it; else None (a --here task, an
    adopted worktree, a task from before #784 that never recorded one, or another folder)."""
    if not isinstance(task, dict) or task.get("mode") != "worktree":
        return None
    wt, made = task.get("worktree"), task.get("worktree_made")
    if not wt or not made or not folder or not os.path.isdir(wt):
        return None
    real = os.path.realpath(wt)
    return real if os.path.realpath(made) == real and os.path.realpath(folder) == real else None


def toml_str(text):
    """`text` as a TOML basic string, or None when it can't be one (a lone surrogate: a name that isn't valid UTF-8)."""
    out = []
    for ch in text:
        n = ord(ch)
        if 0xD800 <= n <= 0xDFFF:
            return None
        if ch in '"\\':
            out.append("\\" + ch)
        elif n < 0x20 or n == 0x7F:
            out.append(f"\\u{n:04X}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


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
    switch is off, it isn't Codex, `folder` isn't a worktree Herdr made for the task or a projects table is there."""
    argv = list(argv)
    at = codex_at(argv)
    real = own_folder(task, folder) if enabled and at is not None else None
    path = toml_str(real) if real else None
    if not path or has_projects(argv):
        return argv
    return argv[:at + 1] + ["-c", f'projects={{{path}={{trust_level="trusted"}}}}'] + argv[at + 1:]


def trusted(s, task, argv, folder, space=None):
    """argv_for with the person's switch (`space`: the space that started the task). `s` is the task list, kept for
    the call sites' shape."""
    if codex_at(list(argv)) is None or own_folder(task, folder) is None:
        return list(argv)
    return argv_for(argv, task, folder, on(space if space is not None else task.get("space")))
