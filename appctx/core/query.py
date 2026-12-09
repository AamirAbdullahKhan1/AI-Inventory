"""Read-only queries over an exported context. Shared by the CLI and the HTTP endpoints."""
from .context import SECTION_ORDER

WHAT = {"ai-components": "ai_components", "features": "features", "requirements": "requirements", "components": "components",
        "relationships": "relationships", "gaps": "gaps", "conflicts": "conflicts", "rejected": "rejected",
        "actors": "actors", "workflows": "workflows", "business-rules": "business_rules", "integrations": "integrations",
        "data-stores": "data_stores", "data-entities": "data_entities", "open-decisions": "open_decisions",
        "ai-absences": "ai_absences", "coverage": "coverage", "sources": "sources", "diagrams": "diagrams",
        "merge-suggestions": "merge_suggestions", "source-authority": "source_authority", "summary": "summary"}


def first_value(entity, field):
    items = entity["claims"].get(field) or []
    return items[0]["value"] if items and items[0]["status"] != "missing" else None


def names(doc):
    out = {}
    for section in SECTION_ORDER:
        for entity in doc[section]:
            out[entity["id"]] = entity["name"]
    return out


def find_evidence(doc, target):
    """Every evidence point behind an entity, claim owner, relationship, conflict or gap id (or name)."""
    found = []

    def scan(entity):
        for field, items in entity["claims"].items():
            for item in items:
                for point in item["evidence"]:
                    found.append({"field": field, "status": item["status"], **point})

    for section in SECTION_ORDER:
        for entity in doc[section]:
            if target in (entity["id"], entity["name"], entity["authored_id"]):
                scan(entity)
            for child in entity.get("acceptance_criteria", []):
                if target in (child["id"], child["authored_id"]):
                    scan(child)
    for rel in doc["relationships"]:
        if rel["id"] == target:
            found += [dict(p, field=rel["relation"], status=rel["status"]) for p in rel["evidence"]]
    for row in doc["conflicts"]:
        if row["id"] == target:
            found += [dict(p, field=row["field"], status="conflict") for s in row["sides"] for p in s["evidence"]]
    for row in doc["gaps"]:
        if row["id"] == target:
            found += [dict(p, field=row["field"], status="gap") for p in row["evidence"]]
    return found


def query(doc, what, *, modality=None, from_name=None, to_name=None, status=None, name=None, evidence_for=None):
    if what == "evidence":
        return find_evidence(doc, evidence_for)
    if what not in WHAT:
        raise ValueError(f"unknown query '{what}'. Choose from: {', '.join(sorted(WHAT) + ['evidence'])}")
    rows = doc[WHAT[what]]
    if not isinstance(rows, list):
        return rows
    label = names(doc)
    if modality:
        rows = [r for r in rows if r.get("claims") and first_value(r, "modality") == modality]
    if status:
        rows = [r for r in rows if r.get("status") == status or any(c["status"] == status for cs in r.get("claims", {}).values() for c in cs)]
    if name:
        rows = [r for r in rows if name.casefold() in str(r.get("name") or r.get("entity_name") or "").casefold()]
    if from_name:
        rows = [r for r in rows if label.get(r.get("from"), "").casefold() == from_name.casefold()]
    if to_name:
        rows = [r for r in rows if label.get(r.get("to"), "").casefold() == to_name.casefold()]
    return rows


def table(rows, doc):
    """A compact plain-text table. Entities show their main claims; everything else shows its own keys."""
    label = names(doc)
    lines = []
    for row in rows:
        if "claims" in row:
            parts = [f"{row['authored_id'] or ''} {row['name']}".strip()]
            for field, items in row["claims"].items():
                if field in ("name", "authored_id", "text"):
                    continue
                item = items[0]
                parts.append(f"{field}={'NOT STATED' if item['status'] == 'missing' else item['value']}")
            lines.append(" | ".join(str(p) for p in parts))
        elif "relation" in row:
            lines.append(f"{label.get(row['from'], '?')} --{row['relation']}--> {label.get(row['to'], '?')} [{row['status']}, {row['modality']}]")
        elif row.get("kind") == "doc_vs_doc":
            sides = " vs ".join(f"{s['value']} ({s['file']} {s['unit_id'].split(':', 1)[1]})" for s in row["sides"])
            lines.append(f"{row['entity_name']}.{row['field']}: {sides}")
        elif "reason" in row and "field" in row:
            lines.append(f"{row['entity_name']}.{row['field']}: {row['reason']}")
        else:
            lines.append(", ".join(f"{k}={v}" for k, v in row.items() if not isinstance(v, (dict, list)))[:200])
    return "\n".join(lines) if lines else "(none)"
