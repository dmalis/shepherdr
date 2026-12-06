"""What a Claude Code agent starts without (dmalis/shepherdr#1147): Settings' list per role ("Task agents start without",
"Chats start without") and a task agent's command output, passed at launch as Claude Code's own --settings keys
(deniedMcpServers, skillOverrides, enabledPlugins, bashOutputMaxChars). Nothing is written to the developer's files.

Interface: apply(argv, role, s, space=None, cwd=None) -> argv, role "task" or "chat", s the store (or anything with
loc["folder"]: whose settings count). A list's entries:
mcp:<server>, skill:<name> (hidden), name-only:<name> (listed without its description, still callable),
plugin:<name>@<marketplace>. skillOverrides doesn't reach a plugin's skills: leave the plugin out.

Chosen: deniedMcpServers, not --strict-mcp-config, which would need every kept server's definition (with its secrets)
copied into the launch, and makes Claude Code exit where an organisation manages MCP. Codex has none of these keys and
starts as it did, as do Claude reviewers (launch.py: no MCP servers or skills already)."""

import json
import os

from .settings import read_settings, setting_sources, settings_for

# role: (its list's section and key, its command output's key in "tasks" or None: Claude Code's own)
ROLES = {"task": ("tasks", "starts_without", "command_output"), "chat": ("agents", "chats_start_without", None)}
# What this added, noted in the launch's own --settings: a resume keeps those, so it takes this back first and adds what
# Settings says now. An env var, as "env" is a key Claude Code documents; nothing else reads it.
NOTE = "SHEPHERDR_STARTS_WITHOUT"


def apply(argv, role, s, space=None, cwd=None):
    """argv (a start's, words before its claude word kept) with what Settings says `role` starts without for s's folder
    in `space`, cwd where the agent runs (default: that folder). Anything but Claude Code, or a --settings it can't read,
    as it is. Never raises: a list never stops a start."""
    out = [str(a) for a in argv or []]
    try:
        from .launch import _settings_in, _with_settings
        at = next((i for i, a in enumerate(out) if (i == 0 or not a.startswith("-")) and os.path.basename(a) in ("claude", "codex")), -1)
        if at < 0 or os.path.basename(out[at]) != "claude":
            return out
        claude = out[at:]
        cur, i = _settings_in(claude)
        if i is None and "--settings" in claude[:-1]:
            return out
        merged = _added(_taken_back(cur), *_wanted(role, s, space, cwd or s.loc["folder"]))
        return out if merged == cur else out[:at] + _with_settings(claude, i, merged)
    except Exception:  # noqa: BLE001
        return out


def _wanted(role, s, space, cwd):
    """(MCP servers, {skill: "off" or "name-only"}, plugins, command output or None) for `role` now. Shepherdr's own
    default yields to what the developer's Claude Code settings say; what they set in Shepherdr's settings does not."""
    d = read_settings()
    got, source = settings_for(s, space, d), setting_sources(s, space, d)
    theirs = _their_settings(cwd)
    section, key, output_key = ROLES[role]
    entries = got[section].get(key)
    default = source.get(f"{section}.{key}") == "default"
    servers, skills, plugins = [], {}, []
    for entry in entries if isinstance(entries, list) else []:
        kind, _, name = str(entry).partition(":")
        name = name.strip()
        if not name:
            continue
        if kind == "mcp":
            servers.append(name)
        elif kind in ("skill", "name-only") and not (default and name in theirs["skills"]):
            skills[name] = "off" if kind == "skill" else "name-only"
        elif kind == "plugin" and "@" in name and not (default and name in theirs["plugins"]):
            plugins.append(name)
    output = got["tasks"].get(output_key) if output_key else None
    if not isinstance(output, int) or isinstance(output, bool) or output <= 0 or (
            theirs["output"] and source.get(f"tasks.{output_key}") == "default"):
        output = None
    return servers, skills, plugins, output


def _their_settings(cwd):
    """What the developer's own Claude Code settings (the project's, then their user file) already say."""
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    files = ([os.path.join(cwd, ".claude", "settings.local.json"), os.path.join(cwd, ".claude", "settings.json")] if cwd else []) \
        + [os.path.join(home, "settings.json")]
    out = {"skills": set(), "plugins": set(), "output": False}
    for path in files:
        try:
            with open(path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        d = d if isinstance(d, dict) else {}
        out["skills"] |= set(d["skillOverrides"]) if isinstance(d.get("skillOverrides"), dict) else set()
        out["plugins"] |= set(d["enabledPlugins"]) if isinstance(d.get("enabledPlugins"), dict) else set()
        env = d.get("env") if isinstance(d.get("env"), dict) else {}
        out["output"] = out["output"] or "bashOutputMaxChars" in d or "BASH_MAX_OUTPUT_LENGTH" in env
    return out


def _added(cur, servers, skills, plugins, output):
    """Settings cur with these added where cur says nothing of its own, and the note of what was."""
    out = dict(cur)
    ours = {}
    denied = list(out.get("deniedMcpServers") or [])
    had = {x.get("serverName") for x in denied if isinstance(x, dict)}
    new = [n for n in dict.fromkeys(servers) if n not in had]
    if new:
        out["deniedMcpServers"] = denied + [{"serverName": n} for n in new]
        ours["mcp"] = new
    for kind, key, want in (("skills", "skillOverrides", skills), ("plugins", "enabledPlugins", dict.fromkeys(plugins, False))):
        have = dict(out.get(key) or {})
        new = {n: v for n, v in want.items() if n not in have}
        if new:
            out[key] = {**have, **new}
            ours[kind] = list(new)
    if output and "bashOutputMaxChars" not in out:
        out["bashOutputMaxChars"] = output
        ours["output"] = True
    if ours:
        out["env"] = {**(out.get("env") or {}), NOTE: json.dumps(ours, separators=(",", ":"))}
    return out


def _taken_back(cur):
    """Settings cur without what an earlier start of the same agent added (its note says what)."""
    env = cur.get("env")
    if not isinstance(env, dict) or NOTE not in env:
        return cur
    ours = json.loads(env[NOTE])
    out = dict(cur)
    out["env"] = {k: v for k, v in env.items() if k != NOTE}
    out["deniedMcpServers"] = [x for x in out.get("deniedMcpServers") or []
                               if not (isinstance(x, dict) and x.get("serverName") in ours.get("mcp", []))]
    for kind, key in (("skills", "skillOverrides"), ("plugins", "enabledPlugins")):
        out[key] = {k: v for k, v in (out.get(key) or {}).items() if k not in ours.get(kind, [])}
    if ours.get("output"):
        out.pop("bashOutputMaxChars", None)
    return {k: v for k, v in out.items() if k not in ("env", "deniedMcpServers", "skillOverrides", "enabledPlugins") or v}
