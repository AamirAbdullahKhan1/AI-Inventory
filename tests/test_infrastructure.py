import json

from appctx.core import service
from appctx.ledger import parser
from appctx.store.db import Store

PLAN = {"terraform_version": "1.7.0", "planned_values": {"root_module": {"resources": [
    {"address": "azurerm_subnet.app", "type": "azurerm_subnet", "values": {"name": "snet-app"}},
    {"address": "azurerm_linux_web_app.fares", "type": "azurerm_linux_web_app",
     "values": {"name": "app-fares-prod", "location": "uksouth", "https_only": True, "tags": {"component": "Fare Service"}}},
    {"address": "azurerm_mssql_database.ledger", "type": "azurerm_mssql_database",
     "values": {"name": "sql-ledger", "public_network_access_enabled": False, "tags": {"component": "Fare Ledger"}}},
    {"address": "azurerm_role_assignment.write", "type": "azurerm_role_assignment",
     "values": {"role_definition_name": "SQL DB Contributor"}}]}},
    "configuration": {"root_module": {"resources": [
        {"address": "azurerm_linux_web_app.fares", "expressions": {"virtual_network_subnet_id": {"references": ["azurerm_subnet.app.id"]}}},
        {"address": "azurerm_role_assignment.write", "expressions": {
            "principal_id": {"references": ["azurerm_linux_web_app.fares.identity"]},
            "scope": {"references": ["azurerm_mssql_database.ledger.id"]}}}]}}}

MANIFESTS = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: gate
  namespace: fares
spec:
  template:
    metadata:
      labels:
        app: gate
    spec:
      containers:
        - image: registry.local/gate:1
          env:
            - name: FARES_URL
              value: https://pricing:8443/api
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: pricing
  namespace: fares
spec:
  template:
    metadata:
      labels:
        app: pricing
    spec:
      containers:
        - image: registry.local/pricing:1
---
apiVersion: v1
kind: Service
metadata:
  name: pricing
spec:
  type: LoadBalancer
  selector:
    app: pricing
"""

SBOM = {"bomFormat": "CycloneDX", "components": [{"name": "flask", "version": "3.0.0"}, {"name": "openai", "version": "1.30.0"}]}

DESIGN = """# Fares High-level design

## Components

| Component | Purpose |
|---|---|
| Fare Service | Prices journeys |

## Data stores

| Data store | Contents |
|---|---|
| Fare Ledger | Fares |
"""


def run(tmp_path, files):
    store = Store(tmp_path / "appctx.sqlite")
    service.ingest(store, "Fares", files)
    _, doc = service.run(store, "Fares", "off", phase="post_development", data_dir=tmp_path, log=lambda m: None)
    assert not doc["run"]["selfcheck"]["failures"]
    again = service.current_export(store, "Fares")                  # what a reopened application shows
    assert again["libraries"] == doc["libraries"] and again["data_flow"] == doc["data_flow"]
    return doc


def facts(entity, field):
    return [c["value"] for c in entity["claims"].get(field, []) if c["value"] is not None]


def test_a_terraform_plan_gives_parts_zones_exposure_and_an_authenticated_flow(tmp_path):
    doc = run(tmp_path, [("hld.md", DESIGN.encode()), ("plan.json", json.dumps(PLAN).encode())])
    service_part = next(e for e in doc["components"] if e["name"] == "Fare Service")
    store = next(e for e in doc["data_stores"] if e["name"] == "Fare Ledger")
    assert [e["name"] for e in doc["components"]] == ["Fare Service"]          # the tag names the documented part
    assert facts(service_part, "trust_zone") == ["snet-app"] and facts(service_part, "hosting_or_region") == ["uksouth"]
    assert "Azure App Service" in facts(service_part, "technology")
    assert facts(store, "exposure") == ["no public network access"]
    flow = next(f for f in doc["data_flow"]["flows"] if f["from"] == service_part["id"])
    assert flow["to"] == store["id"] and flow["authentication"] == "managed identity (SQL DB Contributor)"
    stack = [s for s in doc["report"]["tech_stack"]["items"] if s["kind"] == "technology"]
    assert {"Azure App Service", "Azure SQL Database"} <= {s["value"] for s in stack}


def test_kubernetes_manifests_give_workloads_calls_and_public_entry(tmp_path):
    doc = run(tmp_path, [("k8s.yaml", MANIFESTS.encode())])
    by = {e["name"]: e for e in doc["components"]}
    assert set(by) == {"gate", "pricing"} and facts(by["pricing"], "exposure") == ["public endpoint"]
    assert [(f["from"], f["to"], f["protocol"]) for f in doc["data_flow"]["flows"]] == [(by["gate"]["id"], by["pricing"]["id"], "HTTPS")]


def test_a_bill_of_materials_fills_the_tech_stack_and_marks_ai_libraries(tmp_path):
    doc = run(tmp_path, [("bom.json", json.dumps(SBOM).encode())])
    assert [(x["name"], x["ai"]) for x in doc["libraries"]] == [("flask", False), ("openai", True)]
    assert any("1 of them AI libraries: openai" in t["sentence"] for t in doc["report"]["tech_stack"]["text"])
    assert parser.parse(json.dumps(SBOM).encode(), "bom.json")["artifact"]["role"] == "sbom"
