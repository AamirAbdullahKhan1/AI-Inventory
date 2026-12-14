"""Scores the data flow diagram against the `dfd` block of an answer key (POST-DEV-DFD-CONCEPT section 9).

The block:
  "dfd": {"elements": [{"name", "type": "external"|"process"|"store", "zone"?}],     zone "unplaced" = must not be placed
          "flows":    [{"from", "to", "data"?: [..], "protocol"?, "authentication"?, "encryption"?, "crosses"?: true|false}],
          "gaps":     [{"element", ...}],
          "drift":    [{"subject", "field"?}]}
"""
import re

PASS_MARKS = {"flow_recall": 0.90, "attribute_accuracy": 0.90, "boundary_accuracy": 0.90, "inferred_precision": 0.95}


def share(correct, total):
    return round(correct / total, 2) if total else None


def plain(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text).casefold()).split())


def agrees(expected, found):
    """Every word of the key's short value appears in what was found ('OAuth 2.0' in 'OAuth 2.0 client credentials')."""
    values = expected if isinstance(expected, list) else [expected]
    text = plain(", ".join(found) if isinstance(found, list) else found or "")
    return bool(text) and all(all(word in text.split() for word in plain(v).split()) for v in values)


def score(doc, key, canon):
    model = doc.get("data_flow")
    if not model:
        return {"error": "the run has no data flow diagram (it was not analysed as post-development)"}
    nodes = {n["id"]: n for n in model["nodes"] if n["kind"] != "unknown"}
    named = {canon(n["name"]): n for n in nodes.values()}
    flows = [f for f in model["flows"] if f["status"] != "missing"]
    found = {}
    for f in flows:
        found.setdefault((canon(nodes[f["from"]]["name"]), canon(nodes[f["to"]]["name"])), []).append(f)

    wanted_elements = {(canon(e["name"]), e.get("type")) for e in key.get("elements", [])}
    have_elements = {(name, n["kind"]) for name, n in named.items()}
    right_elements = {(name, kind) for name, kind in wanted_elements if name in named and kind in (None, named[name]["kind"])}

    placed = [e for e in key.get("elements", []) if e.get("zone") and canon(e["name"]) in named]
    zone_right, zone_wrong = 0, []
    for element in placed:
        node = named[canon(element["name"])]
        if element["zone"].casefold() == "unplaced":
            ok = node["zone_basis"] == "unplaced"
        else:
            ok = agrees(element["zone"], node["zone"]) or agrees(node["zone"], element["zone"])
        zone_right += ok
        if not ok:
            zone_wrong.append(f"{element['name']}: expected {element['zone']}, got {node['zone']}")

    wanted = {(canon(f["from"]), canon(f["to"])): f for f in key.get("flows", [])}
    attributes, attributes_wrong, crossing = [0, 0], [], [0, 0]
    for ends, expected in wanted.items():
        matches = found.get(ends)
        if not matches:
            continue
        for field in ("data", "protocol", "authentication", "encryption"):
            if expected.get(field):
                attributes[1] += 1
                if any(agrees(expected[field], m.get(field)) for m in matches):
                    attributes[0] += 1
                else:
                    attributes_wrong.append(f"{expected['from']} -> {expected['to']}: {field}")
        if expected.get("crosses"):
            crossing[1] += 1
            crossing[0] += any(m.get("crosses_boundary") for m in matches)
    inferred = [ends for ends, matches in found.items() if all(m["status"] == "inferred" for m in matches)]
    label = lambda ends: f"{ends[0]} -> {ends[1]}"
    asked = {canon(g["subject"]) for g in model["gaps"]}
    asked_text = " | ".join(plain(g["subject"] + " " + g["missing"]) for g in model["gaps"])
    gap_keys = key.get("gaps", [])
    gaps_found = [g for g in gap_keys if canon(g["element"]) in asked or plain(g["element"]) in asked_text]
    drift_keys = key.get("drift", [])
    drift_found = [d for d in drift_keys if any(canon(o["subject"]) == canon(d["subject"]) and d.get("field") in (None, o.get("field"))
                                                or d.get("field") is None and plain(d["subject"]) in plain(o["subject"])
                                                for o in doc.get("drift") or [])]
    result = {
        "element_recall": share(len(right_elements), len(wanted_elements)),
        "element_precision": share(len(right_elements), len(have_elements)) if wanted_elements else None,
        "flow_recall": share(len(set(wanted) & set(found)), len(wanted)),
        "flow_precision": share(len(set(wanted) & set(found)), len(found)) if wanted else None,
        "attribute_accuracy": share(*attributes), "boundary_accuracy": share(zone_right, len(placed)),
        "crossing_recall": share(*crossing),
        "inferred_precision": share(sum(ends in wanted for ends in inferred), len(inferred)),
        "gap_recall": share(len(gaps_found), len(gap_keys)), "drift_recall": share(len(drift_found), len(drift_keys)),
        "missed_flows": sorted(label(e) for e in set(wanted) - set(found)),
        "extra_flows": sorted(label(e) for e in set(found) - set(wanted)),
        "missed_elements": sorted(f"{n} ({k})" for n, k in wanted_elements - right_elements),
        "wrong_attributes": sorted(attributes_wrong), "wrong_zones": sorted(zone_wrong)}
    result["below_pass_mark"] = sorted(k for k, mark in PASS_MARKS.items() if result[k] is not None and result[k] < mark)
    return result


def format_dfd(result):
    if result.get("error"):
        return "Data flow diagram: " + result["error"]
    lines = ["Data flow diagram: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in result.items()
                                               if isinstance(v, float))]
    if result["below_pass_mark"]:
        lines.append("Below the pass mark: " + ", ".join(result["below_pass_mark"]))
    lines += [f"{k.upper().replace('_', ' ')}: {result[k]}" for k in
              ("missed_flows", "extra_flows", "missed_elements", "wrong_attributes", "wrong_zones") if result[k]]
    return "\n".join(lines)
