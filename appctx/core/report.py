"""The eleven report sections (plan A4), built from the verified export. Every sentence comes from a template and carries the
IDs it was built from; nothing is model prose. An empty section says what is missing and which document types supply it."""
import json
from pathlib import Path

from ..diagrams.observations import observe
from ..resolve.taxonomy import config as taxonomy_config

PHASES = Path(__file__).resolve().parents[2] / "config" / "phases.json"
SECTIONS = ("summary", "users_and_roles", "tech_stack", "end_to_end", "component_inventory", "data", "integrations",
            "security_requirements", "security_observations", "coverage", "open_questions")
SECURITY_KINDS = ("security", "compliance", "data", "non_functional")
NOT_STATED = {"value": None, "status": "not_stated"}


def phase_config():
    return json.loads(PHASES.read_text(encoding="utf-8"))


def units_of(claim):
    return [p.get("unit_id") or p.get("element_id") or p.get("element") for p in claim.get("evidence", [])
            if p.get("unit_id") or p.get("element_id") or p.get("element")]


def fact(entity, field):
    """The first stated, then inferred, value of a field, with its quote and sources; else not stated."""
    claims = entity["claims"].get(field, [])
    for status in ("stated", "inferred"):
        for claim in claims:
            if claim["status"] == status and claim["review"].get("state") not in ("rejected", "superseded"):
                out = {"value": claim["value"], "status": status, "sources": units_of(claim) or list(claim.get("inferred_from", []))}
                if claim.get("evidence"):
                    out["quote"] = claim["evidence"][0].get("quote") or claim["evidence"][0].get("label")
                if claim.get("rule"):
                    out["rule"] = claim["rule"]
                return out
    return dict(NOT_STATED)


def sentence(text, *sources):
    return {"sentence": text, "sources": sorted({s for group in sources for s in (group if isinstance(group, (list, tuple, set)) else [group]) if s})}


def plural(n, word, many=None):
    return f"{n} {word if n == 1 else (many or word + 's')}"


def label(entity):
    return entity.get("display_name") or entity["name"]


def build(doc):
    cfg = phase_config()
    labels = {k: v["label"] for k, v in cfg["doc_types"].items()}
    present = {s.get("doc_type") for s in doc["sources"]}
    tax = taxonomy_config()
    categories = {c["id"]: c for key in ("component_categories", "data_store_categories", "integration_categories") for c in tax[key]}
    by_id = {e["id"]: e for name in ("components", "ai_components", "data_stores", "data_entities", "integrations", "apis",
                                     "actors", "workflows", "features", "requirements") for e in doc[name]}
    rels = [r for r in doc["relationships"] if r["review"].get("state") != "rejected"]
    builders = {"summary": summary, "users_and_roles": users_and_roles, "tech_stack": tech_stack,
                "end_to_end": end_to_end,
                "component_inventory": component_inventory, "data": data, "integrations": integrations,
                "security_requirements": security_requirements, "security_observations": security_observations,
                "coverage": coverage, "open_questions": open_questions}
    context = {"doc": doc, "by_id": by_id, "rels": rels, "categories": categories, "cfg": cfg}
    report = {}
    for number, key in enumerate(SECTIONS, 1):
        spec = cfg["report_sections"][key]
        section = {"number": number, "title": spec["title"], "text": [], "items": [], "missing": []}
        builders[key](section, context)
        if not section["items"] and not section["text"] and not section["missing"]:
            wanted = [t for t in spec["doc_types"]]
            absent = [labels.get(t, t) for t in wanted if t not in present]
            section["missing"].append({"what": f"Nothing for this section was found in the documents.",
                                       "doc_types": absent or [labels.get(t, t) for t in wanted]})
        report[key] = section
    return report


# 1 ------------------------------------------------------------------------------------------------------------------------
def summary(section, ctx):
    doc = ctx["doc"]
    app, phase = doc["application"]["name"], (doc["run"].get("phase_check") or {}).get("phase_label") or doc["run"].get("phase")
    docs = [s for s in doc["sources"] if s["role"] != "diagram"]
    diagrams = [s for s in doc["sources"] if s["role"] == "diagram"]
    text = f"{app} was analysed from {plural(len(docs), 'document')}" + (f" and {plural(len(diagrams), 'diagram')}" if diagrams else "")
    text += f" for the {phase} phase." if phase else "."
    section["text"].append(sentence(text, [s["artifact_id"] for s in doc["sources"]]))
    parts = [(doc["components"], "component"), (doc["ai_components"], "AI component"), (doc["data_stores"], "data store"),
             (doc["integrations"], "integration"), (doc["actors"], "user role")]
    named = [(items, word) for items, word in parts if items]
    if named:
        section["text"].append(sentence("The documents name " + ", ".join(plural(len(i), w) for i, w in named[:-1]) +
                                        (" and " if len(named) > 1 else "") + plural(len(named[-1][0]), named[-1][1]) + ".",
                                        [e["id"] for items, _ in named for e in items]))
    if doc["features"]:
        section["text"].append(sentence(f"It offers {plural(len(doc['features']), 'feature')}: " +
                                        ", ".join(label(f) for f in doc["features"]) + ".", [f["id"] for f in doc["features"]]))
    for fact_entity in doc["summary_facts"]:
        section["text"].append(sentence(f"Stated goal: {label(fact_entity)}", fact_entity["id"]))
    reqs = doc["requirements"]
    if reqs:
        modal = {}
        for r in reqs:
            modal.setdefault(fact(r, "modality")["value"] or "not stated", []).append(r["id"])
        section["text"].append(sentence(f"There are {plural(len(reqs), 'requirement')} (" +
                                        ", ".join(f"{len(v)} {k}" for k, v in sorted(modal.items())) + ") and " +
                                        plural(len(doc["business_rules"]), "business rule") + ".",
                                        [r["id"] for r in reqs], [b["id"] for b in doc["business_rules"]]))
    if doc["ai_absences"]:
        section["text"].append(sentence(f"The documents state {plural(len(doc['ai_absences']), 'thing')} the application does not use, "
                                        "listed in the AI inventory.", [a["id"] for a in doc["ai_absences"]]))
    issues = doc["conflicts"] + doc["gaps"]
    if issues:
        section["text"].append(sentence(f"{plural(len(doc['conflicts']), 'conflict')} between documents and "
                                        f"{plural(len(doc['gaps']), 'missing governance fact')} need review (section 11).",
                                        [i["id"] for i in issues]))
        serious = [g for g in doc["gaps"] if g.get("severity") in ("critical", "high")]
        if serious:
            critical = sum(1 for g in serious if g["severity"] == "critical")
            section["text"].append(sentence(f"{plural(critical, 'critical gap')} and {plural(len(serious) - critical, 'high gap')} "
                                            "matter most for threat modelling (section 11).", [g["id"] for g in serious]))
    units = sum(c.get("units", 0) for c in doc["coverage"])
    used = sum(c.get("units_with_a_record", 0) for c in doc["coverage"])
    if units:
        section["text"].append(sentence(f"{used} of {units} passages in the documents produced a fact (section 10).",
                                        [c["artifact_id"] for c in doc["coverage"]]))


# 2 ------------------------------------------------------------------------------------------------------------------------
def users_and_roles(section, ctx):
    doc, by_id = ctx["doc"], ctx["by_id"]
    for actor in doc["actors"]:
        does = [{"value": c["value"], "quote": c["evidence"][0]["quote"] if c["evidence"] else None, "sources": units_of(c)}
                for c in actor["claims"].get("responsibilities", []) if c["status"] == "stated"]
        approves = [{"relationship": r["id"], "target": r["to"], "target_name": label(by_id[r["to"]]) if r["to"] in by_id else r["to"],
                     "status": r["status"], "quote": r["evidence"][0].get("quote") if r["evidence"] else None}
                    for r in ctx["rels"] if r["from"] == actor["id"] and r["relation"] == "approves"]
        names = [actor["name"].casefold()] + [a.casefold() for a in actor["aliases"]]
        approvals = []
        for ai in doc["ai_components"]:
            for c in ai["claims"].get("human_approval", []):
                quote = (c["evidence"][0].get("quote") if c["evidence"] else "") or ""
                if c["status"] == "stated" and any(n in quote.casefold() for n in names):
                    approvals.append({"ai_component": ai["id"], "ai_component_name": label(ai), "quote": quote, "sources": units_of(c)})
        steps = []
        for wf in doc["workflows"]:
            for c in wf["claims"].get("step", []):
                quote = (c["evidence"][0].get("quote") if c["evidence"] else "") or ""
                if c["status"] == "stated" and any(n in quote.casefold() for n in names):
                    steps.append({"workflow": wf["id"], "workflow_name": label(wf), "quote": quote, "sources": units_of(c)})
        section["items"].append({"ref": actor["id"], "name": label(actor), "can_do": does, "approves": approves,
                                 "approves_ai_output": approvals, "workflow_steps": steps})
        section["text"].append(sentence(f"{label(actor)}: {plural(len(does), 'stated responsibility', 'stated responsibilities')}, "
                                        f"{plural(len(approvals) + len(approves), 'approval')}, "
                                        f"{plural(len(steps), 'workflow step')}.", actor["id"],
                                        [s for d in does for s in d["sources"]], [a["relationship"] for a in approves],
                                        [s for a in approvals for s in a["sources"]], [s for st in steps for s in st["sources"]]))


# 3 ------------------------------------------------------------------------------------------------------------------------
VERB = {"connects_to": "connects to (diagram connector)", "sends_data_to": "sends data to", "reads_from": "reads from",
        "writes_to": "writes to", "authenticates_with": "authenticates with", "hosted_in": "is hosted in",
        "uses_model": "uses the model", "retrieves_from": "retrieves from", "invokes_tool": "invokes the tool",
        "depends_on": "depends on"}


def tech_stack(section, ctx):
    """What the application is built with: stated technologies, AI models and providers, and where parts run."""
    doc, used = ctx["doc"], {}
    for group in ("components", "data_stores", "integrations", "ai_components", "apis"):
        for entity in doc[group]:
            for field, kind in (("technology", "technology"), ("model_or_provider", "ai_model"), ("hosting_or_region", "hosting")):
                found = fact(entity, field)
                if found["value"]:
                    row = used.setdefault((kind, str(found["value"])), {"used_by": [], "sources": []})
                    row["used_by"].append(entity["id"])
                    row["sources"] += found.get("sources", [])
    libraries = doc.get("libraries", [])
    for x in libraries:
        section["items"].append({"kind": "library", "value": x["name"], "version": x["version"], "ai": x["ai"],
                                 "used_by": [], "sources": [x["evidence"]["unit_id"]]})
    if libraries:
        ai = [x for x in libraries if x["ai"]]
        section["text"].append(sentence(
            f"{plural(len(libraries), 'library', 'libraries')} listed in the software bill of materials" +
            (f", {len(ai)} of them AI libraries: " + ", ".join(x["name"] for x in ai) if ai else "") + ".",
            [x["evidence"]["unit_id"] for x in libraries]))
    names = {"technology": "Technology", "ai_model": "AI model or provider", "hosting": "Hosting or region"}
    for (kind, value), row in sorted(used.items()):
        section["items"].append({"kind": kind, "value": value, "used_by": row["used_by"], "sources": sorted(set(row["sources"]))})
        section["text"].append(sentence(f"{names[kind]}: {value}, used by " +
                                        ", ".join(label(ctx["by_id"][e]) for e in row["used_by"]) + ".",
                                        row["used_by"], row["sources"]))


# 4 ------------------------------------------------------------------------------------------------------------------------
def end_to_end(section, ctx):
    doc, by_id, rels = ctx["doc"], ctx["by_id"], ctx["rels"]
    between = {}
    for r in rels:
        between.setdefault(frozenset((r["from"], r["to"])), []).append(r)
    named = [e for e in by_id.values() if e["type"] in ("component", "ai_component", "data_store", "integration", "api", "actor")]
    for wf in doc["workflows"]:
        steps = []
        for kind in ("step", "approval", "exception"):
            for c in wf["claims"].get(kind, []):
                if c["status"] != "stated" or not c["evidence"]:
                    continue
                quote = c["evidence"][0].get("quote") or ""
                mentioned = [e for e in named if any(n.casefold() in quote.casefold() for n in [e["name"]] + e["aliases"] if len(n) > 2)]
                linked, not_described = [], []
                for i, a in enumerate(mentioned):
                    for b in mentioned[i + 1:]:
                        found = between.get(frozenset((a["id"], b["id"])), [])
                        if found:
                            linked += [r["id"] for r in found]
                        elif "actor" not in (a["type"], b["type"]):          # people act through steps, not connections
                            not_described.append([a["id"], b["id"]])
                steps.append({"kind": kind, "text": quote, "status": "stated", "sources": units_of(c),
                              "relationships": sorted(set(linked)), "connections_not_described": not_described})
        flow = {"kind": "workflow", "ref": wf["id"], "name": label(wf), "steps": steps}
        section["items"].append(flow)
        for n, step in enumerate(steps, 1):
            word = {"step": "Step", "approval": "Approval", "exception": "Exception"}[step["kind"]]
            section["text"].append(sentence(f"{label(wf)}, {word.lower()} {n}: {step['text']}", wf["id"], step["sources"], step["relationships"]))
            for a, b in step["connections_not_described"]:
                section["text"].append(sentence(f"The connection between {label(by_id[a])} and {label(by_id[b])} in this step is not described.", a, b, step["sources"]))
    # connection chains from the entry points: front ends, public components, and what actors use
    starts = [e for e in doc["components"] + doc["ai_components"]
              if (fact(e, "category")["value"] in ("web_front_end", "mobile_app", "admin_ui")) or fact(e, "exposure")["value"] == "public"]
    outgoing = {}
    for r in sorted(rels, key=lambda r: r["id"]):
        if r["relation"] != "approves":
            outgoing.setdefault(r["from"], []).append(r)
    seen_rel = set()
    for start in sorted(starts, key=label):
        chain, stack, visited = [], [(start["id"], 0)], {start["id"]}
        while stack and len(chain) < 25:
            node, depth = stack.pop(0)
            for r in outgoing.get(node, []):
                if r["id"] in seen_rel or r["to"] not in by_id:
                    continue
                seen_rel.add(r["id"])
                chain.append({"relationship": r["id"], "from": r["from"], "to": r["to"], "relation": r["relation"], "status": r["status"],
                              "data_carried": [d["data_entity"] for d in r.get("data_carried", [])], "depth": depth + 1})
                if r["to"] not in visited and depth < 5:
                    visited.add(r["to"])
                    stack.append((r["to"], depth + 1))
        if not chain:
            continue
        section["items"].append({"kind": "chain", "ref": start["id"], "name": f"From {label(start)}", "steps": chain})
        for step in chain:
            data_words = [label(by_id[d]) for d in step["data_carried"] if d in by_id]
            text = f"{label(by_id[step['from']])} {VERB.get(step['relation'], step['relation'].replace('_', ' '))} {label(by_id[step['to']])}"
            text += (" (" + ", ".join(data_words) + ")" if data_words else "") + ("." if step["status"] == "stated" else " (unverified).")
            section["text"].append(sentence(text, step["relationship"], step["from"], step["to"]))


# 4 ------------------------------------------------------------------------------------------------------------------------
def category_value(entity, ctx):
    found = fact(entity, "category")
    if found["value"]:
        cat = ctx["categories"].get(found["value"], {})
        found = dict(found, label=cat.get("label", found["value"]), layer=cat.get("layer"))
    else:
        found = dict(found, value="unknown", label="Unknown (review)")
    return found


def component_inventory(section, ctx):
    doc = ctx["doc"]
    application, ai = [], []
    for entity in doc["components"] + doc["data_stores"]:
        category = category_value(entity, ctx)
        application.append({"ref": entity["id"], "name": label(entity), "type": entity["type"], "category": category,
                            "layer": category.get("layer") or ("data" if entity["type"] == "data_store" else None),
                            "exposure": fact(entity, "exposure"), "entry_points": fact(entity, "entry_points"),
                            "owner": fact(entity, "owner"), "technology": fact(entity, "technology")})
    for entity in doc["ai_components"]:
        stated = sum(1 for f, cs in entity["claims"].items() if any(c["status"] == "stated" for c in cs) and f not in ("name", "authored_id"))
        ai.append({"ref": entity["id"], "name": label(entity), "type": "ai_component", "kind": fact(entity, "kind"),
                   "layer": "ai", "exposure": fact(entity, "exposure"), "entry_points": fact(entity, "entry_points"),
                   "owner": fact(entity, "owner"), "governance_fields_stated": stated})
    absences = [{"ref": a["id"], "text": label(a)} for a in doc["ai_absences"]]
    section["items"] = [{"group": "application_inventory", "items": application},
                        {"group": "ai_inventory", "items": ai, "absences": absences}]
    unknown = [i for i in application if i["category"]["value"] == "unknown"]
    section["text"].append(sentence(f"Application inventory: {plural(len(application), 'item')}"
                                    + (f", {len(unknown)} with an unknown category (review)" if unknown else "") + ".",
                                    [i["ref"] for i in application]))
    if ai or absences:          # with neither, there is nothing to cite: section 5 says only what the documents name
        section["text"].append(sentence(f"AI inventory: {plural(len(ai), 'AI component')} and {plural(len(absences), 'stated absence')}.",
                                        [i["ref"] for i in ai], [a["ref"] for a in absences]))
    if not application and not ai:
        section["items"] = []
        section["text"] = []


# 5 ------------------------------------------------------------------------------------------------------------------------
def data(section, ctx):
    doc, rels = ctx["doc"], ctx["rels"]
    for entity in doc["data_entities"]:
        carried = [r["id"] for r in rels if any(d["data_entity"] == entity["id"] for d in r.get("data_carried", []))]
        section["items"].append({"ref": entity["id"], "name": label(entity), "type": "data_entity",
                                 "classification": fact(entity, "classification"), "retention": fact(entity, "retention"),
                                 "stores": fact(entity, "stores"), "attributes": fact(entity, "attributes"), "carried_by": carried})
    for entity in doc["data_stores"]:
        section["items"].append({"ref": entity["id"], "name": label(entity), "type": "data_store",
                                 "category": category_value(entity, ctx), "contents": fact(entity, "contents"),
                                 "classification": fact(entity, "data_classification"), "retention": fact(entity, "retention")})
    for item in section["items"]:
        c = item["classification"]
        text = (f"{item['name']} is classified {c['value'].replace('_', ' ')} ({'stated' if c['status'] == 'stated' else 'inferred: ' + c.get('rule', 'rule')})"
                if c["value"] else f"{item['name']}: classification not stated")
        r = item["retention"]
        text += f"; retention: {r['value']}." if r["value"] else "; retention not stated."
        section["text"].append(sentence(text, item["ref"], c.get("sources", []), r.get("sources", [])))


# 6 ------------------------------------------------------------------------------------------------------------------------
def integrations(section, ctx):
    doc, rels, by_id = ctx["doc"], ctx["rels"], ctx["by_id"]
    for entity in doc["integrations"] + doc["apis"]:
        facts = {f: fact(entity, f) for f in ("protocol", "authentication", "authorisation", "direction", "purpose", "owner")}
        exchanged = sorted({d["data_entity"] for r in rels if entity["id"] in (r["from"], r["to"]) for d in r.get("data_carried", [])})
        missing = [f for f in ("protocol", "authentication", "authorisation", "direction") if facts[f]["value"] is None]
        section["items"].append({"ref": entity["id"], "name": label(entity), "type": entity["type"],
                                 "category": category_value(entity, ctx) if entity["type"] == "integration" else None,
                                 **facts, "data_exchanged": exchanged, "missing": missing})
        section["text"].append(sentence(f"{label(entity)}: " + "; ".join(
            f"{f} {facts[f]['value']}" for f in ("protocol", "authentication", "authorisation", "direction") if facts[f]["value"]) +
            ("; " if len(missing) < 4 else "") + (("not stated: " + ", ".join(missing)) if missing else "") + ".",
            entity["id"], [s for f in facts.values() for s in f.get("sources", [])]))
    providers = {}
    for ai in doc["ai_components"]:
        found = fact(ai, "model_or_provider")
        if found["value"]:
            providers.setdefault(str(found["value"]), []).append(ai["id"])
    for value, owners in sorted(providers.items()):
        section["items"].append({"kind": "ai_model_provider", "value": value, "used_by": owners})
        section["text"].append(sentence(f"AI model or provider: {value}, used by " + ", ".join(label(by_id[o]) for o in owners) + ".", owners))
    identity_words = next(c["words"] for c in taxonomy_config()["component_categories"] if c["id"] == "identity_provider")
    from ..resolve.taxonomy import find_word
    for entity in doc["components"] + doc["integrations"]:
        if fact(entity, "category")["value"] == "identity_provider" or find_word(identity_words, entity["name"]):
            section["items"].append({"kind": "identity_provider", "ref": entity["id"], "name": label(entity)})
            section["text"].append(sentence(f"Identity provider: {label(entity)}.", entity["id"]))


# 7 ------------------------------------------------------------------------------------------------------------------------
def security_requirements(section, ctx):
    groups = {}
    for req in ctx["doc"]["requirements"]:
        kind = fact(req, "kind")["value"]
        if kind in SECURITY_KINDS:
            groups.setdefault(kind, []).append({"ref": req["id"], "authored_id": req.get("authored_id"), "text": fact(req, "text")["value"] or label(req),
                                                "modality": fact(req, "modality"), "polarity": fact(req, "polarity"), "metric": fact(req, "metric")})
    for kind in SECURITY_KINDS:
        if kind in groups:
            section["items"].append({"group": kind, "items": groups[kind]})
            section["text"].append(sentence(f"{kind.replace('_', '-').capitalize()} requirements: {len(groups[kind])}.", [i["ref"] for i in groups[kind]]))


# 8 ------------------------------------------------------------------------------------------------------------------------
def security_observations(section, ctx):
    for cover in ctx["doc"]["coverage"]:
        for picture in cover.get("pictures", []):
            if picture.get("flags"):
                section["text"].append(sentence(
                    f"Possible prompt injection: picture {picture['index'] + 1} of {cover['filename']} holds text addressed to a tool. "
                    "It was treated as data and not followed.", [cover["artifact_id"]]))
    doc = ctx["doc"]
    if not doc.get("data_flow"):
        section["missing"].append({"what": "Security observations from the data flow rules are made for a post-development "
                                           "analysis.", "doc_types": []})
        return
    everything = [s["artifact_id"] for s in doc["sources"]]
    for found in observe(doc):
        section["items"].append(dict(found, kind="observation"))
        section["text"].append(sentence(found["text"], found["sources"] or everything))
    for change in doc.get("drift") or []:
        section["items"].append({"kind": "drift", **{k: change[k] for k in ("change", "what", "subject", "field", "before", "after")},
                                 "sources": everything})
    if doc.get("drift"):
        section["text"].append(sentence(f"{plural(len(doc['drift']), 'difference')} from the pre-development baseline: listed for a "
                                        "person to check.", everything))
    section["missing"].append({"what": "These rules see only what the documents state: they are things to check, not findings. "
                                       "A rule for administrator paths that appear only in a runbook is not built.", "doc_types": []})


# 9 ------------------------------------------------------------------------------------------------------------------------
def coverage(section, ctx):
    doc = ctx["doc"]
    for c in doc["coverage"]:
        section["items"].append({"kind": "file", "artifact_id": c["artifact_id"], "file": c["filename"], "passages": c.get("units", 0),
                                 "passages_with_a_fact": c.get("units_with_a_record", 0), "unread": c.get("regions_not_read", []) + c.get("pages_unread", [])})
    checks = [(7, "integrations", doc["integrations"], "authentication", "have authentication stated"),
              (7, "integrations", doc["integrations"], "protocol", "have a protocol stated"),
              (5, "AI components", doc["ai_components"], "owner", "have an owner stated"),
              (5, "AI components", doc["ai_components"], "human_approval", "state where a person approves"),
              (5, "components", doc["components"], "exposure", "have an exposure found"),
              (5, "components and data stores", doc["components"] + doc["data_stores"], "category", "have a known category"),
              (6, "data entities", doc["data_entities"], "classification", "have a classification"),
              (6, "data entities", doc["data_entities"], "retention", "have a retention period"),
              (8, "requirements", doc["requirements"], "modality", "have a modality")]
    for number, noun, items, field, phrase in checks:
        if not items:
            continue
        have = [e["id"] for e in items if fact(e, field)["value"] is not None]
        section["items"].append({"kind": "section", "section": number, "field": field, "of": len(items), "have": len(have)})
        section["text"].append(sentence(f"Section {number}: {len(have)} of {len(items)} {noun} {phrase}.", [e["id"] for e in items]))


# 10 -----------------------------------------------------------------------------------------------------------------------
def open_questions(section, ctx):
    doc, by_id = ctx["doc"], ctx["by_id"]
    def ask(kind, question, ref, *sources, **extra):
        section["items"].append({"kind": kind, "question": question, "ref": ref, "sources": sentence("", ref, *sources)["sources"], **extra})
    def ask_gap(row):
        why = ("It is not stated in any document." if row.get("open_as", "not_stated") == "not_stated" else
               "The engine found passages about it but could not confirm a value.")
        ask("gap", f"What is the {row['field'].replace('_', ' ')} of {row['entity_name']}? {why}", row["id"], row["entity"],
            severity=row.get("severity", "medium"), open_as=row.get("open_as", "not_stated"))
    for row in doc["gaps"]:                      # the critical and high gaps lead
        if row.get("severity") in ("critical", "high"):
            ask_gap(row)
    for row in doc["conflicts"]:
        values = " or ".join(f"'{s['value']}'" for s in row["sides"])
        ask("conflict", f"Which is right for the {row['field'].replace('_', ' ')} of {row['entity_name']}: {values}?", row["id"], row["entity"])
    for row in (doc.get("data_flow") or {}).get("gaps", []):          # holes in the data flow diagram, most serious first
        ask("data_flow", row["missing"], row["ref"], rank=row["rank"])
    for row in doc["gaps"]:
        if row.get("severity") not in ("critical", "high"):
            ask_gap(row)
    for od in doc["open_decisions"]:
        owner = fact(od, "owner")["value"]
        ask("open_decision", f"Open decision: {fact(od, 'text')['value'] or label(od)}" + (f" (owner: {owner})" if owner else ""), od["id"])
    for r in ctx["rels"]:
        if r["status"] == "unverified" and r["from"] in by_id and r["to"] in by_id:
            ask("unverified_relationship", f"Does {label(by_id[r['from']])} {VERB.get(r['relation'], r['relation'].replace('_', ' '))} "
                f"{label(by_id[r['to']])}? The wording does not confirm it.", r["id"], r["from"], r["to"])
    for entity in doc["components"] + doc["data_stores"] + doc["integrations"]:
        if fact(entity, "category")["value"] is None:
            ask("unknown_category", f"What kind of {entity['type'].replace('_', ' ')} is {label(entity)}? No taxonomy word was found.", entity["id"])
    for need in (doc["run"].get("phase_check") or {}).get("required", []):
        if not need.get("present"):
            ask("missing_document", f"No {' or '.join(need['labels'])} was supplied; it would give {need['reason']}.", *[s["artifact_id"] for s in doc["sources"]])
    for item in section["items"]:
        section["text"].append(sentence(item["question"], item["sources"]))
