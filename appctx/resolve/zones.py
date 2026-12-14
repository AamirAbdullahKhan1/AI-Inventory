"""Where things sit, from deployment tables and sentences: trust zone, region and exposure. These become the trust
boundaries of the data flow diagram. Only what a document says; nothing is assumed."""
import re

from ..core import ids
from ..extract import cues, verify

PARTS = ("part", "component", "components", "system", "service", "services", "element", "name", "what", "resource", "workload")
COLUMNS = {"trust_zone": ("zone", "trust zone", "network zone", "security zone", "subnet", "network", "network segment", "segment", "tier"),
           "hosting_or_region": ("region", "regions", "hosting", "hosted in", "location", "runs on", "deployed to"),
           "exposure": ("exposure", "ingress", "access", "endpoint", "reachable from", "public access")}
PLACED = re.compile(r"\b(?:runs?|is deployed|are deployed|is hosted|are hosted|sits?|is placed|lives?)\s+(?:in|on|inside|within)\s+"
                    r"(?:the\s+|a\s+|an\s+)?(?P<zone>(?:[\w-]+\s+){0,3}?(?:subnet|zone|network|vnet|vpc|dmz)\b)", re.I)
EXPOSED = re.compile(r"\b(?P<exposure>private endpoint|public endpoint|internet[- ]facing|publicly (?:reachable|accessible|exposed)|"
                     r"exposed to the (?:public )?internet|no public (?:access|endpoint))\b", re.I)
PLACEABLE = ("component", "ai_component", "data_store")


def add(index, entity, field, value, unit, quote=None):
    value = " ".join(value.split())
    if any(c["status"] == "stated" and c["value"].casefold() == value.casefold() for c in entity["claims"].get(field, [])):
        return
    evidence = verify.unit_evidence(index, unit, quote)
    if evidence is None:
        return
    entity["claims"][field] = [c for c in entity["claims"].get(field, []) if c["status"] != "missing"]
    ids.add_claim(entity, field, ids.stated(value, evidence, "rule"))


def labels(entity):
    return [entity["name"]] + list(entity.get("aliases") or [])


def apply(entities, index, excluded=frozenset()):
    things = [e for e in entities.values() if e["type"] in PLACEABLE]
    rows = {}
    for unit in index.units.values():
        if unit["id"] in excluded:
            continue
        if unit.get("row") is not None and unit.get("header"):
            rows.setdefault((unit["block_id"], unit["row"]), []).append(unit)
            continue
        if unit.get("origin") not in ("body", "text_box", "image_ocr"):
            continue
        for pattern, field, group in ((PLACED, "trust_zone", "zone"), (EXPOSED, "exposure", "exposure")):
            match = pattern.search(unit["text"])
            if not match:
                continue
            before = unit["start"] + match.start()
            named = [(span[0], e) for e in things for n in labels(e) if (span := verify.locate_name(unit, n)) and span[0] < before]
            if len({e["id"] for _, e in named}) == 1:          # one thing only: never guess between two
                add(index, named[0][1], field, match[group], unit, match[group])
    for cells in rows.values():
        heads = {" ".join(u["header"].split()).strip(" .:").casefold(): u for u in cells}
        part = next((heads[h] for h in PARTS if h in heads), None)
        if part is None:
            continue
        named = [e for e in things if any(verify.locate_name(part, n) for n in labels(e))]
        for field, titles in COLUMNS.items():
            cell = next((heads[h] for h in titles if h in heads), None)
            if cell is None or cell is part or cues.is_placeholder(cell["text"]):
                continue
            for entity in named:
                add(index, entity, field, cell["text"], cell)
