"""A GitHub remote over SSH on a machine whose SSH can't reach GitHub (dmalis/shepherdr#376).

A repo copied from another machine keeps its `git@github.com:` remote. Where this machine never trusted GitHub's host
key, or its SSH key isn't on GitHub, or port 22 is closed, every fetch, ls-remote and push failed ("Host key
verification failed"): ready couldn't push and a task couldn't fetch its base, from herdr-task and from the task's own
shell alike. GitHub serves the same repos over HTTPS, and gh, which Shepherdr already needs for pull requests, signs
git in there (`gh auth git-credential`, what `gh auth setup-git` sets up). So when SSH to GitHub fails here and HTTPS
works, git goes over HTTPS: herdr-task's own git for that one command (network()), a task's shell through a global
git config that includes the person's own and adds the rewrite (shell_env()). The person's files and the repo's
remote are never changed, and SSH that works is always kept."""

import os
import shlex
import subprocess

NET = ("fetch", "push", "ls-remote", "pull")
# What ssh says when it, not the remote's git, refused: GitHub's host key not trusted here, no key GitHub knows, port
# 22 closed or filtered.
SSH_FAILED = ("host key verification failed", "permission denied (publickey", "port 22")
SSH_URL = ("git@github.com:", "ssh://git@github.com/", "ssh://git@github.com:22/")

over_https = None  # this machine, for this process: None not known yet, True SSH to GitHub fails and HTTPS works


def https_base():
    """Where GitHub's HTTPS URLs start (a test points it at a folder of bare repos)."""
    return os.environ.get("HERDR_TASK_GITHUB_HTTPS") or "https://github.com/"


def rules():
    """The git config that sends GitHub's SSH URLs over HTTPS, gh signing in, as (key, value) pairs."""
    gh = os.environ.get("HERDR_TASK_GH") or "gh"
    return [*((f"url.{https_base()}.insteadOf", u) for u in SSH_URL),
            ("credential.https://github.com.helper", f"!{shlex.quote(gh)} auth git-credential")]


def config_args():
    return [a for k, v in rules() for a in ("-c", f"{k}={v}")]


def ssh_failed(err):
    return any(s in (err or "").lower() for s in SSH_FAILED)


def ssh_github(url):
    return (url or "").strip().startswith(SSH_URL)


def remotes(cwd):
    """The repo's remote URLs (fetch and push)."""
    r = subprocess.run(["git", "-C", cwd, "config", "--get-regexp", r"^remote\..*\.(push)?url$"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
    return [x.split(None, 1)[1] for x in r.stdout.splitlines() if len(x.split(None, 1)) == 2]


def on_ssh_github(cwd, args):
    """The command may reach GitHub over SSH: a remote of the repo, or a URL it names, is a GitHub SSH one."""
    return any(ssh_github(u) for u in [*remotes(cwd), *args])


def network(cwd, args, attempt):
    """A git command through attempt(extra args before it): (ok, out, err). A network one that SSH to GitHub refused is
    run once more over HTTPS (nothing reached GitHub the first time); once that worked, later ones go there at once.
    When HTTPS fails too, git's SSH answer stays and says how to get past it."""
    global over_https
    if not args or args[0] not in NET:
        return attempt([])
    if over_https and on_ssh_github(cwd, args):
        return attempt(config_args())
    ok, out, err = attempt([])
    if ok or not ssh_failed(err) or not on_ssh_github(cwd, args):
        if ok and over_https is None and on_ssh_github(cwd, args):
            over_https = False
        return ok, out, err
    ok2, out2, err2 = attempt(config_args())
    if ok2:
        over_https = True
        return ok2, out2, err2
    return ok, out, (f"git can't reach GitHub over SSH from this machine (its host key isn't trusted here, or this "
                     f"machine's SSH key isn't on GitHub), nor over HTTPS through gh: run `gh auth login` here, or "
                     f"`ssh -T git@github.com` once in a terminal to trust GitHub. ({err})")


def probe(cwd, timeout=15):
    """Whether this machine reaches the repo's GitHub remote only over HTTPS: one ls-remote, with no terminal for ssh to
    ask on (a question nobody answers is a failure, not a wait), then once more over HTTPS. Known once per process."""
    if over_https is not None:
        return over_https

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
    return bool(over_https)


def global_config(folder):
    """A global git config file: the person's own (included, never copied) and the HTTPS rules. Its path."""
    own = os.environ.get("GIT_CONFIG_GLOBAL")
    if own:
        includes = [own]
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
        includes = [os.path.join(xdg, "git", "config"), os.path.join(os.path.expanduser("~"), ".gitconfig")]
    lines = ["# Written by herdr-task (dmalis/shepherdr#376): GitHub over HTTPS, as SSH to it fails on this machine.",
             "[include]", *(f"\tpath = {p}" for p in includes if os.path.exists(p))]
    for k, v in rules():
        section, _, name = k.rpartition(".")
        head, _, sub = section.partition(".")
        lines += [f'[{head} "{sub}"]', f'\t{name} = "{v}"']
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, ".github-https.gitconfig")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    return path


def shell_env(main, folder):
    """`env` assignments for a task's shell, so its own git fetch and push reach a GitHub SSH remote over HTTPS where
    SSH to GitHub fails here; none for any other remote, or where SSH works."""
    r = subprocess.run(["git", "-C", main, "remote", "get-url", "origin"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
    if r.returncode != 0 or not ssh_github(r.stdout) or not probe(main):
        return []
    try:
        return [f"GIT_CONFIG_GLOBAL={global_config(folder)}"]
    except OSError:
        return []
