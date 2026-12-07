# Command output an agent can read (#1169)

Assistants read `shepherdr-task` and `shepherdr-secret` by script: `--json | jq`, and secrets by name. Each item
below is what a caller gets, and where it lives.

## `--json` is only JSON

- **The promise.** `add`, `start`, `show` and `list` with `--json` print one JSON value on stdout and nothing else.
  Strings are escaped as JSON escapes them (a prompt's newlines are `\n`, never a raw newline). Words for people,
  a warning among them (the task list past its size bound), go to stderr. Every `--json` answer goes through
  `output.say` (one `json.dumps`); `list` prints its own, also through `json.dumps`.
- **Checked on main, 7 Dec:** both already held. `json.dumps` escapes every control character, and the size
  warning (`Store.bound`) has gone to stderr since layer 5 (#941). What breaks `jq` is the caller's shell: zsh's
  `echo "$out" | jq` turns each `\n` escape back into a raw newline, and jq says "control characters must be
  escaped". No JSON encoding survives that echo (it rewrites `\\` and `\u000a` too), so the fix is in the words:
  each `--json` help says stdout is only JSON and to pipe it straight to jq (or `printf '%s'`), never through
  `echo`.
- **One answer with `--re` too** (found in review): `add`/`start` with `--re` record their result after the command
  said it (`applied_once.wrap`). Under `--json` that answer now waits for the record: saved, it prints as before; not
  saved, the one answer is `{"error": ..., ...the task as saved}` (`applied_once.NotRecorded`, carried by
  `cli._refused` as a save error's details are), never the task and then an error.
- **Guard:** a test through the real command (test/harness.py) adds a task whose prompt holds a newline, a tab and
  a bell, and with the list past its bound: stdout parses strictly as one JSON object and the warning is on stderr.

## `list --json`'s shape, in its help

One folder: an object `{folder, name, kind, tasks: [task, ...], archived, not_shown?}` (`archived`: how many are
archived and left out; `not_shown`: that in words). With `--all`: a list of those, one per folder. With
`--archived`: the same object, its `tasks` the archived ones, without `archived` and `not_shown`. A task in `tasks`
is what `show --json` gives, without show's extras.

## `show --json` names its worker's terminal

- **The word:** `terminal`, the same field `start --json` already gives: the address of its worker's terminal, the
  last agent started for the task (`agents[-1].address`, `t["agents"]` holds workers only; reviewers are in
  `reviewers`). `null` before its first start. It names the last one started, running or not: `live` says which
  agents run now. Read from another machine (`--on`), it carries that machine's name first, as `start`'s does
  (cli.py `remote`), in `show` and in each of `list`'s tasks (`--all` too). `live`'s addresses stay that machine's
  own, as before.
- **Where:** `output.view`, so `list --json`'s tasks carry it too.

## `shepherdr-secret run` and `env`: names apart or together, and under another name

- **Names:** `run A,B -- cmd` and `run A B -- cmd` mean the same; so do mixes (`A,B C`). The same for `env`. Still
  at most 32, each named like an environment variable.
- **Another name:** `NAME=ALIAS` gives the command (or the env file) the value of secret NAME as ALIAS, and not as
  NAME: `shepherdr-secret run CF_DEPLOY_TOKEN=CLOUDFLARE_API_TOKEN -- wrangler deploy`. ALIAS is named like an
  environment variable too. The vault is asked for NAME only, so the wall's broker (`serve`) is unchanged; the
  output masks the value whatever it is called. Two names given the same variable are refused before anything
  runs. The same NAME under two aliases gives both.
- **Where:** `bin/shepherdr-secret`, `names_arg` (one parser for run and env) and `cmd_run`/`cmd_env`; the help of
  both says it.
