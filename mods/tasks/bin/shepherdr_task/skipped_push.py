"""dmalis/shepherdr#730: a base commit whose push GitHub didn't run checks on, by the repo's own paths-ignore.

A docs-only merge to main (check.yml's `push: paths-ignore: ['**/*.md', 'docs/**']`) leaves main's newest commit with
no Check at all. main_breaks.judge then lets the commit before decide, as it does past a [skip ci] commit, but only when
this module says so for sure:
- every file the commit changes against its first parent (local git, never guessed; an empty change never counts)
- matches the `paths-ignore` of a workflow's `on: push:` trigger for that branch, read from `.github/workflows` at that
  very commit.
Anything it can't read for sure (a commit not here even after one fetch, a `paths:` filter, `branches-ignore`, a glob
it doesn't know, a negation) says no: the commit decides itself, the safe side. Patterns are GitHub's filter globs
(fork/sync/gate.py reads check.yml the same way for the install's verdict).
"""

import os
import re

from .base import git

WORKFLOWS = ".github/workflows"


def skipped(folder, base, oid, fetched=None):
    """Whether a push of commit oid to branch base ran no workflow that a paths-ignore leaves out (True only when sure).
    fetched: a one-item list shared within one read, so a missing commit costs at most one fetch."""
    try:
        return _skipped(folder, base, oid, fetched)
    except Exception:  # noqa: BLE001: what can't be read never passes a commit over
        return False


def _skipped(folder, base, oid, fetched):
    if not folder or not oid or not os.path.isdir(folder):
        return False
    if not _here(folder, oid):
        if fetched is None or fetched:
            return False
        fetched.append(True)
        git(folder, "fetch", "-q", "--no-tags", "origin", f"refs/heads/{base}")
        if not _here(folder, oid):
            return False
    ok, out, _ = git(folder, "diff", "--name-only", "--no-renames", f"{oid}^1", oid)
    files = [f for f in out.splitlines() if f] if ok else []
    if not files:
        return False
    ok, out, _ = git(folder, "ls-tree", "--name-only", f"{oid}:{WORKFLOWS}")
    if not ok:
        return False
    for name in out.splitlines():
        if not name.endswith((".yml", ".yaml")):
            continue
        ok, text, _ = git(folder, "show", f"{oid}:{WORKFLOWS}/{name}")
        pats = push_paths_ignore(text, base) if ok else None
        if pats and all(ignored(f, pats) is True for f in files):
            return True
    return False


def _here(folder, oid):
    return git(folder, "cat-file", "-e", f"{oid}^{{commit}}")[0]


def push_paths_ignore(text, branch):
    """The `paths-ignore` patterns of a workflow's `on: push:` trigger when it runs for pushes to branch; None when
    there are none or they can't be read for sure (no push trigger, a `paths:` or `branches-ignore` filter, branches
    that don't name this one, a shape this doesn't read)."""
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    on = next((i for i, ln in enumerate(lines) if re.match(r"^(?:on|\"on\"|'on'|true):\s*$", ln)), None)
    if on is None:
        return None
    push = None
    for i in range(on + 1, len(lines)):
        ln = lines[i]
        if ln and not ln[0].isspace() and not ln.lstrip().startswith("#"):
            break
        m = re.match(r"^(\s+)push:\s*(.*)$", ln)
        if m:
            push = (i, len(m.group(1)), m.group(2).strip())
            break
    if push is None:
        return None
    i, indent, rest = push
    if rest and not rest.startswith("#"):
        return None
    got, key = {"paths-ignore": [], "branches": None}, None
    for ln in lines[i + 1:]:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if len(ln) - len(ln.lstrip()) <= indent:
            break
        m = re.match(r"^\s+([\w-]+):\s*(.*?)\s*(?:#.*)?$", ln)
        if m and not ln.lstrip().startswith("-"):
            key, val = m.group(1), m.group(2)
            if key not in got:
                return None     # paths, branches-ignore, tags…: not read here
            if key == "branches":
                got["branches"] = []
            if val:
                if not (val.startswith("[") and val.endswith("]")):
                    return None
                got[key] += [unquote(x) for x in val[1:-1].split(",") if x.strip()]
            continue
        m = re.match(r"^\s+-\s*(.+?)\s*(?:#.*)?$", ln)
        if m and key in got and got[key] is not None:
            got[key].append(unquote(m.group(1)))
        else:
            return None
    branches = got["branches"]
    if branches is not None and not any((glob_rx(b) or re.compile(r"(?!)")).match(branch) for b in branches):
        return None
    return got["paths-ignore"] or None


def unquote(s):
    s = s.strip()
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"" else s


def glob_rx(pat):
    """GitHub's filter glob as a regex: `**` crosses folders, `*` and `?` don't. None for what isn't read here (a `!`
    negation, a character class, braces)."""
    if pat.startswith("!") or "[" in pat or "{" in pat:
        return None
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pat.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pat[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pat[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pat[i]), i + 1
    return re.compile("^" + out + "$")


def ignored(path, patterns):
    """Whether a changed path matches the paths-ignore patterns; None when a pattern can't be read."""
    rxs = [glob_rx(p) for p in patterns]
    if any(r is None for r in rxs):
        return None
    return any(r.match(path) for r in rxs)
