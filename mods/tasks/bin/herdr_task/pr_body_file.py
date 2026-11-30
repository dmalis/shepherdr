"""ready and reviewed take the pull request description from a file, and never post a path as one (dmalis/shepherdr#692).

`--pr-body` takes the description's text. A worker passed the path of a .md file instead, and the path itself went out
as the whole description. Like gh's `--body-file`, `--pr-body-file <path>` reads the file (UTF-8) into `--pr-body`, and
a `--pr-body` whose whole value is an existing file's path is refused, naming `--pr-body-file`."""

import os

from .base import Fail


def take(args):
    """Puts --pr-body-file's text in args.pr_body, or refuses: a missing, unreadable or empty file, both flags at once,
    or a --pr-body that is only a file's path. Runs before anything is changed, so a refusal leaves the task as it was."""
    path = getattr(args, "pr_body_file", None)
    body = getattr(args, "pr_body", None)
    if path is not None:
        if body is not None:
            raise Fail("Give the pull request description once: --pr-body with its text, or --pr-body-file with the "
                       "path of a file that holds it, not both.")
        args.pr_body = read(path)
        return
    if body is not None and is_path(body):
        raise Fail(f"--pr-body takes the description's text, and {body.strip()!r} is the path of a file. To use that "
                   f"file's text, give --pr-body-file {body.strip()} instead.")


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
    if not text.strip():
        raise Fail(f"--pr-body-file: {path} is empty. Write the pull request description in it, then run it again.")
    return text


def is_path(body):
    """True when the whole value (stripped) is one line naming a file that exists."""
    v = body.strip()
    return bool(v) and "\n" not in v and os.path.isfile(os.path.expanduser(v))
