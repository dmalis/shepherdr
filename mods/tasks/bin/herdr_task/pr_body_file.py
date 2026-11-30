"""ready and reviewed take the pull request description from a file, and never post a path as one (dmalis/shepherdr#692).

`--pr-body` takes the description's text. A worker passed the path of a .md file instead, and the path itself went out
as the whole description. Like gh's `--body-file`, `--pr-body-file <path>` reads the file (UTF-8) into `--pr-body`, and
a `--pr-body` whose whole value is an existing file's path is refused, naming `--pr-body-file`."""

import os
import shlex

from .base import Fail

BOTH = ("Give the pull request description once: --pr-body with its text, or --pr-body-file with the path of a file "
        "that holds it, not both.")


def take(args):
    """Puts --pr-body-file's text in args.pr_body, or refuses: a missing, unreadable or empty file, both flags at once,
    or a --pr-body that is only a file's path. Runs before anything is changed, so a refusal leaves the task as it was."""
    path = getattr(args, "pr_body_file", None)
    body = getattr(args, "pr_body", None)
    if path is not None:
        if body is not None:
            raise Fail(BOTH)
        if getattr(args, "nothing", False) or getattr(args, "told", None) is not None:
            raise Fail("--pr-body-file is a pull request's description, and ready --nothing or --told opens none: "
                       "leave it out.")
        args.pr_body = read(path)
        return
    if body is not None and is_path(body):
        raise Fail(path_given(body))


def forward(machine, argv):
    """`herdr-task --on <machine> ready|reviewed …` goes there as typed, where the caller's files aren't: a
    --pr-body-file is refused here (its file is on this machine), and so is a --pr-body that is a file's path here.
    Nothing is rewritten, so every other option means there what it means here."""
    i = 1 if argv[:1] == ["--detach"] else 0
    if argv[i:i + 1] not in (["ready"], ["reviewed"]):
        return
    for k, a in enumerate(argv):
        if a == "--":
            return
        flag, eq, val = a.partition("=")
        if flag.startswith("--pr-body-") and "--pr-body-file".startswith(flag):   # argparse takes its abbreviations
            val = val if eq else (argv[k + 1] if k + 1 < len(argv) else "")
            raise Fail(f"--pr-body-file reads a file on this machine, and {argv[i]} runs on {machine}: give its text as "
                       f"--pr-body \"$(cat {shlex.quote(val.strip() or 'FILE')})\" instead, or run it on {machine}.")
        if flag == "--pr-body":
            if not eq:
                val = argv[k + 1] if k + 1 < len(argv) else ""
                if val.startswith("-") and " " not in val:
                    continue   # argparse there refuses it as a missing value, as here
            if is_path(val):
                raise Fail(path_given(val, remote=machine))


def path_given(body, remote=None):
    v = body.strip()
    if remote:   # its file is here, and --pr-body-file would read it on the other machine
        return (f"--pr-body takes the description's text, and {v!r} is the path of a file on this machine, which "
                f"isn't the one it runs on ({remote}). To send that file's text, give --pr-body \"$(cat "
                f"{shlex.quote(v)})\" instead.")
    return (f"--pr-body takes the description's text, and {v!r} is the path of a file. To use that file's text, give "
            f"--pr-body-file={shlex.quote(v)} instead.")


def read(path):
    """The file's text, as UTF-8; refused with the reason when it is missing, unreadable, not UTF-8 or empty."""
    where = os.path.expanduser(path.strip())
    if not where:
        raise Fail("--pr-body-file needs the path of a file that holds the pull request description.")
    if not os.path.isfile(where):
        raise Fail(f"--pr-body-file: {path} isn't a file here"
                   + (" (it's a folder)" if os.path.isdir(where) else "")
                   + ". Give the path of the file that holds the pull request description.")
    try:
        with open(where, encoding="utf-8") as f:
            text = f.read()
    except UnicodeDecodeError:
        raise Fail(f"--pr-body-file: {path} isn't UTF-8 text. Save it as UTF-8 and run it again.")
    except OSError as e:
        raise Fail(f"--pr-body-file: couldn't read {path} ({e.strerror or e}).")
    if "\0" in text:
        # UTF-16 text without its mark reads as UTF-8 with NULs in it, which gh can't be given
        raise Fail(f"--pr-body-file: {path} has NUL characters in it (UTF-16, maybe), not UTF-8 text. Save it as UTF-8 "
                   "and run it again.")
    if not text.strip():
        raise Fail(f"--pr-body-file: {path} is empty. Write the pull request description in it, then run it again.")
    return text


def is_path(body):
    """True when the whole value (stripped) is one line naming a file that exists."""
    v = body.strip()
    return bool(v) and "\n" not in v and os.path.isfile(os.path.expanduser(v))
