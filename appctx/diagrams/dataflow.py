"""The data flow diagram of POST-DEV-DFD-CONCEPT: one model built in code from the facts in the export, then drawn.

Elements are external entities (people, external systems, model providers), processes (components, AI components) and
data stores, inside trust boundaries. Every flow says how sure we are: stated, diagram, inferred (by a rule in RULES),
missing (a completeness check failed) or human (a reviewer confirmed it). Nothing is drawn as fact that no document says."""
import re
from xml.sax.saxutils import quoteattr

from ..core.ids import stable_id
from ..extract import cues
from .generate import escape

CAPTION = "Data flow diagram built from the uploaded documents. Unreviewed."
KINDS = {"actors": "external", "integrations": "external", "components": "process", "ai_components": "process", "data_stores": "store"}
NOT_A_FLOW = ("hosted_in", "depends_on")
CALLS = ("calls", "sends_data_to", "authenticates_with", "invokes_tool")     # the target is the one being called
FROM_TARGET = ("reads_from", "retrieves_from")                               # the data moves towards the one that reads
ONE_WAY = ("sends_data_to", "writes_to", "approves")
UNPLACED, PEOPLE, THIRD = "Unplaced (zone not stated)", "Users (outside the application)", "Third-party services"
UNKNOWN = "unknown"                                                          # the other end of a missing flow
NOT_SAID = "Other end not stated"

RULES = {
    "user_reaches_front_end": "A user role with no stated entry point reaches the application's only front end.",
    "front_end_signs_in": "The only front end uses the only stated identity provider to sign users in.",
    "retrieval_reads_index": "A retrieval component reads from the only search index.",
    "embedding_writes_index": "An embedding component writes to the only search index.",
}
FRONT_END = re.compile(r"\b(?:portal|web ?app|website|front[- ]?end|mobile app|app|ui|console|dashboard)\b", re.I)
IDENTITY = re.compile(r"\b(?:entra|identity|sso|sign[- ]?on|okta|auth0|cognito|keycloak|idp)\b", re.I)
INDEX = re.compile(r"\b(?:index|vector|embedding store|knowledge base|search)\b", re.I)
SENSITIVITY = ("public", "internal", "personal", "confidential", "secret", "restricted")
TLS = re.compile(r"https|tls|wss|ssl|sftp", re.I)


def known(entity, field):
    for claim in entity["claims"].get(field, []):
        if claim["status"] in ("stated", "inferred") and claim["value"] is not None and not cues.is_placeholder(claim["value"]) \
                and claim.get("review", {}).get("state") not in ("rejected", "superseded"):
            return str(claim["value"]), claim["status"]
    return None


def words(entity):
    return " ".join([entity["name"]] + [known(entity, f)[0] for f in ("technology", "category") if known(entity, f)])


def evidence_of(entity):
    fields = ["name"] + sorted(entity["claims"])          # the same quote however the claims were stored
    return [p for field in fields for c in entity["claims"].get(field, [])[:1] for p in c["evidence"]][:1]


def only(items):
    return items[0] if len(items) == 1 else None


class Model:
    def __init__(self, doc):
        self.doc = doc
        self.nodes, self.entities, self.flows, self.gaps = {}, {}, {}, []
        self.data = {e["id"]: e for e in doc.get("data_entities", [])}

    # ---- elements and boundaries ----------------------------------------------------------------------------------
    def node(self, key, name, kind, zone, basis, ref, ai=False, exposure=None, evidence=()):
        return self.nodes.setdefault(key, {"id": key, "name": name, "kind": kind, "ai": ai, "zone": zone, "zone_basis": basis,
                                           "ref": ref, "exposure": exposure, "evidence": list(evidence)})

    def elements(self):
        for section, kind in KINDS.items():
            for entity in self.doc.get(section, []):
                found = known(entity, "trust_zone")
                if found:
                    zone, basis = found
                elif section == "actors":
                    zone, basis = PEOPLE, "inferred"
                elif section == "integrations":
                    zone, basis = THIRD, "inferred"
                else:
                    zone, basis = UNPLACED, "unplaced"
                self.entities[entity["id"]] = entity
                self.node(entity["id"], entity["name"], kind, zone, basis, entity["id"], ai=section == "ai_components",
                          exposure=(known(entity, "exposure") or (None,))[0], evidence=evidence_of(entity))
        self.served = {}
        by_name = {n["name"]: i for i, n in self.nodes.items()}
        for api in self.doc.get("apis", []):
            owner = known(api, "served_by")
            if owner and owner[0] in by_name:
                self.served[api["id"]] = by_name[owner[0]]

    def apis_of(self, node_id):
        return [a for a in self.doc.get("apis", []) if self.served.get(a["id"]) == node_id]

    # ---- flows ----------------------------------------------------------------------------------------------------
    def ai_role(self, source, target, relation):
        src, dst = self.nodes.get(source, {}), self.nodes.get(target, {})
        if not (src.get("ai") or dst.get("ai")):
            return None
        if relation == "uses_model":
            return "model call"
        if relation == "invokes_tool":
            return "tool call"
        if relation == "approves":
            return "human approval"
        if relation == "retrieves_from":
            return "retrieval"
        if relation in FROM_TARGET:
            return "retrieval" if INDEX.search(src.get("name", "")) else "memory or context read"
        if dst.get("ai"):
            return "prompt"
        return "memory write" if dst.get("kind") == "store" else "response"

    def flow(self, source, target, relation, status, evidence, rule=None, ref=None):
        role = self.ai_role(source, target, relation)
        key = (source, target, role)
        found = self.flows.get(key)
        rank = {"missing": 0, "inferred": 1, "diagram": 2, "stated": 3, "human": 4}
        if found is None:
            found = self.flows[key] = {"from": source, "to": target, "ai_role": role, "relations": [], "status": status,
                                       "rule": rule, "evidence": [], "data": set(), "direction": "request and response",
                                       "protocol": None, "authentication": None, "encryption": None, "_called": None, "_said": {},
                                       "ref": ref}
        elif rank[status] > rank[found["status"]]:
            found["status"], found["rule"] = status, rule
        found["relations"] = sorted(set(found["relations"]) | {relation})
        found["evidence"] += [p for p in evidence if p not in found["evidence"]]
        if all(r in ONE_WAY for r in found["relations"]):
            found["direction"] = "one way"
        return found

    def stated_flows(self):
        names = {e["name"].casefold(): i for i, e in self.data.items()}
        for rel in self.doc.get("relationships", []):
            source, target = self.served.get(rel["from"], rel["from"]), self.served.get(rel["to"], rel["to"])
            state = rel.get("review", {}).get("state")
            if rel["status"] not in ("stated", "inferred") or rel["relation"] in NOT_A_FLOW or state == "rejected" \
                    or source not in self.nodes or target not in self.nodes or source == target:
                continue
            called = target if rel["relation"] in CALLS else None
            if rel["relation"] in FROM_TARGET:
                source, target = target, source
            diagram = rel.get("source") == "diagram" or all("unit_id" not in p for p in rel["evidence"])
            status = "human" if state in ("confirmed", "edited") else "diagram" if diagram else rel["status"]
            found = self.flow(source, target, rel["relation"], status, rel["evidence"], ref=rel["id"])
            found["_called"] = found["_called"] or called
            for field in ("protocol", "authentication"):
                if rel.get(f"x_{field}"):
                    found["_said"][field] = rel[f"x_{field}"]
            said = " ".join(str(p.get("quote") or p.get("label") or "") for p in rel["evidence"]).casefold()
            found["data"] |= {i for name, i in names.items() if name in said}
            found["data"] |= {d["data_entity"] for d in rel.get("data_carried", []) if d["data_entity"] in self.data}

    def model_flows(self):
        for entity in self.doc.get("ai_components", []):
            model = known(entity, "model_or_provider")
            if not model or any(f["from"] == entity["id"] and f["ai_role"] == "model call" for f in self.flows.values()):
                continue
            key = stable_id("m", model[0].casefold())
            inside = (known(entity, "exposure") or ("",))[0].casefold()
            zone = (known(entity, "trust_zone") or (None,))[0] if "private" in inside else None
            self.node(key, model[0], "external", zone or f"Model provider: {model[0]}", "stated" if zone else "inferred",
                      entity["id"], ai=True)
            claim = entity["claims"]["model_or_provider"][0]
            self.flow(entity["id"], key, "uses_model", "stated" if model[1] == "stated" else "inferred", claim["evidence"],
                      rule=None if model[1] == "stated" else claim.get("rule"), ref=entity["id"])

    def touched(self):
        return {i for f in self.flows.values() for i in (f["from"], f["to"])}

    def infer(self):
        components = self.doc.get("components", [])
        front = only([e for e in components if FRONT_END.search(e["name"])])
        idp = only([e for e in components + self.doc.get("integrations", []) if IDENTITY.search(words(e))])
        index = only([e for e in self.doc.get("data_stores", []) if INDEX.search(words(e))])

        def add(rule, source, target, relation, *basis):
            linked = any({f["from"], f["to"]} == {source["id"], target["id"]} for f in self.flows.values())
            if not linked and source["id"] != target["id"]:
                self.flow(source["id"], target["id"], relation, "inferred", [p for e in basis for p in evidence_of(e)],
                          rule=rule, ref=source["id"])

        if front:
            for actor in self.doc.get("actors", []):
                if actor["id"] not in self.touched():
                    add("user_reaches_front_end", actor, front, "calls", actor, front)
            if idp:
                add("front_end_signs_in", front, idp, "authenticates_with", front, idp)
        if index:
            for ai in self.doc.get("ai_components", []):
                kind = (known(ai, "kind") or ("",))[0]
                if kind == "rag" or "retriev" in ai["name"].casefold():
                    add("retrieval_reads_index", index, ai, "retrieves_from", ai, index)
                if kind == "embedding_model":
                    add("embedding_writes_index", ai, index, "writes_to", ai, index)

    def attributes(self):
        called = {}
        for f in self.flows.values():
            if f["_called"]:
                called.setdefault(f["_called"], []).append(f)
        for f in self.flows.values():
            ends = [self.entities.get(i) for i in (f["from"], f["to"])
                    if self.nodes[i]["kind"] == "external" and i in self.entities]     # an external system's own interface
            apis = self.apis_of(f["_called"]) if f["_called"] else []
            for field in ("protocol", "authentication"):
                values = sorted({v[0] for e in ends + apis if e and (v := known(e, field))})
                f[field] = f["_said"].get(field) or (", ".join(values) if values else None)
            if apis and len(called[f["_called"]]) == 1:                   # one caller: the endpoints' data is its data
                f["data"] |= {i for i, e in self.data.items()
                              if any(c["value"] == e["name"] for a in apis for c in a["claims"].get("carries", []))}
            self.encryption(f)

    def encryption(self, f):
        # the setting of the side that accepts the connection; the other side's "HTTPS only" says nothing about it
        server = f["_called"] or next((i for i in (f["to"], f["from"]) if self.nodes[i]["kind"] == "store"), f["to"])
        stated = known(self.entities[server], "encryption") if server in self.entities else None
        if stated:
            f["encryption"] = stated[0]
        elif f["protocol"] and TLS.search(f["protocol"]):
            f["encryption"] = "TLS (the protocol)"

    # ---- completeness ---------------------------------------------------------------------------------------------
    def gap(self, check, rank, element, question, ref=None):
        self.gaps.append({"id": stable_id("dg", check, element, question), "check": check, "rank": rank, "subject": element,
                          "missing": question, "ref": ref})

    def missing_flow(self, source, target, check, rank, node, question, data=()):
        self.nodes.setdefault(UNKNOWN, {"id": UNKNOWN, "name": "Not stated", "kind": "unknown", "ai": False, "zone": NOT_SAID,
                                        "zone_basis": "unplaced", "ref": None, "exposure": None, "evidence": []})
        f = self.flow(source, target, "calls", "missing", [], ref=node["ref"])
        f["data"] |= set(data)
        self.gap(check, rank, node["name"], question, node["ref"])
        return f

    def checks(self):
        real = [n for n in list(self.nodes.values()) if n["kind"] != "unknown"]
        into = lambda i: [f for f in self.flows.values() if f["to"] == i and f["status"] != "missing"]
        outof = lambda i: [f for f in self.flows.values() if f["from"] == i and f["status"] != "missing"]
        both = lambda i: any(f["direction"] == "request and response" for f in into(i) + outof(i))
        for node in real:
            i, name, apis = node["id"], node["name"], self.apis_of(node["id"])
            if apis and not any(f["_called"] == i for f in self.flows.values()):
                f = self.missing_flow(UNKNOWN, i, "endpoint_caller", 2, node, f"Who calls the {len(apis)} endpoint(s) of {name}?",
                                      [d for d, e in self.data.items() if any(c["value"] == e["name"] for a in apis
                                                                              for c in a["claims"].get("carries", []))])
                for field in ("protocol", "authentication"):
                    values = sorted({v[0] for a in apis if (v := known(a, field))})
                    f[field] = ", ".join(values) if values else None
                self.encryption(f)
                continue
            if node["kind"] == "store":
                if not into(i):
                    self.missing_flow(UNKNOWN, i, "store_writer", 4, node, f"What writes to {name}?")
                if not outof(i):
                    self.missing_flow(i, UNKNOWN, "store_reader", 4, node, f"What reads from {name}?")
            elif node["kind"] == "external":
                if not into(i) and not outof(i):
                    if i in self.entities and self.entities[i]["type"] == "actor":
                        self.missing_flow(i, UNKNOWN, "actor_entry", 3, node, f"How does {name} reach the application?")
                    else:
                        self.missing_flow(UNKNOWN, i, "external_flow", 4, node, f"What exchanges data with {name}?")
            else:
                if not into(i) and not both(i):
                    self.missing_flow(UNKNOWN, i, "process_input", 3, node, f"What sends input to {name}?")
                if not outof(i) and not both(i):
                    self.missing_flow(i, UNKNOWN, "process_output", 3, node, f"Where does the output of {name} go?")
            if node["ai"] and node["kind"] == "process":
                if not any(f["ai_role"] == "model call" for f in outof(i)):
                    self.gap("ai_model", 2, name, f"Which model does {name} call, and where does it run?", node["ref"])
                if into(i) + outof(i) and not any(f["ai_role"] == "prompt" for f in into(i)):
                    self.gap("ai_prompt", 2, name, f"What sends the prompt to {name}, and can a user write into it?", node["ref"])
                entity = self.entities[i]
                if any(f["ai_role"] == "tool call" for f in outof(i)) and not known(entity, "human_approval"):
                    self.gap("tool_approval", 1, name, f"Does a person approve the tool actions of {name}?", node["ref"])
        for node in real:
            if node["zone_basis"] == "unplaced":
                self.gap("unplaced", 3, node["name"], f"Which network zone is {node['name']} in?", node["ref"])

    # ---- the result -----------------------------------------------------------------------------------------------
    def finish(self):
        order = sorted(self.flows.values(), key=lambda f: (zone_rank(self.nodes[f["from"]]["zone"]), self.nodes[f["from"]]["name"].casefold(),
                                                           self.nodes[f["to"]]["name"].casefold(), f["ai_role"] or ""))
        for number, f in enumerate(order, 1):
            f["id"] = f"F{number}"
            a, b = self.nodes[f["from"]], self.nodes[f["to"]]
            unsure = "unplaced" in (a["zone_basis"], b["zone_basis"])
            f["crosses_boundary"] = None if unsure else a["zone"] != b["zone"]
            f["boundary"] = f"{a['zone']} -> {b['zone']}" if f["crosses_boundary"] else None
            carried = sorted(f["data"], key=lambda i: self.data[i]["name"].casefold())
            f["data"] = [self.data[i]["name"] for i in carried]
            levels = [(known(self.data[i], "classification") or ("",))[0] for i in carried]
            levels = [(max((n for n, w in enumerate(SENSITIVITY) if w in v.casefold()), default=-1), v) for v in levels if v]
            f["classification"] = max(levels)[1] if levels else None
            f["missing"] = [] if f["status"] == "missing" else \
                [name for name, value in (("data", f["data"]), ("protocol", f["protocol"]), ("authentication", f["authentication"]),
                                          ("encryption", f["encryption"])) if not value and f["ai_role"] != "human approval"]
            label = f"{f['id']} ({a['name']} -> {b['name']})"
            if f["crosses_boundary"]:
                for name in ("authentication", "encryption", "protocol"):
                    if name in f["missing"]:
                        self.gap(f"crossing_{name}", 1, label, f"What {name} protects {label}, which crosses a trust boundary?", f["ref"])
            if "data" in f["missing"]:
                self.gap("flow_data", 2, label, f"What data does {label} carry?", f["ref"])
            for private in ("_called", "_said"):
                f.pop(private)
        return order

    def build(self):
        self.elements()
        self.stated_flows()
        self.model_flows()
        self.infer()
        self.attributes()
        self.checks()
        flows = self.finish()
        boundaries = {}
        for node in sorted(self.nodes.values(), key=lambda n: (zone_rank(n["zone"]), n["zone"], n["name"].casefold())):
            boundary = boundaries.setdefault(node["zone"], {"zone": node["zone"], "basis": node["zone_basis"], "nodes": []})
            boundary["nodes"].append(node["id"])
        result = {"caption": CAPTION,
                  "nodes": sorted(self.nodes.values(), key=lambda n: (n["kind"], n["name"].casefold())),
                  "flows": flows, "boundaries": list(boundaries.values()),
                  "rules": {r: RULES[r] for r in sorted({f["rule"] for f in flows if f["rule"] in RULES})},
                  "gaps": sorted(self.gaps, key=lambda g: (g["rank"], g["subject"].casefold(), g["check"]))}
        result["levels"] = views(result, self.doc.get("application", {}).get("name") or "The application")
        system = result["levels"][1]
        result["mermaid"], result["drawio"] = system["mermaid"], system["drawio"]
        return result


def zone_rank(zone):
    """Left to right: the Internet and users, the edge, the application, data, third parties, then what is unplaced."""
    z = zone.casefold()
    if zone in (UNPLACED, NOT_SAID):
        return 6 if zone == UNPLACED else 7
    if zone == PEOPLE or "internet" in z:
        return 0
    if re.search(r"public|dmz|edge|front|gateway", z):
        return 1
    if zone == THIRD or zone.startswith("Model provider") or "third" in z or "partner" in z:
        return 5
    if re.search(r"data|database|storage", z):
        return 4
    return 3


# ---- views ---------------------------------------------------------------------------------------------------------
def views(result, application):
    by = {n["id"]: n for n in result["nodes"]}
    inside = {i for i, n in by.items() if n["kind"] in ("process", "store") and not n["zone"].startswith("Model provider")}
    system = {"id": "app", "name": application, "kind": "process", "ai": False, "zone": "Organisation", "zone_basis": "inferred"}
    context_nodes, merged = {"app": system}, {}
    for f in result["flows"]:
        a, b = ("app" if f["from"] in inside else f["from"]), ("app" if f["to"] in inside else f["to"])
        if a == b:
            continue
        for end in (a, b):
            if end != "app":
                context_nodes[end] = by[end]
        row = merged.setdefault((a, b), {"from": a, "to": b, "ids": [], "status": f["status"], "crosses_boundary": True})
        row["ids"].append(f["id"])
        if f["status"] in ("stated", "human"):
            row["status"] = f["status"]
    context = [dict(row, id=", ".join(row["ids"])) for row in merged.values()]
    out = [picture("Level 0: context", list(context_nodes.values()), context),
           picture("Level 1: system", result["nodes"], result["flows"])]
    for node in result["nodes"]:
        if not (node["ai"] and node["kind"] == "process"):
            continue
        near = {node["id"]}
        for _ in range(2):          # its own ends, then what feeds those that are AI parts or people
            for f in result["flows"]:
                for a, b in ((f["from"], f["to"]), (f["to"], f["from"])):
                    if a in near and (a == node["id"] or by[a]["ai"]):
                        near.add(b)
        flows = [f for f in result["flows"] if f["from"] in near and f["to"] in near and (by[f["from"]]["ai"] or by[f["to"]]["ai"])]
        out.append(picture(f"Level 2: {node['name']}", [by[i] for i in sorted(near)], flows, component=node["id"]))
    return out


def picture(title, nodes, flows, component=None):
    zones = {}
    for node in sorted(nodes, key=lambda n: (zone_rank(n["zone"]), n["zone"], n["name"].casefold())):
        zones.setdefault((node["zone"], node["zone_basis"]), []).append(node)
    return {"title": title, "component": component, "mermaid": mermaid(zones, flows), "drawio": drawio(zones, flows, title)}


def edge_label(f):
    return f["id"] + (" ⇄" if f.get("crosses_boundary") else "") + (" (diagram)" if f["status"] == "diagram" else
                                                                        " (person)" if f["status"] == "human" else "")


def mermaid(zones, flows):
    ref, lines, unsure = {}, ["flowchart LR"], []
    shape = {"external": ('["', '"]'), "process": ('("', '")'), "store": ('[("', '")]'), "unknown": ('{{"', '"}}')}
    for number, ((zone, basis), members) in enumerate(zones.items(), 1):
        lines.append(f'  subgraph Z{number}["{escape(zone)}{" (inferred)" if basis == "inferred" else ""}"]')
        for node in members:
            ref[node["id"]] = f"N{len(ref) + 1}"
            start, end = shape[node["kind"]]
            lines.append(f"    {ref[node['id']]}{start}{escape(node['name'])}{end}")
        lines.append("  end")
    for number, f in enumerate(flows):
        arrow = "-->" if f["status"] in ("stated", "diagram", "human") else "-.->"
        lines.append(f'  {ref[f["from"]]} {arrow}|"{escape(edge_label(f))}"| {ref[f["to"]]}')
        if f["status"] == "missing":
            unsure.append(number)
    if unsure:
        lines.append(f"  linkStyle {','.join(map(str, unsure))} stroke:#c53030,stroke-dasharray:2 4")
    ai = [ref[n["id"]] for members in zones.values() for n in members if n["ai"]]
    if ai:
        lines.append("  classDef ai fill:#eee3ff,stroke:#6b46c1")
        lines.append(f"  class {','.join(ai)} ai")
    return "\n".join(lines)


def drawio(zones, flows, title):
    style = {"external": "rounded=0;html=0;", "process": "rounded=1;html=0;", "store": "shape=cylinder3;html=0;",
             "unknown": "rhombus;html=0;dashed=1;strokeColor=#c53030;"}
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    for column, ((zone, basis), members) in enumerate(zones.items()):
        holder = f"z{column}"
        cells.append(f'<mxCell id="{holder}" value={quoteattr(zone + (" (inferred)" if basis == "inferred" else ""))} '
                     f'style="swimlane;dashed=1;html=0;" vertex="1" parent="1"><mxGeometry x="{column * 320}" y="0" width="240" '
                     f'height="{60 + 100 * len(members)}" as="geometry"/></mxCell>')
        for row, node in enumerate(members):
            look = style[node["kind"]] + ("fillColor=#eee3ff;" if node["ai"] else "")
            cells.append(f'<mxCell id={quoteattr(node["id"])} value={quoteattr(node["name"])} style="{look}" vertex="1" '
                         f'parent="{holder}"><mxGeometry x="40" y="{50 + row * 100}" width="160" height="70" as="geometry"/></mxCell>')
    for number, f in enumerate(flows):
        look = "html=0;" + {"inferred": "dashed=1;", "missing": "dashed=1;dashPattern=1 4;strokeColor=#c53030;"}.get(f["status"], "")
        cells.append(f'<mxCell id="e{number}" value={quoteattr(edge_label(f))} style="{look}" edge="1" parent="1" '
                     f'source={quoteattr(f["from"])} target={quoteattr(f["to"])}><mxGeometry relative="1" as="geometry"/></mxCell>')
    return (f'<mxfile><diagram name={quoteattr(title)}><mxGraphModel><root>' + "".join(cells) +
            "</root></mxGraphModel></diagram></mxfile>")


def build(doc):
    return Model(doc).build()
