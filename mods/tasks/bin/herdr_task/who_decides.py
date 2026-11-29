"""Who decides a task's questions (dmalis/shepherdr#551): the person (Herdr's default, as before) or the space's
Assistant. Kept as tasks.decides ("person" or "assistant") in the settings file, Everywhere's or a repo's, and per task
with `--set decides=assistant`.

With the Assistant deciding, the worker's brief says to ask every decision with `herdr-task ask`, which the Assistant
answers, and to keep its question tool for what only the person may decide (AGENTS.md's ban rules: an agent's own
prompts, a provider's refusal, releases, anything upstream). The Assistant hears it in its settings note
(assistant_settings.rows), so upstream's templates stay as they are."""

KEY, LABEL = "decides", "Who decides"
DEFAULT = "person"
VALUES = {"person": "person", "me": "person", "the person": "person", "assistant": "assistant",
          "the assistant": "assistant", "shepherdr": "assistant"}
# What only the person may decide, whoever decides the rest
ONLY_THE_PERSON = ("an agent's trust, permission, sign-in or model prompt, a provider refusing an agent, a release, or "
                   "anything upstream")
LINE = {"person": "the person: ask them a decision with your question tool; `herdr-task ask` is for your Assistant's "
                  "guidance",
        "assistant": "your Assistant: ask it every decision with `herdr-task ask` (it answers, and brings the person only "
                     f"what it can't settle); your question tool only for what only the person may decide: {ONLY_THE_PERSON}"}
# The Assistant's settings note: what it does with such asks
ROW = {"person": "the person (a task asks them its decisions with its question tool, and you for guidance with "
                 "`herdr-task ask`)",
       "assistant": "you (a task asks you every decision with `herdr-task ask`, as a waiting line with ask=\"typed\": "
                    "answer it yourself from the person's instructions and the evidence, and hand up with "
                    "`herdr-task alert` only what you can't settle; " + ONLY_THE_PERSON.replace(", or ", " and ")
                    + " stay the person's)"}


def value_of(v, loose=False):
    """A settings value as "person" or "assistant" (web/shared/decides.ts decidesOf reads the file the same way); None
    for anything else. loose: --set's other spellings too ("me", "shepherdr")."""
    v = str(v).strip().lower() if isinstance(v, str) else ""
    return VALUES.get(v) if loose else v if v in LINE else None


def decides(s, t, space=None):
    """(value, by): the task's own --set decides, else tasks.decides in its settings (its repo's, then Everywhere's).
    by: None for Herdr's default."""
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
    """(text, value, by) of the brief's Settings block line."""
    v, by = decides(s, t, space)
    return LINE[v], v, by


def brief_words(s, t, ht, folder):
    """The closing line's words after its ask sentence: "" while the person decides (the brief as before)."""
    if decides(s, t)[0] != "assistant":
        return ""
    return (f" Your Assistant decides this task's questions: this replaces \"ask the person with your question tool\" "
            f"wherever the rules above say it, while you work. Ask every decision (design, scope, how to finish or hand "
            f"in) with `{ht} ask {s.ref(t)} --folder {folder}` and end your turn: your Assistant answers it, and brings "
            f"the person only what it can't settle. Keep your question tool only for what only the person may decide: "
            f"{ONLY_THE_PERSON}.")


def row(cfg):
    """assistant_settings.rows' line for the resolved settings cfg: (key, label, text, value, parts)."""
    v = value_of((cfg.get("tasks") or {}).get(KEY)) or DEFAULT
    return (KEY, LABEL, ROW[v], v, [("tasks", KEY)])


def repo_words(t):
    """assistant_settings.repo_lines' words for a repo's own tasks.decides, or None."""
    v = value_of(t.get(KEY))
    return f"{LABEL} {'the Assistant' if v == 'assistant' else 'the person'}" if v else None


def not_new(changed, had):
    """settings_pass, the rows that changed: an Assistant told its settings before this row existed isn't sent it while
    it says the default (as before); its label notes it. [] when nothing else changed."""
    if changed is None or had is None or KEY in had:
        return changed
    return [r for r in changed if not (r.get("key") == KEY and r.get("value") == DEFAULT)]
