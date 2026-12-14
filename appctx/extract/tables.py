"""Deterministic table reader: column headers (synonyms in config/tables.json) map cells to fields without the model.

- Requirement tables (ID | Requirement | Priority | Category | Target): requirement entities with modality from the priority cell
  (MoSCoW, or a code defined by a legend line in the same document), kind from the category cell, metric from the target cell.
- Inventory tables (components, AI register, data stores, external systems), also transposed (field names down the first
  column): entities of the table's type with their fields as `stated` claims.
- A cell that says "-", TBD, n/a or is blank gives an explicit `missing` claim, never a value.
Every value carries the cell text as evidence, with exact offsets in the table block, so selfcheck verifies it like any quote.
The cells read here are recorded on the Doc so the model pass does not add a second claim for the same field from the same row.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from ..core import ids
from ..core.vocab import FIELDS
from ..ledger.identifiers import PATTERN as ID_PATTERN
from . import cues, roles, verify

CONFIG = Path(__file__).resolve().parents[2] / "config" / "tables.json"


@lru_cache(maxsize=1)
def config():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def norm(text):
    return " ".join(re.sub(r"[^\w#/+&-]+", " ", str(text).casefold()).split())


def lookup(table, header):
    """table: {field: [synonyms]} -> field for this header, or None."""
    key = norm(header)
    for field, words in table.items():
        if not field.startswith("_") and key in (norm(w) for w in words):
            return field
    return None


NOT_YET = re.compile(r"^\W*(?:planned|future|later release|not yet|pending|to follow|coming)\b", re.I)


def not_stated(text):
    """'-', TBD, n/a, blank, or a cell that only says the value is still to come ('Planned for v2')."""
    value = " ".join(str(text).split()).strip(" .").casefold()
    return (value == "" or value in (w.casefold() for w in config()["not_stated_values"]) or cues.is_placeholder(text)
            or bool(NOT_YET.match(value)))


DECISION_HEADERS = {"issue", "open issue", "question", "open question", "decision", "open decision", "decision needed"}
DECISION_HEADING = re.compile(r"\bopen\s+(?:issues?|questions?|decisions?|points?|items?)\b|\bdecisions\s+(?:to be made|needed|pending)\b", re.I)
SETTLED = {"closed", "resolved", "decided", "done", "agreed"}
SETTLED_NOTE = re.compile(r"(?<!to be )(?<!not )\b(?:decided|resolved)\s*:", re.I)
SECTION_NUMBER = re.compile(r"^\s*(?:[A-Z]?\d+(?:\.\d+)*[.)]?|[A-Z][.)])\s+")
CARD_AI_FIELDS = {"model_or_provider", "human_approval", "permitted_data", "permitted_actions", "prohibitions", "autonomy"}
GENERIC_NAMES = {"entry", "value", "detail", "details", "field", "item", "description", "attribute", "property", "overview", "summary", "purpose"}
DATA_TITLES = {"data", "data type", "data item", "record", "records", "record type", "information", "data set", "dataset", "data category", "entity"}
NAME_TITLES = {"name", "system", "party", "partner", "connection", "link", "service", "part", "element", "capability", "solution"}
FEATURE_ID = re.compile(r"(?:F|E|FEAT|EPIC)-?\d{1,3}", re.I)
FEATURE_NAME_HEADERS = {"feature", "feature name", "epic", "epic name", "name", "title", "capability"}


class Grid:
    """A table block as rows of cells; a cell is the list of its units (usually one)."""
    def __init__(self, ledger, block):
        self.block = block
        cells = {}
        for unit in ledger["units"]:
            if unit["block_id"] == block["id"] and unit.get("row") is not None:
                cells.setdefault((unit["row"], unit.get("column") or 0), []).append(unit)
        self.cells = cells
        self.rows = sorted({r for r, _ in cells})
        self.columns = sorted({c for _, c in cells})
        header_rows = block["metadata"].get("header_rows") or [self.rows[0]] if self.rows else []
        self.header = header_rows[0] if header_rows else None

    def text(self, row, column):
        return " ".join(u["text"] for u in self.cells.get((row, column), [])).strip()

    def units(self, row, column):
        return self.cells.get((row, column), [])


def cell_evidence(index, units):
    first, last = units[0], units[-1]
    return verify.evidence(index, first, first["start"], last["end"])


class Reader:
    def __init__(self, doc, index):
        self.doc, self.index = doc, index
        self.legend = legend_codes(doc.ledger)

    # -- claims -------------------------------------------------------------------------------------------------------------
    def mark(self, grid, row, field):
        self.doc.rule_fields.setdefault((grid.block["id"], row), set()).add(field)

    def missing(self, entity, field, grid, row, column, header):
        units = grid.units(row, column)
        if units:
            ev = cell_evidence(self.index, units)
            claim = ids.claim(None, "missing", evidence=[ev], extractor="rule", rule="table_cell_not_stated",
                              note=f"the '{header}' cell says '{ev['quote'].strip()}'")
        else:
            claim = ids.claim(None, "missing", extractor="rule", rule="table_cell_not_stated",
                              note=f"the '{header}' cell is blank in {grid.block['id']} row {row}")
        entity["claims"][field] = [c for c in entity["claims"].get(field, []) if c["status"] != "missing"] + [claim]

    def stated(self, entity, field, grid, row, column, value=None, rule=None):
        units = grid.units(row, column)
        ev = cell_evidence(self.index, units)
        if value is None:
            value = " ".join(ev["quote"].split())
        header = grid.text(grid.header, column) if grid.header is not None else ""
        claim = ids.stated(value, ev, "rule", note=f"from the '{header}' column" if header else None)
        entity["claims"][field] = [c for c in entity["claims"].get(field, []) if c["status"] not in ("missing",)]
        ids.add_claim(entity, field, claim)

    # -- requirement tables -------------------------------------------------------------------------------------------------
    def requirement_table(self, grid, headers):
        c = config()
        id_col = next((k for k, h in headers.items() if norm(h) in map(norm, c["id_headers"])), None)
        text_col = next((k for k, h in headers.items() if norm(h) in map(norm, c["requirement_text_headers"])), None)
        fields = {k: lookup(c["requirement_field_headers"], h) for k, h in headers.items()}
        fields = {k: f for k, f in fields.items() if f}
        if text_col is None and fields:
            text_col = next((k for k, h in headers.items() if norm(h) in map(norm, c["description_headers"])), None)
        if id_col is None or text_col is None:
            return False
        ids_found = [grid.text(r, id_col) for r in grid.rows if r != grid.header]
        if not ids_found or sum(bool(ID_PATTERN.fullmatch(i.strip())) for i in ids_found) < max(1, len(ids_found) // 2):
            return False
        for row in grid.rows:
            if row == grid.header or not grid.units(row, text_col) or not ID_PATTERN.fullmatch(grid.text(row, id_col).strip()):
                continue
            self.requirement_row(grid, row, id_col, text_col, fields, headers)
        self.skip(grid, keep=lambda row, column: column == text_col and row != grid.header, inventory=False)
        return True

    def skip(self, grid, keep, inventory=True):
        """Cells read by rules are not sent to the model again; `keep` cells still go to the facts pass, and to the inventory
        pass too when `inventory` is False (requirement sentences name entities that appear nowhere else)."""
        for (row, column), units in grid.cells.items():
            for unit in units:
                if inventory or not keep(row, column):
                    self.doc.skip_inventory.add(unit["id"])
                if not keep(row, column):
                    self.doc.skip_facts.add(unit["id"])

    def requirement_row(self, grid, row, id_col, text_col, fields, headers):
        doc, index = self.doc, self.index
        authored = grid.text(row, id_col).strip()
        text_units = grid.units(row, text_col)
        text = grid.text(row, text_col)
        entity = ids.new_entity(doc.application, "requirement", authored, authored_id=authored)
        entity = doc.entities.setdefault(entity["id"], entity)
        if not entity["sources"]:
            entity["sources"] = [doc.aid]
            doc.requirements.append(entity["id"])
        ev = cell_evidence(index, text_units)
        if "text" not in entity["claims"]:
            ids.add_claim(entity, "text", ids.stated(" ".join(ev["quote"].split()) if len(text_units) > 1 else text_units[0]["text"].strip(),
                                                     ev, "parser"))
        if "authored_id" not in entity["claims"]:
            ids.add_claim(entity, "authored_id", ids.stated(authored, cell_evidence(index, grid.units(row, id_col)), "rule"))
        unit = text_units[0]
        self.mark(grid, row, "requirement")
        priority = None
        for column, field in fields.items():
            cell = grid.text(row, column)
            if field == "modality":
                if not_stated(cell):
                    continue
                value, rule, extra = self.priority(cell)
                if value:
                    priority = (value, column, rule, extra)
            elif field == "kind":
                kind = lookup(config()["category_kinds"], cell) if cell else None
                if cell and not kind and "metric" in fields.values():
                    kind = "non_functional"          # an unknown category in a table of targets is a quality
                if kind:
                    entity["claims"]["kind"] = [ids.claim(kind, "inferred", evidence=[cell_evidence(index, grid.units(row, column))],
                                                          extractor="rule", rule="table_category_column",
                                                          inferred_from=[grid.units(row, column)[0]["id"]],
                                                          note=f"category '{cell}' maps to {kind}")]
            elif field == "metric":
                if not_stated(cell):
                    if "metric" not in entity["claims"]:
                        self.missing(entity, "metric", grid, row, column, headers[column])
                    continue
                found = cell_metric(cell, text)
                if found:
                    units = grid.units(row, column)
                    ev = cell_evidence(index, units)
                    entity["claims"]["metric"] = [ids.stated(found, ev, "rule", note=f"from the '{headers[column]}' column")]
        # modality: a priority cell beats the verb in the sentence; polarity from the sentence, else affirmative (it is a requirement)
        verb = cues.modality(text)
        if priority:
            value, column, rule, extra = priority
            cell_units = grid.units(row, column)
            ev = cell_evidence(index, cell_units)
            note = f"the sentence's verb '{verb[1]}' suggests {verb[0]}; the priority cell decides" if verb and verb[0] != value else None
            if rule == "priority_legend":
                claim = ids.claim(value, "inferred", evidence=[ev, extra["evidence"]], extractor="rule", rule="priority_legend",
                                  inferred_from=[cell_units[0]["id"], extra["evidence"]["unit_id"]], note=note)
            else:
                cue = ev["quote"].strip()
                claim = ids.stated(value, ev, "rule", basis={"cue": cue, "start": 0, "end": len(cue)},
                                   note=" ".join(filter(None, [f"from the '{headers[column]}' column", note])))
            entity["claims"]["modality"] = [claim]
        polarity = cues.polarity(text)
        if polarity:
            entity["claims"]["polarity"] = [ids.stated(polarity[0], verify.unit_evidence(index, unit, polarity[1]) or ev, "rule",
                                                       basis={"cue": polarity[1], "start": polarity[2], "end": polarity[3]})]
        elif priority:
            entity["claims"]["polarity"] = [ids.claim("affirmative", "inferred", evidence=[ev], extractor="rule",
                                                      rule="priority_cell_without_negation", inferred_from=[unit["id"]],
                                                      note="a prioritised requirement with no negation is affirmative")]
        elif "polarity" not in entity["claims"]:
            entity["claims"]["polarity"] = [ids.claim(None, "missing", extractor="rule", rule="no_modal_cue",
                                                      note=f"no modal word or priority found for {unit['id']}")]
        if not priority and "modality" not in entity["claims"]:
            if verb:
                entity["claims"]["modality"] = [ids.stated(verb[0], verify.unit_evidence(index, unit, verb[1]), "rule",
                                                           basis={"cue": verb[1], "start": verb[2], "end": verb[3]})]
            else:
                entity["claims"]["modality"] = [ids.claim(None, "missing", extractor="rule", rule="no_modal_cue",
                                                          note=f"no modal word (must, should, may) or priority found for {unit['id']}")]
        if "kind" not in entity["claims"]:
            by_id = roles.kind_from_id(entity.get("authored_id"), doc.ledger["artifact"].get("doc_type"))
            topic = cues.requirement_kind(text)
            if by_id and by_id[0] == "non_functional" and topic and topic[0] != "non_functional":
                by_id = None      # the topic names the kind within the non-functional family
            if by_id:
                ev_id = cell_evidence(index, grid.units(row, id_col))
                entity["claims"]["kind"] = [ids.claim(by_id[0], "inferred", evidence=[ev_id], extractor="rule",
                                                      rule="requirement_id_scheme", inferred_from=[ev_id["unit_id"]], note=by_id[1])]
        if "kind" not in entity["claims"]:
            cue = cues.requirement_kind(text)
            if cue:
                entity["claims"]["kind"] = [ids.stated(cue[0], verify.unit_evidence(index, unit, cue[1]), "rule",
                                                       basis={"cue": cue[1], "start": cue[2], "end": cue[3]})]
        if "metric" not in entity["claims"]:
            found = cues.metric(text)
            if found:
                entity["claims"]["metric"] = [ids.stated(found[0], verify.unit_evidence(index, unit, text[found[1]:found[2]]), "rule")]

    def priority(self, cell):
        key = norm(cell)
        if key in self.legend:
            return self.legend[key][0], "priority_legend", {"evidence": self.legend[key][1]}
        value = lookup(config()["priority_values"], cell)
        if value:
            return value, "priority_column", None
        first = norm(cell).split(" ")[0] if cell.strip() else ""      # "Must have (release 1)"
        value = lookup(config()["priority_values"], first) if len(first) > 1 else None
        return (value, "priority_column", None) if value else (None, None, None)

    # -- inventory tables ---------------------------------------------------------------------------------------------------
    def acceptance_table(self, grid, headers):
        """Given / When / Then columns: one acceptance criterion per row, identified by the first column."""
        named = {norm(h): k for k, h in headers.items()}
        if not all(word in named for word in ("given", "when", "then")):
            return False
        doc, index = self.doc, self.index
        first = grid.columns[0]
        parent = next((k for k, h in headers.items() if k != first and norm(h) in ("requirement", "requirement id", "verifies", "req id")), None)
        for row in grid.rows:
            parts = [grid.units(row, named[w]) for w in ("given", "when", "then")]
            if row == grid.header or not all(parts):
                continue
            authored = grid.text(row, first).strip()
            authored = authored if ID_PATTERN.fullmatch(authored) else None
            units = [u for part in parts for u in part]
            text = " ".join(f"{w} {grid.text(row, named[w.casefold()])}" for w in ("Given", "When", "Then"))
            entity = ids.new_entity(doc.application, "acceptance_criterion", authored or text, authored_id=authored)
            if entity["id"] in doc.entities:
                continue
            doc.entities[entity["id"]] = entity
            entity["sources"] = [doc.aid]
            ev = cell_evidence(index, units)
            ids.add_claim(entity, "text", ids.stated(" ".join(ev["quote"].split()), ev, "parser"))
            if parent is not None and grid.units(row, parent) and ID_PATTERN.fullmatch(grid.text(row, parent).strip()):
                ids.add_claim(entity, "verifies", ids.stated(grid.text(row, parent).strip(), cell_evidence(index, grid.units(row, parent)), "rule"))
        return True

    def decision_table(self, grid, headers, heading):
        """An open-issues or open-questions table: each row not marked closed is an open decision."""
        text_col = next((k for k, h in headers.items() if norm(h) in DECISION_HEADERS), None)
        if text_col is None or not DECISION_HEADING.search(" ".join(heading) if isinstance(heading, list) else str(heading)):
            return False
        doc, index = self.doc, self.index
        status_col = next((k for k, h in headers.items() if norm(h) in ("status", "state")), None)
        for row in grid.rows:
            units = grid.units(row, text_col)
            if row == grid.header or not units:
                continue
            text = " ".join(grid.text(row, text_col).split())
            status = grid.text(row, status_col).strip().casefold() if status_col is not None else ""
            if status in SETTLED or (status == "" and SETTLED_NOTE.search(text)):
                continue
            entity = ids.new_entity(doc.application, "open_decision", text, display_name=text[:60])
            if entity["id"] not in doc.entities:
                doc.entities[entity["id"]] = entity
                entity["sources"] = [doc.aid]
                ids.add_claim(entity, "text", ids.stated(text, cell_evidence(index, units), "rule"))
        return True

    def feature_table(self, grid, headers):
        """A table of features or epics with their IDs (F1, E2): each row is a feature."""
        doc, index = self.doc, self.index
        id_col = next((k for k in grid.columns if sum(1 for r in grid.rows if r != grid.header
                       and FEATURE_ID.fullmatch(grid.text(r, k).strip())) >= 2), None)
        if id_col is None:
            return False
        name_col = next((k for k, h in headers.items() if k != id_col and norm(h) in FEATURE_NAME_HEADERS), None)
        if name_col is None:
            return False
        for row in grid.rows:
            authored, units = grid.text(row, id_col).strip(), grid.units(row, name_col)
            if row == grid.header or not FEATURE_ID.fullmatch(authored) or not units:
                continue
            name = " ".join(grid.text(row, name_col).split())
            entity = ids.new_entity(doc.application, "feature", name, authored_id=authored)
            entity = doc.entities.setdefault(entity["id"], entity)
            if doc.aid not in entity["sources"]:
                entity["sources"].append(doc.aid)
            ids.add_claim(entity, "name", ids.stated(name, cell_evidence(index, units), "rule"))
            ids.add_claim(entity, "authored_id", ids.stated(authored, cell_evidence(index, grid.units(row, id_col)), "rule"))
        return True

    def inventory_table(self, grid, headers, heading):
        c = config()
        names = c["name_headers"]
        name_col, entity_type = None, None
        for column, header in headers.items():
            found = lookup({k: v for k, v in names.items() if not k.startswith("_")}, header)
            if found:
                name_col, entity_type = column, found
                break
            if norm(header) in map(norm, names["_by_heading"]):
                name_col, entity_type = column, heading_type(heading)
                if entity_type:
                    break
                name_col = None
        inferred = name_col is None or entity_type is None
        if inferred:
            name_col, entity_type = by_columns(grid, headers)
        if name_col is None or entity_type is None:
            return False
        columns = {k: lookup(c["field_headers"], h) for k, h in headers.items() if k != name_col}
        if entity_type == "data_entity":
            columns = {k: ("classification" if f == "data_classification" else
                           "stores" if norm(headers[k]) in ("stored in", "held in", "store", "system of record") else f) for k, f in columns.items()}
        id_col = next((k for k, h in headers.items() if norm(h) in map(norm, c["id_headers"])), None)
        for row in grid.rows:
            if row == grid.header or not grid.units(row, name_col):
                continue
            self.inventory_record(entity_type, grid, row, name_col, id_col, columns, headers,
                                  cell=lambda r, col: (grid.units(r, col), grid.text(r, col)))
        read = {k for k, f in columns.items() if f and (f in FIELDS.get(entity_type, ()) or f == "kind")} | ({id_col} - {None})
        if not inferred:          # a table known only by its columns is still shown to the model
            self.skip(grid, keep=lambda row, column: column not in read)          # names and unmapped columns still give context
        return True

    def card_table(self, grid):
        """A two-column field / entry table under a heading that names one thing: that thing's fields."""
        c = config()
        if len(grid.columns) != 2:
            return False
        left, right = grid.columns
        fields = {row: lookup(c["field_headers"], grid.text(row, left)) for row in grid.rows}
        path = grid.block.get("heading_path") or []
        if not path or sum(1 for f in fields.values() if f) < 3:
            return False
        name = SECTION_NUMBER.sub("", path[-1]).strip()
        parents = next((heading_type(h) for h in reversed(path[:-1]) if heading_type(h)), None)
        ai = any(f in CARD_AI_FIELDS for f in fields.values())
        if not name or len(name.split()) > 8 or norm(name) in GENERIC_NAMES or heading_type(name) or not (ai or parents):
            return False
        entity_type = "ai_component" if ai else parents
        heading_block = next((b for b in reversed(self.doc.ledger["blocks"][:grid.block["position"]]) if b["kind"] == "heading"), None)
        unit = next((u for u in self.doc.ledger["units"] if heading_block and u["block_id"] == heading_block["id"]), None)
        span = verify.locate_name(unit, name) if unit is not None else None
        if span is None:
            return False
        doc, index = self.doc, self.index
        written = index.blocks[unit["block_id"]]["original_text"][span[0]:span[1]]
        entity = retype(doc, ids.new_entity(doc.application, entity_type, written))
        ids.add_claim(entity, "name", ids.stated(written, verify.evidence(index, unit, *span), "rule", note="from the heading of its field table"))
        entity.setdefault("_name_unit", unit["id"])
        if doc.aid not in entity["sources"]:
            entity["sources"].append(doc.aid)
        allowed, read = FIELDS.get(entity_type, ()), set()
        for row, field in fields.items():
            units, text = grid.units(row, right), grid.text(row, right)
            if field == "kind" and entity_type == "ai_component" and units:
                cue = cues.ai_kind(text)
                if cue:
                    ev = verify.unit_evidence(index, units[0], cue[1])
                    if ev:
                        entity["claims"]["kind"] = [ids.stated(cue[0], ev, "rule", basis={"cue": cue[1], "start": cue[2], "end": cue[3]})]
                        read.add(row)
                continue
            if field not in allowed:
                continue
            if not units or not_stated(text):
                self.missing(entity, field, grid, row, right, grid.text(row, left))
            else:
                self.stated(entity, field, grid, row, right)
            self.mark(grid, row, field)
            read.add(row)
        self.skip(grid, keep=lambda row, column: row not in read)
        return True

    def transposed_table(self, grid, heading):
        """Field names down the first column, one entity per further column."""
        c = config()
        first_col = grid.columns[0]
        labels = {row: grid.text(row, first_col) for row in grid.rows}
        names = c["name_headers"]
        name_row, entity_type = None, None
        for row, label in labels.items():
            found = lookup({k: v for k, v in names.items() if not k.startswith("_")}, label)
            if found:
                name_row, entity_type = row, found
                break
            if norm(label) in map(norm, names["_by_heading"]) and heading_type(heading):
                name_row, entity_type = row, heading_type(heading)
                break
        if name_row is None:
            # A register with one column per entity: the header row holds the names, the first column the field names
            # ("Field | Agent A | Agent B"). Its type comes from the heading, or from a kind row naming AI kinds.
            mapped = {row: lookup(c["field_headers"], label) for row, label in labels.items() if row != grid.header}
            corner = norm(labels.get(grid.header, ""))
            if sum(1 for f in mapped.values() if f) >= 2 and corner in map(norm, c.get("register_corner_labels", [])):
                kind_row = next((row for row, f in mapped.items() if f == "kind"), None)
                kinds = [cues.ai_kind(grid.text(kind_row, col)) for col in grid.columns[1:]] if kind_row is not None else []
                entity_type = heading_type(heading) or ("ai_component" if kinds and sum(1 for k in kinds if k) * 2 > len(kinds) else None)
                name_row = grid.header if entity_type else None
        fields = {row: lookup(c["field_headers"], label) for row, label in labels.items() if row != name_row}
        if sum(1 for f in fields.values() if f and f in FIELDS.get(entity_type or "", ())) < 2 or name_row is None:
            return False
        id_row = next((r for r, l in labels.items() if norm(l) in map(norm, c["id_headers"])), None)
        for column in grid.columns[1:]:
            if not grid.units(name_row, column):
                continue
            # read column-wise: swap row and column for the record helper
            self.inventory_record(entity_type, grid, column, name_row, id_row, fields, labels, transposed=True)
        read = {r for r, f in fields.items() if f and (f in FIELDS.get(entity_type, ()) or f == "kind")} | ({id_row} - {None})
        self.skip(grid, keep=lambda row, column: row not in read)
        return True

    def inventory_record(self, entity_type, grid, key, name_at, id_at, columns, headers, cell=None, transposed=False):
        doc, index = self.doc, self.index

        def at(position):
            row, column = (position, key) if transposed else (key, position)
            return grid.units(row, column), grid.text(row, column), row, column
        name_units, name_text, nrow, ncol = at(name_at)
        if not_stated(name_text) or len(name_units) != 1:
            return
        unit = name_units[0]
        from .passes import TRAILING_ACRONYM
        written, acronym = name_text.strip(), None
        trailing = TRAILING_ACRONYM.match(written)
        if trailing:
            written, acronym = trailing["full"].strip(), trailing["short"]
        span = verify.locate_name(unit, written)
        if span is None:
            return
        name = index.blocks[unit["block_id"]]["original_text"][span[0]:span[1]]
        entity = retype(doc, ids.new_entity(doc.application, entity_type, name))
        named = ids.add_claim(entity, "name", ids.stated(name, verify.evidence(index, unit, *span), "rule", note="from an inventory table"))
        named.setdefault("note", "from an inventory table")      # the model may have proposed the same span first
        entity.setdefault("_name_unit", unit["id"])
        if not entity["sources"]:
            entity["sources"] = [doc.aid]
        if acronym and acronym not in entity["aliases"]:
            entity["aliases"] = sorted(set(entity["aliases"]) | {acronym})
        row_key = nrow if not transposed else None
        if id_at is not None:
            id_units, id_text, _, _ = at(id_at)
            if id_units and ID_PATTERN.fullmatch(id_text.strip()) and not entity.get("authored_id"):
                entity["authored_id"] = id_text.strip()
                ids.add_claim(entity, "authored_id", ids.stated(id_text.strip(), cell_evidence(index, id_units), "rule"))
        allowed = FIELDS.get(entity_type, ())
        for position, field in columns.items():
            if not field or position == id_at:
                continue
            units, text, row, column = at(position)
            header = headers.get(position, "")
            if field == "kind":
                if entity_type == "ai_component" and units and not not_stated(text):
                    cue = cues.ai_kind(text)
                    if cue:
                        ev = verify.unit_evidence(index, units[0], cue[1])
                        if ev:
                            entity["claims"]["kind"] = [ids.stated(cue[0], ev, "rule", basis={"cue": cue[1], "start": cue[2], "end": cue[3]})]
                continue
            if field not in allowed:
                continue
            if not units or not_stated(text):
                self.missing(entity, field, grid, row, column, header)
            else:
                self.stated(entity, field, grid, row, column)
            if row_key is not None:
                self.mark(grid, row_key, field)
        if row_key is not None:
            self.mark(grid, row_key, "name")


def by_columns(grid, headers):
    """A table whose name column has an unfamiliar title says what it lists through its other columns."""
    c = config()
    columns = [k for k in grid.columns if k in headers]
    if len(columns) < 3:
        return None, None
    name_col, title = columns[0], norm(headers[columns[0]])
    fields = {k: lookup(c["field_headers"], headers[k]) for k in columns[1:]}
    found = set(fields.values())
    if title in DATA_TITLES and found & {"data_classification", "retention"}:
        return name_col, "data_entity"
    if title in NAME_TITLES and found & {"protocol", "authentication"}:
        return name_col, "integration"
    kinds = next((k for k, f in fields.items() if f == "kind"), None)
    if title in NAME_TITLES and kinds is not None and "model_or_provider" in found:
        values = [cues.ai_kind(grid.text(r, kinds)) for r in grid.rows if r != grid.header]
        if values and sum(1 for v in values if v) * 2 > len(values):
            return name_col, "ai_component"
    return None, None


def heading_type(heading):
    words = norm(heading)
    for entity_type, cues_ in config()["heading_types"]:
        if any(norm(c) in words for c in cues_):
            return entity_type
    return None


def retype(doc, entity):
    """One name, one type: a table states the type, so an entity the model typed differently in this document is moved here."""
    if entity["id"] in doc.entities:
        return doc.entities[entity["id"]]
    key = ids.normalise(entity["name"])
    for other in list(doc.entities.values()):
        if other["type"] in FIELDS and other["type"] != entity["type"] and ids.normalise(other["name"]) == key:
            del doc.entities[other["id"]]
            for field, claims in other["claims"].items():
                if field == "name" or field in FIELDS.get(entity["type"], ()) or field in ("authored_id",):
                    for claim in claims:
                        ids.add_claim(entity, field, claim)
            entity["aliases"] = sorted(set(entity["aliases"]) | set(other["aliases"]))
            entity["authored_id"] = entity.get("authored_id") or other.get("authored_id")
            entity["_name_unit"] = other.get("_name_unit")
            entity["sources"] = other["sources"]
            for ref, eid in doc.refs.items():
                if eid == other["id"]:
                    doc.refs[ref] = entity["id"]
            break
    doc.entities[entity["id"]] = entity
    return entity


LEGEND = re.compile(r"(?<![\w-])(?P<code>[A-Z]{1,3}\d{0,2})\s*(?:=|:|means|is|–|—|-)\s*(?P<word>[A-Za-z][A-Za-z -]{2,20}?)(?=\s*(?:[,;.)]|$|\band\b))")


def priority_of(label):
    """'Essential' or 'P1' written in front of a statement -> must / should / may, as the same word in a priority cell."""
    words = norm(label)
    return lookup(config()["priority_values"], words) or (lookup(config()["priority_values"], words.split(" ")[0]) if words.endswith(("priority", "have")) else None)


def legend_codes(ledger):
    """Codes a document defines for priorities ('P1 = mandatory, P2 = desirable'): code -> (modality, evidence)."""
    words = config()["legend_words"]
    found = {}
    index = None
    for unit in ledger["units"]:
        if unit.get("row") is not None:
            continue
        for match in LEGEND.finditer(unit["text"]):
            value = lookup(words, match["word"].strip())
            if value:
                if index is None:
                    index = verify.Index([ledger])
                start = unit["start"] + match.start()
                found.setdefault(norm(match["code"]), (value, verify.evidence(index, unit, start, unit["start"] + match.end())))
    return found


NUMBER = re.compile(r"(?P<op>under|below|less than|within|no more than|at most|up to|at least|above|over|more than|greater than|"
                    r"minimum of|maximum of|min|max|<=|>=|<|>|≥|≤)?\s*(?<![A-Za-z\d.])(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>ms|milliseconds?|seconds?|secs?|s|"
                    r"minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|%|percent|rps|requests per second|mb|gb)?(?![\w.])", re.I)
UNIT_WORD = {"second": "s", "seconds": "s", "sec": "s", "secs": "s", "s": "s", "millisecond": "ms", "milliseconds": "ms", "ms": "ms",
             "percent": "%", "%": "%", "minute": "minutes", "min": "minutes", "mins": "minutes", "hour": "hours", "hr": "hours",
             "hrs": "hours"}
MORE_OPS = {"up to": "<=", "minimum of": ">=", "maximum of": "<=", "min": ">=", "max": "<="}


def cell_metric(cell, sentence=""):
    """A target cell ('p95 under 2 seconds', '99.9%', 'at least 0.8') -> {name, operator, value, unit}."""
    match = NUMBER.search(cell)
    if not match:
        return None
    unit = (match["unit"] or "").lower()
    unit = UNIT_WORD.get(unit, unit)
    op_word = (match["op"] or "").lower()
    operator = cues.OPERATORS.get(op_word) or MORE_OPS.get(op_word)
    named = cues.METRIC_NAME.search(cell) or cues.METRIC_NAME.search(sentence)
    name = " ".join(named[0].lower().split()) if named else ""
    name = "availability" if name.startswith("availab") else name
    if name and name != "availability":
        name = cues.percentile_label(cell, name) if re.search(r"\bp\d{2}\b|percentile", cell, re.I) and not name.startswith("p9") else name
    if operator is None:
        operator = ">=" if (name == "availability" or unit == "%") else "="
    recovery = re.search(r"\bR[PT]O\b", cell)
    name = name or (recovery[0].lower() if recovery else "")
    return cues.bounded_by({"name": name or "target", "operator": operator, "value": match["value"].replace(",", ""), "unit": unit}, cell)


CRITERION = re.compile(r"(?m)^\s*(?P<id>AC-?\d{1,4}(?:[-.]\d{1,4})*)\b[:.\-\s]*(?P<text>Given\b[^\n]*?\bwhen\b[^\n]*?\bthen\b[^\n]*)", re.I)


def cell_criteria(doc, index):
    """Acceptance criteria written inside a table cell, each on its own line with its ID; they verify the row's ID."""
    rows = {}
    for unit in doc.ledger["units"]:
        if unit.get("row") is not None:
            rows.setdefault((unit["block_id"], unit["row"]), []).append(unit)
    for cells in rows.values():
        first = next((u for u in cells if u.get("column") == 0), None)
        parent = first["text"].strip() if first is not None and ID_PATTERN.fullmatch(first["text"].strip()) else None
        for unit in cells:
            for match in CRITERION.finditer(unit["text"]):
                entity = ids.new_entity(doc.application, "acceptance_criterion", match["id"], authored_id=match["id"])
                if entity["id"] in doc.entities or unit["id"] not in index.units:
                    continue
                doc.entities[entity["id"]] = entity
                entity["sources"] = [doc.aid]
                text = " ".join(match["text"].split())
                ids.add_claim(entity, "text", ids.stated(text, verify.unit_evidence(index, unit, match["text"].strip()), "parser"))
                if parent and parent != match["id"]:
                    ids.add_claim(entity, "verifies", ids.stated(parent, verify.unit_evidence(index, first), "rule"))


def read(doc, index):
    """Read every table of the document. Returns the number of tables read by rules."""
    cell_criteria(doc, index)
    reader = Reader(doc, index)
    heading, done, previous = "", 0, None
    for block in doc.ledger["blocks"]:
        if block["kind"] == "heading":
            heading = block["original_text"]
            continue
        if block["kind"] != "table":
            continue
        grid = Grid(doc.ledger, block)
        if grid.header is None or not grid.rows:
            continue
        first = grid.text(grid.header, grid.columns[0])
        if previous and ID_PATTERN.fullmatch(first.strip()) and len(grid.columns) == len(previous):
            # a table continued on the next page: its first row is data, its header is the previous table's
            headers, grid.header = dict(zip(grid.columns, previous.values())), None
            block["metadata"]["continues_table"] = True
        elif len(grid.rows) < 2:
            continue
        else:
            headers = {column: grid.text(grid.header, column) for column in grid.columns}
        previous = headers
        if reader.acceptance_table(grid, headers) or reader.requirement_table(grid, headers) or reader.decision_table(grid, headers, heading) \
                or reader.feature_table(grid, headers) or reader.inventory_table(grid, headers, heading) \
                or reader.card_table(grid) or reader.transposed_table(grid, heading):
            done += 1
            doc.rule_tables.add(block["id"])
    return done
