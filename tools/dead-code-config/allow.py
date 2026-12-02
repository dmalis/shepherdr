"""tools/dead-code's allowlist for vulture: names that look unused to it and are not (docs/develop.md, "Finding dead code").

Vulture reads this file like the rest of the code and counts each name below as used. It matches by name only, so a line
here also hides a real dead function of the same name: write only what is reached by a string, a protocol or a library,
with why, and never a name just to quiet a report (delete the code, or ask whether it is reached some way not listed).
The file is read, never run."""

# --- reached by a string ------------------------------------------------------------------------------------------------
cmd_update_shepherdr  # cli.py: `__dict__["cmd_update" if a.channel else "cmd_update_shepherdr"]`

# --- a protocol or a library calls it, or reads what is set ------------------------------------------------------------
# mods/tasks/bin/shepherdr-task: the zipapp's own finder and loader (Python's import system calls them), and what it sets
dont_write_bytecode  # sys.dont_write_bytecode, read by the import system
has_location  # ModuleSpec's attribute, read by the import system
submodule_search_locations  # ModuleSpec's attribute, read by the import system
find_spec  # importlib's finder protocol (sys.meta_path calls it: the held package imports through it)
create_module  # importlib's loader protocol
get_source  # importlib's loader protocol (tracebacks and `inspect` read it)
formatter_class  # argparse: set on a subparser, read when it prints its help
