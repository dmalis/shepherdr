"""Who decides a task's questions (dmalis/shepherdr#551): the person (Herdr's default, as before) or the space's
Assistant. Kept as tasks.decides ("person" or "assistant") in the settings file, Everywhere's or a repo's, and per task
with `--set decides=assistant`.

With the Assistant deciding, the worker's brief says to ask every decision with `shepherdr-task ask`, which the Assistant
answers, and to keep its question tool for what only the person may decide (AGENTS.md's ban rules: an agent's own
prompts, a provider's refusal, releases, anything upstream). The Assistant hears it in its settings note
(assistant_settings.rows), so upstream's templates stay as they are."""

KEY, LABEL = "decides", "Approvals"
# dmalis/shepherdr#603 (the developer, 2026-12-03): Approvals, Auto by default: the Assistant settles what it can
DEFAULT = "assistant"
OLD = "person"   # what a task started before this setting was told (its brief said the person's question tool)
ASSISTANT = "assistant"   # the value that leaves a task's questions to its Assistant (landing.ask_again reads it)
VALUES = {"person": "person", "me": "person", "the person": "person", "assistant": "assistant",
          "the assistant": "assistant", "shepherdr": "assistant"}
# What only the person may decide, whoever decides the rest
ONLY_THE_PERSON = ("an agent's trust, permission, sign-in or model prompt, a provider refusing an agent, a release, or "
                   "anything upstream")
LINE = {"person": "the person: ask them a decision with your question tool; `shepherdr-task ask` is for your Assistant's "
                  "guidance",
        "assistant": "your Assistant: ask it every decision with `shepherdr-task ask` (it answers, and brings the person only "
                     f"what it can't settle); your question tool only for what only the person may decide: {ONLY_THE_PERSON}"}
# The Assistant's settings note: what it does with such asks
ROW = {"person": "the person (a task asks them its decisions with its question tool, and you for guidance with "
                 "`shepherdr-task ask`)",
       "assistant": "you (a task asks you every decision with `shepherdr-task ask`, as a waiting line with ask=\"typed\": "
                    "answer it yourself from the person's instructions and the evidence. A choice between ways the "
                    "person would notice (what the product does, how it looks or feels, what it costs them) that the "
                    "repo's docs and their earlier decisions don't settle still goes to them with `shepherdr-task alert`, as "
                    "one question with your recommendation first, as does anything else you can't settle; purely "
                    "technical ones you settle, and the task lists them in its pull request as decided without the "
                    "person; " + ONLY_THE_PERSON.replace(", or ", " and ") + " stay the person's)"}


def value_of(v, loose=False):
    """A settings value as "person" or "assistant" (web/shared/decides.ts decidesOf reads the file the same way); None
    for anything else. loose: --set's other spellings too ("me", "shepherdr")."""
    v = str(v).strip().lower() if isinstance(v, str) else ""
    return VALUES.get(v) if loose else v if v in LINE else None


def decides(s, t, space=None, fresh=False):
    """(value, by): what the task's latest brief or handoff said (brief_words keeps it on the task: its worker follows
    those words, so a change while it runs, a setting's or its own --set, reaches it at its next brief, as Review's
    setting does), else the task's own --set decides, else tasks.decides in its settings (its repo's, then
    Everywhere's). by: None for Herdr's default. fresh: without the kept one, for a brief being written."""
    kept = t.get("brief_decides")
    if not fresh and isinstance(kept, dict) and value_of(kept.get("value")):
        return value_of(kept["value"]), kept.get("by")
    if not fresh and t.get("agents"):
        return OLD, None  # started before this setting: its brief said the person's question tool, as before
    own = value_of((t.get("set") or {}).get(KEY))
    if own:
        return own, "task"
    try:
        from .settings import by_layer, settings_for
        space = space or t.get("space")
        v = value_of((settings_for(s, space).get("tasks") or {}).get(KEY)) or DEFAULT
        return v, by_layer(s, space, "tasks", KEY, v, DEFAULT)
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return DEFAULT, None


def line(s, t, space=None):
    """(text, value, by) of the Settings block's line, for `show` and a brief (written after its closing line, which
    keeps the value first): what its worker was told."""
    v, by = decides(s, t, space)
    return LINE[v], v, by


def brief_words(s, t, ht, folder):
    """The closing line's words after its ask sentence: "" while the person decides (the brief as before). Called each
    time a brief or a handoff is written: keeps what it says on the task (brief_decides, a task's own --set included)
    for its Settings block and `show`, GitHub news, its ask after ready and its terminal's label."""
    v, by = decides(s, t, fresh=True)
    t["brief_decides"] = {"value": v, **({"by": by} if by else {})}
    s.dirty = True
    if v != "assistant":
        return ""
    return (f" Your Assistant decides this task's questions: this replaces \"ask the person with your question tool\" "
            f"everywhere in your rules and this brief, the hand-in rule below and GitHub news after ready too. Ask every "
            f"decision (design, scope, how to finish or hand in) with `{ht} ask {s.ref(t)} --folder {folder}` and end "
            f"your turn: your Assistant answers it, and brings the person only what it can't settle. List what it decided "
            f"for you in your ready details, under \"Decided without you\". Keep your question tool only for what only "
            f"the person may decide: {ONLY_THE_PERSON}.")


# The worker's terminal says it, so its session note can say it again after a compaction (reply_note.session_words)
TERMINAL_LABEL = "shepherdr.decides"


def labels(s, t):
    """launch's extra hc labels for a task's worker: none while the person decides (its start as before)."""
    return ["--label", f"{TERMINAL_LABEL}=assistant"] if decides(s, t)[0] == "assistant" else []


SESSION_WORDS = ("Your Assistant decides this task's questions: ask it every decision (design, scope, how to finish or "
                 "hand in, a choice after GitHub news) with your brief's `shepherdr-task ask` command and end your turn, "
                 "instead of your question tool, the hand-in rule above too; it brings the person only what it can't "
                 f"settle. Keep your question tool only for what only the person may decide: {ONLY_THE_PERSON}.")


def session_words(k):
    """The session note's reminder for a task's worker whose Assistant decides (its terminal's label), else ""."""
    return SESSION_WORDS if ((k or {}).get("labels") or {}).get(TERMINAL_LABEL) == "assistant" else ""


def github_words(s, t):
    """GitHub news's words for what isn't a fix or a clear wish when the Assistant decides; None: ghnews's own (the
    person's question tool)."""
    if decides(s, t)[0] != "assistant":
        return None
    return ("ask your Assistant with your brief's `shepherdr-task ask` command and end your turn (it takes your task back to "
            "work; your Assistant decides this task's questions); your question tool only for what only the person may "
            f"decide: {ONLY_THE_PERSON}")


ASK_WORDS = (" · Its Assistant decides this task's questions: answer it yourself; a choice the person would notice (what "
             "the product does, how it looks or feels, what it costs them) that the repo's docs and their earlier "
             "decisions don't settle goes to them with `shepherdr-task alert`, as one question with your recommendation "
             "first; a purely technical one you settle, and the task lists it in its pull request")


def ask_words(s, t):
    """news: a typed ask's line, when its brief said its Assistant decides: the rule rides along, so the Assistant that
    gets it applies it whatever its own setting says (Everywhere's Assistant and a repo's own differ). "" otherwise."""
    return ASK_WORDS if decides(s, t)[0] == "assistant" else ""


def ask_from_ready(s, t):
    """asks: a Ready task's worker asking its Assistant (GitHub news woke it) takes the task back to work first, when its
    Assistant decides; True when it did."""
    # dmalis/shepherdr#617: the person's change since its brief (brief_decides.was: what that brief said) routes its
    # next decision, while its worker still asks as its brief told it
    was = (t.get("brief_decides") or {}).get("was") if isinstance(t.get("brief_decides"), dict) else None
    if t.get("state") != "ready" or "assistant" not in (decides(s, t)[0], was):
        return False
    from .agent_state import back_to_work
    return back_to_work(s, t, "its agent asked its Assistant")


def row(cfg):
    """assistant_settings.rows' line for the resolved settings cfg: (key, label, text, value, parts)."""
    v = value_of((cfg.get("tasks") or {}).get(KEY)) or DEFAULT
    return (KEY, LABEL, ROW[v], v, [("tasks", KEY)])


def repo_words(t):
    """assistant_settings.repo_lines' words for a repo's own tasks.decides, or None."""
    v = value_of(t.get(KEY))
    return ("the Assistant decides" if v == "assistant" else "the person decides") if v else None


def not_new(changed, had):
    """settings_pass, the rows that changed: an Assistant told its settings before this row existed isn't sent it while
    it says what it was doing before (the person: OLD); its label notes it. [] when nothing else changed."""
    if changed is None or had is None or KEY in had:
        return changed
    return [r for r in changed if not (r.get("key") == KEY and r.get("value") == OLD)]
