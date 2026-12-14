"""Reads an OpenAPI or AsyncAPI specification by rule: the service, its operations, how each is authenticated, the
transport, and the data its schemas carry. Every fact cites the line that states it. No model call."""
import re

from ..core import ids
from ..ledger import yamlread
from . import verify

METHODS = ("get", "put", "post", "delete", "patch", "options", "head", "trace", "publish", "subscribe")
PERSONAL = re.compile(r"e-?mail|phone|mobile|address|(?:first|last|full|customer|patient|user)_?name|birth|dob|passport|"
                      r"national_?id|ssn|card_?(?:number|no)|iban|account_?number|salary|diagnosis|health", re.I)


def scheme_words(scheme):
    kind, in_scheme = str(scheme.get("type", "")).lower(), str(scheme.get("scheme", "")).lower()
    if kind == "oauth2":
        flows = scheme.get("flows") or ({scheme["flow"]: None} if scheme.get("flow") else {})
        names = {"clientcredentials": "client credentials", "application": "client credentials",
                 "authorizationcode": "authorization code", "accesscode": "authorization code"}
        said = sorted({names[f.lower()] for f in flows if f.lower() in names})
        return "OAuth 2.0" + (f" {said[0]}" if len(said) == 1 else "")
    if kind == "http":
        return {"basic": "basic authentication", "bearer": "bearer token" + (f" ({scheme['bearerFormat']})" if scheme.get("bearerFormat") else "")}.get(in_scheme, in_scheme)
    return {"apikey": "API key", "httpapikey": "API key", "openidconnect": "OpenID Connect", "mutualtls": "mutual TLS",
            "x509": "mutual TLS", "userpassword": "user name and password"}.get(kind, kind or "unnamed scheme")


def references(node):
    """(holder, key, schema name) of every $ref to a schema inside an operation."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str) and ("/schemas/" in value or "/definitions/" in value):
                yield node, key, value.rsplit("/", 1)[-1]
            else:
                yield from references(value)
    elif isinstance(node, list):
        for value in node:
            yield from references(value)


class Reader:
    rule = "api_specification"

    def __init__(self, doc, index, tree):
        self.doc, self.index, self.tree = doc, index, tree
        self.units = {u["line"]: u for u in doc.ledger["units"]}

    def cite(self, node, key):
        unit = self.units.get(node.lines[key])
        return verify.unit_evidence(self.index, unit) if unit else None

    def entity(self, kind, name, evidence):
        entity = ids.new_entity(self.doc.application, kind, name)
        found = self.doc.entities.setdefault(entity["id"], entity)
        if found is entity:
            found["sources"] = [self.doc.aid]
            ids.add_claim(found, "name", ids.claim(name, "inferred", evidence=[evidence], extractor="parser",
                                                   rule=self.rule, inferred_from=[evidence["unit_id"]]))
        return found

    def fact(self, entity, field, value, evidence, stated=False):
        if stated and verify.value_in_quote(value, evidence["quote"]):
            ids.add_claim(entity, field, ids.stated(value, evidence, "parser"))
        else:
            ids.add_claim(entity, field, ids.claim(value, "inferred", evidence=[evidence], extractor="parser",
                                                   rule=self.rule, inferred_from=[evidence["unit_id"]]))

    def read(self):
        tree = self.tree
        info = tree.get("info") or {}
        service = None
        if info.get("title"):
            service = self.entity("component", info["title"], self.cite(info, "title"))
            self.doc.service_id = service["id"]
        components = tree.get("components") or {}
        schemes = components.get("securitySchemes") or tree.get("securityDefinitions") or {}
        transport = self.transport()
        for path, item in (tree.get("paths") or tree.get("channels") or {}).items():
            holder = tree.get("paths") if tree.get("paths") is not None else tree.get("channels")
            for method, operation in (item or {}).items():
                if method.lower() not in METHODS or not isinstance(operation, dict):
                    continue
                line = self.cite(item, method)
                api = self.entity("api", f"{method.upper()} {path}", line)
                self.fact(api, "method", method, line, stated=True)
                self.fact(api, "path", path, self.cite(holder, path), stated=True)
                if operation.get("summary"):
                    self.fact(api, "purpose", operation["summary"], self.cite(operation, "summary"), stated=True)
                if service:
                    self.fact(api, "served_by", service["name"], line)
                if transport:
                    self.fact(api, "protocol", transport[0], transport[1])
                self.security(api, operation, tree, schemes, line)
                for node, key, name in references(operation):
                    if evidence := self.cite(node, key):
                        self.fact(api, "carries", name, evidence, stated=True)
        for name, scheme in schemes.items():
            if service and isinstance(scheme, dict):
                self.fact(service, "authentication", scheme_words(scheme), self.cite(schemes, name))
        if service and transport:
            self.fact(service, "protocol", transport[0], transport[1])
        self.schemas(components.get("schemas") or tree.get("definitions") or {})

    def transport(self):
        servers = self.tree.get("servers")
        if isinstance(servers, list):
            for number, server in enumerate(servers):
                url = str((server or {}).get("url", ""))
                if url.startswith(("https://", "wss://", "http://", "ws://")):
                    scheme = url.split(":", 1)[0]
                    words = {"https": "REST over HTTPS", "http": "REST over HTTP", "wss": "WebSocket over TLS", "ws": "WebSocket"}[scheme]
                    return words, self.cite(server, "url")
        if isinstance(servers, dict):                        # AsyncAPI
            for server in servers.values():
                if isinstance(server, dict) and server.get("protocol"):
                    return str(server["protocol"]).upper(), self.cite(server, "protocol")
        return None

    def security(self, api, operation, tree, schemes, line):
        holder = operation if "security" in operation else tree
        needed = holder.get("security")
        if needed is None:
            ids.add_claim(api, "authentication", ids.missing("the specification states no security for this operation"))
            return
        evidence = self.cite(holder, "security")
        names = [n for requirement in needed if isinstance(requirement, dict) for n in requirement]
        if not names:
            self.fact(api, "authentication", "none (the specification sets no security)", evidence)
        for name in names:
            self.fact(api, "authentication", scheme_words(schemes.get(name) or {"type": name}), evidence)

    def schemas(self, schemas):
        for name, schema in schemas.items():
            if not isinstance(schema, dict) or not schema.get("properties"):
                continue
            entity = self.entity("data_entity", name, self.cite(schemas, name))
            properties = schema["properties"]
            for field in properties:
                self.fact(entity, "attributes", field, self.cite(properties, field), stated=True)
            stated = schema.get("x-data-classification") or schema.get("x-classification")
            personal = [f for f in properties if PERSONAL.search(f)]
            if stated:
                key = "x-data-classification" if "x-data-classification" in schema else "x-classification"
                self.fact(entity, "classification", stated, self.cite(schema, key), stated=True)
            elif personal:
                self.fact(entity, "classification", "personal data", self.cite(properties, personal[0]))


def numbered(doc):
    """The file's text rebuilt line by line from the ledger, and each unit told its line."""
    lines = [b["metadata"]["line"] for b in doc.ledger["blocks"]]
    whole = [""] * (max(lines, default=0) + 1)
    for block in doc.ledger["blocks"]:
        whole[block["metadata"]["line"]] = block["original_text"]
    for unit, block in zip(doc.ledger["units"], doc.ledger["blocks"]):
        unit["line"] = block["metadata"]["line"]
    return "\n".join(whole[1:])


def read(doc, index):
    """Fills doc.entities from the specification."""
    Reader(doc, index, yamlread.parse(numbered(doc))).read()


def attach(entities, services):
    """A specification's title, or an infrastructure resource's name, may name a part the documents already describe: its
    facts go there, not into a second entry. Returns (notes, {dropped id: kept id})."""
    notes, moved = [], {}
    named = {}
    for key, entity in entities.items():
        if entity["type"] in ("component", "ai_component", "data_store", "integration") and key not in services:
            for name in [entity["name"]] + list(entity.get("aliases") or []):
                named.setdefault(ids.normalise(name), entity)
    for key, spec in [(k, entities[k]) for k in services if k in entities]:
        bases = [ids.normalise(n) for n in [spec["name"]] + list(spec.get("aliases") or [])]
        bases += [re.sub(r"\s*\bapi\b\s*$", "", base).strip() for base in bases]
        target = next((named[base] for base in bases if base in named), None)
        if target is None or target is spec:
            continue
        for field, claims in spec["claims"].items():
            if field != "name" and (field in ("authentication", "protocol") and target["type"] == "integration" or field not in ("authentication", "protocol")):
                for claim in claims:
                    ids.add_claim(target, field, claim)
        target["sources"] = sorted(set(target["sources"]) | set(spec["sources"]))
        for api in entities.values():
            for claim in api["claims"].get("served_by", []) if api["type"] == "api" else []:
                if claim["value"] == spec["name"]:
                    claim["value"] = target["name"]
        del entities[key]
        moved[key] = target["id"]
        notes.append(f"'{spec['name']}', read from a file, is {target['name']}: its facts are recorded there")
    return notes, moved
