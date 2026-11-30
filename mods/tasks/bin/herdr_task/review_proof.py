"""A reviewer's packet carries the task's proof (dmalis/shepherdr#678): the proof page its worker published
(herdr-artifact publish --proof), by each file's path on this machine (the reviewer's sandbox reads files, never the
web app) and its web link when this machine knows one. Nothing when the task has published no proof yet."""

import json
import os
import urllib.parse

from .base import Fail, WHERE
from . import proof

# Files named one by one; the rest by their folder (a proof page holds at most herdr-artifact's MAX_FILES)
SHOWN = 60


def artifact(s, t):
    """The proof artifact's full record ({id, title, version, files, ...}), or None: the one ready named, else the one
    the task published as its proof (proof.find_proof)."""
    got = t.get("proof") if isinstance(t.get("proof"), dict) else None
    try:
        got = got or proof.find_proof(s, t)
    except Fail:
        return None
    aid = (got or {}).get("id")
    if not aid:
        return None
    return next((a for a in proof.artifacts_of(s.loc["folder"]) if isinstance(a, dict) and a.get("id") == aid), None) \
        or proof.artifact_anywhere(aid)


def folder_of(a):
    """Where herdr-artifact keeps its newest version's files (its FILES/<id>/v<version>)."""
    return os.path.join(proof.ARTIFACTS, "files", a["id"], f"v{a.get('version') or 1}")


def link(aid):
    """Its web app link (herdr-artifact's web_link, from this machine's web.json), or None."""
    try:
        with open(os.path.join(WHERE.path("service"), "web.json")) as f:
            base = (json.load(f) or {}).get("link")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(base, str) or not base.startswith("https://"):
        return None
    return (base if base.endswith("/") else base + "/") + "?artifact=" + urllib.parse.quote(aid, safe="")


def words(s, t):
    """The packet's proof part, or None when the task has published no proof."""
    a = artifact(s, t)
    if not a:
        return None
    where = folder_of(a)
    files = [f for f in (a.get("files") or []) if isinstance(f, str)]
    url = link(a["id"])
    lines = [f"The task's proof, as its hand-in will show it: \"{a.get('title') or a['id']}\" (artifact {a['id']}, "
             f"version {a.get('version') or 1})" + (f", {url}" if url else "") + ". Its files are on this machine: "
             "read them (open each picture) to check what the proof shows against the change; a claim the proof makes "
             "that the change doesn't back, or a picture that doesn't show what its caption says, is a finding."]
    lines += [f"- {os.path.join(where, f)}" for f in files[:SHOWN]]
    if len(files) > SHOWN:
        lines.append(f"- and {len(files) - SHOWN} more in {where}")
    if not files:
        lines.append(f"- {where}")
    return "\n".join(lines)
