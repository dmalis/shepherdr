"""For test files of other features that merge through merge_guard.pr_merge: their fake gh never answers a base's own
checks, and When main breaks (dmalis/shepherdr#730) holds a merge whose base it can't read. Here the base is one with
no CI (nothing holds), as before that hold. test_main_breaks.py tests the hold itself.

Use: `from no_base_ci import setUpModule, tearDownModule  # noqa: F401`. A plain assignment, never mock's start():
tests that call mock.patch.stopall() would end it in the middle of the file."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mods", "tasks", "bin"))
from shepherdr_task import main_breaks  # noqa: E402

_real = main_breaks.look


def setUpModule():
    main_breaks.look = lambda s, repo, base: {"state": "none"}


def tearDownModule():
    main_breaks.look = _real
