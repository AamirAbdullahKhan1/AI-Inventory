"""One run: read the latest revision of each file, extract, resolve, check, store."""
from datetime import date
from time import monotonic
import traceback

from ..extract import features, passes, relations, sections as sectioning, tables, verify
from ..model import Gateway, ModelError, ModelMiss
from ..resolve.diagram_merge import merge_diagrams
from ..extract import apispec, batching, infra
from ..ledger import yamlread
from ..extract.prompts import compacting
from ..resolve import zones
from ..resolve import admission, glossary, taxonomy, analyse, conflicts as find_conflicts, gaps as find_gaps, merge
from . import ids

CODE_ROLES = ("api_spec", "iac", "sbom")
STATUS_ORDER = ("failed", "partial", "needs_review", "complete")


def worst(statuses):
    for status in STATUS_ORDER:
        if status in statuses:
            return status
    return "complete"


def evidence_units(entity):
    out = set()
    for claims in entity["claims"].values():
        for item in claims:
            out.update(e["unit_id"] for e in item["evidence"] if "unit_id" in e)
    return out


def apply_authority(entities, excluded_units, index):
    """Drop claims whose evidence lies wholly in excluded units; return what was dropped for source_authority."""
    dropped = []
    for entity in list(entities.values()):
        for field, claims in list(entity["claims"].items()):
            keep = []
            for item in claims:
                points = item["evidence"]
                if points and all(p.get("unit_id") in excluded_units for p in points):
                    dropped.append({"entity": entity["name"], "type": entity["type"], "field": field, "value": item["value"],
                                    "artifact_id": points[0]["artifact_id"], "unit_id": points[0]["unit_id"],
                                    "quote": points[0]["quote"]})
                else:
                    keep.append(item)
            if keep:
                entity["claims"][field] = keep
            else:
                del entity["claims"][field]
        if not any(c["evidence"] for cs in entity["claims"].values() for c in cs):
            del entities[entity["id"]]      # only placeholders (missing claims) remain: nothing of it is in an included source
    # Text under an excluded status is listed too, whether or not a claim was taken from it: the reader must see what was left out.
    # A claim's quote may be a few words of the unit, so the unit's whole text is listed unless a claim already quotes all of it.
    listed = {d["unit_id"] for d in dropped
              if index.units.get(d["unit_id"]) and " ".join(d["quote"].split()) == " ".join(index.units[d["unit_id"]]["text"].split())}
    for unit_id in sorted(excluded_units - listed):
        unit = index.units.get(unit_id)
        if unit is None or unit["kind"] == "heading" or unit["origin"] not in ("body", "table_cell", "text_box", "image_ocr"):
            continue
        dropped.append({"entity": "Excluded text", "type": "text", "field": "not extracted", "value": None,
                        "artifact_id": index.artifact_of(unit_id), "unit_id": unit_id, "quote": unit["text"]})
    return dropped


def picture_only_coverage(ledger, pictures):
    artifact = ledger["artifact"]
    return {"artifact_id": artifact["artifact_id"], "filename": artifact["filename"], "blocks": 0, "units": 0, "tables_found": 0,
            "units_with_a_record": 0, "units_unprocessed": 0, "units_without_record": 0, "regions_not_read": [],
            "pages_unread": [], "candidate_relationship_sentences_not_reviewed": 0, "unprocessed_share": 0.0,
            "pictures": pictures}


def coverage_for(doc, ledger, entities, relationship_unreviewed, sent_failed, pictures=None):
    units = ledger["units"]
    body = [u for u in units if u["origin"] in ("body", "table_cell", "text_box", "image_ocr")]
    referenced = set()
    for entity in entities.values():
        if doc.aid in entity["sources"]:
            referenced |= {u for u in evidence_units(entity) if u.startswith(doc.aid)}
    failed_units = {u for item in sent_failed for u in item["units"]}
    unprocessed = [u for u in body if u["id"] in failed_units]
    artifact = ledger["artifact"]
    return {"artifact_id": doc.aid, "filename": artifact["filename"], "blocks": len(ledger["blocks"]), "units": len(units),
            "tables_found": artifact.get("counts", {}).get("tables_found", 0),
            "units_with_a_record": len([u for u in units if u["id"] in referenced]),
            "units_unprocessed": len(unprocessed), "units_without_record": len(units) - len(referenced) - len(unprocessed),
            "regions_not_read": [r for r in artifact.get("regions_not_read", []) if pictures is None or r["kind"] != "image"],
            "pages_unread": [p for p in artifact.get("unread_pages", []) if not any(
                e["page"] == p["page"] and e["status"] in ("read", "poor_quality") for e in pictures or [])],
            "candidate_relationship_sentences_not_reviewed": relationship_unreviewed,
            "unprocessed_share": round(len(unprocessed) / len(body), 3) if body else 0.0,
            "pictures": pictures or []}


SOURCE_RANK = {"iac": 0, "api_spec": 1, "DEPLOYMENT": 2, "AS_BUILT": 2, "RUNBOOK": 3, "LOGGING": 3, "LLD": 4, "HLD": 5}


def rank_by_source(entities, artifacts):
    """Each field's claims in order of their source's authority, so the first one read is the one that counts."""
    def rank(claim):
        found = [artifacts.get(p.get("artifact_id"), {}) for p in claim.get("evidence", [])]
        return min((SOURCE_RANK.get(a.get("role"), SOURCE_RANK.get(a.get("doc_type"), 6)) for a in found), default=6)
    for entity in entities.values():
        for claims in entity["claims"].values():
            claims.sort(key=rank)


def run_pipeline(store, app, provider, *, run_id, as_of=None, budget=None, concurrency=4, log=lambda m: None, on_gateway=None,
                 phase=None, set_aside=frozenset()):
    as_of = as_of or date.today()
    started = monotonic()
    gateway = Gateway(provider, budget=budget, concurrency=concurrency)
    if on_gateway:
        on_gateway(gateway)
    notes, file_status, coverages, authority_records = [], {}, [], []
    docs, ledgers, excluded = [], [], set()
    latest = [i for i in store.latest_artifacts(app["id"]) if i["artifact_id"] not in set_aside]
    for item in latest:
        ledger = store.ledger(item["artifact_id"])
        ledgers.append(ledger)
    from ..extract import picture_reading
    log("stage: pictures")
    picture_coverage, diagram_labels, picture_notes = picture_reading.read(store, gateway, latest, ledgers, log)
    from ..extract import roles
    types = store.doc_types(app["id"])
    section_roles = {}
    for item, ledger in zip(latest, ledgers):           # by rules, before any model call: what each section is for
        known = types.get(item["artifact_id"]) or {}
        ledger["artifact"]["doc_type"] = ((known.get("chosen") or known.get("detected") or {}).get("doc_type"))
        if ledger["artifact"].get("role") == "document" or any(u.get("origin") == "image_ocr" for u in ledger["units"]):
            section_roles[item["artifact_id"]] = roles.classify(ledger)
    counts = {}
    for sections in section_roles.values():
        for s in sections:
            counts[s["role"]] = counts.get(s["role"], 0) + 1
    log("section roles: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    index = verify.Index(ledgers)
    terms = glossary.build([l for l in ledgers if l["artifact"].get("role") == "document"], index)   # before extraction, by rules
    log(f"glossary: {len(terms)} line(s) from all documents")
    log(f"{len(latest)} file(s) to process in mode '{provider.mode}'")
    modeled = provider.mode != "off"
    spec_docs = []
    compact = compacting()
    for item, ledger in zip(latest, ledgers):
        role = ledger["artifact"].get("role")
        read_text = any(u.get("origin") == "image_ocr" for u in ledger["units"])
        if role in CODE_ROLES:                            # read by rule, never sent to the model
            doc = passes.Doc(app["name"], ledger)
            doc.code_entities, doc.links, doc.libraries = set(), [], []
            try:
                if role == "api_spec":
                    apispec.read(doc, index)
                    if getattr(doc, "service_id", None):
                        doc.code_entities.add(doc.service_id)
                else:
                    trees = yamlread.documents(apispec.numbered(doc))
                    unmapped = infra.read(doc, index, trees, infra.detect(trees))
                    if unmapped:
                        log(f"{ledger['artifact']['filename']}: resource types not mapped, left out: " +
                            ", ".join(f"{k} ({n})" for k, n in sorted(unmapped.items(), key=lambda x: str(x[0]))))
                file_status[doc.aid] = "extracted" if doc.entities or doc.libraries else "no_entities_extracted"
            except ValueError as error:
                doc.reject({"file": ledger["artifact"]["filename"]}, f"the file could not be read by rule: {error}")
                file_status[doc.aid] = "failed"
            spec_docs.append(doc)
            continue
        if role != "document" and not read_text:          # a picture upload is a document only when text was read from it
            pictures_read = any(e["status"] in ("read", "poor_quality") for e in picture_coverage.get(item["artifact_id"], []))
            file_status[item["artifact_id"]] = "parsed" if role != "image" or pictures_read else "not_parsed"
            continue
        doc = passes.Doc(app["name"], ledger)
        mine = ({u["id"] for u in ledger["units"]} & diagram_labels) | roles.unsent(ledger)
        doc.skip_inventory |= mine                          # diagram labels and non-system sections are not prose to read
        doc.skip_facts |= mine
        docs.append(doc)
        records, gone = analyse(index, ledger, as_of)
        authority_records += records
        excluded |= gone
        if not ledger["units"]:
            file_status[doc.aid] = "not_parsed"
            continue
        if not modeled:
            file_status[doc.aid] = "parsed"
            continue
        read = tables.read(doc, index)                     # rules first: the model is not asked for what the tables state
        if read:
            log(f"{ledger['artifact']['filename']}: {read} table(s) read by rules")
        if compact:          # read after this loop, several small documents to a call
            continue
        parts = sectioning.build_sections(ledger, skip=doc.skip_inventory)
        log(f"{ledger['artifact']['filename']}: {len(parts)} section(s)")
        if parts:
            passes.inventory(gateway, doc, index, parts)
        passes.assign_refs(doc)
        facts = sectioning.build_sections(ledger, skip=doc.skip_facts)
        passes.fields(gateway, doc, index, facts)
        log(f"{ledger['artifact']['filename']}: {len(doc.entities)} entities, {len(doc.rejected)} rejected")
    if compact and modeled:
        read = [d for d in docs if d.ledger["units"]]
        batching.inventory(gateway, index, [(d, s) for d in read for s in sectioning.build_sections(d.ledger, skip=d.skip_inventory)])
        for doc in read:
            passes.assign_refs(doc)
        batching.fields(gateway, index, [(d, s) for d in read for s in sectioning.build_sections(d.ledger, skip=d.skip_facts)])
        for doc in read:
            log(f"{doc.ledger['artifact']['filename']}: {len(doc.entities)} entities, {len(doc.rejected)} rejected")
    log("stage: checking evidence and merging")
    entities, suggestions = merge(app["name"], docs + spec_docs)
    dropped = apply_authority(entities, excluded, index)
    ocr = {u["id"] for u in index.units.values() if u.get("origin") == "image_ocr"}
    for entity in entities.values():                      # text read from a picture is lower confidence: say so on the claim
        for claims in entity["claims"].values():
            for claim in claims:
                if claim["evidence"] and all(p.get("unit_id") in ocr for p in claim["evidence"]):
                    note = "read from a picture (OCR): lower confidence"
                    claim["note"] = f"{claim['note']}; {note}" if claim.get("note") and note not in claim["note"] else note
    if modeled:
        features.group_features(gateway, app["name"], entities, index)
    ordered = sorted(entities.values(), key=lambda e: (e["type"], e["name"].casefold(), e["id"]))
    graph_entities = [(f"E{n}", e) for n, e in enumerate(
        [e for e in ordered if e["type"] not in ("requirement", "acceptance_criterion", "business_rule", "open_decision", "ai_absence")], 1)]
    all_relationships, unreviewed_by_doc = {}, {}
    if modeled:
        for group in ([docs] if compact and docs else [[d] for d in docs]):
            found, unread = relations.relationships(gateway, group, index, graph_entities, shared=compact)
            unreviewed_by_doc.update(unread)
            for rel in found:
                if rel["evidence"][0].get("unit_id") in excluded:
                    continue
                kept = all_relationships.setdefault(rel["id"], rel)
                if kept is not rel:
                    if kept["status"] != "stated" and rel["status"] == "stated":     # the source whose wording confirms it wins
                        kept.update(status="stated", check=rel["check"], modality=rel["modality"])
                        kept["evidence"] = rel["evidence"] + kept["evidence"]
                    else:
                        kept["evidence"] += rel["evidence"]
                    kept["sources"] = sorted(set(kept["sources"]) | set(rel["sources"]))
    diagram_records, diagram_conflicts = merge_diagrams(app["name"], ledgers, entities, all_relationships,
                                                         {e["id"]: e["name"] for e in entities.values()})
    admitted_out, admission_notes, moved, unattached = admission.apply(app["name"], entities, all_relationships, suggestions, index, ledgers, excluded, terms)
    for note in admission_notes:
        log(note)
    from ..resolve.diagram_merge import text_limits
    diagram_conflicts += text_limits(all_relationships, entities, index, diagram_records)
    diagram_conflicts = [dict(c, entity=moved.get(c["entity"], c["entity"])) for c in diagram_conflicts
                         if moved.get(c["entity"], c["entity"]) in entities]
    for note in taxonomy.apply(entities, all_relationships, index, excluded):        # categories and threat-model fields
        log(note)
    attached, renamed = apispec.attach(entities, {i for d in spec_docs for i in d.code_entities})
    for note in attached:
        log(note)
    for doc in spec_docs:                               # connections the infrastructure itself states
        for source, relation, target, evidence, extra in doc.links:
            source, target = (moved.get(renamed.get(i, i), renamed.get(i, i)) for i in (source, target))
            if source in entities and target in entities and source != target:
                key = ids.stable_id("r", source, relation, target)
                rel = all_relationships.setdefault(key, {
                    "id": key, "from": source, "to": target, "relation": relation, "status": "stated", "modality": "stated",
                    "evidence": [], "extractor": "parser", "rule": "infrastructure_file",
                    "check": {"outcome": "pass", "reasons": ["declared by an infrastructure file"]}, "review": ids.review(),
                    "sources": [doc.aid]})
                rel.update(extra)
                rel["evidence"].append(evidence)
    zones.apply(entities, index, excluded)                                          # trust zones, regions, exposure
    if phase == "post_development":                     # what was built outranks what was planned
        rank_by_source(entities, {l["artifact"]["artifact_id"]: l["artifact"] for l in ledgers})
    from ..resolve import inherit, search
    for note in inherit.apply(entities, all_relationships, index):                 # tools from agents, entries from registers
        log(note)
    filled = search.search(gateway, entities, index, ledgers, excluded, log)     # every document, before a field is a gap
    log(f"search of every document filled {filled} field(s)")
    ordered = sorted(entities.values(), key=lambda e: (e["type"], e["name"].casefold(), e["id"]))
    rejected = [r for doc in docs + spec_docs for r in doc.rejected] + admitted_out
    failures = [dict(f, artifact_id=doc.aid) for doc in docs for f in doc.failed_sections]
    for doc in docs + spec_docs:
        mine = [f for f in failures if f["artifact_id"] == doc.aid]
        coverages.append(coverage_for(doc, doc.ledger, entities, unreviewed_by_doc.get(doc.aid, 0), mine,
                                      picture_coverage.get(doc.aid)))
        coverages[-1]["sections"] = section_roles.get(doc.aid, [])
        file_status[doc.aid] = ("failed" if mine and len(mine) >= 1 and not doc.entities else
                                "extracted" if any(doc.aid in e["sources"] for e in entities.values()) else
                                "no_entities_extracted" if modeled else "parsed")
    covered = {c["artifact_id"] for c in coverages}
    for item, ledger in zip(latest, ledgers):              # picture uploads and diagram files with pictures
        if item["artifact_id"] in picture_coverage and item["artifact_id"] not in covered:
            coverages.append(picture_only_coverage(ledger, picture_coverage[item["artifact_id"]]))
    for number, entity in enumerate(ordered):
        entity.pop("_name_unit", None)
    from ..resolve.checking import check_conflicts
    from ..resolve.conflicts import target_conflicts
    loose = {u["id"]: dict(u, aliases=[], review=ids.review()) for u in unattached}       # compared, never shown as entities
    conflict_rows, unconfirmed = check_conflicts(gateway, find_conflicts({**entities, **loose}, index)
                                                + target_conflicts(app["name"], entities, index), log)
    conflict_rows += [dict(c, verification=None) for c in diagram_conflicts]
    rejected += [{"artifact_id": c["sides"][0]["artifact_id"], "proposal": {"conflict": c["entity_name"], "field": c["field"],
                  "values": [s["value"] for s in c["sides"]]}, "reason": "conflict check: " + c["verification"]["reason"],
                  "source_unit": c["sides"][0]["unit_id"]} for c in unconfirmed]
    gap_rows = find_gaps(entities, index, all_relationships.values())
    sources = [{"artifact_id": i["artifact_id"], "filename": i["filename"], "logical_name": i["logical_name"],
                "revision": i["revision"], "role": i["role"], "status": file_status.get(i["artifact_id"], "parsed")}
               for i in latest]
    suggestions = [dict(s, entities=list(dict.fromkeys(moved.get(e, e) for e in s["entities"]))) for s in suggestions]
    suggestions = [s for s in suggestions if all(e in entities for e in s["entities"]) and
                   (len(s["entities"]) > 1 or s["kind"] != "possibly_same")]    # an entity removed later takes its suggestion with it
    suggestion_rows = [{"id": ids.stable_id("m", *s["entities"], s["kind"]), "kind": s["kind"], "entities": s["entities"],
                        "reason": s["reason"], "review": ids.review()} for s in suggestions]
    rel_rows = sorted(all_relationships.values(), key=lambda r: r["id"])
    problems = []
    if not modeled:
        problems.append("model mode is off: the prose of the documents was not analysed")
    if failures:
        reasons = sorted({f["reason"][:120] for f in failures})[:3]
        problems.append(f"{len(failures)} region(s) could not be analysed ({'; '.join(reasons)})")
    if gateway.stop_reason:
        problems.append(gateway.stop_reason)
    if gateway.misses:
        problems.append(f"replay: {len(gateway.misses)} request(s) had no recorded answer and were not analysed "
                        "(the documents or the engine changed since they were recorded; nothing was sent)")
    if any(c["unprocessed_share"] > 0.3 for c in coverages):
        problems.append("more than 30% of body units were not processed")
    if any(c["regions_not_read"] or c["pages_unread"] for c in coverages if any(
            r.get("kind") not in ("image",) for r in c["regions_not_read"]) or c["pages_unread"]):
        problems.append("parts of a document were not read")
    review_reasons = list(dict.fromkeys(picture_notes))
    unread = [e for c in coverages for e in c.get("pictures", []) if e["status"] in ("not_read", "failed")]
    if unread:
        problems.append(f"{len(unread)} picture(s) were not read ({'; '.join(sorted({e['reason'] for e in unread})[:2])})")
    if conflict_rows:
        review_reasons.append(f"{len(conflict_rows)} conflict(s)")
    if suggestion_rows:
        review_reasons.append(f"{len(suggestion_rows)} merge suggestion(s)")
    if any(r["status"] == "unverified" for r in rel_rows) or any("relation" in r["proposal"] or "from_id" in r["proposal"] for r in rejected):
        review_reasons.append("unverified or rejected relationships")
    if any(a["effect"] == "unknown" for a in authority_records):
        review_reasons.append("unknown source authority")
    if any(e["name_origin"] == "composed" for e in entities.values()):
        review_reasons.append("composed names")
    status = "partial" if problems else "needs_review" if review_reasons else "complete"
    results = {"entities": ordered, "relationships": rel_rows, "conflicts": conflict_rows + suggestion_rows, "gaps": gap_rows,
               "libraries": sorted((dict(x, source=d.aid) for d in spec_docs for x in d.libraries), key=lambda x: x["name"].casefold()),
              "diagrams": diagram_records, "glossary": terms, "unattached_facts": unattached, "rejected": [dict(r, id=f"x{n}") for n, r in enumerate(rejected)]}
    meta = {"as_of": as_of.isoformat(), "usage": gateway.usage.snapshot(),
            "efficiency": efficiency(gateway.usage, ledgers, monotonic() - started), "coverage": coverages, "sources": sources,
            "source_authority": {"records": authority_records, "excluded": dropped},
            "problems": problems, "review_reasons": review_reasons, "pipeline_status": status}
    return results, meta


def efficiency(usage, ledgers, seconds):
    """Calls, tokens, output-to-input ratio, time and tokens per 1,000 document characters, per run and per document.
    Tokens are those each answer cost when the model produced it, so live and replay runs of the same answers agree."""
    def block(calls, tin, tout, cached, reasoning, chars):
        return {"calls": calls, "input_tokens": tin, "output_tokens": tout, "cached_input_tokens": cached,
                "reasoning_tokens": reasoning,
                "output_to_input": round(tout / tin, 3) if tin else None,
                "tokens_per_1k_chars": round((tin + tout) * 1000 / chars, 1) if chars else None, "characters": chars}
    names = {l["artifact"]["artifact_id"]: l["artifact"]["filename"] for l in ledgers if l}
    chars = {l["artifact"]["artifact_id"]: sum(len(u.get("text", "")) for u in l["units"]) for l in ledgers if l}
    rows = []
    for aid, row in sorted(usage.by_artifact.items(), key=lambda kv: names.get(kv[0], "~" + kv[0])):
        item = block(row["calls"], row["input_tokens"], row["output_tokens"], row["cached_input_tokens"],
                     row.get("reasoning_tokens", 0), chars.get(aid, 0))
        rows.append({"file": names.get(aid, "(whole application)"), **item, "model_seconds": round(row["model_seconds"], 1)})
    total = [sum(r[k] for r in usage.by_artifact.values()) for k in ("calls", "input_tokens", "output_tokens", "cached_input_tokens", "reasoning_tokens")]
    return {**block(*total, sum(chars.values())), "seconds": round(seconds, 1), "documents": rows}
