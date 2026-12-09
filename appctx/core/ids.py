"""Stable identifiers, name normalisation and claim construction."""
from hashlib import sha256
import re

NOW = None  # Reserved: timestamps are passed in explicitly so exports stay deterministic.


def split_words(text):
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(text))
    return re.sub(r"[^0-9A-Za-z]+", " ", text).lower().split()


def normalise(name):
    """Case, punctuation, camelCase/kebab splitting and a trailing plural 's' are ignored."""
    words = split_words(name)
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words)


def application_key(name):
    return normalise(name) or "application"


def entity_id(application, entity_type, name):
    packed = f"{application_key(application)}|{entity_type}|{normalise(name)}"
    return "e_" + sha256(packed.encode("utf-8")).hexdigest()[:12]


def stable_id(prefix, *parts):
    return prefix + "_" + sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12]


def review():
    return {"state": "unreviewed"}


def claim(value, status, *, evidence=None, extractor="model", rule=None, inferred_from=None, note=None, basis=None,
          subject_link=None):
    out = {"value": value, "status": status, "evidence": evidence or [], "extractor": extractor, "review": review()}
    for key, item in (("rule", rule), ("inferred_from", inferred_from), ("note", note), ("basis", basis),
                      ("subject_link", subject_link)):
        if item is not None:
            out[key] = item
    return out


def stated(value, evidence, extractor="model", **kw):
    return claim(value, "stated", evidence=[evidence] if isinstance(evidence, dict) else evidence, extractor=extractor, **kw)


def missing(note):
    return claim(None, "missing", extractor="rule", rule="expected_field_absent", note=note)


def new_entity(application, entity_type, name, *, authored_id=None, display_name=None, name_origin="verbatim"):
    return {"id": entity_id(application, entity_type, name), "type": entity_type, "name": name,
            "display_name": display_name, "name_origin": name_origin, "authored_id": authored_id, "aliases": [],
            "claims": {}, "review": review(), "sources": []}


def add_claim(entity, field, new):
    """Append unless an equal claim (same value and first evidence) is already there."""
    existing = entity["claims"].setdefault(field, [])
    key = (str(new["value"]).casefold(), new["status"], tuple((e.get("unit_id"), e.get("start")) for e in new["evidence"]))
    for old in existing:
        if (str(old["value"]).casefold(), old["status"], tuple((e.get("unit_id"), e.get("start")) for e in old["evidence"])) == key:
            return old
    existing.append(new)
    return new
