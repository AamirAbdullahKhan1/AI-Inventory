"""eval: compare an export to the hand-written answer key and report precision, recall, misses and extras.

Optional key fields (newer keys):
- `aliases` on an expected entity: a found name equal to an alias counts as that entity, everywhere names are compared.
- `also_acceptable`: items that are true but not required. Strict precision counts them as extras; lenient precision ignores them.
  Accepted shapes: {section: [item, ...]} or [{"section"|"type": ..., ...item}, ...]. An item is a name, or an object with
  name / text_contains / authored_id / (from, relation, to) / (entity, field).
- `forbidden_relationships`: [{from, relation?, to}]: a found one is an error.
- `not_conflicts`: [{entity, field?}]: a found conflict matching one is an error.
- `not_actors`: [name, ...] or [{name}]: a found actor with one of these names is an error.
- `not_entities`: [name, ...] or [{name}]: a found entity of any type with one of these names is an error. In the scored
  types it already counts as an extra; elsewhere (APIs, open decisions ...) it is counted in a `not_entities` row.
- `not_open_decisions`: [text, ...] or [{text_contains}]: a closed issue listed as an open decision is an error, counted in
  a `not_open_decisions` row (precision only).
- `source` on any expected item: items with a source (for example a picture) are also scored on their own as
  "picture-only recall".
- `integration_fields_stated`: [{entity, field, value?}]: scored like ai_fields_stated; with a value, the stated value must
  contain it (or be contained in it).
- `trust_boundaries`, `image_checks`: printed as a manual checklist, never scored.
Sections a key leaves out are scored as empty.
Metric keys are compared on `operator`, `value` and `unit` only, and only on the keys present.
"""
import json
from pathlib import Path

from . import ids
from .context import SECTION_ORDER
from .vocab import SECTION_OF
from . import evaluate_dfd

TYPE_SECTIONS = ("component", "data_store", "integration", "ai_component", "actor", "data_entity", "feature", "workflow")
REPORT_SECTIONS = TYPE_SECTIONS + ("requirements", "acceptance_criteria", "business_rules", "relationships", "conflicts", "gaps",
                                   "ai_fields_stated", "integration_fields_stated", "not_entities", "not_open_decisions")
METRIC_KEYS = ("operator", "value", "unit")


def n(text):
    return ids.normalise(text)


def text_of(entity):
    claims = entity["claims"].get("text") or entity["claims"].get("name") or []
    return claims[0]["value"] if claims else entity["name"]


def section_key(name):
    """'components', 'component', 'requirement', 'business_rule' ... -> the report's section name."""
    key = str(name or "").strip().casefold().replace(" ", "_").replace("-", "_")
    for section in REPORT_SECTIONS:
        if key in (section, section.rstrip("s"), section + "s", section[:-1] if section.endswith("s") else section):
            return section
    if key in ("ai_field", "ai_fields", "ai_field_stated"):
        return "ai_fields_stated"
    if key in ("relationship", "relation", "relations"):
        return "relationships"
    return key


def prf(expected, actual, acceptable=frozenset()):
    hit = expected & actual
    extra = actual - expected
    tolerated = {a for a in extra if a in acceptable}
    lenient_found = len(actual) - len(tolerated)
    return {"expected": len(expected), "found": len(actual), "correct": len(hit),
            "precision": round(len(hit) / len(actual), 2) if actual else 1.0,
            "lenient_precision": round(len(hit) / lenient_found, 2) if lenient_found else 1.0,
            "recall": round(len(hit) / len(expected), 2) if expected else 1.0,
            "missed": sorted(map(str, expected - actual)), "extra": sorted(map(str, extra - tolerated)),
            "acceptable_extra": sorted(map(str, tolerated))}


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


def _number(text):
    try:
        return float(str(text).replace(",", "").strip())
    except ValueError:
        return None


def metric_equal(want, got):
    """Compare operator, value and unit, only those present in the key."""
    for k in METRIC_KEYS:
        if k not in want:
            continue
        a, b = want[k], (got or {}).get(k)
        if k == "value" and _number(a) is not None and _number(b) is not None:
            if abs(_number(a) - _number(b)) > 1e-9:
                return False
        elif str(a if a is not None else "").strip().casefold() != str(b if b is not None else "").strip().casefold():
            return False
    return True


class Names:
    """Expected names and their aliases; every found name is mapped to its canonical expected name when it matches one."""
    def __init__(self, expected):
        self.alias = {}
        for e in expected.get("entities", []):
            for alias in e.get("aliases") or []:
                self.alias.setdefault(n(alias), n(e["name"]))

    def __call__(self, name):
        key = n(name)
        return self.alias.get(key, key)


def _acceptable(expected, canon):
    """Section -> predicate over a found label (and the found entity's text, for requirement-like sections)."""
    raw = expected.get("also_acceptable") or {}
    items = []
    if isinstance(raw, dict):
        for section, values in raw.items():
            for value in values or []:
                items.append((section_key(section), value))
    elif isinstance(raw, list):
        for value in raw:
            if isinstance(value, dict) and (value.get("section") or value.get("type")):
                items.append((section_key(value.get("section") or value.get("type")), value))
    unknown = 0
    labels, texts = {}, {}
    for section, value in items:
        bucket = labels.setdefault(section, set())
        if isinstance(value, str):
            if section in ("requirements", "business_rules"):
                texts.setdefault(section, []).append(value.casefold())
            else:
                bucket.add(canon(value))
        elif isinstance(value, dict):
            if "from" in value and "to" in value:
                bucket.add((canon(value["from"]), value.get("relation"), canon(value["to"])))
            elif "entity" in value:
                bucket.add((canon(value["entity"]), value.get("field")))
            elif value.get("authored_id") or value.get("text_contains"):
                texts.setdefault(section, []).append(value)
            elif value.get("name"):
                bucket.add(canon(value["name"]))
            else:
                unknown += 1
        else:
            unknown += 1
    if isinstance(raw, list):
        unknown += sum(1 for v in raw if not (isinstance(v, dict) and (v.get("section") or v.get("type"))))
    return labels, texts, unknown


def _text_match(key, entity):
    if isinstance(key, str):
        return key in text_of(entity).casefold()
    if key.get("authored_id") and entity.get("authored_id") == key["authored_id"]:
        return True
    return bool(key.get("text_contains")) and key["text_contains"].casefold() in text_of(entity).casefold()


def _relation_label(labels, found):
    """A relationship key without a relation accepts any relation between the two names."""
    if found in labels:
        return True
    return (found[0], None, found[2]) in labels


def run_eval(doc, expected):
    expected = {"entities": [], "requirements": [], "acceptance_criteria": [], "business_rules": [], "relationships": [],
                "conflicts": [], "gaps": [], "ai_fields_stated": [], "superseded": [], "kept_apart": [], "ai_absences": [],
                "open_decisions": [], "bad_proposals": [], **expected}
    report = {}
    canon = Names(expected)
    ok_labels, ok_texts, unknown_shapes = _acceptable(expected, canon)
    names = {}
    for name in SECTION_ORDER:
        for entity in doc[name]:
            names[entity["id"]] = entity["name"]
    for entity_type in TYPE_SECTIONS:
        want = {n(e["name"]) for e in expected["entities"] if e["type"] == entity_type}
        have = {canon(e["name"]) for e in doc[SECTION_OF[entity_type]]}
        report[entity_type] = prf(want, have, ok_labels.get(entity_type, set()))
    # requirements
    want_keys = expected["requirements"]
    wrong, fields = [], {"modality": [0, 0], "polarity": [0, 0], "kind": [0, 0], "metric": [0, 0]}
    for key in want_keys:
        entity = find_requirement(doc, key)
        label = key.get("authored_id") or key.get("text_contains")
        if entity is None:
            continue
        for field in ("modality", "polarity", "kind"):
            if field in key:
                fields[field][1] += 1
                good = claim_value(entity, field) == key[field]
                fields[field][0] += good
                if not good:
                    wrong.append(f"{label}.{field}: expected {key[field] if key[field] is not None else 'none'}, got {claim_value(entity, field)}")
        if "metric" in key:
            fields["metric"][1] += 1
            got = claim_value(entity, "metric") or {}
            good = metric_equal(key["metric"], got)
            fields["metric"][0] += good
            if not good:
                wrong.append(f"{label}.metric: expected {({k: v for k, v in key['metric'].items() if k in METRIC_KEYS})}, "
                             f"got {({k: v for k, v in got.items() if k in METRIC_KEYS})}")
    expected_labels = {k.get("authored_id") or k.get("text_contains") for k in want_keys}
    actual_labels, acceptable = set(), set()
    for entity in doc["requirements"]:
        match = next((k for k in want_keys if (k.get("authored_id") and k["authored_id"] == entity["authored_id"]) or
                      (k.get("text_contains") and k["text_contains"].casefold() in text_of(entity).casefold())), None)
        label = (match.get("authored_id") or match.get("text_contains")) if match else f"EXTRA:{entity['authored_id'] or text_of(entity)[:40]}"
        actual_labels.add(label)
        if not match and any(_text_match(k, entity) for k in ok_texts.get("requirements", [])):
            acceptable.add(label)
    report["requirements"] = prf(expected_labels, actual_labels, acceptable)
    report["requirements"]["wrong_values"] = wrong
    report["requirement_fields"] = {f: {"correct": c, "keyed": k, "share": round(c / k, 2) if k else None} for f, (c, k) in fields.items()}
    criteria = {c["authored_id"] for r in doc["requirements"] for c in r.get("acceptance_criteria", [])}
    report["acceptance_criteria"] = prf(set(expected["acceptance_criteria"]), criteria, ok_labels.get("acceptance_criteria", set()))
    rule_keys = [k["text_contains"] for k in expected["business_rules"]]
    found_rules, acceptable = set(), set()
    for entity in doc["business_rules"]:
        match = next((k for k in rule_keys if k.casefold() in text_of(entity).casefold()), None)
        label = match or f"EXTRA:{text_of(entity)[:40]}"
        found_rules.add(label)
        if not match and any(_text_match(k, entity) for k in ok_texts.get("business_rules", [])):
            acceptable.add(label)
    report["business_rules"] = prf(set(rule_keys), found_rules, acceptable)
    # relationships
    want = {(canon(r["from"]), r["relation"], canon(r["to"])) for r in expected["relationships"]}
    stated = [r for r in doc["relationships"] if r["status"] == "stated"]
    have = {(canon(names.get(r["from"], "?")), r["relation"], canon(names.get(r["to"], "?"))) for r in stated}
    rel_ok = ok_labels.get("relationships", set())
    report["relationships"] = prf(want, have, {h for h in have if _relation_label(rel_ok, h)})
    # conflicts and gaps
    conflict_have = {(canon(c["entity_name"]), c["field"]) for c in doc["conflicts"]}
    report["conflicts"] = prf({(canon(c["entity"]), c["field"]) for c in expected["conflicts"]}, conflict_have,
                              ok_labels.get("conflicts", set()))
    report["gaps"] = prf({(canon(g["entity"]), g["field"]) for g in expected["gaps"]},
                         {(canon(g["entity_name"]), g["field"]) for g in doc["gaps"]}, ok_labels.get("gaps", set()))
    # AI fields
    want = {(canon(f["entity"]), f["field"]) for f in expected["ai_fields_stated"]}
    have = {(canon(e["name"]), field) for e in doc["ai_components"] for field, cs in e["claims"].items()
            if any(c["status"] in ("stated", "inferred") for c in cs)}
    have = {h for h in have if h[1] in {w[1] for w in want}}
    report["ai_fields_stated"] = prf(want, have, ok_labels.get("ai_fields_stated", set()))
    if expected.get("integration_fields_stated"):
        report["integration_fields_stated"] = integration_fields(doc, expected["integration_fields_stated"], canon)
    # errors the key forbids
    errors = []
    for r in expected.get("forbidden_relationships") or []:
        a, rel, b = canon(r["from"]), r.get("relation"), canon(r["to"])
        for f in have_rel_all(doc, names, canon):
            if f[0] == a and f[2] == b and (rel is None or f[1] == rel):
                errors.append(f"forbidden relationship found: {f}")
    for c in expected.get("not_conflicts") or []:
        entity, field = canon(c["entity"]), c.get("field")
        for found in conflict_have:
            if found[0] == entity and (field is None or found[1] == field):
                errors.append(f"not-a-conflict raised: {found}")
    banned = {canon(a if isinstance(a, str) else a.get("name", "")) for a in expected.get("not_actors") or []}
    for e in doc["actors"]:
        if canon(e["name"]) in banned:
            errors.append(f"not-an-actor listed as actor: {canon(e['name'])}")
    banned = {canon(a if isinstance(a, str) else a.get("name", "")) for a in expected.get("not_entities") or []}
    elsewhere = set()
    for section in SECTION_ORDER:
        for e in doc[section]:
            if canon(e["name"]) in banned:
                errors.append(f"not-an-entity listed in {section}: {canon(e['name'])}")
                if section not in {SECTION_OF[t] for t in TYPE_SECTIONS}:
                    elsewhere.add(f"{section}:{canon(e['name'])}")
    if expected.get("not_entities"):
        report["not_entities"] = prf(set(), elsewhere)
    closed = [k if isinstance(k, str) else k.get("text_contains") or k.get("text") or "" for k in expected.get("not_open_decisions") or []]
    listed = {k for k in closed if k and any(k.casefold() in text_of(e).casefold() for e in doc["open_decisions"])}
    errors += [f"closed issue listed as an open decision: {k}" for k in sorted(listed)]
    if expected.get("not_open_decisions"):
        report["not_open_decisions"] = prf(set(), listed)
    report["picture_only"] = picture_only(expected, report, canon)
    report["manual_checklist"] = {k: expected[k] for k in ("trust_boundaries", "image_checks") if expected.get(k)}
    report["key_errors"] = errors
    report["key_notes"] = [f"{unknown_shapes} also_acceptable item(s) in a shape eval does not read"] if unknown_shapes else []
    # other checks
    checks = {}
    excluded_text = " ".join(x["quote"] for x in doc["source_authority"]["excluded"]).casefold()
    checks["superseded content listed, not merged"] = all(k["text_contains"].casefold() in excluded_text for k in expected["superseded"]) and \
        not any(k["text_contains"].casefold() in text_of(e).casefold() for k in expected["superseded"] for e in doc["requirements"])
    by_name = {}
    for section in TYPE_SECTIONS:
        for e in doc[SECTION_OF[section]]:
            by_name.setdefault(canon(e["name"]), e["id"])
    for a, b in expected["kept_apart"]:
        checks[f"kept apart: {a} / {b}"] = canon(a) in by_name and canon(b) in by_name and by_name[canon(a)] != by_name[canon(b)]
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
    report["totals"] = totals(report)
    report["efficiency"] = (doc.get("run") or {}).get("efficiency")
    if expected.get("dfd"):
        report["dfd"] = evaluate_dfd.score(doc, expected["dfd"], canon)
    return report


def integration_fields(doc, keys, canon):
    want = {(canon(k["entity"]), k["field"]): k.get("value") for k in keys}
    fields = {f for _, f in want}
    have, wrong = set(), []
    for e in doc["integrations"]:
        for field, claims in e["claims"].items():
            values = [str(c["value"]) for c in claims if c["status"] in ("stated", "inferred") and c["value"] is not None]
            if field not in fields or not values:
                continue
            label = (canon(e["name"]), field)
            value = want.get(label)
            if value and not any(value.casefold() in v.casefold() or v.casefold() in value.casefold() for v in values):
                wrong.append(f"{label}: expected '{value}', got {values}")
                have.add(label + ("wrong value",))
            else:
                have.add(label)
    out = prf(set(want), have)
    out["wrong_values"] = wrong
    return out


def expected_label(section, item, canon):
    """The label an expected item is scored under in its section (None when the section is not scored this way)."""
    if section == "entities":
        return item["type"], canon(item["name"])
    if section == "requirements":
        return section, item.get("authored_id") or item.get("text_contains")
    if section == "business_rules":
        return section, item["text_contains"]
    if section == "relationships":
        return section, (canon(item["from"]), item["relation"], canon(item["to"]))
    if section in ("conflicts", "gaps", "ai_fields_stated", "integration_fields_stated"):
        return section, (canon(item["entity"]), item["field"])
    return None


def picture_only(expected, report, canon):
    """Recall over the expected items that carry a `source` (facts that exist, for example, only in a picture)."""
    total, hit, missed = 0, 0, []
    for section in ("entities", "requirements", "business_rules", "relationships", "conflicts", "gaps", "ai_fields_stated",
                    "integration_fields_stated"):
        for item in expected.get(section) or []:
            if not isinstance(item, dict) or not item.get("source"):
                continue
            found = expected_label(section, item, canon)
            if found is None or found[0] not in report:
                continue
            name, label = found
            total += 1
            if str(label) in set(report[name]["missed"]):
                missed.append(f"{name}: {label} ({item['source']})")
            else:
                hit += 1
    return {"expected": total, "correct": hit, "recall": round(hit / total, 2) if total else None, "missed": missed}


def have_rel_all(doc, names, canon):
    """Every relationship the export shows as a fact or as unverified (a forbidden one is an error either way)."""
    return {(canon(names.get(r["from"], "?")), r["relation"], canon(names.get(r["to"], "?")))
            for r in doc["relationships"] if r["status"] in ("stated", "inferred", "unverified")}


def totals(report):
    sections = [report[s] for s in REPORT_SECTIONS if s in report]
    exp = sum(s["expected"] for s in sections)
    found = sum(s["found"] for s in sections)
    hit = sum(s["correct"] for s in sections)
    ok = sum(len(s["acceptable_extra"]) for s in sections)
    return {"expected": exp, "found": found, "correct": hit, "recall": round(hit / exp, 3) if exp else 1.0,
            "precision": round(hit / found, 3) if found else 1.0,
            "lenient_precision": round(hit / (found - ok), 3) if found - ok else 1.0}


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
    lines = [f"{'section':<24}{'expected':>9}{'found':>7}{'correct':>8}{'precision':>10}{'lenient':>8}{'recall':>8}"]
    for name in REPORT_SECTIONS:
        item = report.get(name)
        if item:
            lines.append(f"{name:<24}{item['expected']:>9}{item['found']:>7}{item['correct']:>8}{item['precision']:>10}"
                         f"{item['lenient_precision']:>8}{item['recall']:>8}")
    t = report["totals"]
    lines.append(f"{'TOTAL':<24}{t['expected']:>9}{t['found']:>7}{t['correct']:>8}{t['precision']:>10}{t['lenient_precision']:>8}{t['recall']:>8}")
    lines.append("")
    if report.get("dfd"):
        lines.append(evaluate_dfd.format_dfd(report["dfd"]))
        lines.append("")
    lines.append("Requirement fields: " + ", ".join(f"{f} {v['correct']}/{v['keyed']}" for f, v in report["requirement_fields"].items() if v["keyed"]))
    lines.append("")
    for name in REPORT_SECTIONS:
        item = report.get(name)
        if not item:
            continue
        if item["missed"]:
            lines.append(f"MISSED {name}: {item['missed']}")
        if item["extra"]:
            lines.append(f"EXTRA  {name}: {item['extra']}")
        if item["acceptable_extra"]:
            lines.append(f"OK-EXTRA {name}: {item['acceptable_extra']}")
        for wrong in item.get("wrong_values", []):
            lines.append(f"WRONG  {name}: {wrong}")
    pic = report.get("picture_only") or {}
    if pic.get("expected"):
        lines.append(f"Picture-only recall: {pic['correct']}/{pic['expected']} = {pic['recall']}")
        for item in pic["missed"]:
            lines.append(f"MISSED picture-only {item}")
    for error in report["key_errors"]:
        lines.append(f"ERROR  {error}")
    for note in report["key_notes"]:
        lines.append(f"NOTE   {note}")
    lines.append("")
    lines.append("Deliberate bad proposals:")
    for key, ok in report["bad_proposals_handled"].items():
        lines.append(f"  [{'ok' if ok else 'FAIL'}] {key}")
    lines.append("Other checks:")
    for key, ok in report["checks"].items():
        lines.append(f"  [{'ok' if ok else 'FAIL'}] {key}")
    manual = report.get("manual_checklist") or {}
    if manual:
        lines.append("Manual checklist (not scored; check by reading the results):")
        for key, items in manual.items():
            for item in items if isinstance(items, list) else [items]:
                lines.append(f"  [ ] {key}: {json.dumps(item, ensure_ascii=False) if not isinstance(item, str) else item}")
    eff = report.get("efficiency")
    if eff:
        lines.append("")
        lines.append(f"Efficiency: {eff['calls']} calls, input {eff['input_tokens']:,}, output {eff['output_tokens']:,} "
                     f"(output/input {eff['output_to_input']}), reasoning {eff.get('reasoning_tokens') or 0:,} of the output, "
                     f"cached input {eff['cached_input_tokens']:,}, "
                     f"{eff['tokens_per_1k_chars']} tokens per 1,000 characters, {eff['seconds']} s")
        for d in eff["documents"]:
            lines.append(f"  {d['file']:<34} calls {d['calls']:>3}  in {d['input_tokens']:>7,}  out {d['output_tokens']:>7,}  "
                         f"ratio {d['output_to_input']}  per 1k chars {d['tokens_per_1k_chars']}  model s {d['model_seconds']}")
    return "\n".join(lines)


def load_expected(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
