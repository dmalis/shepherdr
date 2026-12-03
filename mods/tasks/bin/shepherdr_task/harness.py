"""The harness adapters (docs/specs/layers/6-agent-state.md, "The harness port"): for each coding agent, what its
program tells herdr-core about a prompt it waits on, and what only its screen shows. Adding a harness is one entry in
HARNESSES. Its reports are the prompts table recorded on the real agent on a throwaway herdr-core (the note's "The
prompts table"); a harness not recorded yet is named and held (proven None): herdr-core's own status alone speaks for
it, and no screen of it is read for a start screen. service/agent-state.ts keeps the same reports (REPORTED); both
read test/agent-state-cases.json."""

from collections import namedtuple

from .agent_menu import menu_of
from .agents import startup_reason
from .protocol_gen import Kind, PromptKind

# name: as the person reads it; proven: the version its signals were recorded on, None while held; reports: herdr-core's
# blocked status, (its kind, its msg) -> what it asks; screens: it has start screens its program doesn't report
Harness = namedtuple("Harness", "cli name proven reports screens")

# herdr-core's own kinds, for any program that reports one
KINDS = {"permission": PromptKind.PERMISSION, "question": Kind.QUESTION, "auth": PromptKind.SIGN_IN}

HARNESSES = {h.cli: h for h in (
    # 2.1.335 on herdr-core 0.1.23: its trust screen is blocked, permission, "trust this folder" (before its first
    # status, within half a second); its own dialogs (a notice's choices, the usage-limit menu) are blocked, "dialog open"
    Harness("claude", "Claude Code", "2.1.335",
            {("permission", "trust this folder"): PromptKind.TRUST, (None, "dialog open"): PromptKind.MENU}, True),
    # 0.172: its trust screen reports nothing (no status, turn 0), so its screen says it
    Harness("codex", "Codex", "0.172", {}, True),
    Harness("pi", "pi", None, {}, False),
    Harness("opencode", "opencode", None, {}, False),
)}
# a start screen's words (agents.startup_reason) -> what it asks; any other start screen asks for trust
SIGN_IN = ("Codex needs you to sign in", "Claude Code needs you to sign in")


def of(k):
    """The harness of the agent in terminal k: its shepherdr.agent label; Claude Code when it names none (as before)."""
    return HARNESSES.get((k.get("labels") or {}).get("shepherdr.agent") or "claude") or HARNESSES["claude"]


def asks(h, status):
    """What a program blocked on a prompt waits on, from herdr-core's status: its recorded report, else its kind."""
    if not isinstance(status, dict):
        return None
    return h.reports.get((status.get("kind"), status.get("msg"))) or KINDS.get(status.get("kind"))


def shown(h, screen, reported):
    """What its screen shows it waits on that its program doesn't say: (asks, cause), else None. reported: herdr-core
    has a status from it, so a start screen (shown before any) can't be what holds it."""
    menu = menu_of(screen)
    if menu:
        return PromptKind.MENU, menu["what"] + (f", resets {menu['reset']}" if menu.get("reset") else "")
    why = None if reported or not h.screens else startup_reason(h.cli, screen)
    return (PromptKind.SIGN_IN if why in SIGN_IN else PromptKind.TRUST, why) if why else None
