"""The contract: the typed protocol (protocol/ at the repo's root) read in Python, the same way
service/protocol/contract.ts reads it in TypeScript. Nothing sends with it yet: Delivery will.

Interface:
  Contract.load(data=None)          the registry, the schemas and the built-in role profiles. data defaults to
                                    protocol_gen.DATA, generated from protocol/ (bin/protocol-gen), so an installed
                                    copy that has no protocol/ folder reads the same contract.
  contract.role_problems(profile)   why a role profile is refused ([] when it is taken): its schema, then the
                                    registry (a kind it sends must list its position as a sender).
  contract.lint()                   what keeps the set small: every act a kind, every opener a closer, every kind a
                                    reader, outcomes its closer allows, limits the schemas agree with.
  contract.stall_limit(table, value) G7's limit in minutes for an agent state, a mark or a held cause; None is an
                                    explicit none.
  contract.seen(mark)               what a sender sees of a mark: delivered, not-delivered, not-yet-confirmed or
                                    withdrawn (kinds.json's seen; Delivered only from taken, layer 9).
  contract.conversations(roles=(), may_settle=None)
                                    an in-memory book of conversations; .take(message, caller) checks one message in
                                    protocol/README.md's order and answers as a fixture step does. caller, the caller
                                    check's answer, is required: it is the sender, whatever the message's from says.

The check order, the refusals and every transition come from kinds.json; nothing here names a kind except through
it. Fixtures in protocol/fixtures are the tests both languages must pass with the same answers.
"""
import decimal
import json
import math
import posixpath
import re

from . import protocol_gen as gen
from .protocol_gen import (Act, AnswerOutcome, Closer, ConversationState as State, Delivery, Expect, Kind, Position, Reach, Refusal,
                           ResultOutcome, RoleScope, WakeParty, Writes)

# ---- JSON Schema, draft-07: the keywords protocol/schemas use, and no more ---------------------------------------
# An unknown keyword raises, so a schema change that needs a new one fails loudly in both languages at once.
_IGNORED = {"$schema", "$id", "title", "description", "definitions", "$comment", "examples", "default"}
_DATE_TIME = re.compile(
    r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[Tt]([01][0-9]|2[0-3]):[0-5][0-9]:([0-5][0-9]|60)(\.[0-9]+)?"
    r"([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])\Z")


def canonical(value):
    """One JSON text per value: sorted keys, no spaces, unicode as is, and each number as the double JavaScript reads
    and writes it (3800.0 and 3800 are 3800; 1e21 and 10**21 are 1e+21), so a retry's print is the same in both
    languages. Also how two values are compared."""
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + canonical(value[k]) for k in sorted(value)) + "}"
    if isinstance(value, list):
        return "[" + ",".join(canonical(x) for x in value) + "]"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _js_number(float(value))
    return json.dumps(value, ensure_ascii=False)


def as_doubles(value):
    """The contract's one numeric domain, JSON's number as JavaScript holds it: every number becomes the nearest
    double (10**21 is 1e21, 2**53 + 1 is 2**53). A number no double holds (1e400, NaN) raises ValueError."""
    if isinstance(value, dict):
        return {k: as_doubles(v) for k, v in value.items()}
    if isinstance(value, list):
        return [as_doubles(v) for v in value]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            f = float(value)
        except OverflowError:
            raise ValueError("a number no double holds") from None
        if not math.isfinite(f):
            raise ValueError("a number no double holds")
        return f
    return value


def _js_number(f):
    """ECMAScript's Number::toString: the shortest digits that read back, placed by its rules."""
    if f == 0:
        return "0"
    if not math.isfinite(f):
        raise ValueError("not a JSON number")
    _, digits, exp = decimal.Decimal(repr(abs(f))).normalize().as_tuple()
    d = "".join(map(str, digits))
    k, n = len(d), len(d) + exp
    s = "-" if f < 0 else ""
    if k <= n <= 21:
        return s + d + "0" * (n - k)
    if 0 < n <= 21:
        return s + d[:n] + "." + d[n:]
    if -6 < n <= 0:
        return s + "0." + "0" * -n + d
    e = n - 1
    return s + d[0] + ("." + d[1:] if k > 1 else "") + "e" + ("+" if e >= 0 else "-") + str(abs(e))


def _type_of(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    return "object"


def _is_type(v, t):
    got = _type_of(v)
    if t == "integer":
        return got == "number" and float(v).is_integer()
    return got == t


_PATTERNS = {}


def _pattern(p):
    # JavaScript's $ (no m flag) is the very end; Python's also matches before a last newline
    if p not in _PATTERNS:
        _PATTERNS[p] = re.compile(re.sub(r"(?<!\\)\$$", r"\\Z", p))
    return _PATTERNS[p]


def _path(path):
    out = ""
    for p in path:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else p)
    return out


def schema_errors(schemas, schema_id, value):
    """The one call into the schema checker: [(path, keyword, limit, got)], [] when value is valid. schemas is
    protocol_gen.DATA["schemas"]. Everything else reads the schemas as data (follow), so a library can replace the
    checker here alone (the library research may; TypeScript's twin is schema.ts's schemaErrors). Each error once,
    in the order found, however many branches found it."""
    return list(dict.fromkeys(Schemas(schemas).errors(schema_id, value)))


def follow(docs, base, ref):
    """A $ref read as data: (the schema id it lands in, the node). docs is every schema by its $id."""
    file, _, frag = ref.partition("#")
    sid = posixpath.normpath(posixpath.join(posixpath.dirname(base), file)) if file else base
    node = docs[sid]
    for part in [p for p in frag.split("/") if p]:
        node = node[part]
    return sid, node


class Schemas:
    """The checker behind schema_errors: every schema by its $id, errors(schema_id, value) and valid()."""

    def __init__(self, schemas):
        self.by_id = {s["$id"]: s for s in schemas.values()}

    def _resolve(self, base, ref):
        # Only a relative file and a plain pointer: an absolute URI, an anchor, an escape (~ or %) or an empty token
        # would be misread here, so it is refused (docs/specs/layers/2-the-contract.md, the official suite's cases)
        file, _, frag = ref.partition("#")
        if ":" in file or file.startswith("/") or (frag and (not frag.startswith("/") or "~" in frag or "%" in frag
                                                             or "" in frag.split("/")[1:])):
            raise ValueError(f"protocol schema $ref not supported: {ref}")
        return follow(self.by_id, base, ref)

    def errors(self, schema_id, value):
        out = []
        self._check(schema_id, self.by_id[schema_id], value, [], out)
        return out

    def valid(self, schema_id, value):
        return not self.errors(schema_id, value)

    def _check(self, base, s, v, path, out):
        if s is True:
            return
        if s is False:
            out.append((_path(path), "false", None, None))
            return
        if isinstance(s.get("items"), list) or ("$id" in s and s is not self.by_id.get(base)):
            raise ValueError("protocol schema form not supported: array-form items, or an $id below a schema's root")
        if "$ref" in s:  # draft-07: $ref ignores its siblings
            sid, node = self._resolve(base, s["$ref"])
            self._check(sid, node, v, path, out)
            return
        for key in s:
            if key not in _IGNORED and key not in _KEYWORDS and key not in ("then", "else"):
                raise ValueError(f"protocol schema keyword not supported: {key}")

        def bad(keyword, limit=None, got=None):
            out.append((_path(path), keyword, limit, got))

        def sub(schema, value, p=path):
            e = []
            self._check(base, schema, value, p, e)
            return e

        t = s.get("type")
        if t is not None:
            if not any(_is_type(v, x) for x in (t if isinstance(t, list) else [t])):
                bad("type")
                return
        if "enum" in s and canonical(v) not in [canonical(x) for x in s["enum"]]:
            bad("enum")
        if "const" in s and canonical(v) != canonical(s["const"]):
            bad("const")
        if isinstance(v, str):
            n = len(v)  # code points, as TypeScript's [...s].length
            if "minLength" in s and n < s["minLength"]:
                bad("minLength", s["minLength"], n)
            if "maxLength" in s and n > s["maxLength"]:
                bad("maxLength", s["maxLength"], n)
            if "pattern" in s and not _pattern(s["pattern"]).search(v):
                bad("pattern")
            if s.get("format") == "date-time" and not _DATE_TIME.match(v):
                bad("format")
        if _type_of(v) == "number":
            if "minimum" in s and v < s["minimum"]:
                bad("minimum", s["minimum"], v)
            if "maximum" in s and v > s["maximum"]:
                bad("maximum", s["maximum"], v)
        if isinstance(v, list):
            if "minItems" in s and len(v) < s["minItems"]:
                bad("minItems", s["minItems"], len(v))
            if "maxItems" in s and len(v) > s["maxItems"]:
                bad("maxItems", s["maxItems"], len(v))
            if s.get("uniqueItems") and len({canonical(x) for x in v}) != len(v):
                bad("uniqueItems")
            if "items" in s:
                for i, x in enumerate(v):
                    out.extend(sub(s["items"], x, path + [i]))
            if "contains" in s and not any(not sub(s["contains"], x, path + [i]) for i, x in enumerate(v)):
                bad("contains")
        if isinstance(v, dict):
            for k in s.get("required", []):
                if k not in v:
                    bad("required:" + k)
            if "minProperties" in s and len(v) < s["minProperties"]:
                bad("minProperties", s["minProperties"], len(v))
            if "maxProperties" in s and len(v) > s["maxProperties"]:
                bad("maxProperties", s["maxProperties"], len(v))
            props = s.get("properties", {})
            for k, x in v.items():
                if k in props:
                    out.extend(sub(props[k], x, path + [k]))
                elif "additionalProperties" in s:
                    if s["additionalProperties"] is False:
                        bad("additionalProperties:" + k)
                    else:
                        out.extend(sub(s["additionalProperties"], x, path + [k]))
                if "propertyNames" in s and sub(s["propertyNames"], k, path + [k]):
                    bad("propertyNames:" + k)
            for k, dep in s.get("dependencies", {}).items():
                if k in v:
                    if isinstance(dep, list):
                        for d in dep:
                            if d not in v:
                                bad("dependencies:" + k)
                    else:
                        out.extend(sub(dep, v))
        for x in s.get("allOf", []):
            out.extend(sub(x, v))
        if "anyOf" in s:
            tries = [sub(x, v) for x in s["anyOf"]]
            if all(tries):
                out.extend(e for t in tries for e in t if e[1] == "maxLength")
                bad("anyOf")
        if "oneOf" in s:
            tries = [sub(x, v) for x in s["oneOf"]]
            matched = sum(1 for t in tries if not t)
            if matched != 1:
                if not matched:  # named only when no branch matched, as Ajv does
                    out.extend(e for t in tries for e in t if e[1] == "maxLength")
                bad("oneOf")
        if "not" in s and not sub(s["not"], v):
            bad("not")
        if "if" in s:
            branch = s.get("then") if not sub(s["if"], v) else s.get("else")
            if branch is not None:
                out.extend(sub(branch, v))


# The outcomes that end work as finished, so its landing comes first (the open-under refusal): a task's three, and done
_ENDS = (ResultOutcome.DONE, ResultOutcome.MERGED, ResultOutcome.CLOSED, ResultOutcome.ABANDONED)

_KEYWORDS = {"$ref", "type", "enum", "const", "minLength", "maxLength", "pattern", "format", "minimum", "maximum",
             "minItems", "maxItems", "uniqueItems", "items", "contains", "required", "minProperties",
             "maxProperties", "properties", "additionalProperties", "propertyNames", "dependencies", "allOf",
             "anyOf", "oneOf", "not", "if"}

# ---- addresses ----------------------------------------------------------------------------------------------------
_ADDRESS = re.compile(r"^([a-z][a-z0-9-]*):(?:([A-Za-z0-9._-]+):)?([A-Za-z0-9._/-]+?)(?:#([0-9]+))?\Z")
_TOPIC = "topic:"


class Party:
    """One address, read: its position (developer, shepherdr, assistant, staff, topic, or None for a role no
    profile names), its role's profile, and the task or project it lives in."""

    def __init__(self, address, profiles):
        self.address = address
        self.profile = None
        self.home = None
        if address in (Position.DEVELOPER, Position.SHEPHERDR):
            self.position = Position(address)
        elif isinstance(address, str) and address.startswith(_TOPIC):
            self.position = Position.TOPIC
        else:
            m = _ADDRESS.match(address) if isinstance(address, str) else None
            self.profile = profiles.get(m.group(1)) if m else None
            self.position = Position(self.profile["position"]) if self.profile else None
            self.home = m.group(3) if m else None

    @property
    def scope(self):
        return RoleScope(self.profile["scope"]) if self.profile else None


# ---- the contract -------------------------------------------------------------------------------------------------
class Answer:
    """What the protocol answers for one message: expect is accepted, duplicate, invalid or {"refused": reason};
    state, the states it changed; reaches, how it reaches each recipient; limit, the length rules it broke."""

    def __init__(self, expect, state=None, reaches=None, limit=None):
        self.expect = expect
        self.state = state or {}
        self.reaches = reaches or {}
        self.limit = limit

    @property
    def refused(self):
        return self.expect.get("refused") if isinstance(self.expect, dict) else None

    def as_dict(self):
        """Plain JSON, the same shape TypeScript's answer has: what the parity test compares."""
        d = {"expect": self.expect, "state": self.state, "reaches": self.reaches}
        if self.limit:
            d["limit"] = self.limit
        return json.loads(canonical(d))


def _refused(reason):
    return Answer({"refused": Refusal(reason)})


class Contract:
    def __init__(self, data):
        self.registry = data["kinds"]
        self.schemas = data["schemas"]  # checked only through schema_errors
        self.schema_docs = {s["$id"]: s for s in self.schemas.values()}  # read as data
        self.kinds = self.registry["kinds"]
        self.acts = self.registry["acts"]
        self.builtin = {p["role"]: p for p in data["roles"].values()}
        # the states an obligation is still live in: those a resolve may close (kinds.json's acts' moves)
        self.live = tuple(self.acts[Act.RESOLVE]["moves"]["from"])

    @classmethod
    def load(cls, data=None):
        return cls(data if data is not None else gen.DATA)

    # -- roles --
    def role_problems(self, profile, others=None):
        """[] when the registry takes this profile beside the others (the built-ins by default)."""
        errs = schema_errors(self.schemas, "role.schema.json", profile)
        if errs:
            return [f"schema: {p or '(profile)'} {k}" for p, k, _, _ in errs]
        out = []
        others = self.builtin if others is None else others
        if profile["role"] in others and others[profile["role"]] is not profile:
            out.append(f"the role {profile['role']} exists already")
        pos = profile["position"]
        for k in profile["sends"]:
            if k not in self.kinds:
                out.append(f"sends {k}: no such kind")
            elif pos not in self.kinds[k]["from"]:
                out.append(f"sends {k}: only {', '.join(self.kinds[k]['from'])} send it")
        for k in profile["receives"]:
            if k not in self.kinds:
                out.append(f"receives {k}: no such kind")
            elif pos not in self.kinds[k]["to"]:
                out.append(f"receives {k}: only {', '.join(self.kinds[k]['to'])} receive it")
        for s in profile.get("subscribes", []):
            if s["kind"] not in self.kinds:
                out.append(f"subscribes to {s['kind']}: no such kind")
        if profile["writes"] == Writes.CODE and profile["scope"] == RoleScope.TASK and any(
                o["writes"] == Writes.CODE and o["scope"] == RoleScope.TASK and o["role"] != profile["role"]
                for o in others.values()):
            out.append("a task has one writer already")
        return out

    # -- the set stays small --
    def lint(self):
        """Every act has a kind and its schema lists the same kinds as the registry; every opener has a closer whose
        payload can carry each of its outcomes; every kind has a reader; no staff-only kind reaches the developer;
        the registry's limits are the schemas'. [] when all hold."""
        out = []
        for name in self.acts:
            mine = sorted(k for k, d in self.kinds.items() if d["act"] == name)
            if not mine:
                out.append(f"act {name} has no kind")
            listed = sorted(self.schema_docs[f"acts/{name}.schema.json"]["properties"]["kind"]["enum"])
            if listed != mine:
                out.append(f"act {name}: its schema lists {listed}, kinds.json {mine}")
        receivers = {k for p in self.builtin.values() for k in p["receives"]}
        for name, k in self.kinds.items():
            if not (name in receivers or Position.DEVELOPER in k["to"] or Position.TOPIC in k["to"]):
                out.append(f"kind {name} has no reader")
            if k["from"] == [Position.STAFF] and Position.DEVELOPER in k["to"]:
                out.append(f"kind {name}: staff writes to the developer")
            if self.acts[k["act"]]["opens"]:
                if not k.get("resolve_by"):
                    out.append(f"opener {name} has no closer")
                if not k.get("resolved_with"):
                    out.append(f"opener {name} has no resolve kind")
                for closer in k.get("resolved_with", []):
                    if closer not in self.kinds or self.kinds[closer]["act"] != Act.RESOLVE:
                        out.append(f"opener {name} closes with {closer}, not a resolve kind")
                        continue
                    allowed = self._outcomes_of(closer)
                    for o in k.get("outcomes", []):
                        if o not in allowed:
                            out.append(f"opener {name}: outcome {o} is not one {closer} can carry")
                for o in k.get("wakes", {}).get("on", []):
                    if o not in k.get("outcomes", []):
                        out.append(f"opener {name} wakes on {o}, not one of its outcomes")
            for target in k.get("direct_on", []):
                if target not in self.kinds or not self.acts[self.kinds[target]["act"]]["opens"]:
                    out.append(f"kind {name} directs {target}, which opens nothing")
        for closer in [k for k, d in self.kinds.items() if d["act"] == Act.RESOLVE]:
            if not any(closer in d.get("resolved_with", []) for d in self.kinds.values()):
                out.append(f"resolve kind {closer} closes nothing")
        for table, values in (("agent_state", gen.AgentState), ("mark", gen.Mark), ("held_cause", gen.HeldCause)):
            have = set(self.registry["stall_limits"][table])
            for v in values:
                if v.value not in have:
                    out.append(f"stall_limits.{table} has no limit or explicit none for {v.value}")
            for extra in sorted(have - {v.value for v in values}):
                out.append(f"stall_limits.{table} names {extra}, not one of the set")
        for name, a in self.acts.items():
            mv = a["moves"]
            if a["opens"]:
                bad = mv is None or mv["from"] != [] or mv["to"] is None or "supersedes" not in mv
            else:  # an act on a conversation moves from at least one state, and only an opener supersedes
                bad = mv is not None and (mv["from"] == [] or "supersedes" in mv)
            if bad:
                out.append(f"act {name}: opens and its moves disagree")
        seen = self.registry["seen"]
        for v in gen.Mark:
            if v.value not in seen:
                out.append(f"seen has no delivery state for {v.value}")
        for mark, state in seen.items():
            if mark != "about" and state not in {s.value for s in gen.Seen}:
                out.append(f"seen.{mark} is {state}, not one of the set")
        limits = self.registry["limits"]
        common = self.schema_docs["common.schema.json"]["definitions"]
        for key, got in (("title_chars", common["ref"]["properties"]["title"]["maxLength"]),
                         ("option_label_chars", common["option"]["properties"]["label"]["maxLength"]),
                         ("summary_chars", common["ref"]["properties"]["summary"]["maxLength"])):
            if limits.get(key) != got:
                out.append(f"limits.{key} is {limits.get(key)}, the schema says {got}")
        return out

    def stall_limit(self, table, value):
        """G7: minutes before this agent state, mark or held cause shows as stalled; None is an explicit none."""
        sets = {"agent_state": gen.AgentState, "mark": gen.Mark, "held_cause": gen.HeldCause}
        return self.registry["stall_limits"][table][sets[table](value).value]  # a value outside the set: ValueError

    def seen(self, mark):
        """What a sender sees of this mark: delivered, not delivered, not yet confirmed, or withdrawn (#833,
        promise 2). kinds.json's seen table alone decides it; a value outside the marks: ValueError."""
        return gen.Seen(self.registry["seen"][gen.Mark(mark).value])

    def _outcomes_of(self, resolve_kind):
        node = self.schema_docs["acts/resolve.schema.json"]["definitions"][resolve_kind]["properties"]["outcome"]
        if "$ref" in node:
            _, node = follow(self.schema_docs, "acts/resolve.schema.json", node["$ref"])
        return node["enum"]

    def conversations(self, roles=(), may_settle=None, launch_live=None):
        return Conversations(self, roles, may_settle, launch_live)


class Conversations:
    """One machine's book of messages and conversations, in memory: what Delivery will keep on disk.
    may_settle(conversation id, sender) -> bool is Needs' answer to "may this sender settle it now" (Who decides);
    every sender may, without it. launch_live(conversation id) -> bool is the Review ledger's answer to "is a
    reviewer launch live under this work" (review_ledger.launch_live, layer 8): the schema can't see a launch, so a
    finished end waits for it as for anything open under it (open-under). None: no launch is ever live."""

    def __init__(self, contract, roles=(), may_settle=None, launch_live=None):
        self.c = contract
        self.profiles = dict(contract.builtin)
        for p in roles:
            self.profiles[p["role"]] = p
        self.may_settle = may_settle or (lambda _conversation, _sender: True)
        self.launch_live = launch_live or (lambda _conversation: False)
        self.messages = {}    # id -> {"print", "message", "answer"}
        self.convs = {}       # opener id -> {"kind", "message", "state", "holds", "revision"}
        self.states = {}      # id -> state: conversations, and superseded facts (kinds.json's re-on-inform)
        self.project_of = {}  # a task's home -> the project of the Assistant that made it

    def party(self, address):
        return Party(address, self.profiles)

    def state(self, mid):
        return self.states.get(mid)

    def _same_task(self, a, b):
        if a.scope == b.scope:
            return a.home == b.home
        task, proj = (a, b) if a.scope == RoleScope.TASK else (b, a)
        return self.project_of.get(task.home) == proj.home

    def _is(self, closer, sender, opener):
        """Is sender the party kinds.json's closer word names, for this opener?"""
        if closer == Closer.SENDER:
            return sender == opener["from"]
        if closer == Closer.RECIPIENT:
            return sender in opener["to"]
        p = self.party(sender)
        if closer == Closer.ASSISTANT:  # the Assistant of this conversation, never another project's
            return p.position == Position.ASSISTANT and (sender == opener["from"] or sender in opener["to"])
        return p.position == closer

    def _under(self, cid):
        """Every conversation whose re chain reaches cid."""
        out = []
        for oid, conv in self.convs.items():
            seen, up = set(), conv["message"].get("re")
            while up is not None and up not in seen:
                if up == cid:
                    out.append(oid)
                    break
                seen.add(up)
                up = self.convs[up]["message"].get("re") if up in self.convs else None
        return out

    def _held_homes(self):
        """Who a hold holds: the recipients of a live conversation with a hold. A hold ends with its task, so a closed
        task's holds hold no one (contract.ts's heldHomes)."""
        homes = set()
        for conv in self.convs.values():
            if conv["holds"] and conv["state"] in self.c.live:
                homes.update(self.party(a).home for a in conv["message"]["to"])
        return homes

    def _shape(self, m):
        """Checks 1 to 3 of protocol/README.md's order: its version, its kind, its schema and act. None: it passes."""
        c = self.c
        v = m.get("v")
        if _type_of(v) == "number" and float(v).is_integer() and v > c.registry["version"]:
            return _refused(Refusal.UNSUPPORTED_VERSION)
        kind = m.get("kind")
        if isinstance(kind, str) and kind not in c.kinds and _KIND.match(kind):
            return _refused(Refusal.UNKNOWN_KIND)
        errs = schema_errors(c.schemas, "envelope.schema.json", m)
        if errs or c.kinds[kind]["act"] != m["act"]:
            limits = sorted((p, lim, got) for p, k, lim, got in errs if k == "maxLength")  # each once: schema_errors
            limit = [{"field": p, "limit": lim, "got": got} for p, lim, got in limits]
            return Answer(Expect.INVALID, limit=limit or None)
        if kind == Kind.QUESTION and not _parts_apart(m["payload"].get("parts")):  # one id per part
            return Answer(Expect.INVALID)
        return None

    def _parties(self, m):
        """Checks 5 and 6: who may send it and who may receive it. None: they may."""
        k = self.c.kinds[m["kind"]]
        kind = m["kind"]
        sender = self.party(m["from"])
        if sender.position is None or sender.position not in k["from"] or (
                sender.profile is not None and kind not in sender.profile["sends"]):
            return _refused(Refusal.WRONG_SENDER)
        for to in m["to"]:
            r = self.party(to)
            if r.position is None or r.position not in k["to"] or (
                    r.profile is not None and kind not in r.profile["receives"]):
                return _refused(Refusal.WRONG_RECIPIENT)
            if sender.position == Position.STAFF and r.position == Position.DEVELOPER:
                return _refused(Refusal.WRONG_RECIPIENT)
            if sender.position == Position.STAFF and r.position == Position.STAFF and not self._same_task(sender, r):
                return _refused(Refusal.WRONG_RECIPIENT)
        return None

    def refusal(self, message, caller):
        """What the contract says of one envelope on its own, before any record is written: checks 1 to 3, 5 and 6 of
        protocol/README.md's order (what needs the conversations, 4 and 7, is the record's). -> (the message as
        checked, None) when it passes, or (None, the Answer: invalid or {"refused": reason}). caller is the sender."""
        try:
            m = as_doubles(dict(message))
        except ValueError:
            return None, Answer(Expect.INVALID)
        m["from"] = caller
        bad = self._shape(m) or self._parties(m)
        return (None, bad) if bad else (m, None)

    def take(self, message, caller):
        """Check one message in protocol/README.md's order, record it when accepted, and answer as a fixture step
        does. caller is the caller check's answer (#750), required: from becomes it, whatever the message says, and
        with no verified caller (None) the message is invalid."""
        try:
            m = as_doubles(dict(message))  # one numeric domain, before any check or print
        except ValueError:
            return Answer(Expect.INVALID)
        m["from"] = caller
        c = self.c
        bad = self._shape(m)
        if bad:
            return bad
        mid = m["id"]
        printed = print_of(m)
        if mid in self.messages:
            first = self.messages[mid]
            if first["print"] != printed:
                return _refused(Refusal.SAME_ID_OTHER_PRINT)
            return Answer(Expect.DUPLICATE, first["answer"].state, first["answer"].reaches)
        bad = self._parties(m)
        if bad:
            return bad
        kind = m["kind"]
        k = c.kinds[kind]
        sender = self.party(m["from"])
        act = Act(m["act"])
        changes = {}
        effects = []  # run once every check passed
        extra = {}    # recipients a resolve adds (a covered question's asker), with how it reaches them
        re_id = m.get("re")
        p = m.get("payload", {})
        moves = c.acts[act]["moves"]  # the one transition table
        if c.acts[act]["opens"]:
            if re_id is not None and re_id not in self.convs:
                return _refused(Refusal.UNKNOWN_CONVERSATION)
            sup = m.get("supersedes")
            if sup is not None:
                old = self.convs.get(sup)
                if old is None:
                    return _refused(Refusal.UNKNOWN_CONVERSATION)
                if old["kind"] != kind or old["message"]["from"] != m["from"]:
                    return _refused(Refusal.WRONG_TARGET)
                if old["state"] not in moves["supersedes"]["from"]:
                    return _refused(Refusal.CLOSED)
                changes[sup] = State(moves["supersedes"]["to"])
            for cid in p.get("covers", []):
                if cid not in self.convs:
                    return _refused(Refusal.UNKNOWN_CONVERSATION)
                if self.convs[cid]["kind"] != Kind.QUESTION:
                    return _refused(Refusal.WRONG_TARGET)
                if "parts" in self.convs[cid]["message"]["payload"]:  # one pick can't answer each part
                    return _refused(Refusal.WRONG_TARGET)
                if self.convs[cid]["state"] not in c.live:  # settled once, never handed up again (#833, from #883)
                    return _refused(Refusal.CLOSED)
            changes[mid] = State(moves["to"])
        elif act == Act.INFORM:
            if re_id is not None and re_id not in self.messages:
                return _refused(Refusal.UNKNOWN_CONVERSATION)
            sup = m.get("supersedes")
            if sup is not None:
                old = self.messages.get(sup)
                if old is None:
                    return _refused(Refusal.UNKNOWN_CONVERSATION)
                om = old["message"]
                if om["kind"] != kind or om["from"] != m["from"] or any(
                        canonical(om.get("payload", {}).get(x)) != canonical(p.get(x)) for x in k.get("coalesce", [])):
                    return _refused(Refusal.WRONG_TARGET)
                if self.states.get(sup) == State.SUPERSEDED:
                    return _refused(Refusal.CLOSED)
                changes[sup] = State.SUPERSEDED
        else:
            conv = self.convs.get(re_id)
            if conv is None:
                return _refused(Refusal.UNKNOWN_CONVERSATION)
            ok = c.kinds[conv["kind"]]
            if ok["act"] not in c.acts[act]["on"]:
                return _refused(Refusal.WRONG_TARGET)
            if act == Act.ACCEPT and not ok.get("accept"):
                return _refused(Refusal.WRONG_TARGET)
            if act == Act.DIRECT and conv["kind"] not in k.get("direct_on", []):
                return _refused(Refusal.WRONG_TARGET)
            opener = conv["message"]
            op = opener.get("payload", {})
            if act == Act.RESOLVE:
                if kind not in ok["resolved_with"] or p.get("outcome") not in ok["outcomes"]:
                    return _refused(Refusal.WRONG_TARGET)
                if "pick" in p and "options" in op and p["pick"] not in [o["id"] for o in op["options"]]:
                    return _refused(Refusal.WRONG_TARGET)
                if conv["kind"] in (Kind.QUESTION, Kind.HAND_UP) and not _fits(op, p):  # words, never an invented pick
                    return _refused(Refusal.WRONG_TARGET)
                if not _answers_its_parts(op.get("parts"), p):
                    return _refused(Refusal.WRONG_TARGET)
            if conv["state"] not in moves["from"]:
                return _refused(Refusal.CLOSED)
            moved = State(moves["to"]) if moves["to"] is not None else None
            if act == Act.DIRECT and sender.position == Position.ASSISTANT and not any(
                    self._same_task(sender, self.party(a)) for a in opener["to"]):
                return _refused(Refusal.NOT_ALLOWED)   # another project's Assistant directs none of this one's tasks
            if act == Act.ACCEPT:
                if m["from"] not in opener["to"]:
                    return _refused(Refusal.NOT_ALLOWED)
                changes[re_id] = moved
            elif act == Act.WITHDRAW:
                if not any(self._is(x, m["from"], opener) for x in ok["withdraw_by"]):
                    return _refused(Refusal.NOT_ALLOWED)
                changes[re_id] = moved
            elif act == Act.RESOLVE:
                if not any(self._is(x, m["from"], opener) for x in ok["resolve_by"]):
                    return _refused(Refusal.NOT_ALLOWED)
                if ok.get("settle_rule") and not self.may_settle(re_id, m["from"]):
                    return _refused(Refusal.NOT_ALLOWED)
                if kind == Kind.ANSWER and "head" in op and "base" in op and (
                        p.get("head") != op["head"] or p.get("base") != op["base"]):
                    return _refused(Refusal.STALE)
                if p["outcome"] in _ENDS and (any(
                        self.convs[u]["state"] in c.live for u in self._under(re_id)) or self.launch_live(re_id)):
                    return _refused(Refusal.OPEN_UNDER)
                changes[re_id] = moved
                for cid in op.get("covers", []):
                    q = self.convs[cid]
                    if q["state"] in moves["from"]:
                        changes[cid] = moved
                        w = c.kinds[q["kind"]]["wakes"]
                        woken = w["party"] == WakeParty.SENDER and p["outcome"] in w["on"]
                        extra[q["message"]["from"]] = Reach.WAKE if woken else Reach.NEXT_TURN
            elif kind == Kind.HOLD:
                effects.append(lambda: conv["holds"].append({"id": mid, "from": m["from"]}))
            elif kind == Kind.RESUME:
                hold = next((h for h in conv["holds"] if h["id"] == p["hold"]), None)  # by its id, never the latest
                if not hold:
                    return _refused(Refusal.CLOSED)
                if not (m["from"] == hold["from"] or sender.position in (Position.DEVELOPER, Position.SHEPHERDR)):
                    return _refused(Refusal.NOT_ALLOWED)
                effects.append(lambda: conv["holds"].remove(hold))
            elif kind == Kind.AMEND:
                if p.get("revision") != conv["revision"] + 1:
                    return _refused(Refusal.STALE)
                effects.append(lambda: conv.__setitem__("revision", p["revision"]))
        reaches = self._reaches(m, k, extra)
        # every check passed: record it
        for f in effects:
            f()
        if c.acts[act]["opens"]:
            self.convs[mid] = {"kind": kind, "message": m, "state": State.OPEN, "holds": [], "revision": 1}
            if kind == Kind.TASK:
                for to in m["to"]:
                    self.project_of[self.party(to).home] = sender.home
        for cid, st in changes.items():
            self.states[cid] = st
            if cid in self.convs:
                self.convs[cid]["state"] = st
        answer = Answer(Expect.ACCEPTED, changes, reaches)
        self.messages[mid] = {"print": printed, "message": m, "answer": answer}
        return answer

    def _reaches(self, m, k, extra):
        """How the message reaches each recipient (kinds.json's delivery and wakes, the token rules)."""
        c = self.c
        out = {}
        held = self._held_homes()
        staff_named = any(self.party(a).position == Position.STAFF for a in m["to"])
        woken = None
        if m["act"] == Act.RESOLVE:
            conv = self.convs[m["re"]]
            w = c.kinds[conv["kind"]]["wakes"]
            if m["payload"]["outcome"] in w["on"]:
                if w["party"] == WakeParty.SENDER:
                    woken = conv["message"]["from"]
                else:
                    parent = self.convs.get(conv["message"].get("re"))
                    woken = parent["message"]["from"] if parent else None
        for to in list(m["to"]) + [a for a in extra if a not in m["to"]]:
            r = self.party(to)
            if r.position == Position.DEVELOPER or k["delivery"] == Delivery.SCREEN:
                how = Reach.SCREEN
            elif m["act"] == Act.RESOLVE:
                how = Reach.WAKE if to == woken or extra.get(to) == Reach.WAKE else Reach.NEXT_TURN
            elif k["delivery"] == Delivery.NEXT_TURN:
                how = Reach.NEXT_TURN
            elif m["kind"] == Kind.CHAT and r.position == Position.ASSISTANT and staff_named:
                how = Reach.NEXT_TURN  # kinds.json's developer-direct-to-staff: the Assistant's copy
            else:
                how = Reach.WAKE
            if how == Reach.WAKE and r.home in held and m["kind"] not in (Kind.HOLD, Kind.RESUME):
                how = Reach.HELD
            out[to] = how
        return out


def _parts_apart(parts):
    """A many-part question's parts each have their own id (an answer names a part by it)."""
    ids = [x["id"] for x in parts or []]
    return len(set(ids)) == len(ids)


def _answers_its_parts(parts, p):
    """One shape for a many-part question's answer (#833): answered, it names every part once by its id, each pick
    one of that part's own choices, a part with none answered in words, and no pick for the whole; no answer needed carries no parts; a question with no
    parts takes none."""
    if parts is None or p.get("outcome") != AnswerOutcome.ANSWERED:
        return "parts" not in p
    if "pick" in p or "parts" not in p:
        return False
    asked = {x["id"]: x for x in parts}
    named = [a["part"] for a in p["parts"]]
    if sorted(named) != sorted(asked):
        return False
    # a part with choices takes one of them; a part with none takes words, never an invented pick (#946's follow-up)
    return all(_words(a) and "pick" not in a if "options" not in asked[a["part"]]
               else "pick" not in a or a["pick"] in [o["id"] for o in asked[a["part"]]["options"]] for a in p["parts"])


def _words(a):
    return bool(str(a.get("words") or "").strip())


def _fits(q, p):
    """An answer fits a question or a hand-up with no choices and no parts only in words, never a pick (or blank words)
    invented for it (hand-up.json). One with choices or parts is checked by its own rules; a hand-up's card answers the
    questions it covers with its own choices (researcher.json)."""
    if p.get("outcome") != AnswerOutcome.ANSWERED or "options" in q or "parts" in q:
        return True
    return "pick" not in p and _words(p)


_KIND = re.compile(r"^[a-z][a-z0-9-]{0,39}\Z")
_PRINT = ("act", "kind", "from", "to", "re", "supersedes", "made", "body", "refs", "payload")  # print-is-the-whole-envelope


def print_of(m):
    """A message's print: canonical JSON of the whole envelope as sent (_PRINT), the same bytes on every retry. Its id
    and version are the key, and `space`, Delivery's own stamp, is outside it: a retry after a task moved is the same."""
    return canonical({f: m[f] for f in _PRINT if f in m})
