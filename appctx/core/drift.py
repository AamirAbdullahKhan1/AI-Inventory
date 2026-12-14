"""What differs between the pre-development baseline and what was built. Observations for a person to check, never
conflicts: a later document that says something else may simply be the newer truth."""
from . import ids

PARTS = ("component", "ai_component", "data_store", "data_entity", "integration", "api")
COMPARED = ("protocol", "authentication", "model_or_provider", "hosting_or_region", "human_approval", "permitted_actions",
            "permitted_data", "data_classification", "classification", "retention", "owner", "technology", "trust_zone", "exposure", "encryption")


def key(entity):
    return entity["type"], ids.normalise(entity["name"])


def said(entity, field):
    return sorted({" ".join(str(c["value"]).split()) for c in entity["claims"].get(field, [])
                   if c["status"] == "stated" and c["value"] is not None}, key=str.casefold)


def compare(before, after):
    """before, after: stored run results ({'entities': [...], 'relationships': [...]})."""
    out = []

    def note(change, what, subject, field=None, old=None, new=None):
        out.append({"id": ids.stable_id("dr", change, what, subject, field or ""), "change": change, "what": what,
                    "subject": subject, "field": field, "before": old, "after": new})

    old_parts = [e for e in before["entities"] if e["type"] in PARTS]
    new_parts = [e for e in after["entities"] if e["type"] in PARTS]
    lookup = {}
    for entity in old_parts:
        for name in [entity["name"]] + list(entity.get("aliases") or []):
            lookup.setdefault((entity["type"], ids.normalise(name)), entity)
    matched, names = {}, {}
    for entity in new_parts:
        for name in [entity["name"]] + list(entity.get("aliases") or []):
            old = lookup.get((entity["type"], ids.normalise(name)))
            if old is not None:
                matched[entity["id"]] = old
                break
    had = {e["type"] for e in old_parts}
    for entity in new_parts:
        old = matched.get(entity["id"])
        if old is None:
            if entity["type"] in had:          # a kind the baseline never listed (say, endpoints) is detail, not drift
                note("added", entity["type"], entity["name"])
            continue
        names[old["id"]] = entity["id"]
        for field in COMPARED:
            a, b = said(old, field), said(entity, field)
            if a and b and {v.casefold() for v in a}.isdisjoint(v.casefold() for v in b):
                note("changed", entity["type"], entity["name"], field, "; ".join(a), "; ".join(b))
    still = {e["id"] for e in matched.values()}
    for entity in old_parts:
        if entity["id"] not in still:
            note("removed", entity["type"], entity["name"])

    def flows(results, rename):
        title = {e["id"]: e["name"] for e in results["entities"]}
        return {(rename.get(r["from"], r["from"]), r["relation"], rename.get(r["to"], r["to"])):
                f"{title.get(r['from'])} {r['relation']} {title.get(r['to'])}"
                for r in results["relationships"] if r["status"] == "stated" and r["from"] in title and r["to"] in title}
    old_flows, new_flows = flows(before, names), flows(after, {})
    for k in sorted(set(new_flows) - set(old_flows)):
        note("added", "relationship", new_flows[k])
    for k in sorted(set(old_flows) - set(new_flows)):
        note("removed", "relationship", old_flows[k])
    return out
