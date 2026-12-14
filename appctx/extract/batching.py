"""Compact requests: sections of several small documents share one call. Each reply item goes back to the document whose
unit it cites, so evidence and rejections stay with that document."""
from ..core import ids
from . import passes
from .prompts import expand_facts, expand_inventory, facts_request, inventory_request
from .sections import Section

PACK_CHARS = 12000          # about 3,000 tokens of document text


def packs(pairs, limit=PACK_CHARS):
    """[(doc, section)] -> lists whose section texts together stay within the limit, in the given order."""
    out, size = [], 0
    for doc, section in pairs:
        if not out or size + len(section.text) > limit:
            out.append([])
            size = 0
        out[-1].append((doc, section))
        size += len(section.text)
    return out


def joined(number, members):
    entries, settled = [], set()
    for doc, section in members:
        name = doc.ledger["artifact"]["filename"]
        first, *rest = section.entries
        entries += [(first[0], [name] + list(first[1] or ()), first[2])] + rest
        settled |= section.settled
    whole = Section(number, "*", "several documents", entries).render()
    whole.settled = settled
    return whole


class Shared:
    """Stands for the pack's documents when a request fails: the failure is recorded on each of them."""
    def __init__(self, members):
        self.failed_sections = self
        self.members = members

    def append(self, failure):
        for doc in {id(d): d for d, _ in self.members}.values():
            mine = [u["id"] for u in doc.ledger["units"] if u["id"] in set(failure["units"])]
            if mine:
                doc.failed_sections.append(dict(failure, units=mine))


def owners(members):
    """unit id -> (document, its reference in that document's own section)"""
    return {unit["id"]: (doc, ref) for doc, section in members for ref, unit in section.unit_map.items()}


def route(whole, members, items, deliver):
    mine, found = owners(members), {}
    for item in items:
        unit = whole.resolve(item.get("unit"))
        doc, ref = mine[unit["id"]] if unit else (members[0][0], None)
        found.setdefault((id(doc), ref is None), (doc, []))[1].append(dict(item, unit=ref) if ref else item)
    for doc, rows in found.values():
        deliver(doc, rows)


def inventory(gateway, index, pairs):
    for number, members in enumerate(packs(pairs)):
        whole = joined(number, members)
        parts = {(id(d), u["id"]): s for d, s in members for u in s.units}

        def handle(section, data, members=members, parts=parts):
            def deliver(doc, rows):
                for part in {id(s): s for d, s in members if d is doc}.values():
                    refs = set(part.unit_map)
                    here = [r for r in rows if r.get("unit") in refs or r.get("unit") is None]
                    passes.inventory_handler(doc, index)(part, {"entities": here})
                    rows = [r for r in rows if r not in here]
            route(section, members, data["entities"], deliver)
        passes.run_sections(gateway, [whole], inventory_request, handle, Shared(members), expand_inventory)


def fields(gateway, index, pairs):
    memory = {}
    for number, members in enumerate(packs(pairs)):
        whole = joined(number, members)
        table = {}                                        # entity id -> entity, over the pack's documents
        for doc, _ in members:
            for _, entity in doc.entity_list():
                table.setdefault(entity["id"], entity)
        refs = {f"E{n}": entity for n, entity in enumerate(table.values(), 1)}

        def handle(section, data, members=members, refs=refs):
            def deliver(doc, rows):
                local = {eid: ref for ref, eid in doc.refs.items()}
                for row in rows:
                    entity = refs.get(row.get("entity") or "")
                    if entity is None:
                        continue
                    if entity["id"] not in local:      # named in another document of the pack: this one states a fact about it
                        shell = ids.new_entity(doc.application, entity["type"], entity["name"])
                        shell.update(id=entity["id"], sources=[doc.aid], aliases=list(entity.get("aliases") or []))
                        doc.entities[entity["id"]] = shell
                        local[entity["id"]] = f"E{len(doc.refs) + 1}"
                        doc.refs[local[entity["id"]]] = entity["id"]
                    row["entity"] = local[entity["id"]]
                part = next(s for d, s in members if d is doc and (not rows or rows[0]["unit"] is None or rows[0]["unit"] in s.unit_map))
                passes.fields_handler(doc, index, memory.setdefault(id(doc), {"id": None}))(part, {"items": rows})
            by_part = {}
            for item in data["items"]:
                unit = section.resolve(item.get("unit"))
                by_part.setdefault(next((i for i, (_, s) in enumerate(members) if unit and unit in s.units), 0), []).append(item)
            for i in sorted(by_part):
                route(section, members, by_part[i], deliver)
        passes.run_sections(gateway, [whole], lambda s, refs=refs: facts_request(s, list(refs.items())), handle, Shared(members),
                            expand_facts)
    for doc in {id(d): d for d, _ in pairs}.values():
        passes.finish(doc, index)
