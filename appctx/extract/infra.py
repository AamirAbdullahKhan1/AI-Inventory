"""Reads infrastructure files (Terraform plan or state JSON, ARM templates, Kubernetes manifests) and software bills of
materials (CycloneDX, SPDX) by rule. No model call. Every fact cites the line that states it; a resource type that is
not in config/infrastructure.json is counted and left alone."""
import json
import re
from pathlib import Path

from .apispec import Reader as Base

CONFIG = json.loads((Path(__file__).resolve().parents[2] / "config" / "infrastructure.json").read_text(encoding="utf-8"))
NAME_TAGS = ("component", "application-component", "service", "name", "Name", "Component", "Service")
ROLE_WRITES = re.compile(r"contributor|writer|sender|owner|publisher", re.I)


def detect(trees):
    """The kind of code-readable file a list of parsed documents is, else None."""
    first = trees[0] if trees else None
    if not isinstance(first, dict):
        return None
    if first.get("bomFormat") == "CycloneDX":
        return "cyclonedx"
    if "spdxVersion" in first:
        return "spdx"
    if "terraform_version" in first and any(k in first for k in ("planned_values", "resource_changes", "values")):
        return "terraform"
    resources = first.get("resources")
    if isinstance(resources, list) and ("deploymentTemplate" in str(first.get("$schema", "")) or
                                        any(isinstance(r, dict) and str(r.get("type", "")).startswith("Microsoft.") for r in resources)):
        return "arm"
    if all(isinstance(d, dict) and "apiVersion" in d and "kind" in d for d in trees):
        return "kubernetes"
    return None


def tls(value):
    return f"TLS {str(value).upper().replace('TLS', '').replace('_', '.').strip('. ')} or later"


class Reader(Base):
    rule = "infrastructure_file"

    def __init__(self, doc, index, tree):
        super().__init__(doc, index, tree)
        self.unmapped = {}

    def part(self, kind, name, evidence, alias=None, technology=None):
        entity = self.entity(kind, str(name), evidence)
        if alias and str(alias) != str(name) and str(alias) not in entity["aliases"]:
            entity["aliases"].append(str(alias))
        if technology:
            self.fact(entity, "technology", technology, evidence)
        if kind == "ai_component":
            self.fact(entity, "kind", "model_integration", evidence)
        self.doc.code_entities.add(entity["id"])
        return entity

    def link(self, source, relation, target, evidence, **extra):
        if evidence and source["id"] != target["id"]:
            self.doc.links.append((source["id"], relation, target["id"], evidence, extra))

    def said(self, entity, field, node, key, words=None):
        """A fact from node[key]: stated when the file's own word is the value, else inferred from that line."""
        line = self.cite(node, key)
        if line:
            self.fact(entity, field, words or str(node[key]), line, stated=words is None)


# ---- Terraform -------------------------------------------------------------------------------------------------------
def tf_resources(tree):
    def walk(module):
        yield from (r for r in module.get("resources") or [] if isinstance(r, dict))
        for child in module.get("child_modules") or []:
            yield from walk(child)
    root = ((tree.get("planned_values") or tree.get("values") or {}).get("root_module")) or {}
    found = list(walk(root))
    if not found:
        for change in tree.get("resource_changes") or []:
            after = (change.get("change") or {}).get("after")
            if isinstance(after, dict):
                change["values"] = after
                found.append(change)
    return found


def read_terraform(reader):
    tree = reader.tree
    configuration = (((tree.get("configuration") or {}).get("root_module") or {}).get("resources")) or []
    refs = {r.get("address"): r.get("expressions") or {} for r in configuration if isinstance(r, dict)}
    resources = tf_resources(tree)
    by_address, parts = {r.get("address"): r for r in resources}, {}

    def referenced(address, attribute):
        """Addresses of the resources an attribute refers to, at any depth."""
        found = []

        def walk(node):
            if isinstance(node, dict):
                for ref in node.get("references") or []:
                    base = ".".join(str(ref).split(".")[:2])
                    if base in by_address and base not in found:
                        found.append(base)
                for value in node.values():
                    walk(value) if isinstance(value, (dict, list)) else None
            elif isinstance(node, list):
                for value in node:
                    walk(value)
        walk(refs.get(address, {}).get(attribute))
        return found

    for resource in resources:
        kind_tech = CONFIG["terraform"].get(resource.get("type"))
        values = resource.get("values") or {}
        if not kind_tech:
            reader.unmapped[resource.get("type")] = reader.unmapped.get(resource.get("type"), 0) + 1
            continue
        tags = values.get("tags") if isinstance(values.get("tags"), dict) else {}
        tag = next((k for k in NAME_TAGS if tags.get(k)), None)
        given = values.get("name") or resource.get("name") or resource.get("address")
        evidence = reader.cite(tags, tag) if tag else reader.cite(values, "name") if values.get("name") else reader.cite(resource, "address")
        entity = reader.part(kind_tech[0], tags[tag] if tag else given, evidence, alias=given, technology=kind_tech[1])
        parts[resource.get("address")] = entity
        for key in ("location", "region"):
            if values.get(key):
                reader.said(entity, "hosting_or_region", values, key)
        for key in ("public_network_access_enabled", "publicly_accessible"):
            if values.get(key) is not None:
                reader.said(entity, "exposure", values, key,
                            "public endpoint" if str(values[key]).lower() == "true" else "no public network access")
        if str(values.get("https_only", "")).lower() == "true":
            reader.said(entity, "encryption", values, "https_only", "HTTPS only")
        for key in ("minimum_tls_version", "minimal_tls_version", "min_tls_version"):
            if values.get(key):
                reader.said(entity, "encryption", values, key, tls(values[key]))
        for key in ("virtual_network_subnet_id", "subnet_id"):
            subnet = str(values.get(key) or "")
            if "/subnets/" in subnet:
                reader.said(entity, "trust_zone", values, key, subnet.rsplit("/subnets/", 1)[1])
            else:
                for address in referenced(resource.get("address"), key):
                    named = by_address[address].get("values") or {}
                    if named.get("name"):
                        reader.said(entity, "trust_zone", named, "name")
        model = values.get("model")
        model = model[0] if isinstance(model, list) and model else model
        if resource.get("type") == "azurerm_cognitive_deployment" and isinstance(model, dict) and model.get("name"):
            reader.said(entity, "model_or_provider", model, "name")

    for resource in resources:
        address, values = resource.get("address"), resource.get("values") or {}
        if resource.get("type") == "azurerm_private_endpoint":
            for target in (parts.get(t) for t in referenced(address, "private_service_connection")):
                line = reader.cite(resource, "type")
                if target and line:
                    reader.fact(target, "exposure", "private endpoint", line)
        if resource.get("type") == "azurerm_role_assignment":
            role = str(values.get("role_definition_name") or "")
            line = reader.cite(values, "role_definition_name") if role else None
            for source in [parts[a] for a in referenced(address, "principal_id") if a in parts]:
                for target in [parts[a] for a in referenced(address, "scope") if a in parts]:
                    reader.link(source, "writes_to" if ROLE_WRITES.search(role) else "reads_from", target, line,
                                x_authentication=f"managed identity ({role})")


# ---- ARM templates and resource exports --------------------------------------------------------------------------------
def read_arm(reader):
    def walk(resources, parent=""):
        for resource in resources or []:
            if not isinstance(resource, dict):
                continue
            kind = str(resource.get("type", ""))
            full = kind if "." in kind.split("/")[0] else f"{parent}/{kind}"
            yield full.lower(), resource
            yield from walk(resource.get("resources"), full)

    for kind, resource in walk(reader.tree.get("resources")):
        kind_tech = CONFIG["arm"].get(kind)
        if not kind_tech:
            reader.unmapped[kind] = reader.unmapped.get(kind, 0) + 1
            continue
        tags = resource.get("tags") if isinstance(resource.get("tags"), dict) else {}
        tag = next((k for k in NAME_TAGS if tags.get(k)), None)
        given = str(resource.get("name", kind))
        given = given if given.startswith("[") else given.split("/")[-1]
        evidence = reader.cite(tags, tag) if tag else reader.cite(resource, "name" if "name" in resource else "type")
        entity = reader.part(kind_tech[0], tags[tag] if tag else given, evidence, alias=given, technology=kind_tech[1])
        if resource.get("location") and not str(resource["location"]).startswith("["):
            reader.said(entity, "hosting_or_region", resource, "location")
        properties = resource.get("properties") if isinstance(resource.get("properties"), dict) else {}
        access = str(properties.get("publicNetworkAccess", "")).lower()
        if access in ("enabled", "disabled"):
            reader.said(entity, "exposure", properties, "publicNetworkAccess",
                        "public endpoint" if access == "enabled" else "no public network access")
        if str(properties.get("httpsOnly", "")).lower() == "true":
            reader.said(entity, "encryption", properties, "httpsOnly", "HTTPS only")
        for key in ("minimalTlsVersion", "minimumTlsVersion"):
            if properties.get(key):
                reader.said(entity, "encryption", properties, key, tls(properties[key]))
        subnet = str(properties.get("virtualNetworkSubnetId") or "")
        if "/subnets" in subnet:
            quoted = re.findall(r"'([^']+)'", subnet)
            reader.said(entity, "trust_zone", properties, "virtualNetworkSubnetId",
                        quoted[-1] if quoted else subnet.rsplit("/subnets/", 1)[-1])
        model = properties.get("model")
        if kind.endswith("/deployments") and isinstance(model, dict) and model.get("name"):
            reader.said(entity, "model_or_provider", model, "name")


# ---- Kubernetes --------------------------------------------------------------------------------------------------------
ADDRESS = re.compile(r"(?:(?P<scheme>[a-z+]+)://)?(?:[^@/\s]*@)?(?P<host>[a-z0-9-]+)(?:\.[a-z0-9.-]+)?(?::\d+)?(?:/|$)")


def read_kubernetes(reader):
    documents = reader.tree
    workloads, services = [], {}
    for item in documents:
        kind = str(item.get("kind", "")).lower()
        meta = item.get("metadata") or {}
        if kind not in CONFIG["kubernetes_workloads"]:
            continue
        spec = item.get("spec") or {}
        if kind == "cronjob":
            spec = ((spec.get("jobTemplate") or {}).get("spec")) or {}
        template = spec.get("template") or {}
        labels = ((template.get("metadata") or {}).get("labels")) or meta.get("labels") or {}
        key = "app.kubernetes.io/name" if labels.get("app.kubernetes.io/name") else None
        containers = (template.get("spec") or {}).get("containers") or []
        image = str((containers[0] or {}).get("image", "")) if containers else ""
        database = next((words for stem, words in CONFIG["database_images"].items()
                         if image.rsplit("/", 1)[-1].startswith(stem)), None)
        name = labels[key] if key else meta.get("name")
        if not name:
            continue
        evidence = reader.cite(labels, key) if key else reader.cite(meta, "name")
        entity = reader.part("data_store" if database else "component", name, evidence, alias=meta.get("name"),
                             technology=database or f"Kubernetes {item['kind']}")
        if meta.get("namespace"):
            reader.said(entity, "trust_zone", meta, "namespace", f"Kubernetes namespace {meta['namespace']}")
        workloads.append((entity, labels, containers))
    for item in documents:
        if str(item.get("kind", "")).lower() != "service":
            continue
        spec, meta = item.get("spec") or {}, item.get("metadata") or {}
        selector = spec.get("selector") or {}
        chosen = [w for w in workloads if selector and all(w[1].get(k) == v for k, v in selector.items())]
        if len(chosen) == 1:
            services[meta.get("name")] = chosen[0][0]
            if spec.get("type") in ("LoadBalancer", "NodePort"):
                reader.said(chosen[0][0], "exposure", spec, "type", "public endpoint")
    for item in documents:
        if str(item.get("kind", "")).lower() != "ingress":
            continue
        for rule in (item.get("spec") or {}).get("rules") or []:
            for path in ((rule or {}).get("http") or {}).get("paths") or []:
                service = ((path or {}).get("backend") or {}).get("service") or {}
                if service.get("name") in services:
                    reader.said(services[service["name"]], "exposure", service, "name", "public endpoint")
    for entity, _, containers in workloads:
        for container in containers:
            for variable in (container or {}).get("env") or []:
                value = str((variable or {}).get("value", ""))
                match = ADDRESS.match(value)
                if match and match["host"] in services and (match["scheme"] or ":" in value):
                    scheme = (match["scheme"] or "").split("+")[0]
                    extra = {"x_protocol": scheme.upper()} if scheme else {}
                    reader.link(entity, "calls", services[match["host"]], reader.cite(variable, "value"), **extra)


# ---- Software bill of materials ----------------------------------------------------------------------------------------
def read_sbom(reader, kind):
    for row in reader.tree.get("components" if kind == "cyclonedx" else "packages") or []:
        if not isinstance(row, dict) or not row.get("name"):
            continue
        name = str(row["name"])
        if row.get("group"):
            name = f"{row['group']}/{name}"
        version = row.get("version" if kind == "cyclonedx" else "versionInfo")
        evidence = reader.cite(row, "name")
        if evidence:
            reader.doc.libraries.append({"name": name, "version": str(version) if version else None,
                                         "ai": any(word in name.lower() for word in CONFIG["ai_libraries"]), "evidence": evidence})


def read(doc, index, trees, kind):
    """Fills doc.entities, doc.links and doc.libraries. Returns the unmapped resource types with their counts."""
    reader = Reader(doc, index, trees if kind == "kubernetes" else trees[0])
    if kind in ("cyclonedx", "spdx"):
        read_sbom(reader, kind)
    else:
        {"terraform": read_terraform, "arm": read_arm, "kubernetes": read_kubernetes}[kind](reader)
    return reader.unmapped
