"""A GitHub remote over SSH on a machine whose SSH can't reach GitHub (dmalis/shepherdr#376).

A repo copied from another machine keeps its `git@github.com:` remote. Where this machine never trusted GitHub's host
key, or its SSH key isn't on GitHub, or port 22 is closed, every fetch, ls-remote and push failed ("Host key
verification failed"): ready couldn't push and a task couldn't fetch its base, from shepherdr-task and from the task's own
shell alike (and in a terminal, ssh's "Are you sure you want to continue connecting?" waited for an answer nobody
gives). GitHub serves the same repos over HTTPS, and gh, which Shepherdr already needs for pull requests, signs git in
there (`gh auth git-credential`, what `gh auth setup-git` sets up). So when SSH to GitHub fails for a repo and HTTPS
works, git goes over HTTPS: shepherdr-task's own git for that command (network()), a task's shell through command-line
git config in its environment (shell_env()). gh is then the only credential helper for github.com, so its token is
never handed to another helper (a `store` one would write it to disk). The person's files and the repo's remote are
never changed, and SSH that works, or a repo's own core.sshCommand, is always kept."""

import os
import shlex
import subprocess

NET = ("fetch", "push", "ls-remote", "pull")
# What ssh says when it, not the remote's git, refused: GitHub's host key not trusted here, no key GitHub knows, port
# 22 closed or filtered.
SSH_FAILED = ("host key verification failed", "permission denied (publickey", "port 22")
SSH_URL = ("git@github.com:", "ssh://git@github.com/", "ssh://git@github.com:22/")
# What git over HTTPS says when it couldn't sign in, as opposed to GitHub refusing what it was sent (a rule, a hook).
NO_SIGN_IN = ("terminal prompts disabled", "could not read username", "could not read password",
              "authentication failed", "returned error: 401", "returned error: 403", "auth git-credential")

over_https = {}  # a repo (its git folder) -> True: SSH to GitHub fails for it and HTTPS works; False: SSH works


def https_base():
    """Where GitHub's HTTPS URLs start (a test points it at a folder of bare repos)."""
    return os.environ.get("SHEPHERDR_TASK_GITHUB_HTTPS") or "https://github.com/"


def rules():
    """The git config that sends GitHub's SSH URLs over HTTPS with gh alone signing in (the empty helper clears the
    list git collected so far), as (key, value) pairs."""
    gh = os.environ.get("SHEPHERDR_TASK_GH") or "gh"
    return [*((f"url.{https_base()}.insteadOf", u) for u in SSH_URL),
            ("credential.https://github.com.helper", ""),
            ("credential.https://github.com.helper", f"!{shlex.quote(gh)} auth git-credential")]


def config_args():
    return [a for k, v in rules() for a in ("-c", f"{k}={v}")]


def _sq(s):
    return "'" + s.replace("'", "'\\''") + "'"


def config_env():
    """rules() as GIT_CONFIG_PARAMETERS, the environment form of `git -c`: the highest level, so `git config --global`
    still writes the person's own file. (GIT_CONFIG_COUNT's GIT_CONFIG_KEY_<n> would not do: Codex leaves out of a
    shell's environment every name with KEY in it.)"""
    return " ".join(f"{_sq(k)}={_sq(v)}" for k, v in rules())


def ssh_failed(err):
    return any(s in (err or "").lower() for s in SSH_FAILED)


def ssh_github(url):
    return (url or "").strip().startswith(SSH_URL)


def _git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, universal_newlines=True)
    return r.stdout.split() if r.returncode == 0 else []


def target(args):
    """The remote (a name or a URL) a fetch, push, ls-remote or pull names: its first word that isn't an option;
    origin when it names none."""
    return next((a for a in args[1:] if not a.startswith("-")), "origin")


def urls(cwd, args):
    """Where the command goes: the URL it names, or its remote's (push: its push URLs, all of them)."""
    to = target(args)
    if ":" in to or "/" in to:
        return [to]
    return _git(cwd, "remote", "get-url", *(["--push"] if args[0] == "push" else []), "--all", "--", to)


def repo(cwd):
    got = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return got[0] if got else os.path.realpath(cwd)


def network(cwd, args, attempt):
    """A git command through attempt(extra args before it): (ok, out, err). A network one to a GitHub SSH remote that
    ssh refused is run once more over HTTPS (nothing reached GitHub the first time; never a push with several
    destinations, as one may have taken it); once that worked for the repo, later ones go there at once. When HTTPS
    fails too, the answer says why: GitHub's own words when it refused, else how to get past SSH."""
    if not args or args[0] not in NET:
        return attempt([])
    to = urls(cwd, args)
    if not any(ssh_github(u) for u in to):
        return attempt([])
    key = repo(cwd)
    if over_https.get(key):
        return attempt(config_args())
    ok, out, err = attempt([])
    if ok:
        over_https.setdefault(key, False)
        return ok, out, err
    if not ssh_failed(err):
        return ok, out, err
    if args[0] == "push" and len(to) > 1:
        return ok, out, hint(err)
    ok2, out2, err2 = attempt(config_args())
    if ok2:
        over_https[key] = True
        return ok2, out2, err2
    if any(s in err2.lower() for s in NO_SIGN_IN):
        return ok, out, hint(err)
    return ok2, out2, f"{err2}\n(This went over HTTPS: SSH to GitHub fails on this machine: {err.splitlines()[0]})"


def hint(err):
    return (f"git can't reach GitHub over SSH from this machine (its host key isn't trusted here, or this machine's "
            f"SSH key isn't on GitHub), nor over HTTPS through gh: run `gh auth login` here, or `ssh -T git@github.com` "
            f"once in a terminal to trust GitHub. ({err})")


def probe(cwd, timeout=15):
    """Whether this repo reaches its GitHub origin only over HTTPS: one ls-remote, with no terminal for ssh to ask on
    (a question nobody answers is a failure, not a wait), then once more over HTTPS. Known once per process."""
    key = repo(cwd)
    if key not in over_https:
        def attempt(extra):
            try:
                r = subprocess.run(["git", "-C", cwd, *extra, "ls-remote", "--exit-code", "origin", "HEAD"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   universal_newlines=True, timeout=timeout, start_new_session=True,
                                   env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"})
            except (OSError, subprocess.TimeoutExpired):
                return False, "", "timed out"
            return r.returncode == 0, "", r.stderr.strip()

        network(cwd, ("ls-remote", "origin"), attempt)
    return bool(over_https.get(key))


def shell_env(folder):
    """`env` assignments for a task's shell, so its own git fetch and push reach a GitHub SSH origin over HTTPS where
    SSH to GitHub fails for it; none for any other remote, or where SSH works."""
    if not any(ssh_github(u) for u in _git(folder, "remote", "get-url", "--all", "--", "origin")) or not probe(folder):
        return []
    return [f"GIT_CONFIG_PARAMETERS={config_env()}"]


def ssh_configured(cwd):
    """The repo (or the person) set git's own ssh command: git_quick then keeps it."""
    return bool(_git(cwd, "config", "core.sshCommand"))
