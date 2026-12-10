"""One small model call per candidate conflict: do the two quotes describe the same attribute of the same thing, and do they
disagree? The verdict is kept as evidence on the conflict. Without an answer (model off, nothing recorded for a replay)
the conflict stays, marked as not checked.

The check only removes a conflict the rules could not establish: two free-text values that the model says describe
different attributes or different things. When the rules established it (both values named in the attribute taxonomy,
or differing durations or amounts), a negative verdict is kept on the conflict for the reviewer but does not remove it:
on the tuning cases the check wrongly dismissed "approval above 2,500" against "above 5,000" and "OAuth 2.0" against
"an SSH key" for the same integration."""
from ..extract.prompts import conflict_check_request
from ..model import ModelError

LABELS = {"human_approval": "human approval", "transport_security": "transport security"}


def check_conflicts(gateway, rows, log=lambda m: None):
    """Returns (kept rows, dropped rows). Rows that are not between two documents' words are kept unchecked."""
    candidates = [(n, row) for n, row in enumerate(rows) if row["kind"] == "doc_vs_doc" and all(s.get("quote") for s in row["sides"])]
    requests = [conflict_check_request(n, row["entity_name"], LABELS.get(row["field"], row["field"]), *row["sides"][:2])
                for n, row in candidates]
    verdicts = {}
    if requests:
        try:
            outcomes = gateway.run_many(requests)
        except ModelError as error:
            outcomes = [(r, error) for r in requests]
        for (n, _), (_, outcome) in zip(candidates, outcomes):
            if isinstance(outcome, Exception):
                verdicts[n] = {"checked": False, "same_attribute": None, "disagree": None,
                               "reason": f"not checked: {type(outcome).__name__}"}
            else:
                data = outcome.data
                verdicts[n] = {"checked": True, "same_attribute": bool(data["s"]), "disagree": bool(data["d"]),
                               "reason": data["w"][:200]}
    kept, dropped = [], []
    for n, row in enumerate(rows):
        verdict = verdicts.get(n)
        by_rule = row.pop("_by_rule", False)
        row = dict(row, verification=verdict)
        if verdict and verdict["checked"] and not by_rule and verdict["same_attribute"] is False:
            dropped.append(row)
            log(f"conflict on {row['entity_name']}.{row['field']} not kept: {verdict['reason']}")
        else:
            kept.append(row)
    return kept, dropped
