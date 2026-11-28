"""A provider's refusal is never answered on another agent (dmalis/shepherdr#434).

AGENTS.md: "no retrying on another agent after a quota refusal". A reviewer its provider stopped (its sign-in, its
allowance, a rate or plan limit, a refusal) is the person's: Herdr never tells its worker to start it again on its own
or to move the review to the other CLI. Only an error known not to be one may: an outage or dropped connection that
passes, a full context window, or the CLI itself crashing. Unsure counts as a refusal.
The words are read by provider.provider_error, the one classifier the tick's Stopped uses too; this adds only what a
crash of the CLI itself looks like, and only where that classifier found nothing of the provider."""

import re

from .agents import REASONS
from .provider import provider_error

# provider_error's reasons that say nothing of the account: they pass by themselves, or the prompt was too long
NOT_REFUSALS = ("Provider overloaded", "Model at capacity", "Connection dropped", "Provider server error",
                "Context window full")
# What a screen may state outright: a screen holds any words (a diff under review, too), so only these count there
STATED = (REASONS["signed_out"], "Out of allowance", "Rate limited")
# The CLI itself fell over (Python, Rust, Node, a signal, a non-zero exit)
CRASH = re.compile(r"Traceback \(most recent call last\)|\bpanicked at\b|Segmentation fault|core dumped|"
                   r"\bSIG(?:SEGV|ABRT|BUS|ILL)\b|\buncaught (?:exception|error)|\bunhandled (?:exception|promise rejection)|"
                   r"\bexited with (?:code|status) [1-9]|\b(?:TypeError|ReferenceError|RangeError|SyntaxError):", re.I)
UNSURE = "Provider error"


def refusal(words, code="", status=0):
    """The provider's refusal an agent's error may be, in a few words (provider_error's reason; UNSURE when nothing
    in it says), or None when it is known not to be one."""
    reason = provider_error(words, code, status)["reason"] or UNSURE
    if reason in NOT_REFUSALS or (reason == UNSURE and CRASH.search(str(words or ""))):
        return None
    return reason


def stated(text):
    """The refusal a screen states outright (signed out, out of allowance, rate limited), else None."""
    reason = provider_error(text or "")["reason"] or ""
    return reason if reason.startswith(STATED) else None
