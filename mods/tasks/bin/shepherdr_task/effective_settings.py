"""Effective settings: the settings a folder's tasks get, and where each comes from (config)."""

import json

from .output import say
from .settings import setting_sources, settings_for, worktrees_on
from .store import open_store


def cmd_config(args):
    with open_store(args) as s:
        out = {"folder": s.loc["folder"], "settings": settings_for(s), "from": setting_sources(s), "worktrees": worktrees_on(s)}
    where = "a worktree each" if out["worktrees"] else "in the folder itself"
    # SHEP-322: tasks are named by their titles; a task's key is shepherdr-task's own, so --prefix (an older Assistant's
    # habit) changes nothing.
    if getattr(args, "prefix", None) is not None:
        out["prefix_ignored"] = True
    # SHEP-335: what this repo's tasks get, and where each comes from (Everywhere, this repo, or Herdr's default)
    shown = [f"  {k}: {json.dumps(out['settings'][k.split('.')[0]].get(k.split('.')[1]) if '.' in k else out['settings'][k])} ({v})"
             for k, v in out["from"].items() if k.split(".")[0] in ("tasks", "worker", "reviewer")]
    say(args, out, "\n".join([f"{out['folder']}: tasks work {where}." + (" Tasks are named by their titles now: --prefix changes nothing."
                                                                         if out.get("prefix_ignored") else ""),
                               "Settings for its tasks (a task's own --set wins):", *shown]))
