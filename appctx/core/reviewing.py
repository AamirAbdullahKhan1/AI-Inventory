"""Human review: confirm, reject or edit. Decisions are keyed by stable ids and an evidence fingerprint, so they
survive a re-run and are flagged 're_review_needed' only when the quoted evidence changed."""
from ..extract import verify
from ..model import ModelError
from .context import SECTION_ORDER, claim_key, entity_fingerprint


def locate(doc, kind, target):
    """Returns (fingerprint, store_kind, store_target) for something in the export, or None."""
    if kind in ("entity", "claim"):
        entity_id, _, field = target.partition("/")
        for section in SECTION_ORDER:
            for entity in doc[section]:
                for item in [entity] + entity.get("acceptance_criteria", []):
                    if item["id"] != entity_id:
                        continue
                    if kind == "entity":
                        return verify.fingerprint([p for c in item["claims"].get("name", []) for p in c["evidence"]]), "entity", entity_id
                    claims = item["claims"].get(field)
                    if claims:
                        return verify.fingerprint([p for c in claims for p in c["evidence"]]), "claim-edit", f"{entity_id}/{field}"
        return None
    table = {"relationship": "relationships", "conflict": "conflicts", "gap": "gaps", "merge_suggestion": "merge_suggestions"}[kind]
    for row in doc[table]:
        if row["id"] == target:
            if kind == "relationship":
                points = row["evidence"]
            elif kind == "conflict":
                points = [p for s in row["sides"] for p in s["evidence"]]
            elif kind == "gap":
                points = row["evidence"]
            else:
                return row["id"], kind, target
            return verify.fingerprint(points), kind, target
    return None


def record(store, doc, args=None, *, application=None, kind=None, target=None, decision=None, reason=None, reviewer=None,
           field=None, value=None):
    if args is not None:
        application, kind, target, decision = args.application, args.kind, args.target, args.decision
        reason, reviewer, field, value = args.reason, args.reviewer, args.field, args.value
    if not (reason or "").strip() or not (reviewer or "").strip():
        raise ModelError("a review needs a reason and a reviewer name")
    app = store.application(application, create=False)
    if kind == "claim" and "/" not in target and field:
        target = f"{target}/{field}"
    found = locate(doc, kind, target)
    if found is None:
        raise ModelError(f"nothing in the export matches {kind} '{target}'")
    fingerprint, store_kind, store_target = found
    edit = None
    if decision == "edit":
        if kind != "claim" or value is None:
            raise ModelError("edit applies to a claim (entity_id/field) and needs a value")
        edit = {"value": value}
    elif kind == "claim":
        store_kind = "claim"        # confirm/reject a specific claim by its key
        entity_id, _, claim_field = target.partition("/")
        for section in SECTION_ORDER:
            for entity in doc[section]:
                if entity["id"] == entity_id:
                    items = entity["claims"].get(claim_field, [])
                    if items:
                        store_target = claim_key(entity_id, claim_field, items[0])
                        fingerprint = verify.fingerprint(items[0]["evidence"])
    store.add_review(app["id"], store_kind, store_target, fingerprint, decision, reason.strip(), reviewer.strip(), edit)
