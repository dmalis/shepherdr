"""For test files of other features that merge through merge_guard.pr_merge: their fake gh never answers a base's own
checks, and When main breaks (dmalis/shepherdr#730) holds a merge whose base it can't read. Here the base is one with
no CI (nothing holds), as before that hold. test_main_breaks.py tests the hold itself.

The same for the merge's author (dmalis/shepherdr#889): pr_merge names a GitHub no-reply email as the merge commit's
author, read from the repo's git config or `gh api user`, which these fakes don't answer. Here it is a fixed no-reply
address. test_merge_author.py tests the author itself, and patches only the base (base_without_ci()).

And for Land only up to date (layer 8, #832): its fakes don't answer a base's newest commit, so every head here has it
(up_to_date()). test_land_up_to_date.py tests the line itself.

Use: `from no_base_ci import setUpModule, tearDownModule  # noqa: F401`. A plain assignment, never mock's start():
tests that call mock.patch.stopall() would end it in the middle of the file. A file that tests one of the two uses
base_without_ci() or fixed_author() and its own setUpModule/tearDownModule."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mods", "tasks", "bin"))
from shepherdr_task import land_line, main_breaks, merge_guard  # noqa: E402

_real_look, _real_author, _real_line = main_breaks.look, merge_guard.author_email, land_line.look
FIXED_AUTHOR = "1+test@users.noreply.github.com"


def base_without_ci():
    main_breaks.look = lambda s, repo, base: {"state": "none"}


def fixed_author():
    merge_guard.author_email = lambda t, s, call: (FIXED_AUTHOR, None)


def up_to_date():
    land_line.look = lambda forge, repo, base, head: ("0" * 40, True)


def restore():
    main_breaks.look, merge_guard.author_email, land_line.look = _real_look, _real_author, _real_line


def setUpModule():
    base_without_ci()
    fixed_author()
    up_to_date()


def tearDownModule():
    restore()
