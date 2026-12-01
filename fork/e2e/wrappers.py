"""The e2e run's one stand-in on the throwaway service's PATH (its bin folder, first on every agent's PATH there).

codex, unavailable, for the setup whose second reviewer is missing: signed out (`codex login status` says "Not
logged in"), and every other command refuses. Only on the throwaway's PATH, only while that setup runs; the real
codex and its sign-in are never touched (AGENTS.md "Nothing that risks a ban")."""
import os

CODEX = """#!/bin/sh
# e2e (fork/e2e/wrappers.py): Codex made unavailable for one setup; the real one is never run
if [ "$1" = login ] && [ "$2" = status ]; then echo "Not logged in"; exit 1; fi
echo "codex is unavailable in this e2e setup" >&2
exit 1
"""


def codex_missing(bin_dir, on):
    """Puts the unavailable codex first on the throwaway's PATH (on) or takes it away again."""
    p = os.path.join(bin_dir, "codex")
    if on:
        with open(p, "w") as f:
            f.write(CODEX)
        os.chmod(p, 0o755)
    elif os.path.exists(p):
        os.remove(p)
