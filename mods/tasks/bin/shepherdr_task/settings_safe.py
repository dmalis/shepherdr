"""The settings file's one safe write from shepherdr-task (dmalis/shepherdr, "Settings wipe: find, prevent"; the service's
twin is service/settings-safe.ts, which says the same rules).

- A file read for a change is read strictly: none is {}, an unreadable one refuses (read_settings' {} for "can't
  read it" once wrote a whole file with everything else gone).
- Never a wiped file (wiped()): one that lost more than one entry (a repo's, a space's, a machine's or an Everywhere
  section: a whole top-level section with them), or one emptied that held more than one row, unless the person's own
  action asked for a reset; never over a file that can't be read now.
- The file before is kept, the last five as settings.json.1 (newest) to .5.
- A throwaway shepherdr-task (a test's: its own task store or data folder, or SHEPHERDR_TASK_THROWAWAY) is refused the real
  file."""
import hashlib
import json
import os
import pwd
import shutil

from . import durable

BACKUPS = 5
MARKS = {"version", "pushed_from", "here", "revision"}   # revision: authority.py's counter


class SettingsEmptied(Exception):
    pass


class Stale(Exception):
    """A write that must find the file as it expects found it changed (write_checked, authority.save's check): its
    words are the developer's; nothing was written."""


def _filled(v):
    if isinstance(v, dict):
        return any(_filled(x) for x in v.values())
    if isinstance(v, list):
        return bool(v)
    return v is not None


def holds(d):
    """Whether a settings file holds any setting at all (Everywhere's, a machine's, a space's or a repo's)."""
    return isinstance(d, dict) and any(k not in MARKS and _filled(v) for k, v in d.items())


def entries(d):
    """The file's entries that hold something, "<section>/<key>": each repo, space, machine and Everywhere section."""
    if not isinstance(d, dict):
        return []
    out = []
    for k, v in d.items():
        if k in MARKS or not _filled(v):
            continue
        out += [f"{k}/{i}" for i, x in v.items() if _filled(x)] if isinstance(v, dict) else [k]
    return out


def _rows(v):
    """A Settings row: an agent pick ({agent, model, ...}) is one, else each value."""
    if isinstance(v, dict):
        return (1 if _filled(v) else 0) if "agent" in v else sum(_rows(x) for x in v.values())
    return 1 if _filled(v) else 0


def lost(before, after):
    """The entries `before` held that `after` lost whole."""
    now = set(entries(after))
    return [e for e in entries(before) if e not in now]


def _at(d, entry):
    sec, _, key = entry.partition("/")
    v = d.get(sec) if isinstance(d, dict) else None
    return (v.get(key) if isinstance(v, dict) else None) if key else v


def wiped(before, after, allow=()):
    """`after` is `before` wiped: more than one entry lost whole (two repos, a section of several), one of several rows
    lost whole at once, or emptied when it held more than one row. `allow`: the entries the person's own change was in
    (a repo's last row), which may go. One change changes one row, so it never wipes."""
    if not holds(before):
        return False
    gone = [e for e in lost(before, after) if e not in allow]
    if len(gone) > 1 or any(_rows(_at(before, e)) > 1 for e in gone):
        return True
    kept = sum(_rows(_at(before, e)) for e in entries(before) if e not in allow)
    return not holds(after) and kept > 1


def checksum(text):
    """What a checked write leaves beside the file (settings.json.sum): the settings sync trusts a copy that matches it."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stamp(path, text):
    durable.write(f"{path}.sum", checksum(text) + "\n")


def throwaway(env=None):
    """A test's shepherdr-task, never by its session: an installed service keeps a session of its own name."""
    env = os.environ if env is None else env
    return bool(env.get("SHEPHERDR_DATA") or env.get("SHEPHERDR_TASK_STORE") or env.get("SHEPHERDR_TASK_THROWAWAY") == "1")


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


def back_up(path, to=None):
    """Keeps `path` as <to>.1 (to: path itself by default), the older ones moved down to .5 (the oldest goes)."""
    if not os.path.exists(path):
        return
    to = to or path
    try:
        os.remove(f"{to}.{BACKUPS}")
    except FileNotFoundError:
        pass
    for i in range(BACKUPS - 1, 0, -1):
        if os.path.exists(f"{to}.{i}"):
            durable.move(f"{to}.{i}", f"{to}.{i + 1}")
    shutil.copy2(path, f"{to}.1")


def write(path, d, reset=False, allow=(), tmp="triage-tmp", storage=None):
    """Writes the settings file whole and atomically, as the service does, the one before kept as .1, its checksum
    beside it. Refuses the real file from a throwaway shepherdr-task, a write over a file that can't be read now, and a wiped
    file (`allow` as wiped's), unless `reset` (the person's own action). With the authority boundary's switch on, it is
    the boundary's save with no base (authority.py, layer 10b): no authority key moves, and the revision is raised.
    storage: the conversation store's (tests)."""
    from . import authority
    if authority.on(path):
        authority.save(d, None, path=path, reset=reset, allow=allow, writer=tmp, storage=storage)
        return
    # under the file's own lock, as a setting request's Set saves (write_checked): never between its check and its write
    with durable.Lock(f"{path}.lock"):
        write_whole(path, d, reset=reset, allow=allow, tmp=tmp)


def write_checked(path, guard, reset=False, allow=(), trusted=False):
    """write()'s save with the switch off for a write that must find the file as it expects (a setting request's Set:
    person_ask.expected): under the file's own lock (the boundary's, authority.save), guard(the file as it is now)
    returns what to write (applied: its own edits over it), or raises to refuse, nothing written; the file is then
    written whole, confirmed (write_whole), in the same step."""
    with durable.Lock(f"{path}.lock"):
        d = guard(read_strict(path) if os.path.exists(path) else {})
        write_whole(path, d, reset=reset, allow=allow, trusted=trusted, confirmed=True)


def applied(now, base, next):
    """The file as it is now with a writer's own edits: each value where `next` differs from `base`, the copy the writer
    started from, set (or removed) in `now`; everything else as `now` holds it. So a save made from a copy read
    before another writer's change never puts that change back."""
    if not isinstance(base, dict) or not isinstance(next, dict):
        return json.loads(json.dumps(next))
    out = json.loads(json.dumps(now)) if isinstance(now, dict) else {}
    for k in set(base) | set(next):
        if k not in next:
            out.pop(k, None)
        elif k not in base:
            out[k] = json.loads(json.dumps(next[k]))
        elif base[k] != next[k]:
            out[k] = applied(out.get(k), base[k], next[k])
    return out


def write_whole(path, d, reset=False, allow=(), tmp="triage-tmp", trusted=False, confirmed=False):
    """write()'s own save, the file whole: called by write() with the switch off, and by authority.save under its locks
    (test_repo.AuthorityGuard: by nothing else). trusted: its removals come from a copy a checked write left (the
    settings sync, the keeper: service/settings-safe.ts's), so only an unreadable file refuses. confirmed (the
    boundary's): as service/settings-safe.ts writes it (dmalis/shepherdr#599): the checksum first holds the file's sum
    as it is and the new one, then the file, synced, private, through a temp name of its own (never a fenced one),
    then the new sum alone; and a second history, <file>.kept.1 to .5, which no older Shepherdr's write rotates (its
    script rotates .1 to .5 even when the fence then refuses it)."""
    if throwaway() and os.path.realpath(path) in real_files():
        raise SettingsEmptied("a throwaway shepherdr-task may not write the real settings file")
    if not reset and os.path.exists(path):
        try:
            with open(path) as f:
                before = json.load(f)
        except (OSError, ValueError):
            raise SettingsEmptied("the settings file can't be read now; nothing was changed") from None
        if not trusted and wiped(before, d, allow):
            gone = [e for e in lost(before, d) if e not in allow]
            raise SettingsEmptied(f"that would drop {', '.join(gone) if gone else 'every setting'} from the settings file; "
                                  "a reset is the person's own action")
    d["version"] = 1
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    back_up(path)
    if confirmed:
        back_up(path, f"{path}.kept")
        text = json.dumps(d, indent=2) + "\n"
        was = ""
        try:
            with open(path) as f:
                now = f.read()
            with open(f"{path}.sum") as f:
                if checksum(now) in [x.strip() for x in f.read().splitlines()]:
                    was = checksum(now)
        except OSError:
            pass
        durable.write(f"{path}.sum", "".join(x + "\n" for x in (was, checksum(text)) if x), sync=True, private=True)
        durable.write(path, text, sync=True, private=True)
        try:
            durable.write(f"{path}.sum", checksum(text) + "\n", sync=True, private=True)
        except OSError:
            pass   # the checksum keeps the sum before too: the file is still vouched for
        return
    t = f"{path}.{tmp}"
    text = json.dumps(d, indent=2) + "\n"
    with open(t, "w") as f:
        f.write(text)
    durable.move(t, path)   # its own temp name (`tmp`): the service's write uses another
    stamp(path, text)
