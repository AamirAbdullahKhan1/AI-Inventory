"""eval: compare an export to the hand-written answer key and report precision, recall, misses and extras."""
import json
from pathlib import Path

from . import ids
from .context import SECTION_ORDER
from .vocab import SECTION_OF

TYPE_SECTIONS = ("component", "data_store", "integration", "ai_component", "actor", "data_entity", "feature", "workflow")


def n(text):
    return ids.normalise(text)


def text_of(entity):
    claims = entity["claims"].get("text") or entity["claims"].get("name") or []
    return claims[0]["value"] if claims else entity["name"]


def prf(expected, actual):
    hit = expected & actual
    return {"expected": len(expected), "found": len(actual), "correct": len(hit),
            "precision": round(len(hit) / len(actual), 2) if actual else 1.0,
            "recall": round(len(hit) / len(expected), 2) if expected else 1.0,
            "missed": sorted(map(str, expected - actual)), "extra": sorted(map(str, actual - expected))}


def find_requirement(doc, key):
    for entity in doc["requirements"]:
        if key.get("authored_id") and entity["authored_id"] == key["authored_id"]:
            return entity
        if key.get("text_contains") and key["text_contains"].casefold() in text_of(entity).casefold():
            return entity
    return None


def claim_value(entity, field):
    claims = entity["claims"].get(field) or []
    return claims[0]["value"] if claims and claims[0]["status"] != "missing" else None


def run_eval(doc, expected):
    report = {}
    names = {}
    for entity_type in TYPE_SECTIONS:
        want = {n(e["name"]) for e in expected["entities"] if e["type"] == entity_type}
        have = {n(e["name"]) for e in doc[SECTION_OF[entity_type]]}
        report[entity_type] = prf(want, have)
    for name in SECTION_ORDER:
        for entity in doc[name]:
            names[entity["id"]] = entity["name"]
    # requirements
    want_keys = expected["requirements"]
    found, wrong = set(), []
    for number, key in enumerate(want_keys):
        entity = find_requirement(doc, key)
        label = key.get("authored_id") or key.get("text_contains")
        if entity is None:
            continue
        found.add(label)
        for field in ("modality", "polarity", "kind"):
            if field in key and key[field] is not None and claim_value(entity, field) != key[field]:
                wrong.append(f"{label}.{field}: expected {key[field]}, got {claim_value(entity, field)}")
        if key.get("modality") is None and "modality" in key and claim_value(entity, "modality") is not None:
            wrong.append(f"{label}.modality: expected none, got {claim_value(entity, 'modality')}")
        if "metric" in key:
            got = claim_value(entity, "metric") or {}
            if any(str(got.get(k)) != str(v) for k, v in key["metric"].items()):
                wrong.append(f"{label}.metric: expected {key['metric']}, got {got}")
    expected_labels = {k.get("authored_id") or k.get("text_contains") for k in want_keys}
    actual_labels = set()
    for entity in doc["requirements"]:
        match = next((k for k in want_keys if (k.get("authored_id") and k["authored_id"] == entity["authored_id"]) or
                      (k.get("text_contains") and k["text_contains"].casefold() in text_of(entity).casefold())), None)
        actual_labels.add((match.get("authored_id") or match.get("text_contains")) if match else f"EXTRA:{entity['authored_id'] or text_of(entity)[:40]}")
    report["requirements"] = prf(expected_labels, actual_labels)
    report["requirements"]["wrong_values"] = wrong
    criteria = {c["authored_id"] for r in doc["requirements"] for c in r.get("acceptance_criteria", [])}
    report["acceptance_criteria"] = prf(set(expected["acceptance_criteria"]), criteria)
    rules = {k["text_contains"] for k in expected["business_rules"] for e in doc["business_rules"]
             if k["text_contains"].casefold() in text_of(e).casefold()}
    report["business_rules"] = prf({k["text_contains"] for k in expected["business_rules"]}, rules)
    # relationships
    want = {(n(r["from"]), r["relation"], n(r["to"])) for r in expected["relationships"]}
    have = {(n(names.get(r["from"], "?")), r["relation"], n(names.get(r["to"], "?"))) for r in doc["relationships"] if r["status"] == "stated"}
    report["relationships"] = prf(want, have)
    # conflicts and gaps
    report["conflicts"] = prf({(n(c["entity"]), c["field"]) for c in expected["conflicts"]},
                              {(n(c["entity_name"]), c["field"]) for c in doc["conflicts"]})
    report["gaps"] = prf({(n(g["entity"]), g["field"]) for g in expected["gaps"]},
                         {(n(g["entity_name"]), g["field"]) for g in doc["gaps"]})
    # AI fields
    want = {(n(f["entity"]), f["field"]) for f in expected["ai_fields_stated"]}
    have = {(n(e["name"]), field) for e in doc["ai_components"] for field, cs in e["claims"].items()
            if any(c["status"] in ("stated", "inferred") for c in cs)}
    have = {h for h in have if h[1] in {w[1] for w in want}}
    report["ai_fields_stated"] = prf(want, have)
    # other checks
    checks = {}
    excluded_text = " ".join(x["quote"] for x in doc["source_authority"]["excluded"]).casefold()
    checks["superseded content listed, not merged"] = all(k["text_contains"].casefold() in excluded_text for k in expected["superseded"]) and \
        not any(k["text_contains"].casefold() in text_of(e).casefold() for k in expected["superseded"] for e in doc["requirements"])
    by_name = {}
    for section in TYPE_SECTIONS:
        for e in doc[SECTION_OF[section]]:
            by_name[n(e["name"])] = e["id"]
    for a, b in expected["kept_apart"]:
        checks[f"kept apart: {a} / {b}"] = n(a) in by_name and n(b) in by_name and by_name[n(a)] != by_name[n(b)]
    checks["AI absence recorded"] = all(any(k["text_contains"].casefold() in text_of(e).casefold() for e in doc["ai_absences"])
                                        for k in expected["ai_absences"])
    checks["open decision recorded"] = all(any(k["text_contains"].casefold() in text_of(e).casefold() for e in doc["open_decisions"])
                                           for k in expected["open_decisions"])
    # deliberate bad proposals
    handled = {}
    for bad in expected["bad_proposals"]:
        match = bad["match"]
        if bad["expect"] == "rejected":
            ok = any(all(_matches(r["proposal"], k, v) for k, v in match.items()) for r in doc["rejected"])
        else:
            ok = any(all(_rel_matches(rel, names, k, v) for k, v in match.items()) for rel in doc["relationships"]
                     if rel["status"] == "unverified")
        handled[bad["id"]] = ok
    report["bad_proposals_handled"] = handled
    report["checks"] = checks
    return report


def _matches(proposal, key, wanted):
    if not isinstance(proposal, dict):
        return False
    if key == "quote_contains":
        return wanted.casefold() in str(proposal.get("quote") or proposal.get("value") or "").casefold()
    if key == "from":
        return wanted in (proposal.get("from_name"), proposal.get("from_id"))
    if key == "to":
        return wanted in (proposal.get("to_name"), proposal.get("to_id"))
    return proposal.get(key) == wanted


def _rel_matches(rel, names, key, wanted):
    if key == "from":
        return names.get(rel["from"]) == wanted
    if key == "to":
        return names.get(rel["to"]) == wanted
    return rel.get(key) == wanted


def format_report(report):
    lines = [f"{'section':<24}{'expected':>9}{'found':>7}{'correct':>8}{'precision':>10}{'recall':>8}"]
    for name, item in report.items():
        if isinstance(item, dict) and "precision" in item:
            lines.append(f"{name:<24}{item['expected']:>9}{item['found']:>7}{item['correct']:>8}{item['precision']:>10}{item['recall']:>8}")
    lines.append("")
    for name, item in report.items():
        if isinstance(item, dict) and "precision" in item:
            if item["missed"]:
                lines.append(f"MISSED {name}: {item['missed']}")
            if item["extra"]:
                lines.append(f"EXTRA  {name}: {item['extra']}")
            for wrong in item.get("wrong_values", []):
                lines.append(f"WRONG  {name}: {wrong}")
    lines.append("")
    lines.append("Deliberate bad proposals:")
    for key, ok in report["bad_proposals_handled"].items():
        lines.append(f"  [{'ok' if ok else 'FAIL'}] {key}")
    lines.append("Other checks:")
    for key, ok in report["checks"].items():
        lines.append(f"  [{'ok' if ok else 'FAIL'}] {key}")
    return "\n".join(lines)


def load_expected(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
