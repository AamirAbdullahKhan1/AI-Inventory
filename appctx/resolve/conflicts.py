"""Conflicts between documents and gaps in what the documents state. Silence is never a conflict."""
import json
import re
from functools import lru_cache
from pathlib import Path

from ..core import ids
from ..core.vocab import AI_REQUIRED, INTEGRATION_REQUIRED
from ..extract import cues, verify

ENUMERABLE = ("autonomy", "human_approval", "protocol", "authentication", "retention", "expiry", "direction", "model_or_provider")
NUMERIC = ("retention", "expiry")


MODEL_ID = re.compile(r"(?<![\w.])[a-z]+(?:-[a-z]+)*[- ]?\d+[a-z]?(?:\.\d+)?(?:[- ](?:mini|nano|micro|small|medium|large|turbo|pro|lite|"
                      r"flash|instruct|preview|\d+b)\b|-[a-z0-9.]+)*(?![\w])", re.I)
MODEL_SUFFIX = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8}|v\d+(?:\.\d+)*)$")


def model_ids(text):
    """Model identifiers named in a value. A size or variant ('-mini', '-large') is part of the model; only a version or date
    suffix is a more specific form of the same model."""
    out = set()
    for match in MODEL_ID.finditer(text):
        name = re.sub(r"\s+", "-", match[0].casefold())
        name = MODEL_SUFFIX.sub("", name)
        if not re.match(r"(?:version|release|v|section|page|tier|level|phase|step|in|of|to|at|up|than|over|under)-?\d", name):
            out.add(name)
    return out


def comparable(field, claim):
    value = claim["value"]
    if value is None or cues.is_placeholder(value):
        return None
    if field in NUMERIC:
        days = cues.duration_days(str(value))
        return f"{days:g} days" if days is not None else verify.squash(value)
    if field in WORDED:
        return worded_signature(str(value))
    if field == "direction":
        return direction_label(str(value))
    if field == "model_or_provider":
        found = model_ids(str(value))
        return "|".join(sorted(found)) if found else None      # a provider name alone disagrees with no model
    return verify.squash(value)


DIRECTION = (("both", re.compile(r"\b(?:bi-?directional|two-way|both ways|in both directions)\b", re.I)),
             ("out", re.compile(r"\boutbound\b|\bone-way out\b|\bwrite-only\b", re.I)),
             ("in", re.compile(r"\binbound\b|\bread-only\b|\bread by\b", re.I)))


def direction_label(text):
    """Only explicit labels compare: two sentences describing different flows ('A sends X to B', 'B sends Y to A') describe
    a two-way integration, not a disagreement."""
    for label, pattern in DIRECTION:
        if pattern.search(text):
            return label
    return None


APPROVAL_OBJECT = re.compile(r"\bapprov\w*\b[^.]*?\b(?:for|of)\s+(?:every|each|all|any)?\s*(?:the\s+)?(?P<object>[a-z]+)", re.I)


def approval_object(text):
    match = APPROVAL_OBJECT.search(text)
    return ids.normalise(match["object"]) if match else None


def approval_statements(entities):
    """Approval requirements that name no subject, keyed by the thing they approve ('approval ... for shortlists')."""
    out = {}
    for entity in entities.values():
        if entity["type"] != "requirement" or entity["claims"].get("applies_to"):
            continue
        for claim in entity["claims"].get("text", []):
            if claim["status"] == "stated" and cues.APPROVAL.search(claim["value"] or ""):
                found = approval_object(claim["value"])
                if found:
                    out.setdefault(found, []).append(dict(claim, rule="approval_requirement_on_same_object"))
    return out


WORDED = ("human_approval",)
NOT_REQUIRED = re.compile(r"\b(?:not required|no approval|none|no human|fully automatic|automatic(?:ally)?|without (?:approval|review))\b", re.I)


LIMITED = re.compile(r"\bonly\b|\bsolely\b|\bjust for\b|\bunless\b|\bexcept(?:ing)?\b|\bprovided that\b|\bin (?:the )?(?:case|cases) (?:of|where)\b", re.I)


def worded_signature(text):
    """Free-text approval and autonomy statements differ in wording without disagreeing. Compare only what can disagree:
    the amounts and thresholds, and whether approval is required at all. Equal signatures are not a conflict."""
    numbers = sorted(n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text))
    # scope: "every X" and "only X with Y" disagree even with no numbers
    scope = "limited" if LIMITED.search(text) else "all"
    return ("none" if NOT_REQUIRED.search(text) else "required") + "|" + ("" if numbers else scope) + "|" + ",".join(numbers)


ATTRIBUTES = ("protocol", "transport_security", "authentication")
COMPARED = ("protocol", "authentication")          # transport security is recorded, never compared (no field asks for it)


@lru_cache(maxsize=1)
def attribute_words():
    raw = json.loads((Path(__file__).resolve().parents[2] / "config" / "integration_attributes.json").read_text(encoding="utf-8"))
    return {attribute: [(canon, re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
                                          + r")(?![\w-])", re.I)) for canon, words in raw[attribute].items()]
            for attribute in ATTRIBUTES}


def attributes_of(text):
    """{attribute: frozenset of canonical values} named in a value. 'SOAP over HTTPS' -> protocol {SOAP}, transport {TLS}.
    Mutual TLS names transport security and authentication; it is compared only as authentication."""
    found = {}
    for attribute, entries in attribute_words().items():
        values = frozenset(canon for canon, pattern in entries if pattern.search(text))
        if values:
            found[attribute] = values
    return found


def integration_groups(entity):
    """Integration protocol and authentication values, each filed under the attribute it actually describes."""
    groups = {attribute: {} for attribute in COMPARED}
    for field in COMPARED:
        for claim in entity["claims"].get(field, []):
            if claim["status"] == "missing" or not claim["evidence"] or not isinstance(claim["value"], str):
                continue
            if cues.is_placeholder(claim["value"]):
                continue
            named = attributes_of(claim["value"])
            if not named:            # not in the taxonomy: compared as written, with its own field only
                groups[field].setdefault(("text", verify.squash(claim["value"])), []).append(claim)
                continue
            for attribute in COMPARED:
                if attribute in named:
                    groups[attribute].setdefault(("set", named[attribute]), []).append(claim)
    return groups


# An added factor (MFA) goes with any mechanism, and a sign-on protocol (OIDC, SAML) is not a credential: neither disagrees.
ADDITIVE = frozenset({"multi-factor authentication", "OpenID Connect", "SAML"})


def disagree(a, b):
    """Two values of one attribute disagree unless one is a more specific form of the other ('OAuth 2.0' and
    'OAuth 2.0 client credentials')."""
    (kind_a, va), (kind_b, vb) = a, b
    if kind_a != kind_b:
        return False          # a value outside the taxonomy ('single sign-on') cannot be shown to disagree with one inside it
    if kind_a == "set":
        va, vb = va - ADDITIVE, vb - ADDITIVE
        if not va or not vb:
            return False
        return not (va <= vb or vb <= va)
    return va != vb


def side(claim, index):
    point = claim["evidence"][0] if claim["evidence"] else None
    return {"value": claim["value"], "artifact_id": point["artifact_id"] if point else None,
            "file": index.artifacts[point["artifact_id"]]["filename"] if point else None,
            "unit_id": point.get("unit_id") if point else None, "quote": point.get("quote") if point else None,
            "evidence": [point] if point else []}


def conflicts(entities, index):
    out = []
    loose = approval_statements(entities)
    for entity in entities.values():
        if entity["type"] == "integration":
            for field, groups in integration_groups(entity).items():
                keys = list(groups)
                artifacts = {key: {c["evidence"][0]["artifact_id"] for c in claims} for key, claims in groups.items()}
                pairs = [(a, b) for i, a in enumerate(keys) for b in keys[i + 1:] if disagree(a, b) and
                         (artifacts[a] != artifacts[b] or len(artifacts[a]) > 1)]
                if pairs:
                    a, b = pairs[0]
                    out.append(dict(row(entity, field, groups[a][0], groups[b][0], index),
                                    _by_rule=a[0] == b[0] == "set"))     # both values named in the attribute taxonomy
        for field in ENUMERABLE:
            if entity["type"] == "integration" and field in COMPARED:
                continue
            groups = {}
            claims = list(entity["claims"].get(field, []))
            if field == "human_approval" and entity["type"] == "ai_component" and loose:
                # an approval requirement about the same approved object ("every shortlist" / "only shortlists with ...")
                objects = {approval_object(c["value"]) for c in claims if c["status"] == "stated" and isinstance(c["value"], str)}
                claims += [c for o in objects if o for c in loose.get(o, [])]
            for claim in claims:
                if claim["status"] == "missing" or (field == "autonomy" and claim["status"] != "stated"):
                    continue          # autonomy is a category; a model's free-text paraphrase of it is not evidence of disagreement
                key = comparable(field, claim)
                if key is None or not claim["evidence"]:
                    continue
                groups.setdefault(key, []).append(claim)
            if len(groups) < 2:
                continue
            artifacts = {key: {c["evidence"][0]["artifact_id"] for c in claims} for key, claims in groups.items()}
            keys = list(groups)
            pairs = [(a, b) for i, a in enumerate(keys) for b in keys[i + 1:] if artifacts[a] != artifacts[b] or len(artifacts[a]) > 1]
            if field == "model_or_provider":      # naming one of the other's models is not a disagreement
                pairs = [(a, b) for a, b in pairs if not (set(a.split("|")) <= set(b.split("|")) or set(b.split("|")) <= set(a.split("|")))]
            if not pairs:
                continue
            a, b = pairs[0]
            out.append(dict(row(entity, field, groups[a][0], groups[b][0], index),
                            _by_rule=field in NUMERIC + ("model_or_provider",) or (field in WORDED and any(ch.isdigit() for ch in a + b))))
    return out


DESIGN_DOCS = {"HLD", "LLD", "ADR", "DEPLOYMENT", "API_SPEC", "AGENT_SPEC", "MODEL_CARD", "DATA_MODEL"}
_TIME = r"(?P<v>\d+(?:\.\d+)?)\s*(?P<u>ms|milliseconds?|seconds?|s|minutes?|min|hours?|h|days?)\b"
MEASURES = {      # measure -> (patterns in a design statement, True when a higher figure is better)
    "availability": ((r"(?P<v>\d{2,3}(?:\.\d+)?)\s*%\s*(?:\w+\s+){0,2}?(?:availability|uptime|available)",
                      r"(?:availability|uptime)\b[^.\d]{0,40}?(?P<v>\d{2,3}(?:\.\d+)?)\s*%"), True),
    "rpo": ((r"(?:\bRPO\b|recovery point)[^.\d]{0,40}?" + _TIME, _TIME + r"\s+(?:\bRPO\b|recovery point)"), False),
    "rto": ((r"(?:\bRTO\b|recovery time)[^.\d]{0,40}?" + _TIME, _TIME + r"\s+(?:\bRTO\b|recovery time)",
            r"\b(?:restored|recovered|brought back(?: online)?|back online|running again)\b[^.\d]{0,40}?\bwithin\s+(?:about\s+)?" + _TIME), False),
    "response time": ((r"(?:response|reply) time\b[^.\d]{0,40}?" + _TIME,), False),
}
SECONDS = {"ms": 0.001, "millisecond": 0.001, "milliseconds": 0.001, "s": 1, "second": 1, "seconds": 1, "minute": 60, "minutes": 60,
           "min": 60, "h": 3600, "hour": 3600, "hours": 3600, "day": 86400, "days": 86400}
FIELD_NAMES = {"rto": "recovery_time_objective", "rpo": "recovery_point_objective", "response time": "response_time"}


def measure_of(name):
    name = str(name).casefold()
    for measure, words in (("availability", ("availab", "uptime")), ("rpo", ("rpo", "recovery point")), ("rto", ("rto", "recovery time")),
                           ("response time", ("response time", "reply time"))):
        if any(w in name for w in words):
            return measure
    return None


def target_conflicts(application, entities, index):
    """A requirement's target against what a design document says the system is built to do, for the same measure and the
    same named thing (or the application)."""
    out = []
    things = [e for e in entities.values() if e["type"] in ("component", "ai_component", "data_store", "integration", "api")]

    def named(text):
        low = " " + " ".join(text.casefold().split()) + " "
        return {e["id"] for e in things for n in [e["name"]] + list(e.get("aliases") or []) if re.search(rf"(?<!\w){re.escape(n.casefold())}(?!\w)", low)}

    design = [u for u in index.units.values() if index.artifacts.get(index.artifact_of(u["id"]), {}).get("doc_type") in DESIGN_DOCS]
    app = application.casefold()
    for requirement in [e for e in entities.values() if e["type"] == "requirement"]:
        for claim in requirement["claims"].get("metric", [])[:1]:
            value = claim.get("value")
            text = next((c["value"] for c in requirement["claims"].get("text", [])), "")
            measure = measure_of(value.get("name", "") + " " + text) if isinstance(value, dict) else None
            if measure is None or not claim["evidence"]:
                continue
            patterns, higher = MEASURES[measure]
            try:
                wanted = float(value["value"]) * (1 if higher else SECONDS[value["unit"]])
            except (KeyError, ValueError):
                continue
            mine = named(text)
            for unit in design:
                found = next((m for p in patterns for m in [re.search(p, unit["text"], re.I)] if m), None)
                if not found:
                    continue
                theirs = named(unit["text"])
                prefix, _, last = unit["id"].rpartition(":")
                if not theirs and re.search(r"\bit\b", unit["text"], re.I) and re.fullmatch(r"s[1-9]\d*", last):
                    previous = index.units.get(f"{prefix}:s{int(last[1:]) - 1}")     # "... it is restored within 4 hours"
                    theirs = named(previous["text"]) if previous else set()
                if mine and not (mine & theirs) or not mine and (theirs or app not in unit["text"].casefold()):
                    continue
                stated = float(found["v"]) * (1 if higher else SECONDS[found["u"].lower()])
                if not (stated < wanted if higher else stated > wanted):
                    continue
                subject = entities[sorted(mine & theirs)[0]] if mine else requirement
                point = verify.unit_evidence(index, unit)
                other = ids.stated(found[0], point, "rule")
                out.append(dict(row(subject, FIELD_NAMES.get(measure, measure), claim, other, index), _by_rule=True,
                                entity_name=subject["name"] if mine else application))
                break
    return out


def row(entity, field, first, second, index):
    return {"id": ids.stable_id("c", entity["id"], field), "kind": "doc_vs_doc", "entity": entity["id"],
            "entity_name": entity["name"], "field": field, "sides": [side(first, index), side(second, index)],
            "owner": next((c["value"] for c in entity["claims"].get("owner", []) if c["status"] == "stated"), None),
            "review": ids.review()}


WRITES = re.compile(r"\b(?:writes?|updates?|creates?|deletes?|cancels?|submits?|sends?|posts?|issues?|books?|refunds?|pays?|"
                    r"approves?|rejects?|changes?|modif(?:y|ies)|executes?|triggers?|places?|amends?)\b", re.I)
PERSONAL = re.compile(r"\b(?:personal|pii|special category|sensitive|health|medical|patient|customer|applicant|candidate|employee|"
                      r"passport|address|e-?mail|phone|date of birth|bank|card|salary|financial)\b", re.I)
WRITE_RELATIONS = ("writes_to", "sends_data_to", "approves")
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def texts(entity):
    return " ".join(str(c["value"]) for claims in entity["claims"].values() for c in claims
                    if c["status"] in ("stated", "inferred") and isinstance(c["value"], str))


def severity(entity, field, entities, relationships):
    """For threat modelling: critical when an AI component acts without a stated human approval, or sees personal data
    without stated permitted data; high for a missing owner or integration authentication; the rest medium or low."""
    if entity["type"] == "ai_component":
        kind = next((c["value"] for c in entity["claims"].get("kind", []) if c["status"] in ("stated", "inferred")), None)
        linked = [r for r in relationships if entity["id"] in (r["from"], r["to"])]
        if field == "human_approval" and kind in ("agent", "tool") and (
                any(r["from"] == entity["id"] and r["relation"] in WRITE_RELATIONS for r in linked) or WRITES.search(texts(entity))):
            return "critical"
        if field == "permitted_data":
            others = [entities[r["to"] if r["from"] == entity["id"] else r["from"]] for r in linked
                      if (r["to"] if r["from"] == entity["id"] else r["from"]) in entities]
            data = [o for o in others if o["type"] in ("data_store", "data_entity")]
            if PERSONAL.search(texts(entity)) or any(PERSONAL.search(texts(o) + " " + o["name"]) for o in data):
                return "critical"
    if field == "owner" or (entity["type"] == "integration" and field == "authentication"):
        return "high"
    return "low" if field == "protocol" else "medium"


def open_as(claims, placeholder):
    """Whether the documents are silent, or the engine found something it could not confirm."""
    from .search import NOT_SURE
    if placeholder:
        return "not_stated"
    notes = [c.get("note") or "" for c in claims if c["status"] == "missing"]
    return "not_sure" if any(n.startswith(NOT_SURE) for n in notes) else "not_stated"


SIGN_ON = re.compile(r"\b(?:single sign[- ]?on|sso|openid connect|oidc|saml|multi-factor|mfa|two-factor|sign[- ]?in|log[- ]?in)\b", re.I)
IDP_WORDS = re.compile(r"\b(?:identity(?: provider| service| platform)?|idp|directory service|single sign[- ]?on|sso)\b|"
                       r"\b(?:authenticat\w*|sign\w* in|log\w* in)\s+(?:with|through|via|using|against)\b", re.I)


def identity_provider(entity):
    """An integration users sign in through: its name or purpose says so, or its protocol is a sign-on protocol."""
    values = [entity["name"]] + [str(c["value"]) for f in ("purpose", "description", "protocol", "kind", "category")
                                 for c in entity["claims"].get(f, []) if c.get("value")]
    protocols = [str(c["value"]) for c in entity["claims"].get("protocol", []) if c.get("value")]
    return any(IDP_WORDS.search(v) for v in values) or any(SIGN_ON.search(p) for p in protocols)


def gaps(entities, index, relationships=()):
    out = []
    relationships = list(relationships)
    for entity in entities.values():
        required = AI_REQUIRED if entity["type"] == "ai_component" else INTEGRATION_REQUIRED if entity["type"] == "integration" else ()
        for field in required:
            claims = entity["claims"].get(field, [])
            real = [c for c in claims if c["status"] != "missing" and not cues.is_placeholder(c["value"])]
            sign_on = None
            if real and field == "authentication" and entity["type"] == "integration" and identity_provider(entity) and \
                    all(SIGN_ON.search(str(c["value"])) for c in real):
                # the sign-on it gives users is not how the system itself authenticates to it
                sign_on, real = real, []
            if real:
                continue
            placeholder = next((c for c in claims if c["status"] != "missing"), None)
            searched = next((c for c in reversed(claims) if c["status"] == "missing"), None)
            out.append({"id": ids.stable_id("g", entity["id"], field), "entity": entity["id"], "entity_name": entity["name"],
                        "entity_type": entity["type"], "field": field,
                        "reason": ("states only the sign-on this identity provider gives users ("
                                   + ", ".join(sorted({str(c["value"]) for c in sign_on})) + "), not how the system authenticates to it")
                        if sign_on else "stated as undecided" if placeholder else "not stated in any document",
                        "evidence": [p for c in sign_on for p in c["evidence"]][:3] if sign_on else placeholder["evidence"] if placeholder else [],
                        "note": (placeholder or searched or {}).get("note") if claims and not sign_on else None,
                        "severity": severity(entity, field, entities, relationships),
                        "open_as": "not_stated" if sign_on else open_as(claims, placeholder),
                        "review": ids.review()})
    out.sort(key=lambda g: (SEVERITY_ORDER[g["severity"]], g["entity_name"].casefold(), g["field"]))
    return out
