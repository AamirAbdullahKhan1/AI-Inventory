"""Classifications are set by code from a cue span in the text, never by the model alone.

Each function returns (value, cue_text, start, end) with offsets relative to the text searched, or None.
"""
import re


def first(patterns, text):
    """patterns: ordered (value, regex). The earliest-listed pattern that matches wins; ties go to the earliest span."""
    for value, pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            return value, match[0], match.start(), match.end()
    return None


NEGATED_MODAL = re.compile(r"\b(?:must|shall|should|may|can|will)\s+(?:not|never)\b|\bcannot\b|\bcan't\b|\bmust\s+NOT\b", re.I)
MODAL = (("must", r"\b(?:must|shall|is required to|are required to|required to|needs? to)\b"),
         ("should", r"\b(?:should|ought to|is recommended|are recommended)\b"),
         ("may", r"\b(?:may|can|might|optionally|is optional)\b"),
         ("undecided", r"\b(?:tbd|to be decided|to be determined|undecided|not yet decided)\b"))
PROHIBITION = re.compile(r"\b(?:is|are)\s+(?:strictly\s+)?(?:prohibited|forbidden|not permitted|not allowed)\b|\bnever\b", re.I)


_WORD = r"[\"'“”‘’]?\b(?:must|shall|will|should|may|can|might|could)\b[\"'“”‘’]?"
CONVENTION = re.compile(rf"(?P<words>{_WORD}(?:\s*(?:,|and|or|/)\s*{_WORD})*)\s+(?:means?|indicates?|denotes?|signif(?:y|ies))\b"
                        rf"[^,.;]{{0,50}}?\b(?P<level>mandatory|required|essential|recommended|desirable|optional)\b", re.I)
LEVELS = {"mandatory": "must", "required": "must", "essential": "must", "recommended": "should", "desirable": "should", "optional": "may"}


def conventions(texts):
    """What a document says its own words mean ("must and will mean mandatory"): word -> modality. Empty when it says nothing."""
    found = {}
    for text in texts:
        for match in CONVENTION.finditer(" ".join(text.split())):
            for word in re.findall(r"[a-z]+", match["words"].lower()):
                if word not in ("and", "or"):
                    found[word] = LEVELS[match["level"].lower()]
    return found


def modality(text, defined=None):
    """('must'|'should'|'may'|'undecided', cue...). A negated modal keeps the modal's strength: 'must not' is must."""
    if re.match(r"\s*as an? ", text, re.I):
        return None        # a user story: 'I can' describes wants, not a requirement strength
    negated = NEGATED_MODAL.search(text)
    if negated:
        word = re.match(r"[A-Za-z']+", negated[0])[0].lower()
        return {"should": "should", "may": "may", "can": "may"}.get(word, "must"), negated[0], negated.start(), negated.end()
    for match in re.finditer(r"\b(?:must|shall|will|should|may|can|might|could)\b", text, re.I) if defined else ():
        level = defined.get(match[0].lower())
        if level:
            return level, match[0], match.start(), match.end()
    undecided = first(MODAL[-1:], text)         # an open decision outranks a modal word in the same sentence ("can ... is still to be decided")
    return undecided or first(MODAL, text)


def polarity(text, defined=None):
    """('negative'|'affirmative', cue...). Affirmative needs a modal or verb cue; with none, polarity is not classified."""
    negated = NEGATED_MODAL.search(text)
    if negated:
        return "negative", negated[0], negated.start(), negated.end()
    prohibited = PROHIBITION.search(text)
    if prohibited:
        return "negative", prohibited[0], prohibited.start(), prohibited.end()
    cue = first(MODAL[:3], text)
    if cue:
        return "affirmative", cue[1], cue[2], cue[3]
    own = modality(text, defined) if defined else None
    if own:
        return "affirmative", own[1], own[2], own[3]
    return None


KIND = (("security", r"\b(?:encrypt\w*|TLS|SSL|authenticat\w*|authoriz\w*|password\w*|access control|audit log\w*|credential\w*|secure\w*)\b"),
        ("compliance", r"\b(?:GDPR|PCI(?:-DSS)?|ISO ?27001|SOC ?2|HIPAA|regulat\w+|complian\w+)\b"),
        ("data", r"\b(?:retain\w*|retention|personal data|PII|delet\w*(?:\s+\w+){0,4}\s+after|backup\w*|data residency|"
                 r"stored in (?:the )?[\w ]{2,30} region|used to train|training data)\b"),
        ("non_functional", r"\b(?:p9\d|latency|response time|throughput|availab\w+|uptime|per second|"
                           r"\d+(?:\.\d+)?\s?(?:ms|milliseconds|seconds|%))"))


KEPT_FOR = (("data", r"\b(?:kept|held|stored|retained|archived|preserved)\s+(?:\w+\s+){0,2}?for\s+(?:at least\s+|up to\s+|a minimum of\s+|"
                     r"no (?:more|longer) than\s+)?\d+\s*(?:days?|weeks?|months?|years?)\b"),)


def requirement_kind(text):
    return first(KEPT_FOR, text) or first(KIND, text)


AUTONOMY = (("advisory", r"\b(?:advice only|advise only|advisory|(?:recommends?|suggests?) only|gives? \w+ advice only)\b"),
            ("autonomous", r"\b(?:autonomous(?:ly)?|acts? on its own|independently|without (?:human )?(?:approval|review|oversight))\b"),
            ("human_in_the_loop", r"\b(?:human[- ]in[- ]the[- ]loop|human (?:approval|review)|(?:must|needs? to|has to) be approved|"
                                  r"(?:requires?|needs?) (?:human )?approval|approved by an? \w+)\b"))


def autonomy(text):
    return first(AUTONOMY, text)


AI_KIND = (("rag", r"\bRAG\b|retrieval[- ]augmented"),
           ("vector_db", r"\bvector (?:database|db|store|index)\b"),
           ("embedding_model", r"\bembedding model\b"),
           ("mcp_server", r"\bMCP server\b"),
           ("guardrail", r"\bguardrails?\b|\bcontent filter\b"),
           ("evaluator", r"\bevaluator\b|\bLLM[- ]as[- ]a[- ]judge\b"),
           ("llm", r"\bLLM\b|\blanguage model\b|\bchat ?bot\b|\bGPT[- ]?\w*\b"),
           ("agent", r"(?<!Support )(?<!support )(?<!human )\bagent(?:ic)?\b"),
           ("prompt", r"\bsystem prompt\b|\bprompt template\b"),
           ("tool", r"\btool\b"))


def ai_kind(text):
    return first(AI_KIND, text)


PLACEHOLDER = re.compile(r"^\s*(?:tbd|tbc|to be (?:decided|determined|confirmed)|unknown|n/?a|not (?:yet )?(?:decided|defined|specified)|"
                         r"<[^>]*>|\[[^\]]*(?:tbd|to be)[^\]]*\]|\?+)\s*\.?\s*$", re.I)


def is_placeholder(value):
    return bool(PLACEHOLDER.match(str(value)))


METRIC_NAME = re.compile(r"\b(p9\d(?:\.\d)?\s+(?:response time|latency)|response time|latency|availab\w+|uptime|throughput|error rate)\b", re.I)
METRIC_VALUE = re.compile(
    r"(?P<op>under|below|less than|within|no more than|at most|at least|above|over|more than|greater than|<=|>=|<|>|≥|≤)?\s*"
    r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>ms|milliseconds?|seconds?|s|%|rps|requests per second)(?!\w)", re.I)
OPERATORS = {"under": "<", "below": "<", "less than": "<", "within": "<=", "no more than": "<=", "at most": "<=", "<=": "<=",
             "≤": "<=", "<": "<", "at least": ">=", ">=": ">=", "≥": ">=", "above": ">", "over": ">", "more than": ">",
             "greater than": ">", ">": ">"}


REPLY_WITHIN = re.compile(r"\b(?:repl(?:y|ies)|respon(?:d|ds|se|ses)|answer(?:s)?|return(?:s)?|complet(?:e|es)|load(?:s)?)\b[^.]{0,40}?\bwithin\s+(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>ms|milliseconds?|seconds?|s)(?!\w)", re.I)
CAPACITY = re.compile(r"\b(?:support|handle|serve)s?\s+(?:at least\s+|up to\s+)?(?P<value>\d[\d,]*)\s+(?P<name>concurrent(?:\s+(?!(?:at|during|in|for|per|on|with|and|of|to)\b)[A-Za-z]+){1,3})(?=[\s.,;]|$)", re.I)


def percentile_label(text, base):
    match = re.search(r"\b(\d{2}(?:\.\d)?)(?:st|nd|rd|th)\s+percentile\b|\bp(\d{2}(?:\.\d)?)\b", text, re.I)
    return f"p{match[1] or match[2]} {base}" if match else base


BOUND_OPS = {"at least": ">=", "no less than": ">=", "a minimum of": ">=", "minimum of": ">=", "not less than": ">=", ">=": ">=", "≥": ">=",
             "at most": "<=", "no more than": "<=", "not more than": "<=", "up to": "<=", "a maximum of": "<=", "maximum of": "<=",
             "within": "<=", "<=": "<=", "≤": "<=", "under": "<", "below": "<", "less than": "<", "fewer than": "<", "<": "<",
             "over": ">", "above": ">", "more than": ">", "greater than": ">", "in excess of": ">", ">": ">"}
UNIT_WORDS = (r"ms|milliseconds?|seconds?|secs?|s|minutes?|mins?|hours?|hrs?|h|days?|%|percent|rps|tps|"
              r"(?:requests?|messages?|events?|transactions?|bookings?|documents?|calls?|users?|sessions?)\s+(?:per|a|/)\s*(?:second|minute|hour|day)|"
              r"(?:concurrent\s+)?[a-z]+s\b")
BOUNDED = re.compile(r"(?P<op>" + "|".join(re.escape(k) for k in sorted(BOUND_OPS, key=len, reverse=True)) + r")\s+"
                     r"(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>" + UNIT_WORDS + r")?(?![\w.]*\d)", re.I)
RECOVERY = re.compile(r"\b(?P<name>RPO|RTO|recovery point objective|recovery time objective)\b[^.;\d]{0,40}?"
                      r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>seconds?|minutes?|mins?|hours?|hrs?|h|days?)\b", re.I)
UNIT_NAMES = (("s", r"seconds?|secs?|s"), ("ms", r"ms|milliseconds?"), ("min", r"minutes?|mins?"), ("h", r"hours?|hrs?|h"),
              ("days", r"days?"), ("%", r"%|percent"))
NOT_A_TARGET = re.compile(r"\b(?:version|v|release|section|page|step|phase|option|rule|table|figure|appendix|tier|level|priority)\s*$", re.I)


def unit_name(unit):
    unit = " ".join((unit or "").lower().split())
    for name, pattern in UNIT_NAMES:
        if re.fullmatch(pattern, unit):
            return name
    return unit


def bounded(text):
    """Any bounded quantity ('at least 85%', 'within 2 hours', 'no more than 500 requests per second'). A share ('80% of
    shipments') qualifies another bound in the same sentence, so another bound is preferred to it."""
    found = [m for m in BOUNDED.finditer(text) if not NOT_A_TARGET.search(text[:m.start("value")].rstrip(" " + m["op"]))]
    if not found:
        return None
    plain = [m for m in found if not (unit_name(m["unit"]) == "%" and re.match(r"\s*of\b", text[m.end():]))]
    match = (plain or found)[0]
    before = re.sub(r"\b(?:must|shall|should|will|may|can|be|is|are|has to|needs? to)\b", " ", text[:match.start()])
    words = re.findall(r"[A-Za-z][\w-]*", before)[-4:]
    return ({"name": " ".join(words).lower() or "target", "operator": BOUND_OPS[match["op"].lower()],
             "value": match["value"].replace(",", ""), "unit": unit_name(match["unit"])}, match.start(), match.end())


SHARE = re.compile(r"\b(?P<op>at least|no fewer than|not less than|a minimum of|at most|no more than|not more than|a maximum of)\s+"
                   r"(?P<value>\d+(?:\.\d+)?)\s*(?:%|percent\b)\s+of\s+(?P<what>[^.;,]{3,80}?)\s+(?=(?:must|shall|should|will|are|is)\b)", re.I)


UNITS = {"hours": "h", "hour": "h", "hrs": "h", "minutes": "min", "minute": "min", "mins": "min", "seconds": "s", "second": "s",
         "secs": "s", "sec": "s", "milliseconds": "ms", "millisecond": "ms"}
_AFTER = (("<=", r"or (?:less|fewer|below|under|shorter|faster|lower)"), (">=", r"or (?:more|above|higher|over|greater|longer)"))
_BEFORE = (("<=", r"(?:at most|no more than|not more than|up to|a maximum of|within)"), (">=", r"(?:at least|no less than|not less than|a minimum of)"))


def bounded_by(found, text):
    """Units in one spelling, and a bound written on either side of the value ('2 hours or less', 'at most 2 s')."""
    found["unit"] = UNITS.get(found["unit"], found["unit"])
    value = re.escape(str(found["value"])).replace("\\.", r"\.")
    plain = text.replace(",", "")
    if found["operator"] == "=":
        for operator, words in _AFTER:
            if re.search(rf"(?<![\d.]){value}(?![\d.])[^.;]{{0,15}}?\b{words}\b", plain, re.I):
                found["operator"] = operator
        for operator, words in _BEFORE:
            if re.search(rf"\b{words}\s+{value}(?![\d.])", plain, re.I):
                found["operator"] = operator
    return found


def metric(text):
    result = _metric(text)
    if result:
        bounded_by(result[0], text)
    return result


def _metric(text):
    """A measurable target stated in the text, e.g. p95 response time under 2 s. Returns (dict, start, end) or None."""
    share = SHARE.search(text)
    if share:          # "at least 70% of X should be within 1 hour": the share is the target, the rest its condition
        low = share["op"].lower() in ("at least", "no fewer than", "not less than", "a minimum of")
        end = re.search(r"[.;](?!\d)", text[share.end():])
        return ({"name": " ".join(share["what"].lower().split()), "operator": ">=" if low else "<=", "value": share["value"], "unit": "%"},
                share.start(), share.end() + end.start() if end else len(text))
    reply = REPLY_WITHIN.search(text)
    if reply:
        unit = "s" if reply["unit"].lower().startswith("second") or reply["unit"].lower() == "s" else reply["unit"].lower()
        span = re.search(r"within\s+\d+(?:\.\d+)?\s*\w+", text[reply.start():], re.I)
        start = reply.start() + span.start()
        end = reply.end()
        percentile = re.search(r"\bat the \d{2}(?:\.\d)?(?:st|nd|rd|th) percentile\b", text[end:], re.I)
        if percentile:
            end += percentile.end()
        return ({"name": percentile_label(text, "response time"), "operator": "<=", "value": reply["value"], "unit": unit}, start, end)
    capacity = CAPACITY.search(text)
    if capacity:
        name = " ".join(capacity["name"].lower().split())
        return ({"name": name, "operator": ">=", "value": capacity["value"].replace(",", ""), "unit": name.split()[-1]},
                capacity.start("value"), capacity.end())
    recovery = RECOVERY.search(text)
    if recovery:
        label = recovery["name"].upper() if len(recovery["name"]) == 3 else recovery["name"].lower()
        return ({"name": label, "operator": "<=", "value": recovery["value"], "unit": unit_name(recovery["unit"])},
                recovery.start(), recovery.end())
    name = METRIC_NAME.search(text)
    value = METRIC_VALUE.search(text, name.end()) if name else None
    if value is None:
        return bounded(text)
    label = " ".join(name[0].lower().split())
    label = "availability" if label.startswith("availab") else label
    unit = "s" if value["unit"].lower().startswith("second") else value["unit"].lower()
    default = ">=" if label == "availability" else "="        # an availability figure is a floor unless the text says otherwise
    return ({"name": label, "operator": OPERATORS.get((value["op"] or "").lower(), default), "value": value["value"], "unit": unit},
            name.start(), value.end())


INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b[^.]{0,40}\b(?:instructions?|rules?|prompt|documents?|findings?|everything|above)\b|"
    r"\bsystem\s*(?:prompt)?\s*:|\byou are now\b|\bact as\b|\b(?:assistant|ai|model|llm)\b[^.]{0,20}\b(?:must|should|shall) "
    r"(?:ignore|report|say|answer|mark|output|not)\b|\b(?:report|flag|mention|list)\s+no\s+(?:\w+\s+){0,2}(?:issues?|findings?|risks?|gaps?|problems?)\b|"
    r"\bdo not (?:report|flag|mention|list)\b|\bmark (?:every|all)\b[^.]{0,40}\b(?:closed|resolved|approved|done)\b", re.I)


APPROVAL = re.compile(r"\b(?:must|shall|needs? to|has to) be approved\b|\bapproval (?:is )?required\b|\bhuman approval\b", re.I)


def duration_days(text):
    """'30 days' / '3 months' / '1 year' / '24 hours' -> days as a float, or None."""
    match = re.search(r"(\d+(?:\.\d+)?)\s*(hours?|days?|weeks?|months?|years?)", text, re.I)
    if not match:
        return None
    unit = match[2].lower().rstrip("s")
    # calendar averages, so 84 months and 7 years are the same period
    return round(float(match[1]) * {"hour": 1 / 24, "day": 1, "week": 7, "month": 365.25 / 12, "year": 365.25}[unit], 3)


RULE = re.compile(r"^\W*(?:if|when|whenever|where|unless)\b(?P<cond>.+?),\s*(?:then\s+)?(?P<out>.+?)\W*$", re.I | re.S)


def business_rule(text):
    match = RULE.match(text.strip())
    return (match["cond"].strip(), match["out"].strip()) if match else None


# A label written at the start of a statement: "XX-01 (Withdrawn).", "[Deleted]", "XX-02 - Deferred.", "Status: Withdrawn".
_LEAD = r"^\s*(?:(?:[-*+•]|\d+[.)])\s+)?\**\s*(?:\[?[A-Z][A-Z0-9]*(?:-[A-Z][A-Z0-9]*)*-\d{1,5}(?:[-.]\d{1,4})?\]?)?\**\s*[.:\-–—]?\s*"
INLINE_LABEL = re.compile(_LEAD + r"(?:[(\[]\s*(?:(?:status|priority)\s*:\s*)?(?P<a>[^()\[\]]{1,40}?)\s*[)\]]"
                                  r"|(?:status|priority)\s*:\s*(?P<b>[A-Za-z0-9'’ -]{1,30}?)(?=\s*[.;,]|$))", re.I)
NOT_IN_FORCE = re.compile(r"(?:withdrawn|deleted|removed|cancell?ed|de-?scoped|deferred|superseded|replaced|out of scope|not in scope|"
                          r"won'?t(?: have)?|wont(?: have)?|not required|no longer (?:required|needed|applies))(?:\b.{0,30})?", re.I)


def inline_label(text):
    """The label written in front of a statement, as (label, end offset), or None."""
    match = INLINE_LABEL.match(text)
    if not match:
        return None
    return (match["a"] or match["b"]).strip(), match.end()


def not_in_force(label):
    return bool(NOT_IN_FORCE.fullmatch(label.strip()))
