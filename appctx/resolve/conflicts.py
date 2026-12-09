"""Conflicts between documents and gaps in what the documents state. Silence is never a conflict."""
import re

from ..core import ids
from ..core.vocab import AI_REQUIRED, INTEGRATION_REQUIRED
from ..extract import cues, verify

ENUMERABLE = ("autonomy", "human_approval", "protocol", "authentication", "retention", "expiry", "direction")
NUMERIC = ("retention", "expiry")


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
        for field in ENUMERABLE:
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
            if not pairs:
                continue
            a, b = pairs[0]
            out.append({"id": ids.stable_id("c", entity["id"], field), "kind": "doc_vs_doc", "entity": entity["id"],
                        "entity_name": entity["name"], "field": field,
                        "sides": [side(groups[a][0], index), side(groups[b][0], index)],
                        "owner": next((c["value"] for c in entity["claims"].get("owner", []) if c["status"] == "stated"), None),
                        "review": ids.review()})
    return out


def gaps(entities, index):
    out = []
    for entity in entities.values():
        required = AI_REQUIRED if entity["type"] == "ai_component" else INTEGRATION_REQUIRED if entity["type"] == "integration" else ()
        for field in required:
            claims = entity["claims"].get(field, [])
            real = [c for c in claims if c["status"] != "missing" and not cues.is_placeholder(c["value"])]
            if real:
                continue
            placeholder = next((c for c in claims if c["status"] != "missing"), None)
            out.append({"id": ids.stable_id("g", entity["id"], field), "entity": entity["id"], "entity_name": entity["name"],
                        "entity_type": entity["type"], "field": field,
                        "reason": "stated as undecided" if placeholder else "not stated in any document",
                        "evidence": placeholder["evidence"] if placeholder else [],
                        "note": (placeholder or claims[0] if claims else {}).get("note") if claims else None,
                        "review": ids.review()})
    return out
