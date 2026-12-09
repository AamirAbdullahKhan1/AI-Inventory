"""Shared vocabulary: entity types, fields, relations. One place, so passes, schema and export agree."""

SCHEMA_VERSION = "1.0"

ENTITY_TYPES = ("component", "data_store", "data_entity", "integration", "api", "actor", "ai_component", "feature", "workflow")
AI_KINDS = ("llm", "prompt", "rag", "embedding_model", "vector_db", "agent", "mcp_server", "tool", "guardrail",
            "model_integration", "evaluator")
AI_FIELDS = ("purpose", "model_or_provider", "hosting_or_region", "inputs", "data_sources", "outputs", "permitted_data",
             "data_classification", "permitted_actions", "prohibitions", "autonomy", "human_approval", "user_exposure",
             "failure_behaviour", "safeguards", "logging_and_monitoring", "owner", "undecided")
FIELDS = {
    "ai_component": AI_FIELDS,
    "component": ("purpose", "owner", "technology"),
    "data_store": ("purpose", "contents", "retention", "technology", "data_classification"),
    "data_entity": ("attributes", "classification", "retention", "stores"),
    "integration": ("purpose", "protocol", "authentication", "direction", "owner"),
    "api": ("method", "path", "purpose"),
    "actor": ("responsibilities",),
    "feature": ("description",),
    "workflow": ("description",),
}
# A field that is not stated for an AI component becomes an explicit `missing` claim, never a guess.
MODALITIES = ("must", "should", "may", "undecided")
POLARITIES = ("affirmative", "negative")
REQUIREMENT_KINDS = ("functional", "non_functional", "security", "data", "compliance")
RELATIONS = ("calls", "sends_data_to", "reads_from", "writes_to", "authenticates_with", "hosted_in", "uses_model",
             "retrieves_from", "invokes_tool", "approves", "depends_on")
DIAGRAM_RELATION = "connects_to"
ITEM_KINDS = ("field", "requirement", "business_rule", "acceptance_criterion", "open_decision", "ai_absence", "workflow_step")

# Export sections for entity types.
SECTION_OF = {"component": "components", "data_store": "data_stores", "data_entity": "data_entities",
              "integration": "integrations", "api": "apis", "actor": "actors", "ai_component": "ai_components",
              "feature": "features", "workflow": "workflows", "requirement": "requirements",
              "business_rule": "business_rules", "ai_absence": "ai_absences", "open_decision": "open_decisions",
              "summary_fact": "summary_facts"}
STORED_TYPES = tuple(SECTION_OF)

# Names that never merge across documents on the name alone.
GENERIC_NAMES = {"database", "admin", "administrator", "system", "service", "user", "api", "portal", "application", "app",
                 "server", "client", "gateway", "platform", "module", "component", "tool", "agent", "store", "cache",
                 "queue", "frontend", "backend", "ui"}

# Governance fields that must be stated for an AI component; a missing one raises a gap.
AI_REQUIRED = ("owner", "human_approval", "permitted_data")
INTEGRATION_REQUIRED = ("protocol", "authentication")
