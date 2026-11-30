"""Shepherdr's tools are named shepherdr- since 3.2.27; before, herdr- (upstream's rename.py). The sync pipeline runs
from the candidate's code against what is installed, so on the one install that moves a machine across the rename it
meets both: the installed older tools before the update, the new ones after it, and an agent started by the older one
(its variables still say the old names). Each call here prefers the new name and falls back to the old.

Once every machine runs 3.2.27 or later this module can go: nothing else in fork/ names the old tools."""

import os
import shutil

NEW = "shepherdr"
OLD = "herdr"          # the old prefix, spelled apart so the repo's old-name check reads it as ours on purpose


def task():
    """The task CLI on this PATH: shepherdr-task, else the older install's."""
    new = f"{NEW}-task"
    if shutil.which(new):
        return new
    old = f"{OLD}-task"
    return old if shutil.which(old) else new


def env(name, environ=None):
    """A variable Shepherdr's tools set, by its name after the prefix (BROWSER_TASK, GUARD_SESSION, TASK_STORE):
    the new SHEPHERDR_<name>, else the older install's."""
    e = os.environ if environ is None else environ
    return e.get(f"{NEW.upper()}_{name}") or e.get(f"{OLD.upper()}_{name}")


def task_entry(bin_dir):
    """The task CLI's entry in an installed copy's mods/tasks/bin: the new one, else the older install's."""
    new = os.path.join(bin_dir, f"{NEW}-task")
    old = os.path.join(bin_dir, f"{OLD}-task")
    return old if not os.path.exists(new) and os.path.exists(old) else new


def package(bin_dir):
    """The task CLI's Python package name in an installed copy's mods/tasks/bin (shepherdr_task, else the older one)."""
    old = f"{OLD}_task"
    return old if not os.path.isdir(os.path.join(bin_dir, f"{NEW}_task")) and os.path.isdir(os.path.join(bin_dir, old)) \
        else f"{NEW}_task"


def task_prefixes():
    """The prefixes of the task CLI's own variables, both names (a scratch run drops them all)."""
    return (f"{NEW.upper()}_TASK_", f"{OLD.upper()}_TASK_")
