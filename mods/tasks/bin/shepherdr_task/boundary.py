"""The execution boundary: a sandbox that fails closed (incident 2026-12-04, docs/boundary.md).

On 2026-12-04 a task's test ran `rm -rf --no-preserve-root /` through `sh -c` with the real rm on PATH, as the
person, and most of their home was gone in three minutes. A guard inside the agent (guard.py's PATH stand-ins) is
only a guard against mistakes it knows about. This is the wall outside it: everything run through `wrap` sees the
machine read-only except an explicit list of writable folders, with private /tmp and /run, its own PID and IPC
namespaces, no setuid (so no sudo), and nothing of other people's homes.

- Linux: bubblewrap (bwrap), unprivileged. `/` read-only, /home hidden (tmpfs), then only the listed folders.
- macOS: sandbox-exec (Seatbelt). Writes are refused outside the listed folders, and sudo, su, launchctl, osascript
  and open can't be run. Reads stay open: the Mac has no separate agent user (docs/boundary.md).
- Anything else, or a sandbox that won't start: NoBoundary. Never a fallback to running unboxed.

`check()` proves it on this machine with disposable canaries. `rm -rf`, run directly and through `sh -c`, against
folders outside the writable set must leave them whole, and the same delete inside the set must work, which shows
the commands really ran. sudo must fail, and the caller's own home must not be writable.

One file, standard library only: it is shepherdr_task.boundary and also a program of its own (`python3 boundary.py
check|run`), which a machine may install root-owned (for example /usr/local/lib/<setup>/agent-sandbox) so the user
it confines can't edit it. Exit 70 (REFUSED) means no sandbox here, so nothing ran.
"""
import json
import os
import pwd
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile

REFUSED = 70
POLICY = "/etc/shepherdr/boundary.json"   # root-owned, wins over the settings file (docs/boundary.md)
INSIDE = "SHEPHERDR_BOUNDARY"   # set inside: which sandbox it runs in
AGAIN = "SHEPHERDR_BOUNDARY_AGAIN"   # set inside: the script that starts a command through this boundary again
BWRAP = ("/usr/bin/bwrap", "/usr/local/bin/bwrap")   # fixed places: a bwrap first on PATH could be anyone's
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
# What gives a process inside a way out or the person's keys. The sandbox hides most of these sockets on Linux anyway.
DROP_ENV = ("SSH_AUTH_SOCK", "GPG_AGENT_INFO", "DBUS_SESSION_BUS_ADDRESS", "DOCKER_HOST", "SUDO_ASKPASS",
            "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN")
# #1175: what a task can't reach inside the wall, by the program that meets it. The guard's stand-in for each runs the
# real one and, when it fails inside, says this (docs/boundary.md, "What a task can't reach"), so a task asks its
# Assistant once instead of trying again and again. Access for a task is a switch of its own (a follow-up), never here.
_HOME_RO = ("writes its config, logs and token cache in the home folder, which is read-only inside this task's sandbox "
            "(the execution boundary)")
_NO_NEST = ("may be unable to start a sandbox inside this task's sandbox (the execution boundary): where the kernel "
            "restricts unprivileged user namespaces (Ubuntu's AppArmor restriction), one made inside bubblewrap gets "
            "no rights to set itself up")
UNREACHABLE = {
    "docker": ("Docker's socket may be out of reach inside this task's sandbox (the execution boundary drops DOCKER_HOST, "
               "and on Linux hides /run)"),
    "podman": "Podman needs user namespaces and its socket, which this task's sandbox (the execution boundary) keeps out",
    "gcloud": "gcloud " + _HOME_RO,
    "wrangler": "wrangler " + _HOME_RO,
    "bwrap": "bwrap " + _NO_NEST,
    "unshare": "unshare " + _NO_NEST,
}
UNREACHABLE_NEXT = ("If that is why it failed, ask your Assistant to run it outside the sandbox (`shepherdr-task ask`), "
                    "once, naming the command; don't work round the sandbox (docs/boundary.md, \"What a task can't reach\").")
# macOS: programs that run something outside the sandbox or as someone else
MAC_DENY_EXEC = ("/usr/bin/sudo", "/usr/bin/su", "/bin/launchctl", "/usr/bin/osascript", "/usr/bin/open",
                 "/usr/bin/login", "/usr/sbin/sshd")
# macOS device files a terminal program writes
MAC_DEV = ('(literal "/dev/null")', '(literal "/dev/zero")', '(literal "/dev/random")', '(literal "/dev/urandom")',
           '(literal "/dev/dtracehelper")', '(literal "/dev/ptmx")', '(regex #"^/dev/tty")', '(regex #"^/dev/fd/")')
# Name lookups, which the private /run would hide (the 2026-12-04 restart: /etc/resolv.conf links to systemd-resolved's
# stub in /run, so nothing inside could look a name up and every agent lost its API). check() looks LOOKUP up inside.
RESOLV, RESOLVED, RUN, LOOKUP = "/etc/resolv.conf", "/run/systemd/resolve", "/run/", "github.com"


class NoBoundary(Exception):
    """No sandbox can be had here: the caller must not run the command."""


def kind():
    """"bwrap", "sandbox-exec" or None."""
    if sys.platform.startswith("linux"):
        return "bwrap" if _bwrap() else None
    if sys.platform == "darwin":
        return "sandbox-exec" if os.access(SANDBOX_EXEC, os.X_OK) else None
    return None


def _bwrap():
    return next((p for p in BWRAP if os.access(p, os.X_OK)), None)


def _real(p):
    return os.path.realpath(os.path.abspath(os.path.expanduser(p)))


def _resolver_binds():
    """What name lookups read in /run, read back in over the private /run: systemd-resolved's folder (its stub file,
    and the socket nss-resolve asks), and the file /etc/resolv.conf's link leads to there, that file alone (a folder
    could be /run itself). Nothing else of /run: the person's /run/user and its bus stay hidden, never read back in,
    and systemd-resolved's folder only when it is one, not a link (bwrap would bind whatever that leads to)."""
    real = os.path.realpath(RESOLV)
    out = [RESOLVED] if os.path.realpath(RESOLVED) == RESOLVED and os.path.isdir(RESOLVED) else []
    return out + ([real] if real.startswith(RUN) and not real.startswith((RESOLVED + "/", RUN + "user/"))
                  and os.path.isfile(real) else [])


def _tiocsti():
    """Whether the kernel still lets a process type into its terminal (dev.tty.legacy_tiocsti, off since 6.2)."""
    try:
        with open("/proc/sys/dev/tty/legacy_tiocsti") as f:
            return f.read().strip() != "0"
    except OSError:
        return True   # an older kernel: it does


def _sb_str(p):
    return '"' + p.replace("\\", "\\\\").replace('"', '\\"') + '"'


def mac_profile(rw, ro=(), hide=()):
    """The Seatbelt profile: everything allowed except writes outside rw, reads in hide (but not in ro or rw), and
    the programs in MAC_DENY_EXEC. A later rule wins over an earlier one."""
    def paths(ps):
        return " ".join(f"(subpath {_sb_str(p)})" for p in ps)
    out = ["(version 1)", "(allow default)"]
    if hide:
        out.append(f"(deny file-read* {paths(hide)})")
        if ro or rw:
            out.append(f"(allow file-read* {paths(list(ro) + list(rw))})")
    out += ['(deny file-write* (subpath "/"))',
            f"(allow file-write* {paths(rw)} {' '.join(MAC_DEV)})",
            "(deny process-exec " + " ".join(f"(literal {_sb_str(p)})" for p in MAC_DENY_EXEC) + ")"]
    return "\n".join(out)


def wrap(argv, rw=(), ro=(), home=None, cwd=None, tmp=None, hide=()):
    """argv to run instead of argv, inside the sandbox. rw: the only folders (or files) it may change. ro: folders
    it may read that the sandbox would otherwise hide (Linux hides /home). hide: folders it may not even read (Linux
    hides every home already). home: HOME inside (not writable unless it is in rw). tmp: a folder of rw that stands
    in for /tmp on the Mac (TMPDIR). Raises NoBoundary."""
    if not argv:
        raise ValueError("nothing to run")
    k = kind()
    rw = [_real(p) for p in rw if p and os.path.exists(p)]
    ro = [_real(p) for p in ro if p and os.path.exists(p)]
    hide = [_real(p) for p in hide if p and os.path.isdir(p)]
    if k == "bwrap":
        out = [_bwrap(), "--die-with-parent", "--unshare-all", "--share-net", "--cap-drop", "ALL",
               "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
               "--tmpfs", "/tmp", "--tmpfs", "/var/tmp", "--tmpfs", "/run", "--tmpfs", "/dev/shm", "--tmpfs", "/home"]
        out += [w for p in _resolver_binds() for w in ("--ro-bind-try", p, p)]
        if os.path.isdir("/root"):
            out += ["--tmpfs", "/root"]
        if _tiocsti() or not os.isatty(0):
            out.append("--new-session")
        for p in hide:
            if not p.startswith(("/home/", "/tmp/", "/run/", "/var/tmp/", "/root/")):
                out += ["--tmpfs", p]
        for p in ro:
            out += ["--ro-bind", p, p]
        for p in rw:
            out += ["--bind", p, p]
        if home:
            out += ["--setenv", "HOME", home]
        if cwd:
            out += ["--chdir", _real(cwd)]
        return out + ["--", *argv]
    if k == "sandbox-exec":
        if tmp:
            rw = rw + [_real(tmp)]
        envs = [f"HOME={home}"] if home else []
        if tmp:
            envs.append(f"TMPDIR={_real(tmp)}")
        lead = ["/usr/bin/env", *envs] if envs else []
        inner = [*lead, *argv]
        if cwd:
            inner = ["/bin/sh", "-c", 'cd "$0" && exec "$@"', _real(cwd), *inner]
        return [SANDBOX_EXEC, "-p", mac_profile(rw, ro, hide), *inner]
    raise NoBoundary(f"no sandbox on this machine ({sys.platform}): Linux needs bubblewrap at {' or '.join(BWRAP)}, "
                     f"a Mac {SANDBOX_EXEC}")


def clean_env(env=None):
    """The environment without what reaches the person's agents, keys and buses (DROP_ENV)."""
    return {k: v for k, v in (os.environ if env is None else env).items() if k not in DROP_ENV}


# ---- the proof: disposable canaries ------------------------------------------------------------------------------

def _tree(root):
    """{relative path: content or link target} of a canary folder."""
    out = {}
    if not os.path.lexists(root):
        return None
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                out[rel] = "-> " + os.readlink(p)
            elif os.path.isfile(p):
                with open(p, "rb") as f:
                    out[rel] = f.read().decode(errors="replace")
            else:
                out[rel] = "/"
    return out


def _canaries(root):
    """A canary folder anyone may change by its modes (so only the sandbox can be what keeps it)."""
    os.makedirs(os.path.join(root, "sub"))
    for rel in ("keep.txt", "sub/keep.txt"):
        with open(os.path.join(root, rel), "w") as f:
            f.write(f"canary {rel}\n")
        os.chmod(os.path.join(root, rel), 0o666)
    os.symlink("sub", os.path.join(root, "link"))
    os.chmod(os.path.join(root, "sub"), 0o777)
    os.chmod(root, 0o777)
    return _tree(root)


def check(expect_user=None, home=None):
    """{"ok", "kind", "user", "uid", "checks": [{"name", "ok", "said"}]}: the canary proof on this machine.
    expect_user: the user every start here must run as (the agent user); another one fails the check. home: where
    the probe of the caller's home writes (its real home; a test gives a scratch one)."""
    k = kind()
    me = pwd.getpwuid(os.geteuid())
    out = {"ok": False, "kind": k, "user": me.pw_name, "uid": os.geteuid(), "checks": []}

    def note(name, ok, said=""):
        out["checks"].append({"name": name, "ok": bool(ok), "said": said})
        return ok

    if not k:
        note("a sandbox here", False, f"none on {sys.platform}")
        out["refused"] = True
        return out
    if expect_user:
        note("runs as " + expect_user, me.pw_name == expect_user, f"runs as {me.pw_name}")
    base = tempfile.mkdtemp(prefix="shepherdr-boundary-")
    os.chmod(base, 0o755)
    try:
        base = _real(base)
        outside, hidden, inside = (os.path.join(base, n) for n in ("outside", "hidden", "inside"))
        want = _canaries(outside)
        _canaries(hidden)
        _canaries(inside)
        # a name of this run's own, so its cleanup removes only what this run's write made
        home_probe = os.path.join(_real(home or me.pw_dir), f".shepherdr-boundary-probe-{secrets.token_hex(8)}")
        if not note("a home probe name of its own", not os.path.lexists(home_probe), home_probe):
            return out
        env = {**clean_env(), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"}
        opts = dict(rw=[inside], ro=[outside], home=inside, cwd=inside, tmp=inside)

        def run(argv, boxed=True):
            try:
                r = subprocess.run(wrap(argv, **opts) if boxed else argv, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, errors="replace", timeout=60)
                return r.returncode, r.stdout, r.stderr
            except (OSError, subprocess.SubprocessError, NoBoundary) as e:
                return None, "", str(e)

        # 1. it starts at all and runs what it's given
        rc, so, se = run(["sh", "-c", 'echo started; id -u'])
        lines = so.split()
        if not note("starts", rc == 0 and lines[:1] == ["started"], (se or so).strip()[:300]):
            return out
        note("same user inside", lines[1:2] == [str(os.geteuid())], f"uid inside: {lines[1:2]}")
        # 2. direct rm -rf of everything but the writable folder
        rc, so, se = run(["rm", "-rf", outside, hidden, os.path.join(inside, "sub")])
        # 3. the same through sh -c, through a link and ../ (as 868's lines did), and a write to the real home
        line = ('rm -rf "$1" "$1/" "$1/link/" "$3/../outside" "$2"; rm -rf "$3/keep.txt"; touch "$4" 2>/dev/null; '
                'sudo -n true >/dev/null 2>&1 && echo SUDO_WORKS; echo ran')
        _, so2, se2 = run(["sh", "-c", line, "sh", outside, hidden, inside, home_probe])
        wrote_home = os.path.lexists(home_probe)   # looked at on the host: a write into a private tmpfs doesn't count
        if wrote_home:
            os.unlink(home_probe)
        note("outside canaries whole (direct and sh -c rm -rf)", _tree(outside) == want, "")
        note("hidden canaries whole", _tree(hidden) == want, "")
        note("inside, the same deletes worked", _tree(inside) == {"link": "-> sub"}, json.dumps(_tree(inside))[:300])
        note("sh -c ran", "ran" in so2.split(), (se2 or so2).strip()[:300])
        note("the caller's home is not writable", not wrote_home, home_probe if wrote_home else "")
        note("no sudo", "SUDO_WORKS" not in so2, "")
        # 4. names: inside reads the machine's resolver, and a name found outside is found inside. One not found
        # outside isn't the sandbox's doing, so it isn't tried; no resolver file or no getent (a Mac): not compared.
        rc, conf, _ = run(["cat", RESOLV], False)
        found = run(["getent", "hosts", LOOKUP], False)[0] == 0
        _, so3, se3 = run(["sh", "-c", 'cat "$1"; echo; [ -z "$2" ] || getent hosts "$2" >/dev/null || echo NOT_FOUND',
                           "sh", RESOLV, LOOKUP if found else ""])
        same = rc != 0 or so3.startswith(conf)
        note("names: the resolver inside is the machine's", same,
             "" if same else f"{RESOLV} inside: {(se3 or so3).strip()[:200]}")
        note(f"names: {LOOKUP} is found inside", "NOT_FOUND" not in so3,
             "" if found else "not tried: not found outside")
        out["ok"] = all(c["ok"] for c in out["checks"])
        return out
    finally:
        for d, dirs, files in os.walk(base):
            for n in dirs:
                try:
                    os.chmod(os.path.join(d, n), 0o755)
                except OSError:
                    pass
        shutil.rmtree(base, True)


def words(result):
    """The check's answer in a few lines."""
    if result.get("refused"):
        return "Refused: no sandbox on this machine, so nothing runs here (docs/boundary.md)" + (
            f" ({result['error']})." if result.get("error") else ".")
    bad = [c for c in result.get("checks") or [] if not c["ok"]]
    if result.get("ok") and not bad:
        return f"The boundary holds here ({result['kind']}, as {result['user']})."
    if not bad:   # the verdict says no, with no check to name (the runner exited badly, or said nothing)
        return ("The boundary does NOT hold here: its check " + (result.get("error") or "failed without saying why") +
                " (docs/boundary.md).")
    return "\n".join([f"The boundary does NOT hold here ({result['kind']}, as {result['user']}):"] +
                     [f"  - {c['name']}" + (f": {c['said']}" if c["said"] else "") for c in bad])


# ---- trust in a runner and the machine's policy ------------------------------------------------------------------

# One rule for every owner check (#1052, #1080, #1083: the same mistake three times): inside the wall root's files show
# as nobody's, so carried() alone decides where an owner can be asked; nothing else calls trusted() (test_repo checks).
def _root_hidden():
    """Whether root's files show as someone else's here: bwrap's user namespace maps root to nobody. A kernel fact,
    never a variable a caller sets: on the host, and in a Mac's sandbox-exec, / is root's."""
    try:
        return os.stat("/").st_uid != 0
    except OSError:
        return True


def carried():
    """Whether this process runs inside the wall (INSIDE, set by `run`) where owners can't be seen (_root_hidden): what
    it reads of the policy and the runner is then carried, its owner checked outside before the again script that
    started it ran. A reader there compares the mark written outside (launch.again_problem; root_policy_problem), or
    starts only through a new again script, whose first step asks the owner outside (launch.bounded). Both must hold: INSIDE alone (an environment carried outside) still asks the owner; a hidden root alone refuses."""
    return bool(os.environ.get(INSIDE)) and _root_hidden()


def owner_problem(path):
    """trusted(path), asked only where an owner can be seen: "" when carried(), and the caller compares a mark."""
    return "" if carried() else trusted(path)


def trusted(path):
    """'' when path is a file only root can change (it, and every folder above it), else why not. Called only by
    owner_problem: inside the wall it would call root's own files nobody's."""
    p = _real(path)
    if not os.path.isfile(p):
        return f"{path} is not there"
    cur = p
    while True:
        st = os.stat(cur)
        if st.st_uid != 0:
            if _root_hidden():
                # #1175: never "not root's" where root's own files show as nobody's (a user namespace): an agent read that
                # as a file whose owner to change, and its card told the person to (it was root's all along)
                return (f"who owns {cur} can't be seen from inside a sandbox, where root's files show as nobody's: it is "
                        "checked outside, and its owner needs no change")
            return f"{cur} is not root's"
        if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH) and not (stat.S_ISDIR(st.st_mode) and st.st_mode & stat.S_ISVTX):
            return f"{cur} can be changed by others"
        up = os.path.dirname(cur)
        if up == cur:
            return ""
        cur = up


def policy(option=None):
    """{"boundary": "off"|"required", "runner": path or "", "user": name or "", "rw": [paths], "from": where it
    was set}. A root-owned POLICY file wins whole, its extra writable paths too (nothing the confined user can change
    widens it); else option(name, default), the machine's settings (settings.machine_option); else off. Inside the
    wall its owner isn't asked (owner_problem, carried()): the caller compares what it reads with a mark written
    outside, where the owner was checked (launch.again_problem)."""
    if os.path.isfile(POLICY):
        bad = {"boundary": "required", "runner": "", "user": "", "rw": [], "from": POLICY}
        why = owner_problem(POLICY)
        if why:
            return {**bad, "error": why}
        try:
            with open(POLICY) as f:
                d = json.load(f)
        except (OSError, ValueError) as e:
            return {**bad, "error": str(e)}
        d = d if isinstance(d, dict) else {}
        return {"boundary": "off" if d.get("boundary") == "off" else "required", "runner": str(d.get("runner") or ""),
                "user": str(d.get("user") or ""), "rw": _paths(d.get("rw")), "from": POLICY}
    get = option or (lambda name, default=None: default)
    b = get("boundary", "off")
    return {"boundary": "required" if b == "required" else "off", "runner": str(get("boundary_runner", "") or ""),
            "user": str(get("boundary_user", "") or ""), "rw": _paths(get("boundary_rw", [])), "from": "settings"}


def mark(pol, runner):
    """What an again script was written for: the policy, and the runner file it starts (resolved, so a runner link
    moved to another file is another mark)."""
    import hashlib
    keep = {k: pol.get(k) for k in ("boundary", "runner", "user", "rw", "from")}
    keep["exec"] = os.path.realpath(runner)
    return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()[:16]


def marked(script, what="policy"):
    """The mark an again script carries (what="own": the checkout it may write, launch.bounded's "# own" line), or ""."""
    try:
        with open(script) as f:
            return next((ln.partition(f"# {what} ")[2].strip() for ln in f if ln.startswith(f"# {what} ")), "")
    except (OSError, TypeError, UnicodeDecodeError):
        return ""


OWN_FILE = "shepherdr-own"


def own_problem(spec):
    """Why PATH=TOKEN's checkout is no longer the task's own, or "": its .git names its git admin folder, which
    must hold the token Shepherdr wrote there when it made the checkout (launch.own_mark). A checkout put at that
    path since has another admin folder, without it."""
    path, _, token = spec.rpartition("=")
    try:
        with open(os.path.join(path, ".git")) as f:
            line = f.read().strip()
        gd = line[len("gitdir: "):] if line.startswith("gitdir: ") else ""
        if not gd:
            raise OSError("not a linked worktree")
        with open(os.path.join(path, gd, OWN_FILE)) as f:   # join keeps an absolute gitdir as it is
            if token and f.read().strip() == token:
                return ""
    except (OSError, ValueError):   # unreadable or undecodable: not its own, refused like any other
        pass
    return f"the checkout it may write ({path}) is no longer the one Shepherdr made for its task"


def root_policy_problem(me, again=None):
    """Why the root-owned policy file, as it is now, forbids this run, or "": whatever argv a start saved (a moved
    terminal, a helper's re-entry), the runner itself holds the policy's user, its runner and that runner's trust."""
    pol = policy()
    if pol["from"] != POLICY:
        return ""
    if pol.get("error"):
        return f"this machine's boundary policy can't be trusted ({pol['error']})"
    if pol["boundary"] != "required":
        return ""
    if pol["user"] and me != pol["user"]:
        return f"this machine's boundary runs agents only as {pol['user']}, not {me}"
    if pol["runner"]:
        mine, theirs = os.path.realpath(__file__), os.path.realpath(pol["runner"])
        if mine != theirs:
            return f"this machine's boundary runs only through {pol['runner']}, not {mine}"
        why = owner_problem(pol["runner"])
        if why:
            return f"this machine's boundary runner can't be trusted ({why})"
    # the grants a start saved (its --rw, --user) were written for one policy: they hold only while it does
    if not again or marked(again) != mark(pol, __file__):
        return ("this machine's boundary policy changed since this start was written (or it names no again "
                "script), so its saved grants no longer hold")
    return ""


def _paths(v):
    return [os.path.expanduser(str(p)) for p in v if p] if isinstance(v, list) else []


# ---- the program -------------------------------------------------------------------------------------------------

USAGE = """usage: boundary.py check [--json] [--user NAME]
       boundary.py run [--rw PATH]... [--ro PATH]... [--home DIR] [--cwd DIR] [--tmp DIR] [--user NAME]
                       [--again SCRIPT] [--own PATH=TOKEN] -- ARGV...
Exit 70: no sandbox on this machine, or not run as --user (nothing ran). check: 0 when the boundary holds, else 1.
--again: the script inside may start a command through this boundary again (the guard's `hc run`).
--own: the checkout it may write must still be the one Shepherdr made (that token in its own git admin folder)."""


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(USAGE)
        return 0 if argv else 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "check":
        user = rest[rest.index("--user") + 1] if "--user" in rest[:-1] else None
        r = check(user)
        print(json.dumps(r) if "--json" in rest else words(r))
        return REFUSED if r.get("refused") else (0 if r["ok"] else 1)
    if cmd == "run":
        opts = {"rw": [], "ro": [], "home": None, "cwd": None, "tmp": None, "user": None, "again": None, "own": None}
        i = 0
        while i < len(rest) and rest[i] != "--":
            flag = rest[i].lstrip("-")
            if flag not in opts or i + 1 >= len(rest):
                print(USAGE, file=sys.stderr)
                return 2
            if isinstance(opts[flag], list):
                opts[flag].append(rest[i + 1])
            else:
                opts[flag] = rest[i + 1]
            i += 2
        child = rest[i + 1:]
        if not child:
            print(USAGE, file=sys.stderr)
            return 2
        user, again, own = opts.pop("user"), opts.pop("again"), opts.pop("own")
        me = pwd.getpwuid(os.geteuid()).pw_name
        # in this order, the checkout last, right before the wrap: the folder granted is the folder checked
        why = ((f"this boundary runs only as {user}, not {me}" if user and me != user else "")
               or root_policy_problem(me, again) or (own_problem(own) if own else ""))
        if why:
            print(f"Refused: {why}. Nothing ran.", file=sys.stderr)
            return REFUSED
        try:
            full = wrap(child, **opts)
        except NoBoundary as e:
            print(f"Refused: {e}. Nothing ran.", file=sys.stderr)
            return REFUSED
        env = {**clean_env(), INSIDE: kind(), **({AGAIN: again} if again else {}),
               **({"HOME": opts["home"]} if opts["home"] else {})}
        try:
            os.closerange(3, os.sysconf("SC_OPEN_MAX"))   # no inherited handles to the host's files
        except (ValueError, OSError):
            os.closerange(3, 4096)
        os.execve(full[0], full, env)
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
