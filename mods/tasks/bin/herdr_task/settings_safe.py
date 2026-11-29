"""The settings file's one safe write from herdr-task (dmalis/shepherdr, "Settings wipe: find, prevent"; the service's
twin is service/settings-safe.ts, which says the same rules).

- A file read for a change is read strictly: none is {}, an unreadable one refuses (read_settings' {} for "can't
  read it" once wrote a whole file with everything else gone).
- Never an emptied file: one that lost every Everywhere key, or every setting, unless the person's own action asked
  for a reset.
- The file before is kept, the last five as settings.json.1 (newest) to .5.
- A throwaway herdr-task (a test's: its own task store, session or HERDR_TASK_THROWAWAY) is refused the real file."""
import json
import os
import pwd
import shutil

BACKUPS = 5
MARKS = {"version", "pushed_from", "here"}
LIVE_SESSIONS = ("", "shepherdr", "default")


class SettingsEmptied(Exception):
    pass


def _filled(v):
    if isinstance(v, dict):
        return any(_filled(x) for x in v.values())
    if isinstance(v, list):
        return bool(v)
    return v is not None


def holds(d):
    """Whether a settings file holds any setting at all (Everywhere's, a machine's, a space's or a repo's)."""
    return isinstance(d, dict) and any(k not in MARKS and _filled(v) for k, v in d.items())


def _everywhere(d):
    e = d.get("everywhere") if isinstance(d, dict) else None
    return len(e) if isinstance(e, dict) else 0


def _leaves(v):
    if isinstance(v, dict):
        return sum(_leaves(x) for x in v.values())
    return 1 if _filled(v) else 0


def _settings(d):
    return sum(_leaves(v) for k, v in d.items() if k not in MARKS) if isinstance(d, dict) else 0


def emptied(before, after):
    """`after` is `before` emptied: every setting gone when there were several, or every Everywhere section gone when
    there were several. One change changes one setting, so it never does either: taking the one last setting back to
    its default still writes."""
    if not holds(before):
        return False
    return (not holds(after) and _settings(before) > 1) or (_everywhere(before) > 1 and _everywhere(after) == 0)


def throwaway(env=None):
    env = os.environ if env is None else env
    session = env.get("SHEPHERDR_SESSION")
    return bool(env.get("SHEPHERDR_DATA") or env.get("HERDR_TASK_STORE") or env.get("HERDR_TASK_THROWAWAY") == "1"
                or (session is not None and session not in LIVE_SESSIONS))


def real_files():
    """The person's own settings files, by every name they have had: this HOME's and the account's own home's."""
    homes = {os.path.expanduser("~")}
    try:
        homes.add(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        pass
    out = []
    for h in homes:
        out += [os.path.join(h, ".config", "shepherdr", "settings.json"), os.path.join(h, ".herdr", "shepherdr.json")]
    try:
        from . import layout
        out += [layout.Where().new("settings"), layout.Where().old("settings")]
    except Exception:
        pass
    return {os.path.realpath(p) for p in out}


def read_strict(path):
    """The file as it is: {} only when there is none. Unreadable refuses, so a change never writes over it."""
    try:
        with open(path) as f:
            d = json.load(f)
    except FileNotFoundError:
        # none yet: a new file. Gone while its backup is there: something removed it, so a change never starts it
        # again from nothing
        if os.path.exists(f"{path}.1"):
            raise SettingsEmptied("the settings file is missing (its last copy is settings.json.1); nothing was changed") from None
        return {}
    except (OSError, ValueError) as e:
        raise SettingsEmptied(f"the settings file can't be read now ({e}); nothing was changed") from None
    if not isinstance(d, dict):
        raise SettingsEmptied("the settings file isn't a settings file now; nothing was changed")
    return d


def back_up(path):
    """Keeps `path` as path.1, the older ones moved down to .5 (the oldest goes)."""
    if not os.path.exists(path):
        return
    try:
        os.remove(f"{path}.{BACKUPS}")
    except FileNotFoundError:
        pass
    for i in range(BACKUPS - 1, 0, -1):
        if os.path.exists(f"{path}.{i}"):
            os.replace(f"{path}.{i}", f"{path}.{i + 1}")
    shutil.copy2(path, f"{path}.1")


def write(path, d, reset=False, tmp="triage-tmp"):
    """Writes the settings file whole and atomically, as the service does, the one before kept as .1. Refuses the real
    file from a throwaway herdr-task, and an emptied file unless `reset` (the person's own action)."""
    if throwaway() and os.path.realpath(path) in real_files():
        raise SettingsEmptied("a throwaway herdr-task may not write the real settings file")
    before = None
    try:
        with open(path) as f:
            before = json.load(f)
    except (OSError, ValueError):
        pass
    if not reset and emptied(before, d):
        raise SettingsEmptied("that would empty the settings file; a reset is the person's own action")
    d["version"] = 1
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    back_up(path)
    t = f"{path}.{tmp}"
    with open(t, "w") as f:
        f.write(json.dumps(d, indent=2) + "\n")
    os.replace(t, path)
