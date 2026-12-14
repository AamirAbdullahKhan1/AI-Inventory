"""Security observations from the data flow graph (POST-DEV-DFD-CONCEPT section 6). Fixed rules, each with a fixed
severity and the flows and facts that triggered it. They are things for the client to check, never findings."""
import re

from .dataflow import PEOPLE, SENSITIVITY, known

SEVERITY = {"unauthenticated_crossing": "high", "unencrypted_sensitive_crossing": "high", "tool_without_approval": "high",
            "writable_retrieval": "high", "store_reachable_from_internet": "high", "outside_stated_region": "medium",
            "control_changed_since_design": "medium"}
REGIONS = {"uk": ("uk",), "united kingdom": ("uk",), "eu": ("westeurope", "northeurope", "france", "germany", "sweden", "eu-", "europe"),
           "european union": ("westeurope", "northeurope", "france", "germany", "sweden", "eu-", "europe"),
           "us": ("us-", "eastus", "westus", "centralus"), "united states": ("us-", "eastus", "westus", "centralus"),
           "india": ("india", "ap-south")}
RESIDENCY = re.compile(r"\b(?:remain|stay|reside|be stored|be processed|be kept|be hosted)\b[^.]{0,40}?\b(?:in|within)\s+(?:the\s+)?"
                       r"(?P<where>united kingdom|united states|european union|uk|eu|us|india)\b", re.I)
NO_AUTH = re.compile(r"^\s*(?:none|no authentication|anonymous|not required)\b", re.I)
CONTROLS = ("authentication", "encryption", "human_approval", "exposure", "trust_zone")


def sensitive(flow):
    level = (flow.get("classification") or "").casefold()
    return any(word in level for word in SENSITIVITY[2:])


def observe(doc):
    flow_model = doc.get("data_flow")
    if not flow_model:
        return []
    nodes = {n["id"]: n for n in flow_model["nodes"]}
    entities = {e["id"]: e for name in ("actors", "integrations", "components", "ai_components", "data_stores") for e in doc.get(name, [])}
    flows = [f for f in flow_model["flows"] if f["status"] != "missing"]
    out = []

    def add(rule, text, used=(), refs=()):
        sources = [nodes[f[end]]["ref"] for f in used for end in ("from", "to") if nodes[f[end]]["ref"]] + list(refs)
        out.append({"rule": rule, "severity": SEVERITY[rule], "text": text, "flows": [f["id"] for f in used],
                    "sources": sorted(set(sources))})

    def name(f):
        return f"{f['id']} ({nodes[f['from']]['name']} to {nodes[f['to']]['name']})"

    for f in flows:
        if f["crosses_boundary"] and f["ai_role"] != "human approval":
            if not f["authentication"]:
                add("unauthenticated_crossing", f"{name(f)} crosses a trust boundary and no authentication is stated.", [f])
            elif NO_AUTH.match(f["authentication"]):
                add("unauthenticated_crossing", f"{name(f)} crosses a trust boundary and is stated to use no authentication.", [f])
            if sensitive(f) and not f["encryption"]:
                add("unencrypted_sensitive_crossing",
                    f"{name(f)} carries {f['classification']} data across a trust boundary and no encryption in transit is stated.", [f])
        if f["ai_role"] == "tool call":
            entity = entities.get(f["from"])
            if entity and not known(entity, "human_approval"):
                add("tool_without_approval", f"{nodes[f['from']]['name']} can call {nodes[f['to']]['name']} and no human approval "
                    "of its actions is stated.", [f])
        if f["ai_role"] == "retrieval":
            for write in (w for w in flows if w["to"] == f["from"]):
                writer = write["from"]
                people = nodes[writer]["zone"] == PEOPLE or any(u["to"] == writer and nodes[u["from"]]["zone"] == PEOPLE for u in flows)
                if people:
                    add("writable_retrieval", f"{nodes[f['to']]['name']} retrieves from {nodes[f['from']]['name']}, which "
                        f"{nodes[writer]['name']} writes to on behalf of users: text a user controls could reach the model.", [write, f])
                    break
    for node in nodes.values():
        if node["kind"] != "store":
            continue
        direct = [f for f in flows if node["id"] in (f["from"], f["to"]) and
                  PEOPLE in (nodes[f["from"]]["zone"], nodes[f["to"]]["zone"])]
        exposure = (node.get("exposure") or "").casefold()
        if direct or re.search(r"public endpoint|internet|publicly", exposure):
            add("store_reachable_from_internet", f"{node['name']} appears reachable from outside: " +
                (f"its exposure is stated as '{node['exposure']}'." if not direct else "a user role connects to it directly."),
                direct, [node["ref"]])
    wanted = {}
    for requirement in doc.get("requirements", []):
        text = requirement.get("name", "") + " " + " ".join(str(c["value"]) for c in requirement["claims"].get("text", []))
        if found := RESIDENCY.search(text):
            wanted[found["where"].lower()] = requirement["id"]
    for where, requirement in wanted.items():
        for entity in doc.get("ai_components", []) + doc.get("data_stores", []):
            region = known(entity, "hosting_or_region")
            if region and not any(mark in region[0].casefold().replace(" ", "") for mark in REGIONS[where]):
                add("outside_stated_region", f"A requirement keeps data in {where.upper()}, but {entity['name']} is stated to run in "
                    f"'{region[0]}'.", [], [requirement, entity["id"]])
    named = {n["name"]: n["ref"] for n in nodes.values() if n["ref"]}
    for change in doc.get("drift") or []:
        if change["change"] == "changed" and change["field"] in CONTROLS:
            ref = named.get(change["subject"])
            add("control_changed_since_design", f"The {change['field'].replace('_', ' ')} of {change['subject']} was "
                f"'{change['before']}' in the design and is '{change['after']}' as built.", [], [ref] if ref else
                [s["artifact_id"] for s in doc.get("sources", [])])
    order = {"high": 0, "medium": 1, "low": 2}
    unique = {(o["rule"], o["text"]): o for o in out}
    return sorted(unique.values(), key=lambda o: (order[o["severity"]], o["rule"], o["text"]))
