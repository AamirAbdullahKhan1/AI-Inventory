"""Build the Application Context export from stored results, review decisions and run metadata."""
import copy

from ..extract import verify
from .phases import canonical
from .vocab import SCHEMA_VERSION, SECTION_OF

SECTION_ORDER = ("requirements", "business_rules", "features", "workflows", "actors", "components", "ai_components",
                 "ai_absences", "data_stores", "data_entities", "integrations", "apis", "open_decisions", "summary_facts")


def claim_key(entity_id, field, item):
    return f"{entity_id}/{field}/{verify.fingerprint(item['evidence'])}/{str(item['value'])[:40]}"


def overlay(kind, target, fingerprint, reviews):
    """The review record for an item, or 're_review_needed' when its evidence changed since the decision."""
    found = reviews.get((kind, target))
    if not found:
        return {"state": "unreviewed"}
    state = {"confirm": "confirmed", "reject": "rejected", "edit": "edited"}.get(found["decision"], found["decision"])
    if found["fingerprint"] != fingerprint:
        state = "re_review_needed"
    return {"state": state, "decision": found["decision"], "reason": found["reason"], "reviewer": found["reviewer"], "at": found["at"]}


def entity_fingerprint(entity):
    points = [p for c in entity["claims"].get("name", []) for p in c["evidence"]]
    return verify.fingerprint(points)


def export_entity(entity, reviews):
    out = {k: copy.deepcopy(v) for k, v in entity.items() if k not in ("claims", "note") or k == "note"}
    out["review"] = overlay("entity", entity["id"], entity_fingerprint(entity), reviews)
    claims = {}
    for field, items in entity["claims"].items():
        claims[field] = []
        for item in items:
            item = copy.deepcopy(item)
            item["review"] = overlay("claim", claim_key(entity["id"], field, item), verify.fingerprint(item["evidence"]), reviews)
            claims[field].append(item)
        edit = reviews.get(("claim-edit", f"{entity['id']}/{field}"))
        if edit and edit["edit"] is not None:
            for original in claims[field]:
                original["review"] = {**original["review"], "state": "superseded"}
            claims[field].append({"value": edit["edit"]["value"], "status": "inferred", "evidence": [], "extractor": "human",
                                  "rule": "human_edit", "inferred_from": [u for c in items for e in c["evidence"] for u in [e.get("unit_id")] if u][:5],
                                  "note": edit["reason"], "review": {"state": "edited", "reviewer": edit["reviewer"], "at": edit["at"],
                                                                      "reason": edit["reason"], "decision": "edit"}})
    out["claims"] = claims
    out["human_validated"] = out["review"]["state"] in ("confirmed", "edited")
    out.setdefault("merge", None)
    out.setdefault("authored_id", None)
    return out


def build(results, meta, reviews, app, *, mode):
    sections = {name: [] for name in SECTION_ORDER}
    criteria = {}
    entities = {e["id"]: export_entity(e, reviews) for e in results["entities"]}
    for entity in entities.values():
        if entity["type"] == "acceptance_criterion":
            parent = next((c for c in entity["claims"].get("verifies", [])), None)
            criteria.setdefault(parent["value"] if parent else None, []).append(entity)
    for entity in entities.values():
        if entity["type"] == "acceptance_criterion":
            continue
        name = SECTION_OF.get(entity["type"])
        if name:
            entity["acceptance_criteria"] = criteria.get(entity["authored_id"] or entity["name"], []) if entity["type"] == "requirement" else []
            if entity["type"] != "requirement":
                del entity["acceptance_criteria"]
            sections[name].append(entity)
    relationships = []
    for rel in results["relationships"]:
        rel = copy.deepcopy(rel)
        rel["review"] = overlay("relationship", rel["id"], verify.fingerprint(rel["evidence"]), reviews)
        relationships.append(rel)
    conflicts, suggestions = [], []
    for row in results["conflicts"]:
        row = copy.deepcopy(row)
        if row["kind"] in ("doc_vs_doc", "doc_vs_diagram"):
            points = [p for s in row["sides"] for p in s["evidence"]]
            row["review"] = overlay("conflict", row["id"], verify.fingerprint(points), reviews)
            conflicts.append(row)
        else:
            row["review"] = overlay("merge_suggestion", row["id"], row["id"], reviews)
            suggestions.append(row)
    gaps = []
    for row in results["gaps"]:
        row = copy.deepcopy(row)
        row["review"] = overlay("gap", row["id"], verify.fingerprint(row["evidence"]), reviews)
        gaps.append(row)
    counts = {name: len(items) for name, items in sections.items()}
    states = {}
    for entity in entities.values():
        states[entity["review"]["state"]] = states.get(entity["review"]["state"], 0) + 1
    doc = {"schema_version": SCHEMA_VERSION, "application": {"id": app["id"], "name": app["name"]},
           "run": {"mode": mode, "as_of": meta["as_of"], "status": meta["pipeline_status"], "usage": meta["usage"], "efficiency": meta.get("efficiency"),
                   "problems": meta["problems"], "review_reasons": meta["review_reasons"], "selfcheck": None,
                   "diff": meta.get("diff"), "limits": meta.get("limits"), "cost": meta.get("cost"),
                   "phase": canonical(meta.get("phase")), "phase_check": meta.get("phase_check")},
           "sources": [{**s, "doc_type": (meta.get("doc_types") or {}).get(s["artifact_id"], {}).get("doc_type"),
                        "doc_type_source": (meta.get("doc_types") or {}).get(s["artifact_id"], {}).get("source")} for s in meta["sources"]], "coverage": meta["coverage"],
           "summary": {"counts": counts, "relationships": len(relationships), "conflicts": len(conflicts), "gaps": len(gaps),
                       "merge_suggestions": len(suggestions), "rejected": len(results["rejected"]), "review_states": states},
           **sections, "relationships": relationships, "diagrams": results["diagrams"], "conflicts": conflicts, "gaps": gaps,
           "libraries": results.get("libraries", []),
           "merge_suggestions": suggestions, "glossary": results.get("glossary", []),
           "unattached_facts": results.get("unattached_facts", []), "source_authority": meta["source_authority"],
           "review": {"decisions": [{"kind": k[0], "target": k[1], "decision": v["decision"], "reason": v["reason"],
                                     "reviewer": v["reviewer"], "at": v["at"]} for k, v in sorted(reviews.items())]},
           "rejected": results["rejected"],
           "x_reserved": {"code_entities": [], "dependencies": [], "data_flows": [], "trust_boundaries": []}}
    from ..diagrams import dataflow
    from ..diagrams.generate import generate
    doc["diagrams"] = doc["diagrams"] + generate(doc)
    doc["data_flow"] = dataflow.build(doc) if doc["run"]["phase"] == "post_development" else None
    doc["drift"] = meta.get("drift")
    if doc["data_flow"] and doc["drift"]:
        added = {o["subject"] for o in doc["drift"] if o["change"] == "added" and o["what"] == "relationship"}
        title = {e["id"]: e["name"] for e in results["entities"]}
        new = {r["id"] for r in results["relationships"] if f"{title.get(r['from'])} {r['relation']} {title.get(r['to'])}" in added}
        for flow in doc["data_flow"]["flows"]:
            flow["changed_since_design"] = flow["ref"] in new
    from .report import build as build_report
    doc["report"] = build_report(doc)
    return doc
