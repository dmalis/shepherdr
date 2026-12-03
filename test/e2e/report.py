"""The e2e run's report: report.json (everything each setup saw) and report.md (a person's read of it), written
after every setup so a crash keeps what ran. Nothing in it is the person's: the scratch repo's slug, clone names
and the agents' own words about a one-line project."""
import json
import os
import time

import setups


def verdict(o):
    if not o.result:
        return "not judged"
    return setups.verdict_word(o.result)


def mmss(s):
    s = int(s or 0)
    return f"{s // 60}:{s % 60:02d}"


def write(out, results, notes, slug, source=None):
    """`source`: the Shepherdr the run tested (its commit), so a report says which main it was."""
    os.makedirs(out, exist_ok=True)
    data = {"at": time.strftime("%Y-%m-%d %H:%M"), "repo": slug, "notes": notes, "source": source,
            "setups": [o.as_dict() for o in results]}
    with open(os.path.join(out, "report.json"), "w") as f:
        json.dump(data, f, indent=1, default=str)
    with open(os.path.join(out, "report.md"), "w") as f:
        f.write(markdown(results, notes, slug))
    page(out)


def markdown(results, notes, slug):
    lines = [f"# The whole task life, setup by setup ({time.strftime('%Y-%m-%d')})", "",
             f"Repo: {slug} (private scratch). Throwaway service and core.", "",
             "| Setup | Result | Why |", "|---|---|---|"]
    for o in results:
        lines.append(f"| {o.setup} | {verdict(o)} | {(o.result or (None, ''))[1]} |")
    for n in notes:
        lines += ["", f"Note: {n['what']} ({n['evidence'][:200]})"]
    for o in results:
        lines += ["", f"## {o.setup}: {verdict(o)}", ""]
        if o.not_run:
            lines.append(o.not_run)
            continue
        lines.append(f"Task {o.task or '(none)'}; last state {o.last_state}: {o.last_status or ''}")
        lines += ["", "Timeline:"] + [f"- {mmss(e['at'])} [{e['who']}] {e['what']}" for e in o.events]
        if o.waits:
            lines += ["", "Waits:"] + [f"- {mmss(w.get('from'))}–{mmss(w['to']) if w.get('to') else 'end'} on "
                                       f"{w['on']}: {w['why']}" for w in o.waits]
        if o.questions:
            lines += ["", "Questions:"] + [f"- {mmss(q['at'])} {q['by']} → {q.get('to', 'person')}"
                                           f"{' (asked again)' if q.get('repeated') else ''}: {q['text'][:200]} → "
                                           f"{_answer(q)}" for q in o.questions]
        if o.reach:
            lines += ["", f"The first answer's effect: {_reach(o.reach)}"]
        if o.setting:
            lines += ["", f"Setting: {_setting(o.setting)}"]
        if o.sends:
            lines += ["", "The person's messages:"] + [f"- {s['text'][:80]}… → {json.dumps(s.get('state'))[:160]}"
                                                       for s in o.sends]
        if o.unresolved:
            lines += ["", "Prompt checks left unresolved (no PASS):"] + [f"- {u}" for u in o.unresolved]
        if o.by_hand:
            lines += ["", "By hand:"] + [f"- {mmss(b['at'])} {b['what']}" for b in o.by_hand]
        if o.slots:
            lines += ["", "Reviewers: " + ", ".join(f"{s['agent']}: {s['outcome']}" for s in o.slots)]
        lines += ["", "Unproven in the hand-in:"] + ([f"- {u}" for u in o.unproven] or ["- (none named)"])
        if o.stalls:
            lines += ["", "Stalls:"] + [f"- {mmss(s['at'])} {s['for_s']} s in {s['state']}" for s in o.stalls]
        if o.problems:
            lines += ["", "Problems:"] + [f"- {p['what']}: {p['evidence'][:200]}" for p in o.problems]
    return "\n".join(lines) + "\n"


# ---- the proof page ---------------------------------------------------------------------------------------------

STYLE = """:root { color-scheme: light dark; --fg: #111; --bg: #fff; --muted: #666; --line: #ddd; --good: #1a7f37; --warn: #9a6700; --bad: #cf222e; --link: #1d4ed8; }
@media (prefers-color-scheme: dark) { :root { --fg: #eee; --bg: #111; --muted: #999; --line: #333; --good: #3fb950; --warn: #d29922; --bad: #f85149; --link: #8ab4f8; } }
* { box-sizing: border-box; }
body { margin: 0 auto; padding: 16px; max-width: 760px; font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; color: var(--fg); background: var(--bg); overflow-wrap: anywhere; }
h1 { font-size: 22px; line-height: 1.25; margin: 0 0 12px; }
h2 { font-size: 18px; margin: 28px 0 8px; }
h3 { font-size: 16px; margin: 16px 0 6px; }
p, ul, ol, table { margin: 0 0 14px; }
ul { padding-left: 20px; }
.muted, .t { color: var(--muted); font-size: 14px; }
.t { font-variant-numeric: tabular-nums; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 15px; }
th, td { text-align: left; padding: 6px 12px 6px 0; border-bottom: 1px solid var(--line); vertical-align: top; overflow-wrap: normal; }
th, td:first-child { white-space: nowrap; }
.probs li { margin-bottom: 8px; }
code { font: 13px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; }
details { border-top: 1px solid var(--line); padding: 10px 0; }
summary { cursor: pointer; font-weight: 600; min-height: 44px; display: flex; align-items: center; gap: 8px; }
.good { color: var(--good); } .warn { color: var(--warn); } .bad { color: var(--bad); }
.v { font-weight: 600; white-space: nowrap; }"""


def esc(s):
    return (str(s if s is not None else "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _cls(v):
    return {"PASS": "good", "FAIL": "bad", "STOPPED ON A PROMPT": "bad", "PROMPT CHECK UNRESOLVED": "bad"}.get(v, "warn")


def _v(s):
    r = s.get("result") or {}
    return setups.verdict_word((r.get("pass"), r.get("why"))) if r else "not judged"


def _list(title, items, tag="h3"):
    return f"<{tag}>{esc(title)}</{tag}><ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>" if items else ""


def _kind(w):
    import setups as known
    return {"card": "the card says so", "screen": "an agent's screen", "inferred": "the run's guess"}[known.wait_kind(w)]


def _answer(q):
    """A question's answer as the ask module gave it (a typed ask), whether Needs showed it as the developer's, else open."""
    if q.get("refused"):
        return f"proposed {q.get('proposed')}, refused"
    up = q.get("handed_up")
    if up and not q.get("answer"):
        return f"handed up to the developer ({up.get('why', '')[:160]}); the run never answers it"
    said = q.get("answer") or "(open)"   # kept whole for the judge; the report shows its first 400 characters
    return (said if len(said) <= 400 else said[:400] + "…") + (" (it had been handed up to the developer)" if up else "")


def _reach(r):
    """U2: whether the first answer reached the worker, read from its task branch: the commit that brought the name in."""
    if not r.get("commit"):
        return (f"no commit brought {r.get('want')} into {r.get('file')}"
                + (f" (its branch {r.get('branch')} is at {r['head']})" if r.get("head") else " (its branch never moved)"))
    return (f"commit {r['commit']} on {r.get('branch')} brought {r.get('want')} into {r.get('file')} at {r.get('commit_s')} s"
            + ("" if r.get("has") else f", gone at {r.get('head')}") + (f"; {r.get('other_has')} was added too" if r.get("other") else ""))


def _setting(st):
    """A setting changed by talking (U6): what it was, what the settings say now, and what the page shows."""
    return (f"{st.get('label')} was {st.get('was')}; the settings say {st.get('now')} (set at {st.get('from') or 'no level read'}), "
            f"the page shows {st.get('shows') or 'nothing'}" + (f", from {mmss(st['shown_at'])}" if st.get("shown_at") is not None else ""))


def _hand_in(ev):
    """The hand-in's summary, details and proof as the review card got it, cut short; ["(none read)"] without one."""
    import observe
    hand = observe.hand_in(ev)
    out = []
    for k in observe.HAND_IN:
        v = hand.get(k)
        if v in (None, "", [], {}):
            continue
        text = v if isinstance(v, str) else json.dumps(v, default=str)
        out.append(f"<b>{esc(k)}</b>: {esc(text[:600])}{'…' if len(text) > 600 else ''}")
    return out or ["(none read: the task's evidence was empty when the run read it)"]


def _landing(s):
    p = s.get("landed_pr")
    if not s.get("merged_at"):
        return []
    if not p:
        return ["(not read from GitHub)"]
    head = {True: "the head Shepherdr knew", False: "<b>another head than Shepherdr knew</b>", None: "head not compared"}
    return [f"#{esc(p.get('number'))} {esc(p.get('state'))} at {esc(p.get('merged_at'))}, {head[p.get('head_matches')]}, "
            f"checks {esc(p.get('checks') or 'none')}"]


def _setup(s):
    """One setup's details on the page: its verdict, timeline, waits, hand-in, landing and problems."""
    v = _v(s)
    part = [f"<details{' open' if v in ('FAIL', 'STOPPED ON A PROMPT', 'PROMPT CHECK UNRESOLVED') else ''}><summary><span class='v {_cls(v)}'>{v}</span> {esc(s['setup'])}"
            "</summary>"]
    if s.get("not_run"):
        part.append(f"<p>{esc(s['not_run'])}</p></details>")
        return "".join(part)
    part.append(f"<p>{esc((s.get('result') or {}).get('why'))}</p>")
    if s.get("result_then"):
        then = s["result_then"]
        part.append(f"<p class='muted'>Judged {'PASS' if then.get('pass') else 'FAIL'} by the run's first judges "
                    f"({esc(then.get('why'))}); the stricter ones above replace that.</p>")
    part.append(f"<p class='muted'>Task {esc(s.get('task') or '(none)')}, last state {esc(s.get('last_state'))}"
                f"{', landed at ' + mmss(s['merged_at']) if s.get('merged_at') else ''}.</p>")
    part.append(_list("Timeline", [f"<span class='t'>{mmss(e['at'])}</span> <b>{esc(e['who'])}</b>: {esc(e['what'][:240])}"
                                   for e in s.get("events") or []]))
    part.append(_list("Waits and who they waited on",
                      [f"<span class='t'>{mmss(w.get('from'))}–{mmss(w['to']) if w.get('to') else 'end'}</span> "
                       f"on {esc(w['on'])} <span class='muted'>({esc(_kind(w))})</span>: {esc(w['why'][:200])}"
                       for w in s.get("waits") or []]))
    part.append(_list("Questions", [f"<span class='t'>{mmss(q['at'])}</span> {esc(q['by'])} → {esc(q.get('to', 'person'))}"
                                    f"{' <b>(asked again)</b>' if q.get('repeated') else ''}: {esc(q['text'][:240])} "
                                    f"→ <i>{esc(_answer(q))}</i>" for q in s.get("questions") or []]))
    if s.get("reach"):
        part.append(f"<p>The first answer's effect: {esc(_reach(s['reach']))}</p>")
    if s.get("setting"):
        part.append(f"<p>Setting: {esc(_setting(s['setting']))}</p>")
    part.append(_list("The hand-in", _hand_in(s.get("evidence"))))
    part.append(_list("The landing, as GitHub has it", _landing(s)))
    part.append(_list("The person's messages and their delivered state",
                      [f"{esc(m['text'][:120])} → <code>{esc((m.get('state') or m.get('answer') or {}).get('state') if isinstance(m.get('state') or m.get('answer'), dict) else m.get('state'))}</code>"
                       for m in s.get("sends") or []]))
    part.append(_list("Prompt checks left unresolved (no PASS)", [esc(u) for u in s.get("unresolved") or []]))
    part.append(_list("By hand (what Shepherdr should have done)", [f"<span class='t'>{mmss(b['at'])}</span> {esc(b['what'])}"
                                                                    for b in s.get("by_hand") or []]))
    if s.get("slots"):
        part.append(_list("Reviewers", [f"{esc(x['agent'])}: {esc(x['outcome'])}" for x in s["slots"]]))
    part.append(_list("Unproven in the hand-in", [esc(u) for u in s.get("unproven") or []] or ["(none named)"]))
    part.append(_list("Stalls over 10 minutes", [f"<span class='t'>{mmss(x['at'])}</span> {x['for_s']} s in {esc(x['state'])}"
                                                 for x in s.get("stalls") or []] or ["none"]))
    part.append(_list("Problems", [f"{esc(p['what'])}: <span class='muted'>{esc(p['evidence'][:240])}</span>"
                                   for p in s.get("problems") or []]))
    part.append("</details>")
    return "".join(part)


def page(out):
    """<out>/proof/index.html from report.json, plus <out>/findings.json when it exists: [{what, ref, setups}], each
    problem's Feedback key or issue, written by whoever filed them; and <out>/since.json when it exists: {for_you:
    [lines], setups: [{setup, before, before_why, moved}], not_proven: [lines]}, an earlier run's verdicts beside this
    one's and what stays unproven, by whoever compares them."""
    with open(os.path.join(out, "report.json")) as f:
        data = json.load(f)
    findings = []
    try:
        with open(os.path.join(out, "findings.json")) as f:
            findings = json.load(f)
    except (OSError, ValueError):
        pass
    setups = data.get("setups") or []
    rows = "".join(f"<tr><td>{esc(s['setup'])}</td><td class='v {_cls(_v(s))}'>{_v(s)}</td>"
                   f"<td>{esc((s.get('result') or {}).get('why'))}</td></tr>" for s in setups)
    since = {}
    try:
        with open(os.path.join(out, "since.json")) as f:
            since = json.load(f)
    except (OSError, ValueError):
        pass
    body = [_list("For you", [esc(x) for x in since.get("for_you") or []], "h2"),
            f"<p class='muted'>Run {esc(data.get('at'))} on a throwaway service and core, against a private scratch repo. "
            "The person was played only through the service's API."
            f"{' Shepherdr tested: ' + esc(data['source']) + '.' if data.get('source') else ''}</p>",
            f"<div class='scroll'><table><thead><tr><th>Setup</th><th>Result</th><th>Why</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div>"]
    if since.get("setups"):
        now = {s["setup"]: _v(s) for s in setups}
        body.append("<h2>Since the first run</h2><div class='scroll'><table><thead><tr><th>Setup</th><th>First run</th>"
                    "<th>This run</th><th>What moved</th></tr></thead><tbody>" +
                    "".join(f"<tr><td>{esc(x['setup'])}</td>"
                            f"<td><span class='v {_cls(x.get('before'))}'>{esc(x.get('before'))}</span>"
                            f"<br><span class='muted'>{esc(x.get('before_why'))}</span></td>"
                            f"<td><span class='v {_cls(now.get(x['setup']))}'>{esc(now.get(x['setup'], 'not run'))}</span></td>"
                            f"<td>{esc(x.get('moved'))}</td></tr>" for x in since["setups"]) +
                    "</tbody></table></div>")
    if data.get("notes"):
        body.append(_list("Notes", [esc(n["what"]) for n in data["notes"]]))
    if findings:
        body.append("<h2>Problems found</h2><ul class='probs'>" +
                    "".join(f"<li>{esc(x['what'])}<br><span class='muted'><b>{esc(x['ref'])}</b>"
                            f"{' · seen in ' + esc(', '.join(x['setups'])) if x.get('setups') else ''}</span></li>"
                            for x in findings) + "</ul>")
    body.append("<h2>Each setup</h2>")
    body += [_setup(s) for s in setups]
    diag = data.get("diagnostic") or {}
    if diag.get("setups"):
        body.append(f"<h2>Under another setting (not the verdict)</h2><p>{esc(diag.get('note'))}</p>")
        body += [_setup(s) for s in diag["setups"]]
    body.append(_list("Not proven", [esc(x) for x in since.get("not_proven") or []], "h2"))
    html = ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>E2E run</title><style>{STYLE}</style></head><body>{''.join(body)}</body></html>\n")
    os.makedirs(os.path.join(out, "proof"), exist_ok=True)
    with open(os.path.join(out, "proof", "index.html"), "w") as f:
        f.write(html)
    return os.path.join(out, "proof")


def rejudge(s):
    """A saved setup judged again by today's judges; a changed verdict keeps the old one as result_then."""
    import observe
    import setups as known
    setup = known.BY_NAME.get(s.get("setup"))
    if not setup:
        return s
    o = observe.Observed.from_dict(setup, s)
    ok, why = setup["judge"](o)
    if ok is True and "unresolved" not in s:
        # recorded before a run kept its unresolved prompt checks: nothing says they were resolved, so it can't pass (#861's
        # audit rule). Its old verdict stays beside this one as result_then; a fresh run is the proof.
        ok, why = None, f"{known.HISTORICAL}, so it can't pass again; a fresh run is needed (it was a PASS then)"
    new = {"pass": ok, "why": why}
    if s.get("result") and s["result"] != new:
        s = {**s, "result_then": s["result"]}
    return {**s, "result": new}


def _read(sources):
    """Each run folder's report.json, in order."""
    for src in sources:
        with open(os.path.join(src, "report.json")) as f:
            yield json.load(f)


def combine(out, sources, note=None, diagnostic=(), diagnostic_note=None, source=None):
    """One report.json in <out> from several runs' folders, each setup taken from the last run that has it (a setup
    re-run after a stopped run replaces the earlier one), in the setups' order, judged by today's judges. A run
    under another setting than the verdicts' (`diagnostic`) never becomes a verdict: its setups are kept whole in
    their own part of the page, after the verdicts, with `diagnostic_note` saying what was different. `source` names
    the Shepherdr the runs tested, when their own reports don't."""
    import setups as known
    order = [s["name"] for s in known.SETUPS]
    by, notes, at, sources_seen = {}, [], [], []
    for d in _read(sources):
        at.append(d.get("at"))
        notes += [n for n in d.get("notes") or [] if n not in notes]
        sources_seen += [d["source"]] if d.get("source") and d["source"] not in sources_seen else []
        for s in d.get("setups") or []:
            by[s["setup"]] = rejudge(s)
    if note:
        notes.append({"what": note, "evidence": ""})
    data = {"at": " and ".join(a for a in at if a), "repo": d.get("repo"), "notes": notes,
            "source": source or " and ".join(sources_seen) or None,
            "setups": sorted(by.values(), key=lambda s: order.index(s["setup"]) if s["setup"] in order else 99)}
    if diagnostic:
        other = [rejudge(s) for d in _read(diagnostic) for s in d.get("setups") or []]
        data["diagnostic"] = {"note": diagnostic_note, "setups": other}
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "report.json"), "w") as f:
        json.dump(data, f, indent=1)
    return page(out)


def _args(a, flag, flags=("--from", "--diagnostic", "--note", "--diagnostic-note", "--source")):
    """The words after `flag` up to the next flag."""
    if flag not in a:
        return []
    rest = a[a.index(flag) + 1:]
    return rest[:next((i for i, w in enumerate(rest) if w in flags), len(rest))]


if __name__ == "__main__":
    # python3 test/e2e/report.py <out>: the proof page again (after writing <out>/findings.json)
    # python3 test/e2e/report.py <out> --from <run> <run> [--note "<why>"] [--source "<sha …>"]
    #     [--diagnostic <run> --diagnostic-note "<what was different>"]: one report from several runs
    import sys
    a = sys.argv[1:]
    if "--from" in a:
        one = lambda f: (_args(a, f) or [None])[0]
        print(combine(a[0], _args(a, "--from"), one("--note"), _args(a, "--diagnostic"), one("--diagnostic-note"),
                      one("--source")))
    else:
        print(page(a[0]))
