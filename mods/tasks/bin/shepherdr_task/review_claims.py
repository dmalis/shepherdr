"""Which sentences of a text say a review passed (dmalis/shepherdr#775, #832): only a verdict about the review or a
reviewer is one ("Codex passed", "the review found nothing", "Review: clean", "no findings"). "pass" used for something
else in the same sentence ("an agent could pass as you", "test_repo passes") is none.

Chosen: read the words right around the verdict for its subject. Turned down: any pass word in a sentence that names
the reviewer, which refused honest hand-ins."""
import re

VERDICT = re.compile(r"\b(?:passed|passes|pass(?![-\w])|approved|approves|lgtm|found nothing|nothing to fix|"
                     r"no (?:must-fix )?findings|clean(?=\s*(?:[.,;:!?)]|$)))\b", re.I)
# "didn't pass", "never passed", "not approved": no claim; "would pass", "to pass": no verdict
NEG = re.compile(r"\b(not|never|didn't|did not|doesn't|isn't|wasn't|hasn't|cannot|can't|won't|without|before)\W+(\w+\W+)?$",
                 re.I)
MAYBE = re.compile(r"\b(would|could|can|may|might|should|will|must|to)\s+(\w+ly\s+)?$", re.I)
# a sentence ends at its punctuation, a dash, or a new line that doesn't carry on a wrapped one (a lower-case start)
SENTENCE = re.compile(r"(?<=[.!?;])\s+|\s+[—–]\s+|\n(?!\s*[a-z])")
MARKER = re.compile(r"^\s*(?:[-*+•>#|]+|\d+[.)])\s+")
# a reviewer's name reads as "@"
SUBJECT = {"@", "review", "reviews", "reviewer", "reviewers", "reviewed", "verdict", "verdicts", "findings"}
# the only words that may stand between that subject and its verdict
LINK = set("a an the its it this that one two three both all round rounds look run result outcome report has have had is "
           "was are were did does also then just now still came come back ended ends finished returned returns reported "
           "reports said says gave gives given got found with as recorded and in on of first second third final last "
           "only own whole change work diff branch commit rated : , (".split())
COUNTED = {"first", "second", "third", "final", "last", "next", "one", "another"}   # "a second pass": a noun
WORD = re.compile(r"@|[\w'’-]+|[:,()]")
OF = re.compile(r"\b(review|reviewer|round|look) (?:of|on) (?:the|its|this)(?: [\w-]+){1,2}(?= )")   # what it reviewed
THING = r"(?:it|this|the (?:change|fix|work|diff|branch))"
# "passed review", "passed Codex's review", "approved by Codex", "nothing to fix, says Codex"
AFTER = re.compile(rf"(?:\s+(?:{THING}|that|all|cleanly))?(?:"
                   r",?\s+(?:by|from|per|in|says|said)\s+(?:(?:the|its|a)\s+)?(?:@|(?:review|reviews|reviewer|reviewers)\b)"
                   r"|\s+(?:(?:(?:the|its|a)\s+)?(?:@\s+)?reviews?|@)(?=\s*(?:$|[.,;:!?)]|(?:round|with|and|but|too)\b)))",
                   re.I)
# "Codex read the diff and passed it": the reviewer the sentence starts with is still its subject
STARTS = re.compile(r"^[\s(\"“]*(?:(?:the|both)\s+)?(?:@|review)", re.I)
JOINED = re.compile(r"\b(?:and|but|then)\s+(?:(?:it|has|then|also|\w+ly)\s+)*$", re.I)
ASIDE = re.compile(r"(?:@|\breview(?:er)?)\s*,\s*(?:after|having|on|in)\b[^,]*,\s*$", re.I)   # "Codex, after …, passed"
ENDS = re.compile(rf"(?:\s+{THING})?(?=\s*(?:$|[.,;:!?)]|with\b))", re.I)


def _about_review(s, m):
    before, word, after = s[:m.start()], m.group().lower(), s[m.end():]
    if NEG.search(before) or MAYBE.search(before):
        return False
    if word == "lgtm" or word.startswith("no "):   # a review's words, whoever the sentence is about
        return True
    words = [re.sub(r"['’]s$", "", w) for w in WORD.findall(OF.sub(r"\1", before.lower()))]
    if word == "pass" and words and words[-1] in COUNTED:
        return False
    aside = 0   # inside a "(…)" the walk steps over
    for w in reversed(words):
        if w == ")":
            aside += 1
        elif aside:
            aside -= w == "("
        elif w in SUBJECT:
            return True
        elif not (w in LINK or w.isdigit() or w.endswith("ly")):
            break
    if ASIDE.search(before):
        return True
    if AFTER.match(after) and not (word == "pass" and after.startswith(" in ")):   # "a forked pass in the review"
        return True
    return bool(word in ("passed", "approved", "found nothing") and STARTS.match(before) and JOINED.search(before)
                and ENDS.match(after))


def claims(text, names):
    """The sentences of text that say a review passed or found nothing, as written (less a list marker). names: what a
    reviewer may be called."""
    named = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")\b(?:['’]s)?",
                       re.I)
    out = []
    # never split at ":": "Claude Code: passed" keeps its reviewer's name
    for part in SENTENCE.split(str(text or "")):
        read = named.sub("@", re.sub(r"[*`]", "", MARKER.sub("", part)))
        if any(_about_review(read, m) for m in VERDICT.finditer(read)):
            out.append(" ".join(MARKER.sub("", part).split()))
    return out
