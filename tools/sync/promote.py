"""Stable moves up by promote, and goes back (docs/specs/channels.md, "Phase 2, part 1"; dmalis/shepherdr#848).

- **The developer's yes** (`allow-stable`): one use, for one run, written only from a terminal of the developer's own
  (shepherdr_task/caller.py's process ancestry, which fails closed). It names what Stable may take: an Insiders install
  tag, main's tip as it is now (the yes keeps its commit), or `back`. A run takes it as it pins its candidate; the same
  run may take it again on a resume, no other run.
- **Promote** (`promote <insiders-tag>`): in place of `settle` for a run that moves Stable up. It pins the tag's exact
  commit, never main's tip, after its gates: the developer's yes for that tag, the hours Insiders ran that commit
  healthily (`channels.promote_hours`, 48 unless set) and, with `channels.promote_e2e` on, an end-to-end run on that
  commit whose every setup passed. The rest is Stable's install step as for any install: install, health (its own
  `ours-*` tag), rollback to the baseline on a failed health, finish.
- **Back** (`back`): Stable goes back to the install it ran before its last promote, by `recover`'s steps with the
  rollback's fenced down steps, so the task records written meanwhile are kept in the older layout.
- **Stable's settle** of main's tip, once Insiders is installed on this home, takes the developer's yes naming main
  (`allow-stable main`): the commit it names is the one installed.

Every promote and back is kept in Stable's state (`promotions`), never removed."""
import json
import os
import pwd
import re
import time

from . import proof, release, state
from .release import git, is_ancestor, rev
from .state import Refused

PATH = "promote"            # a run's path (st["run"]["path"]): Stable moves up to an Insiders tag
BACK = "back"               # a run's path: Stable goes back to the install before its last promote
YES = "stable_yes"          # the developer's yes, in Stable's state: {what, tag, sha, at, used}
WANTED = "yes_wanted"       # the held run's request for it, shown as a card: {rev, tag, sha, run, status, brings, gates}
CARD_KEY = "channels.promote_card"
BRINGS_MAX = 30             # the merged PRs a card lists
TAG = re.compile(r"^insiders-(\d+\.\d+\.\d+)-(\d+)$")
HOURS_KEY, E2E_KEY = "channels.promote_hours", "channels.promote_e2e"
BACK_STEP = "the developer took Stable back"
REACHED = "reached the developer's"    # test/e2e/setups.py ENDS: a setup that ends at the developer's step, by design
E2E_SETUPS = os.path.join("test", "e2e", "setups.py")


# --- the developer's yes ---

def real_home():
    """The account's home from the password database, never $HOME (a test's or an agent's)."""
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return os.path.expanduser("~")


def tasks_module(name):
    state.layout()      # puts this checkout's mods/tasks/bin first on sys.path
    import importlib
    return importlib.import_module(f"shepherdr_task.{name}")


def insiders_here(p):
    """Whether Shepherdr Insiders is installed on this home: its root's marker names it."""
    L = state.layout()
    return L.marker(L.channel_root("insiders", p.home)) == "insiders"


def resolve(repo, what, sha=None):
    """{what, tag, sha} for a yes or a promote: an Insiders tag on the fork whose commit is on main, `main` at the
    exact commit the developer names (never main's moving tip), or `back`. Refused in words, nothing written."""
    if what == "back":
        return {"what": "back", "tag": None, "sha": None}
    if what == "main":
        tip = release.fetch_main(repo)
        full = rev(repo, f"{sha}^{{commit}}") if re.fullmatch(r"[0-9a-f]{7,40}", sha or "") else None
        if not full:
            raise Refused("main's yes names the exact commit Stable takes: --sha <commit on main>", outcome="stop")
        if not is_ancestor(repo, full, tip):
            raise Refused(f"{sha} isn't on main", outcome="stop")
        return {"what": "main", "tag": None, "sha": full}
    if not TAG.match(what or ""):
        raise Refused(f"{what!r} isn't an Insiders install tag (insiders-<version>-<n>), main or back", outcome="stop")
    tip = release.fetch_main(repo)
    ok, _, _ = git(repo, "fetch", "--no-tags", "origin", f"+refs/tags/{what}:refs/tags/{what}", timeout=600)
    sha = rev(repo, f"refs/tags/{what}") if ok else None
    if not sha:
        raise Refused(f"the tag {what} isn't on the fork", outcome="stop")
    if not is_ancestor(repo, sha, tip):
        raise Refused(f"the tag {what} names a commit that isn't on main", outcome="stop")
    return {"what": "promote", "tag": what, "sha": sha}


def allow(p, repo, what, env=None, procs=None, live=None, run=None, sha=None):
    """`allow-stable <insiders-tag|main|back>`: the developer's yes for one run, from a terminal of their own. Refused
    for an agent, herdr-core or a caller that can't be told (fails closed); it replaces an earlier unused yes. Main's
    is the early exception, one run and one commit: it names both (`--run`, `--sha`), and only that run takes it."""
    if p.channel:
        raise Refused("the developer's yes is Stable's: run it without --channel", outcome="stop")
    if what == "main" and not run:
        raise Refused("main's yes is for one run: --run <the held run's key> --sha <the commit>", outcome="stop")
    caller = tasks_module("caller")
    if live is None:
        live = os.path.realpath(p.home) == os.path.realpath(real_home())
    why = caller.agent_caller(env, procs, live)
    if why:
        raise Refused("only the developer can let Stable move, from a terminal of their own outside Herdr (a plain "
                      f"terminal or ssh): {why}. Nothing was changed.", outcome="stop", kind="permission")
    yes = dict(resolve(repo, what, sha), at=state.stamp(), used=None, run=run or None)
    with state.locked(p) as st:
        st[YES] = yes
    said = {"promote": f"Stable may move up to {yes['tag']}",
            "main": f"Stable's run {run} may take main at {str(yes['sha'])[:12]}",
            "back": "Stable may go back to the install before its last move up"}[yes["what"]]
    return {"yes": yes, "says": said + (": that run only." if yes["run"] else ": one run, the next that asks.")}


def card_on(settings_path=None):
    """Approve Stable from a card (`channels.promote_card`, default on) as the effective-settings module reads it. A
    settings file that can't be read is off: nothing is shown or taken on defaults."""
    eff = tasks_module("effective_settings")
    e = eff.effective(eff.read(settings_path), eff.Everywhere(), CARD_KEY)
    return e.value is True


def service_pid(p):
    """The running service's pid, from the run file its own folder keeps (service.json), or None."""
    try:
        folder = tasks_module("layout").where(p.home).path("service")
        with open(os.path.join(folder, "service.json"), encoding="utf-8") as f:
            pid = (json.load(f) or {}).get("pid")
    except (OSError, ValueError, AttributeError, KeyError):
        return None
    return pid if isinstance(pid, int) and pid > 1 else None


def brings(repo, base, sha):
    """The merged pull requests between Stable's commit and the tag's, newest first: [{"n", "title"}], at most
    BRINGS_MAX. A commit without (#n) in its subject is a line without a number."""
    if not state.SHA.match(base or ""):
        return []
    ok, out, _ = git(repo, "log", "--first-parent", f"-{BRINGS_MAX}", "--format=%s", f"{base}..{sha}")
    rows = []
    for line in (out or "").splitlines() if ok else []:
        m = re.search(r"\(#(\d+)\)\s*$", line)
        rows.append({"n": int(m.group(1)) if m else None, "title": (line[:m.start()] if m else line).strip()[:140]})
    return rows


def want_yes(p, run, folder, repo, tag, sha, base, found, settings_path=None):
    """The held run's request for the developer's yes, kept in its own lock block (the refusal after it writes
    nothing). One request per run, tag and commit: asked again, the same request keeps its revision and its status
    (a declined one stays declined). Nothing when the card's switch is off."""
    if not card_on(settings_path):
        return None
    import secrets
    with state.locked(p) as st:
        cur = st.get(WANTED)
        if isinstance(cur, dict) and (cur.get("tag"), cur.get("sha"), (cur.get("run") or {}).get("key"),
                                      (cur.get("run") or {}).get("folder")) == (tag, sha, run, folder):
            return dict(cur)
        st[WANTED] = {"rev": secrets.token_hex(8), "tag": tag, "sha": sha, "run": {"key": run, "folder": folder},
                      "status": "open", "at": state.stamp(), "brings": brings(repo, base, sha), "gates": found}
        return dict(st[WANTED])


def waiting(st, req):
    """Whether the request's run still waits for the yes: it holds Stable's install lease (between promote's refusal
    and its hold), or it was the last run and ended held (finish lets the lease go, but the hold stays: that is the
    durable wait the card answers). Another run's lease, or a later run, ends the request. service/stable-card.ts
    cardOf reads the same two lines to show the card."""
    run = req.get("run") or {}
    lease = st.get("lease") or {}
    if lease:
        return (lease.get("run"), lease.get("folder")) == (run.get("key"), run.get("folder"))
    last = st.get("run") or {}
    return last.get("key") == run.get("key") and bool(last.get("held"))


def approve_card(p, repo, rev, answer="approve", env=None, procs=None, live=None, service_pid=None,
                 settings_path=None):
    """The card's answer: `approve` writes the developer's yes for that request's tag and run, `later` declines the
    request. It takes the answer only from Shepherdr's running service (caller.served_by: its chain holds the pid its
    run file names, no agent between), which itself takes the tap only through the tailnet door, opened by tailscaled.
    One request, one answer: an answered request, another revision, a run that no longer holds the lease or a tag that
    moved is refused. Every refusal writes nothing and says the terminal command (docs/specs/channels.md, "The yes
    from a card")."""
    if p.channel:
        raise Refused("the developer's yes is Stable's: run it without --channel", outcome="stop")
    st0 = state.load(p)
    want = st0.get(WANTED) if isinstance(st0.get(WANTED), dict) else {}
    cmd = f"tools/pipeline allow-stable {want.get('tag') or '<insiders-tag>'}"

    def no(why):
        return Refused(f"{why}. The yes from a terminal of the developer's own outside Herdr still works: `{cmd}`. "
                       "Nothing was changed.", outcome="stop", kind="permission")
    if not card_on(settings_path):
        raise no("Approve from a card is off (channels.promote_card), or the settings can't be read")
    if answer not in ("approve", "later", "started"):
        raise Refused("an answer is approve, later or started", outcome="stop")
    caller = tasks_module("caller")
    if live is None:
        live = os.path.realpath(p.home) == os.path.realpath(real_home())
    why = caller.served_by(service_pid, env, procs, live)
    if why:
        raise no(f"only the developer's tap on the card can say yes this way, and {why}")
    with state.locked(p) as st:
        cur = st.get(WANTED)
        if not isinstance(cur, dict) or cur.get("rev") != rev:
            raise no("no such request: it is another, or gone")
        run = cur.get("run") or {}
        # the service's start of the held run failed after the yes was saved: the same approve again starts it, with
        # the same yes (nothing new is written), until the start is told done
        again = cur.get("status") == "approved" and not cur.get("started") and answer in ("approve", "started")
        if cur.get("status") != "open" and not again:
            raise Refused(f"that request was already answered ({cur.get('status')}). Nothing was changed.", outcome="stop",
                          kind="permission")
        if not waiting(st, cur):
            raise Refused(f"run {run.get('key')} no longer waits for Stable's yes, so its request is no longer open. "
                          f"The terminal yes still works: `{cmd}`. Nothing was changed.", outcome="stop", kind="permission")
        if again:
            y = st.get(YES) if isinstance(st.get(YES), dict) else {}
            if (y.get("tag"), y.get("sha"), y.get("run"), y.get("used")) != (cur.get("tag"), cur.get("sha"), run.get("key"), None):
                raise Refused("that yes was already used or replaced. Nothing was changed.", outcome="stop", kind="permission")
            if answer == "started":
                cur["started"] = state.stamp()
                return {"answer": "started", "says": "The held run was started."}
            return {"yes": dict(y), "says": f"Stable may move up to {cur['tag']}: run {run.get('key')} only."}
        if answer == "started":
            raise Refused("nothing was approved yet. Nothing was changed.", outcome="stop", kind="permission")
        if answer == "later":
            cur["status"] = "declined"
            return {"answer": "later", "says": "Stable stays where it is; the run stays held."}
        yes = resolve(repo, cur["tag"])
        if yes["sha"] != cur.get("sha"):
            raise Refused(f"{cur['tag']} no longer names the commit the card showed. Nothing was changed.",
                          outcome="stop", kind="permission")
        st[YES] = dict(yes, at=state.stamp(), used=None, run=run.get("key"))
        cur["status"] = "approved"
        return {"yes": dict(st[YES]), "says": f"Stable may move up to {cur['tag']}: run {run.get('key')} only."}


def take_yes(st, what, sha, run, tag=None):
    """The developer's yes for this run, marked used by it, or None. One use: a yes another run used is gone; the same
    run takes its own again (a resume). A promote's yes names its tag: two tags on one commit never share it."""
    y = st.get(YES)
    if not isinstance(y, dict) or y.get("what") != what or (sha and y.get("sha") != sha):
        return None
    if tag and y.get("tag") and y["tag"] != tag:
        return None
    if y.get("run") and y["run"] != run:           # a yes that names its run is that run's only
        return None
    used = y.get("used")
    if used and used.get("run") != run:
        return None
    if not used:
        y["used"] = {"run": run, "at": state.stamp()}
    return dict(y)


def has_yes(st, what, sha, run, tag=None):
    """Whether take_yes would give this run its yes, without marking it used."""
    return take_yes(json.loads(json.dumps(st)), what, sha, run, tag) is not None


def no_yes(what, words, run=None, sha=None):
    """Held for the developer: the exact command they run, in a terminal of their own (never an agent's). Main's names
    the run and the commit."""
    cmd = f"tools/pipeline allow-stable {what}" + (f" --run {run} --sha {sha[:12] if sha else '<commit>'}"
                                                  if what == "main" else "")
    return Refused(f"{words} waits for the developer's yes for this one run: they run `{cmd}` from a checkout of main, "
                   "in a terminal of their own outside Herdr, then the run is started again", outcome="held",
                   kind="permission", gate="developer-yes", allow=what)


def install_yes(p, st, run, sha):
    """Right before Stable's install begins (install.install, under its lock): the developer's yes for this exact
    run and commit. A promote always needs it, an install of main once Insiders is here. A run that adopted another's
    settled candidate takes a fresh yes of its own; the one its owner took is never reused. Refused held, nothing
    moved (the lock discards the mark)."""
    from . import install
    if p.channel:
        return
    r = st.get("run") or {}
    if r.get("path") == PATH:
        what, name, words = "promote", r.get("tag") or sha[:12], f"Moving Stable up to {r.get('tag') or sha[:12]}"
    elif r.get("path") == install.OURS and insiders_here(p):
        what, name, words = "main", "main", f"Installing main ({sha[:12]}) on Stable"
    else:
        return
    if not take_yes(st, what, sha, run, r.get("tag") if what == "promote" else None):
        raise no_yes(name, words, run, sha)


def forward(repo, base, sha, name):
    """Stable moves up only: the commit it runs now is an ancestor of the target. A move down would skip the fenced
    down steps that keep the task records readable by the older code: that is a back. Refused held, nothing written."""
    if base and base != sha and not is_ancestor(repo, base, sha):
        raise Refused(f"{name} isn't ahead of what Stable runs ({base[:12]}): installing it would go back without the "
                      "steps that keep the task records; Stable goes back only by a back run (--back)", outcome="held",
                      kind="gate", gate="promote-forward")


# --- the gates ---

def gate_settings(settings_path=None):
    """{key: (value, source)} of the two gates, as the effective-settings module reads them (Everywhere's or the
    default). A file that can't be trusted gives no value: the promote is held, never passed on defaults."""
    eff = tasks_module("effective_settings")
    r = eff.read(settings_path)
    out = {}
    for key in (HOURS_KEY, E2E_KEY):
        e = eff.effective(r, eff.Everywhere(), key)
        out[key] = (e.value, e.source)
    return out


def source_words(source):
    return {"default": "the default", "everywhere": "set Everywhere"}.get(source, source)


def healthy_hours(home, sha, now=None):
    """(hours Insiders ran that commit healthily, or None, why not). From its healthy install in Insiders' own record
    to the next install begun there (a newer merge starts the hours again), or now while it still runs it. A commit
    Insiders quarantined, or an Insiders whose last rollback broke, has none."""
    now = time.time() if now is None else now
    pi = state.Paths(home, channel="insiders")
    st = state.load(pi)
    if st.get("phase") == "broken":
        return None, "Insiders' last rollback broke"
    q = state.quarantined(st, sha)
    if q:
        return None, f"it failed in Insiders (at {q.get('step') or 'health'})"
    mine = [i for i in st.get("installs") or [] if i.get("sha") == sha and i.get("at")]
    if not mine:
        return None, "Insiders has no healthy install of it"
    start = state.parse_stamp(mine[0]["at"])
    later = [i.get("at") for i in st.get("installs") or [] if i.get("sha") != sha and i.get("at")]
    later += [q.get("at") for q in st.get("quarantine") or [] if q.get("sha") != sha and q.get("at")]
    ins = st.get("install") or {}
    if ins.get("sha") and ins.get("sha") != sha and ins.get("at"):
        later.append(ins["at"])
    ends = [state.parse_stamp(a) for a in later if state.parse_stamp(a) > start]
    end = min(ends) if ends else now
    return max(0.0, (end - start) / 3600), None


def setup_names(repo, sha=None):
    """The end-to-end runner's setups (test/e2e/setups.py's SETUPS), by name: the tag's commit's own when it has the
    runner, else this checkout's (the pipeline's own code)."""
    ok, text, _ = git(repo, "show", f"{sha}:{E2E_SETUPS}") if sha else (False, "", "")
    if not ok:
        own = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        try:
            with open(os.path.join(own, E2E_SETUPS), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            return []
    body = text.split("\nSETUPS = [", 1)[1] if "\nSETUPS = [" in text else ""
    return re.findall(r'^\s*\{"name": "([a-z0-9-]+)"', body, re.M)


def e2e_problem(folder, sha, names):
    """None when the end-to-end run in `folder` (its report.json) tested that commit, with nothing uncommitted, and
    every setup the runner has passed or ended at the developer's step as it is meant to; else why not. A setup not
    run, UNPROVEN, stopped on a prompt or failed is no pass."""
    if not folder:
        return "no end-to-end run was named (--e2e <its out folder>)"
    path = folder if folder.endswith(".json") else os.path.join(folder, "report.json")
    try:
        with open(path, encoding="utf-8") as f:
            rep = json.load(f)
    except (OSError, ValueError):
        return "the end-to-end run's report can't be read"
    source = str(rep.get("source") or "")
    if not source or not sha.startswith(source.split(",")[0].strip() or "-"):
        return "the end-to-end run tested another commit"
    if "not committed" in source:
        return "the end-to-end run tested a tree with changes not committed"
    got = {s.get("setup"): (s.get("result") or {}) for s in rep.get("setups") or [] if isinstance(s, dict)}
    if not names:
        return "the runner's setups can't be read"
    bad = []
    for n in names:
        r = got.get(n)
        ok = bool(r) and (r.get("pass") is True or (r.get("pass") is None and str(r.get("why") or "").startswith(REACHED)))
        if not ok:
            bad.append(n)
    if bad:
        return f"the end-to-end run didn't pass {', '.join(bad)}"
    return None


def gates(p, repo, sha, e2e=None, settings_path=None, now=None):
    """(what each gate found, [why not, for each gate that holds]). Read-only."""
    s = gate_settings(settings_path)
    hours_v, hours_src = s[HOURS_KEY]
    e2e_v, e2e_src = s[E2E_KEY]
    found, holds = {}, []
    if hours_v is None or e2e_v is None:
        return found, ["the settings file can't be read, so the gates can't be: nothing moves on defaults"]
    had, why = healthy_hours(p.home, sha, now)
    found["hours"] = {"need": hours_v, "source": hours_src, "ran": None if had is None else round(had, 2)}
    if had is None:
        holds.append(f"Insiders' healthy hours: {why}")
    elif had < hours_v:
        holds.append(f"Insiders ran it healthily {had:.1f} hours of the {hours_v:g} that Moving Stable up asks "
                     f"({HOURS_KEY}, {source_words(hours_src)})")
    found["e2e"] = {"need": e2e_v, "source": e2e_src}
    if e2e_v:
        problem = e2e_problem(e2e, sha, setup_names(repo, sha))
        found["e2e"]["report"] = None if problem else e2e
        if problem:
            holds.append(f"{problem} ({E2E_KEY}, {source_words(e2e_src)})")
    return found, holds


# --- promote: the settle of a run that moves Stable up ---

def promote(p, run, folder, repo, tag, e2e=None, settings_path=None, now=None):
    """Pins the Insiders tag's commit as this run's candidate (phase settled, path promote) once its gates hold and
    the developer's yes for it is taken. `nothing` when Stable runs it already. Nothing is written when refused."""
    from . import install
    if p.channel:
        raise Refused("promote moves Stable: run it without --channel", outcome="stop")
    target = resolve(repo, tag)
    sha = target["sha"]
    with state.locked(p) as st:
        state.owns_lease(st, run, folder)
        phase = st.get("phase")
        if phase in state.MOVING:
            raise Refused(f"the phase is {phase}: finish that first (preflight says where to resume)", outcome="stop")
        base = dict(st.get("baseline") or {})
        bad = state.quarantined(st, sha)
    if not state.SHA.match(base.get("sha") or ""):
        raise Refused("there is no baseline yet: run baseline first", outcome="stop")
    out = {"tag": tag, "candidate": None, "baseline": base["sha"], "rehearse": False}
    if base["sha"] == sha:
        return dict(out, path="nothing", why=f"Stable runs {tag} already")
    if bad:
        raise Refused(f"{tag} is quarantined on Stable (it failed at {bad.get('step')})", outcome="held",
                      kind="gate", gate="promote-quarantine")
    forward(repo, base["sha"], sha, tag)
    found, holds = gates(p, repo, sha, e2e, settings_path, now)
    if holds:
        raise Refused(f"{tag} can't move Stable up yet: " + "; ".join(holds), outcome="held", kind="gate",
                      gate="promote-gates", gates=found)
    # the proven rollback, run here on a scratch root (proof.py), never an Assistant's checklist: after the tag's own
    # writes, the down steps to Stable's install keep every task for Stable's own reader
    try:
        found["rollback"] = dict(proof.down_proof(repo, sha, base["sha"]), ok=True, to=base["sha"])
    except proof.Failed as e:
        found["rollback"] = {"ok": False, "to": base["sha"], "step": e.step, "why": e.why}
        raise Refused(f"{tag} can't move Stable up yet: going back from it to Stable's install isn't proven "
                      f"({e.step}: {e.why})", outcome="held", kind="gate", gate="promote-rollback", gates=found)
    in_main = release.release_in(repo, sha)
    if not in_main:
        raise Refused("no upstream release is an ancestor of the tag's commit", outcome="held", kind="pipeline")
    start = rev(repo, "HEAD")
    with state.locked(p) as st:
        waiting = not has_yes(st, "promote", sha, run, tag)
    if waiting:         # every gate passed and only the yes is missing: its request, written before the refusal
        want_yes(p, run, folder, repo, tag, sha, base["sha"], found, settings_path)
    with state.locked(p) as st:
        state.owns_lease(st, run, folder)
        if st.get("phase") != phase or (st.get("baseline") or {}).get("sha") != base["sha"]:
            raise Refused("the state moved meanwhile: promote again", outcome="stop")
        yes = take_yes(st, "promote", sha, run, tag)
        if not yes:
            raise no_yes(tag, f"Moving Stable up to {tag}")
        r = st.get("run") if (st.get("run") or {}).get("key") == run else {}
        st["run"] = {"key": run, "folder": folder, "path": PATH, "start": (r or {}).get("start") or start,
                     "at": state.stamp(), "tag": tag}
        state.set_phase(st, "settled")
        st["run"]["settled_from"] = phase
        st["main"], st["in_main"] = sha, in_main
        st["release"], st["candidate"], st["sync"] = dict(in_main), sha, None
        promos = [x for x in st.get("promotions") or [] if not (x.get("run") == run and x.get("sha") == sha)]
        st["promotions"] = promos[-(state.KEEP - 1):] + [
            {"tag": tag, "sha": sha, "run": run, "at": state.stamp(), "yes": yes, "gates": found,
             "from": {k: base.get(k) for k in ("sha", "version", "tag")}, "outcome": None}]
        out["rehearse"] = not state.rehearsal_passed(st, install.pipeline_hash(repo, sha))
    return dict(out, path=PATH, candidate=sha, release=in_main, gates=found)


def promoted(st, sha, outcome, **more):
    """The last promote of that commit, its outcome set (installed, rolled-back)."""
    for x in reversed(st.get("promotions") or []):
        if x.get("sha") == sha:
            x["outcome"] = outcome
            x.update(more)
            return


def main_yes(p, st, run, tip, repo, pin=None):
    """Stable's settle of main once Insiders is installed here: the commit the developer's yes names, taken for this
    run (an ancestor of main's tip), or Refused held for their yes. None when Insiders isn't installed here. A run
    pinned to a commit (`--sha`, its brief's) takes only a yes that names that commit.

    The hold names the commit this run would install: its pin, else main's tip as this settle read it. Never the
    state's `candidate`, which is the last run's and outlives it (feedback 903fe7bdef)."""
    if p.channel or not insiders_here(p):
        return None
    want = pin or tip
    y = st.get(YES) if isinstance(st.get(YES), dict) else {}
    if (y.get("what") != "main" or y.get("run") != run or (y.get("used") and y["used"].get("run") != run)
            or (pin and y.get("sha") != pin)):
        raise no_yes("main", "Installing main on Stable", run, want)
    if not state.SHA.match(y.get("sha") or "") or not is_ancestor(repo, y["sha"], tip):
        raise Refused("the developer's yes names a commit that isn't on main", outcome="held", kind="permission",
                      gate="developer-yes", allow="main")
    forward(repo, (st.get("baseline") or {}).get("sha"), y["sha"], f"main as the developer's yes named it ({y['sha'][:12]})")
    return y["sha"]


# --- back: Stable to the install before its last promote ---

def last_promote(st):
    """The last promote that installed and that Stable still runs, or None."""
    base = (st.get("baseline") or {}).get("sha")
    for x in reversed(st.get("promotions") or []):
        if x.get("outcome") == "installed" and not x.get("back"):
            return x if x.get("sha") == base else None
    return None


def back(p, run, folder, repo, live=True, hostname=None, env=None):
    """`back`: with the developer's yes, Stable returns to the install it ran before its last promote, by recover's
    steps with the rollback's fenced down steps (records kept in the older layout), health on it. The tag it left is
    quarantined on Stable; the promote's record stays, marked back."""
    from . import install
    if p.channel:
        raise Refused("back moves Stable: run it without --channel", outcome="stop")
    with state.locked(p) as st:
        rb = st.get("rollback") or {}
        resumed = st.get("phase") == "rolling-back" and rb.get("back")
    if not resumed:
        with state.locked(p) as st:
            if st.get("lease"):
                state.owns_lease(st, run, folder)
            last = last_promote(st)
            if not last:
                raise Refused("Stable runs no install it moved up to, so there is nothing to go back from; nothing "
                              "moved", outcome="stop", gate="back")
            to = last.get("from") or {}
            if not state.SHA.match(to.get("sha") or ""):
                raise Refused("the install before the last move up isn't recorded; nothing moved", outcome="stop")
            if not take_yes(st, "back", None, run):
                raise no_yes("back", "Taking Stable back")
            r = st.get("run") if (st.get("run") or {}).get("key") == run else {}
            st["run"] = {"key": run, "folder": folder, "path": BACK, "start": (r or {}).get("start") or rev(repo, "HEAD"),
                         "at": state.stamp(), "from_tag": last.get("tag"), "to": to}
        point = {"sha": to["sha"], "version": to.get("version"), "tag": to.get("tag")}
    else:
        point = None
    out = install.recover(p, run, folder, live=live, hostname=hostname, env=env, point=point, step=BACK_STEP)
    with state.locked(p) as st:
        left = out.get("quarantined")
        for x in reversed(st.get("promotions") or []):
            if x.get("sha") == left and not x.get("back"):
                x["back"] = {"run": run, "at": state.stamp(), "to": out.get("baseline")}
                break
    return out


def back_words(snap):
    """A back in the developer's words: where Stable is now, and the tag it left."""
    r = snap.get("run") or {}
    to = r.get("to") or {}
    now_on = to.get("tag") or to.get("version") or "its install before the move up"
    return f"Stable is back on {now_on}, as the developer asked; {r.get('from_tag') or 'the tag it left'} won't be moved up to again."
