"""Build to last (dmalis/shepherdr#794): an advice setting, on by default, that asks a task's agents to build for the
next change as well as this one. Kept as tasks.build_to_last (true or false) in the settings file, Everywhere's or a
repo's. Shepherdr can't check it was followed, so Settings shows it as Advice (VISION.md, promise 8).

On, its words reach each agent from here, never from upstream's templates (fork-patch: "Keep the templates as they
are"):
- the worker's (WORKER) as its brief's Settings block line (settings.task_settings), which `show` prints too;
- the reviewer's (REVIEWER) in the prompt Herdr writes for each round (review_records.prompt_for); a reviewer the
  worker starts itself gets them through that same Settings line, which says to put them in its prompt;
- the Assistant's (PLAN, KEEP) as its settings note's row (assistant_settings.rows): its session hears them at every
  start, and a running one again when the setting changes.
Off, none of them is sent: the Settings line says only "off", and the reviewer's prompt and the Assistant's row carry
none of the words. The words are #794's, as written; they name no skill."""

KEY, LABEL = "build_to_last", "Build to last"
DEFAULT = True

# P3, the worker's
WORKER = ("Build for the next change, not only this one. Before you write, find the code that already owns this and change "
          "it there, never a second way beside it. Use the project's own words for its things (its docs, its screens, the "
          "names already in the code) in code, tests and messages. Put new behaviour behind a small interface and test it "
          "through that interface, with expected values that don't come from the code under test. Follow the project's own "
          "written rules and recorded decisions where it keeps any. What should change but is outside your task goes in "
          "your ready details as a follow-up, never into this change. Where your CLI has a skill that fits a step, use it.")
# P2, the reviewer's
REVIEWER = ("Also read the change as whoever changes this area next: a second way to do what the project already does in "
            "one place, a new name for a thing the project already names, a test that only repeats the code or reaches past "
            "the interface, a rule in the project's own instruction files it breaks. Each is a finding like any other, with "
            "file, line and level. One that only makes the next change harder is minor, unless the project's own files say "
            "it is more: it goes under \"Follow-up:\", first in that list.")
# P5, the Assistant's plan: how an ask is split, then what each task's prompt holds
PLAN = ("Each task is one behaviour through every layer it needs, small enough that one agent can hold all of it; an ask "
        "too big for that starts with a task that writes the plan, and the building tasks come after it. Each gets a short "
        "title for the person and a full prompt: the goal, the files in scope, the code that owns this today and the "
        "interface to keep or change, the project's words for the things involved, what is left out, what done looks "
        "like, how to check it, and \"don't merge or start other agents\". Read the code for these yourself: the person "
        "is asked only for decisions, never for facts the project can tell you.")
# P6, what the Assistant keeps of a ready task
KEEP = ("A ready task's follow-ups about the code's shape (a second way to do one thing, a wrong name, a test that proves "
        "little) are kept, not dropped. When two tasks leave one in the same area, add one small cleanup task for that "
        "area with both in its brief and don't start it: it waits under Up next. Say so in one line. Never ask about it.")

OFF = "off"
SELF_REVIEW = " A reviewer you start yourself gets this line in its prompt, word for word: "
REVIEWER_HEAD = "Build to last (the person's setting, advice): "
ROW_ON = "on (advice: Shepherdr doesn't check it). When you split an ask into tasks: "
ROW_OFF = "off (nothing about building for the next change goes to tasks)"
# switch_offer's card: the value in a few words
OFFER = {"on": "on (advice: tasks build for the next change too, and reviewers read for it)", "off": "off"}


def value_of(v):
    """A settings value as True or False; None for anything else (web/shared/task-groups.ts buildToLastOf reads the file
    the same way)."""
    return v if isinstance(v, bool) else None


def on_in(cfg):
    """tasks.build_to_last in resolved settings cfg (settings_for's or assistant_settings.resolve's), else DEFAULT."""
    v = value_of((cfg.get("tasks") or {}).get(KEY))
    return DEFAULT if v is None else v


def on(s, t=None, space=None):
    """(on, by) for a task's folder: its repo's, then Everywhere's, else DEFAULT; by: who set a value that isn't the
    default (settings.by_layer), None for the default. A settings file that can't be read keeps the default."""
    try:
        from .settings import by_layer, settings_for
        space = space or (t or {}).get("space")
        v = on_in(settings_for(s, space))
        return v, by_layer(s, space, "tasks", KEY, v, DEFAULT)
    except Exception:  # noqa: BLE001
        return DEFAULT, None


def line(s, t, space=None, self_review=False):
    """(label, text, value, by) of the Settings block's line. self_review: review is on and the worker starts its own
    reviewer (Herdr doesn't write its prompt), so the line hands it the reviewer's words too."""
    v, by = on(s, t, space)
    if not v:
        return LABEL, OFF, False, by
    return LABEL, WORKER + (SELF_REVIEW + REVIEWER if self_review else ""), True, by


def reviewer_part(s, t):
    """The reviewer's prompt part Herdr writes, or "" while off."""
    return REVIEWER_HEAD + REVIEWER if on(s, t)[0] else ""


def row(cfg):
    """assistant_settings.rows' line for the resolved settings cfg: (key, label, text, value, parts)."""
    v = on_in(cfg)
    return (KEY, LABEL, ROW_ON + PLAN + " " + KEEP if v else ROW_OFF, "on" if v else "off", [("tasks", KEY)])


def repo_words(t):
    """assistant_settings.repo_lines' words for a repo's own tasks.build_to_last, or None."""
    v = value_of(t.get(KEY))
    return None if v is None else f"{LABEL} {'on' if v else 'off'}"
