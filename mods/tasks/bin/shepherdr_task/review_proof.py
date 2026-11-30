"""A reviewer's packet carries the task's proof (dmalis/shepherdr#678): the proof page its worker published
(shepherdr-artifact publish --proof), by each file's path on this machine (the reviewer's sandbox reads files, never the
web app) and its web link when this machine knows one. Nothing when the task has published no proof yet."""

import json
import os
import urllib.parse

from .base import Fail, SESSION, WHERE
from . import proof

WEB_DOC = "shepherdr.web"   # shepherdr-artifact's WEB_DOC: the web app's link, on every machine its host linked


def remember(s, t, given):
    """ready's --proof, kept for the reviewer's packet even when ready is refused (a round still owed): the page the
    hand-in will show. A ready without --proof drops it, so the packet then follows ready's own find."""
    t.pop("review_proof", None)
    if not given:
        return
    try:
        got = proof.find_proof(s, t, given)
    except Fail:
        return
    if got:
        t["review_proof"] = got


def artifact(s, t):
    """The proof artifact's full record ({id, title, version, files, ...}), or None: the one ready last named, else
    the one ready kept, else the one the task published as its proof (proof.find_proof)."""
    got = next((x for x in (t.get("review_proof"), t.get("proof")) if isinstance(x, dict) and x.get("id")), None)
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
    """Where shepherdr-artifact keeps its newest version's files (its FILES/<id>/v<version>)."""
    return os.path.join(proof.ARTIFACTS, "files", a["id"], f"v{a.get('version') or 1}")


def core_link():
    """The web app's link its host wrote for every machine it linked (shepherdr-artifact's core_doc), or None."""
    from .carry_over import rpc
    try:
        [got] = rpc(SESSION, [("doc.get", {"name": WEB_DOC})], timeout=10)
        return ((got or {}).get("value") or {}).get("link")
    except (Fail, AttributeError, ValueError):
        return None


def web_link():
    """This machine's own web.json link (the service writes it), or None."""
    try:
        with open(os.path.join(WHERE.path("service"), "web.json")) as f:
            return (json.load(f) or {}).get("link")
    except (OSError, ValueError, AttributeError):
        return None


def link(aid):
    """Its web app link, found as shepherdr-artifact's web_link finds it (the host's word, then web.json), or None."""
    for get in (core_link, web_link):
        base = get()
        if isinstance(base, str) and base.startswith("https://"):
            return (base if base.endswith("/") else base + "/") + "?artifact=" + urllib.parse.quote(aid, safe="")
    return None


def asked(s, t):
    """Whether the task's Settings block asks for proof (its Proof line); False when it can't be read."""
    from .proof_hold import asked as proof_asked
    try:
        return proof_asked(s, t)
    except Exception:  # noqa: BLE001: a settings file that can't be read: no proof words, as with Proof off
        return False


def brief_step(s, t):
    """The brief's review step, before its `reviewed`: the proof first, while Proof is on ("" when off), so its
    reviewer's packet has it. The proof's own rules (the worker template's Proof rule) stay as they are."""
    return (", publish your proof page (Proof is on: `shepherdr-artifact publish <dir> --task <your task's key> --proof`, as "
            "your Proof rule says) so your reviewer's packet lists its files, and update it (`shepherdr-artifact update`) "
            "when a later fix changes what it shows") if asked(s, t) else ""


def words(s, t):
    """The packet's proof part: its files, else "No proof yet" in one line while Proof is on; None with Proof off."""
    a = artifact(s, t)
    if not a:
        return ("No proof yet: this task hasn't published its proof page, though its Proof setting asks for one, so "
                "there is none to check in this round.") if asked(s, t) else None
    where = folder_of(a)
    files = [f for f in (a.get("files") or []) if isinstance(f, str)]
    url = link(a["id"])
    lines = [f"The task's proof, as its hand-in will show it: \"{a.get('title') or a['id']}\" (artifact {a['id']}, "
             f"version {a.get('version') or 1})" + (f", {url}" if url else "") + ". Its files are on this machine: "
             "read them (open each picture) to check what the proof shows against the change; a claim the proof makes "
             "that the change doesn't back, or a picture that doesn't show what its caption says, is a finding."]
    lines += [f"- {os.path.join(where, f)}" for f in files] or [f"- {where}"]
    return "\n".join(lines)
