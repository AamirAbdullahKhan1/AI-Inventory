"""Fields a thing inherits when it does not state its own.

- A tool inherits the owner and the human approval of the agent that uses it (an `invokes_tool` relationship), unless the
  tool states its own. With several agents, it inherits only a value they all share.
- An entry of a register (an AI or integration table) inherits the owner stated for the whole register, in the text of
  the same section ("All models in this register are owned by X", "Register owner: X").

An inherited value is `inferred`: it closes the gap, but is marked for review, with its rule, the reason, and the evidence of
the parent's value."""
import re

from ..core import ids
from ..extract import cues, verify

FROM_AGENT = ("owner", "human_approval")
REGISTER_OWNER = re.compile(r"\b(?:register|inventory|catalogue|catalog|table|list|all (?:models|agents|tools|components|ai components|"
                            r"integrations|interfaces|entries|items))\b[^.]{0,80}?\b(?:owned by|maintained by|owner\s*(?:is|:))\s+"
                            r"(?:the\s+)?(?P<v>[A-Z][\w&-]*(?:\s+[A-Z][\w&-]*){0,4})", re.I)


def stated(entity, field):
    return [c for c in entity["claims"].get(field, []) if c["status"] in ("stated", "inferred") and not cues.is_placeholder(c["value"])]


def has_own(entity, field):
    return any(c["status"] == "stated" for c in stated(entity, field))


def give(entity, field, value, rule, reason, evidence, sources):
    claim = ids.claim(value, "inferred", evidence=list(evidence), extractor="rule", rule=rule, inferred_from=sources, note=reason)
    entity["claims"][field] = [c for c in entity["claims"].get(field, []) if c["status"] != "missing"] + [claim]


def from_agents(entities, relationships):
    users = {}
    for rel in relationships.values():
        if rel["relation"] == "invokes_tool" and rel["from"] in entities and rel["to"] in entities:
            users.setdefault(rel["to"], set()).add(rel["from"])
    done = 0
    for tool_id, agent_ids in users.items():
        tool = entities[tool_id]
        kinds = {c["value"] for c in tool["claims"].get("kind", []) if c.get("value")}
        server = "server" in tool["name"].casefold() or ("mcp_server" in kinds and "tool" not in kinds)
        if tool["type"] != "ai_component" or server or (kinds and "tool" not in kinds):
            continue          # only tools inherit: a server, guardrail or model an agent calls keeps its own gaps
        for field in FROM_AGENT:
            if stated(tool, field):
                continue
            values = {}
            for agent_id in sorted(agent_ids):
                for claim in stated(entities[agent_id], field)[:1]:
                    values.setdefault(verify.squash(str(claim["value"])), []).append((entities[agent_id], claim))
            if len(values) != 1 or len(next(iter(values.values()))) != len(agent_ids):
                continue                         # agents disagree, or one states nothing: nothing to inherit
            parents = next(iter(values.values()))
            agent, claim = parents[0]
            give(tool, field, claim["value"], "inherited_from_agent",
                 f"inherited from {', '.join(a['name'] for a, _ in parents)}, which uses this tool; the tool states no {field.replace('_', ' ')}",
                 claim["evidence"][:1], [p["unit_id"] for p in claim["evidence"][:1] if p.get("unit_id")] or [agent["id"]])
            done += 1
    return done


def from_registers(entities, index):
    """Entries whose name was read from a table inherit an owner stated for the table in the text of its section."""
    by_block = {}
    for entity in entities.values():
        if entity["type"] not in ("ai_component", "integration"):
            continue
        for claim in entity["claims"].get("name", []):
            point = claim["evidence"][0] if claim["evidence"] else {}
            unit = index.units.get(point.get("unit_id"))
            if unit is not None and unit.get("row") is not None:
                by_block.setdefault(unit["block_id"], []).append(entity)
                break
    done = 0
    for block_id, members in by_block.items():
        block = index.blocks[block_id]
        section = block.get("heading_path") or []
        artifact = index.artifact_of(index.units and next(u["id"] for u in index.units.values() if u["block_id"] == block_id))
        found = None
        for unit in index.units.values():
            if unit.get("row") is not None or unit["block_id"] == block_id:
                continue
            if (index.blocks[unit["block_id"]].get("heading_path") or []) != section or index.artifact_of(unit["id"]) != artifact:
                continue
            match = REGISTER_OWNER.search(unit["text"])
            if match and not any(verify.locate_name(unit, m["name"]) for m in members):
                found = (unit, match)
                break
        if not found:
            continue
        unit, match = found
        point = verify.evidence(index, unit, unit["start"] + match.start(), unit["start"] + match.end())
        for entity in members:
            if stated(entity, "owner"):
                continue
            give(entity, "owner", match["v"], "inherited_from_register",
                 "inherited from the owner stated for the whole register it is listed in", [point], [unit["id"]])
            done += 1
    return done


def apply(entities, relationships, index):
    """Mutates entities. Returns notes."""
    registers = from_registers(entities, index)
    agents = from_agents(entities, relationships)
    return [f"inherited: {registers} owner(s) from registers, {agents} field(s) of tools from their agents"]
