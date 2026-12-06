#!/usr/bin/env python3
"""Generate a DRAFT Fabric ingestion plan from a normalized manifest."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from validate_manifest import validate, dependency_graph_diagnostics
import hashlib
import re


def sanitize_activity_name(source_table: str, lookup_key: str) -> str:
    """Return a stable Fabric-safe Copy activity name (letters/digits/underscore)."""
    slug = re.sub(r"[^A-Za-z0-9_]+", "_", str(source_table)).strip("_")
    slug = re.sub(r"_+", "_", slug).upper() or "SOURCE_TABLE"
    suffix = hashlib.sha1(str(lookup_key).encode("utf-8")).hexdigest()[:8].upper()
    # Keep comfortably below common activity-name limits and avoid collisions
    # after sanitizing distinct SAP/BW object names.
    slug = slug[:96].rstrip("_")
    return f"COPY_{slug}_TO_BRONZE_{suffix}"


def copy_lineage_columns(table: dict) -> list[dict]:
    """Resolve approved Copy Data Additional columns for Bronze batch lineage."""
    processing = table.get("bronze_processing") or {}
    configured = processing.get("additional_columns")
    if configured:
        return [dict(item) for item in configured]
    run_id_column = processing.get("run_id_column", "_IA_COPY_RUN_ID")
    ingested_at_column = processing.get("ingested_at_column", "INGESTED_AT")
    return [
        {"name": run_id_column, "value": "@pipeline().parameters.BRONZE_BATCH_ID", "value_type": "Expression"},
        {"name": ingested_at_column, "value": "@utcNow()", "value_type": "Expression"},
    ]


def build(doc: dict) -> dict:
    tables = doc["tables"]
    by_key = {table["lookup_key"]: table for table in tables}

    def readiness(table):
        issues = []
        if not table.get("key_columns"):
            issues.append("business/technical key is missing")
        missing_parents = [parent for parent in table.get("parent_lookup_keys", []) if parent not in by_key]
        if missing_parents:
            issues.append(f"required parent lookup_key(s) are missing from manifest: {missing_parents}")
        if table.get("dependency_type") == "NEEDS_CONFIRMATION":
            issues.append("dependency classification or parent mapping requires confirmation")
        if table.get("table_type") == "NEEDS_CONFIRMATION":
            issues.append("business table_type requires confirmation")
        if table.get("dependency_type") in {"DEPENDENT", "SUBDEPENDENT"} and not table.get("parent_lookup_keys"):
            issues.append("dependent table has no resolved parent lookup key")
        if table.get("load_type") == "NEEDS_CONFIRMATION":
            issues.append("load_type requires confirmation")
        if not isinstance(table.get("dependency_level"), int) or isinstance(table.get("dependency_level"), bool):
            issues.append("dependency depth is unresolved")
        if table.get("source_type") == "ROUTE_TO_BE_CONFIRMED" or table.get("source_connector_route") == "ROUTE_TO_BE_CONFIRMED":
            issues.append("source connector route is not confirmed")
        alias = table.get("source_connection_alias")
        connection = doc.get("connections", {}).get(alias, {})
        if not connection.get("approved", False) or not connection.get("connection_id"):
            issues.append("source connection is not approved/resolved")
        if table.get("load_type") in {"DELTA", "DEPENDENT_DELTA", "CDC"} and not table.get("delta_tracking_mode"):
            issues.append("delta tracking semantics and checkpoint policy are not approved")
        bronze_processing = table.get("bronze_processing") or {}
        bronze_mode = str(bronze_processing.get("mode", "")).upper()
        additions = {item.get("name") for item in bronze_processing.get("additional_columns", []) if isinstance(item, dict)}
        source_columns = {item.get("name") for item in table.get("columns", []) if isinstance(item, dict)}
        if bronze_mode not in {"RUN_ID", "INGESTED_AT", "FULL"}:
            issues.append("Bronze-to-Enrich batch/checkpoint read mode is not configured")
        elif bronze_mode == "RUN_ID":
            run_column = bronze_processing.get("run_id_column")
            if not run_column or run_column not in additions | source_columns:
                issues.append("RUN_ID mode requires the Copy Data activity to stamp the configured run_id_column")
            tie_columns = table.get("merge_tiebreaker_columns", [])
            missing_tie_columns = [column for column in tie_columns if column not in additions | source_columns]
            if missing_tie_columns:
                issues.append(f"Copy Data does not stamp Bronze merge tie-breaker column(s): {missing_tie_columns}")
        elif bronze_mode == "INGESTED_AT":
            ingested_column = bronze_processing.get("ingested_at_column")
            if not ingested_column or ingested_column not in additions | source_columns:
                issues.append("INGESTED_AT mode requires a stamped ingested_at_column")
        elif bronze_mode == "FULL" and table.get("load_type") not in {"FULL", "SNAPSHOT"} and not bronze_processing.get("full_refresh_approved", False):
            issues.append("FULL Bronze read is blocked without FULL/SNAPSHOT load type or explicit full_refresh_approved")
        if table.get("source", "").upper() == "SAP" and "MANDT" not in [c.upper() for c in table.get("key_columns", [])]:
            issues.append("confirm client filter or include MANDT in keys/dependency joins")
        if not table.get("is_active", True):
            issues.append("table is inactive in the supplied lookup")
        return issues

    graph_diagnostics = dependency_graph_diagnostics(doc)
    graph_acyclic = graph_diagnostics["acyclic"]
    cycle_nodes = set(graph_diagnostics["cycle_nodes"])
    readiness_by_key = {table["lookup_key"]: readiness(table) for table in tables}
    for cycle_key in cycle_nodes:
        if cycle_key in readiness_by_key:
            readiness_by_key[cycle_key].append("table participates in a dependency cycle")
    deployment_blockers = [
        {"lookup_key": table["lookup_key"], "lookup_id": table.get("lookup_id"),
         "source_table": table["source_table"], "issues": readiness_by_key[table["lookup_key"]]}
        for table in tables if readiness_by_key[table["lookup_key"]]
    ]
    levels: dict[str, list[str]] = {}
    edges = []
    active_keys = {table["lookup_key"] for table in tables if table.get("is_active", True)}
    # Unresolved rows are visible in the review plan but are never scheduled.
    blocked_keys = {
        table["lookup_key"] for table in tables
        if table.get("is_active", True) and (
            table.get("dependency_type") == "NEEDS_CONFIRMATION"
            or table.get("table_type") == "NEEDS_CONFIRMATION"
            or table.get("load_type") == "NEEDS_CONFIRMATION"
            or (table.get("dependency_type") in {"DEPENDENT", "SUBDEPENDENT"} and not table.get("parent_lookup_keys"))
            or not isinstance(table.get("dependency_level"), int)
            or isinstance(table.get("dependency_level"), bool)
            or not table.get("key_columns")
            or table["lookup_key"] in cycle_nodes
            or str((table.get("bronze_processing") or {}).get("mode", "")).upper() not in {"RUN_ID", "INGESTED_AT", "FULL"}
            or (
                str((table.get("bronze_processing") or {}).get("mode", "")).upper() == "RUN_ID"
                and (
                    not (table.get("bronze_processing") or {}).get("run_id_column")
                    or (table.get("bronze_processing") or {}).get("run_id_column") not in (
                        {item.get("name") for item in (table.get("bronze_processing") or {}).get("additional_columns", []) if isinstance(item, dict)}
                        | {item.get("name") for item in table.get("columns", []) if isinstance(item, dict)}
                    )
                    or any(column not in (
                        {item.get("name") for item in (table.get("bronze_processing") or {}).get("additional_columns", []) if isinstance(item, dict)}
                        | {item.get("name") for item in table.get("columns", []) if isinstance(item, dict)}
                    ) for column in table.get("merge_tiebreaker_columns", []))
                )
            )
            or (
                str((table.get("bronze_processing") or {}).get("mode", "")).upper() == "INGESTED_AT"
                and (table.get("bronze_processing") or {}).get("ingested_at_column") not in (
                    {item.get("name") for item in (table.get("bronze_processing") or {}).get("additional_columns", []) if isinstance(item, dict)}
                    | {item.get("name") for item in table.get("columns", []) if isinstance(item, dict)}
                )
            )
            or (
                str((table.get("bronze_processing") or {}).get("mode", "")).upper() == "FULL"
                and table.get("load_type") not in {"FULL", "SNAPSHOT"}
                and not (table.get("bronze_processing") or {}).get("full_refresh_approved", False)
            )
            or any(parent not in active_keys for parent in table.get("parent_lookup_keys", []))
        )
    }
    changed = True
    while changed:
        changed = False
        for table in tables:
            key = table["lookup_key"]
            if table.get("is_active", True) and key not in blocked_keys:
                if any(parent in blocked_keys for parent in table.get("parent_lookup_keys", [])):
                    blocked_keys.add(key)
                    changed = True

    scheduled = [table for table in tables if table.get("is_active", True) and table["lookup_key"] not in blocked_keys]
    for table in tables:
        if not table.get("is_active", True):
            continue
        level_value = table.get("dependency_level")
        unresolved = (
            table.get("dependency_type") == "NEEDS_CONFIRMATION"
            or table.get("table_type") == "NEEDS_CONFIRMATION"
            or table.get("load_type") == "NEEDS_CONFIRMATION"
            or not isinstance(level_value, int)
            or isinstance(level_value, bool)
        )
        level = "UNRESOLVED" if unresolved else str(level_value)
        levels.setdefault(level, []).append(table["source_table"])

    for table in tables:
        dependencies = table.get("dependencies_json", [])
        for parent_key in table.get("parent_lookup_keys", []):
            parent = by_key.get(parent_key)
            if parent is None:
                continue
            mapping = next((item for item in dependencies if item.get("master_lookup_key") == parent_key), {})
            edges.append({
                "parent_lookup_key": parent_key,
                "parent_legacy_lookup_id": parent.get("lookup_id"),
                "parent_table": parent["source_table"],
                "child_lookup_key": table["lookup_key"],
                "child_legacy_lookup_id": table.get("lookup_id"),
                "child_table": table["source_table"],
                "parent_columns": mapping.get("master_columns", table.get("master_columns", [])),
                "child_columns": mapping.get("dependent_columns", table.get("dependent_columns", [])),
                "scope_mode": mapping.get("scope_mode", table.get("scope_mode")),
                "required_before_child": True,
                "parent_active": parent.get("is_active", True),
                "child_active": table.get("is_active", True),
            })

    numeric_levels = [int(level) for level in levels if level.isdigit()]
    max_level = max(numeric_levels, default=0)
    sublevels = list(range(2, max_level + 1))
    main_activities = [
        {"name": "SET_BRONZE_BATCH_ID", "type": "SetVariable", "depends_on": [],
         "variable": "BRONZE_BATCH_ID",
         "value": "@if(empty(pipeline().parameters.BRONZE_BATCH_ID_OVERRIDE), pipeline().RunId, pipeline().parameters.BRONZE_BATCH_ID_OVERRIDE)",
         "purpose": "Use the parent pipeline RunId once, or a persisted override when deliberately replaying the same logical batch."},
        {"name": "NB_BOOTSTRAP_CONTROL_TABLES", "type": "Notebook", "depends_on": ["SET_BRONZE_BATCH_ID"],
         "parameters": {"BRONZE_BATCH_ID": "@variables('BRONZE_BATCH_ID')",
                        "IS_BACKFILL": "@pipeline().parameters.IS_BACKFILL"}},
        {"name": "PL_INGEST_INDEPENDENT", "type": "InvokePipeline",
         "depends_on": ["NB_BOOTSTRAP_CONTROL_TABLES"],
         "parameters": {"dependency_type": "INDEPENDENT", "dependency_level": 0,
                        "BRONZE_BATCH_ID": "@variables('BRONZE_BATCH_ID')",
                        "IS_BACKFILL": "@pipeline().parameters.IS_BACKFILL"}},
        {"name": "PL_INGEST_DEPENDENT", "type": "InvokePipeline",
         "depends_on": ["PL_INGEST_INDEPENDENT"],
         "parameters": {"dependency_type": "DEPENDENT", "dependency_level": 1,
                        "BRONZE_BATCH_ID": "@variables('BRONZE_BATCH_ID')",
                        "IS_BACKFILL": "@pipeline().parameters.IS_BACKFILL"}},
    ]
    for level in sublevels:
        previous = f"PL_INGEST_SUBDEPENDENT_L{level-1}" if level > 2 else "PL_INGEST_DEPENDENT"
        main_activities.append({
            "name": f"PL_INGEST_SUBDEPENDENT_L{level}",
            "type": "InvokePipeline",
            "depends_on": [previous],
            "parameters": {"dependency_type": "SUBDEPENDENT", "dependency_level": level,
                           "BRONZE_BATCH_ID": "@variables('BRONZE_BATCH_ID')",
                           "IS_BACKFILL": "@pipeline().parameters.IS_BACKFILL"},
        })
    last_child = f"PL_INGEST_SUBDEPENDENT_L{sublevels[-1]}" if sublevels else "PL_INGEST_DEPENDENT"
    main_activities.append({"name": "NB_FINALIZE_INGESTION_RUN", "type": "Notebook", "depends_on": [last_child],
                            "parameters": {"BRONZE_BATCH_ID": "@variables('BRONZE_BATCH_ID')",
                                           "IS_BACKFILL": "@pipeline().parameters.IS_BACKFILL"}})

    return {
        "plan_type": "FabricIngestionPlan",
        "status": "DRAFT_NOT_DEPLOYED",
        "review_required": bool(blocked_keys or deployment_blockers or not graph_acyclic),
        "deployment_blockers": deployment_blockers,
        "table_readiness": [
            {"lookup_key": table["lookup_key"], "source_table": table["source_table"],
             "status": "READY_FOR_USER_APPROVAL" if not readiness_by_key[table["lookup_key"]] else "BLOCKED_NEEDS_REVIEW",
             "issues": readiness_by_key[table["lookup_key"]]}
            for table in tables
        ],
        "inactive_tables": [table["source_table"] for table in tables if not table.get("is_active", True)],
        "scheduled_lookup_keys": [table["lookup_key"] for table in scheduled],
        "blocked_tables": [
            {"lookup_key": table["lookup_key"], "lookup_id": table.get("lookup_id"),
             "source_table": table["source_table"],
             "reason": (
                 f"Missing required parent lookup_key(s): {[p for p in table.get('parent_lookup_keys', []) if p not in by_key]}"
                 if any(p not in by_key for p in table.get("parent_lookup_keys", []))
                 else "Table participates in a dependency cycle" if table["lookup_key"] in cycle_nodes
                 else "Business/technical key is missing" if not table.get("key_columns")
                 else f"Blocked because required parent(s) are inactive or blocked: {[p for p in table.get('parent_lookup_keys', []) if p in blocked_keys or p not in active_keys]}"
             )}
            for table in tables if table["lookup_key"] in blocked_keys
        ],
        "project": doc["project"],
        "fabric_targets": doc["fabric"],
        "connection_map": doc["connections"],
        "mandatory_control_tables": [
            {"name": "ingestion_lookup", "lakehouse": doc["fabric"]["control_lakehouse"],
             "write_engine": "Spark Delta", "contains_dependency_fields": True,
             "identity_key": "lookup_key", "legacy_lookup_id_is_globally_unique": False},
            {"name": "ingestion_log", "lakehouse": doc["fabric"]["control_lakehouse"],
             "write_engine": "Spark Delta", "mode": "append-only", "references": "lookup_key"},
        ],
        "dependency_graph": {
            "complete": not graph_diagnostics["missing_parent_refs"],
            "missing_parent_refs": graph_diagnostics["missing_parent_refs"],
            "cycle_nodes": graph_diagnostics["cycle_nodes"],
            "nodes": [
                {"lookup_key": table["lookup_key"], "lookup_id": table.get("lookup_id"),
                 "source": table.get("source"), "source_table": table["source_table"],
                 "table_type": table["table_type"], "dependency_type": table["dependency_type"],
                 "dependency_level": table["dependency_level"]}
                for table in tables
            ],
            "edges": edges,
            "acyclic": graph_acyclic,
        },
        "pipeline_parameters": {
            "BRONZE_BATCH_ID_OVERRIDE": {"type": "String", "default": "", "purpose": "Optional persisted batch ID for deliberate replay; blank uses the parent PL_INGEST_MAIN run ID."},
            "IS_BACKFILL": {"type": "Bool", "default": False, "purpose": "Must be true for historical backfill; Enrich notebook then requires verified source sequence columns."},
        },
        "pipeline_hierarchy": {
            "main": "PL_INGEST_MAIN",
            "sequence": [activity["name"] for activity in main_activities],
            "children": [
                {"name": "PL_INGEST_INDEPENDENT", "dependency_type": "INDEPENDENT", "levels": [0]},
                {"name": "PL_INGEST_DEPENDENT", "dependency_type": "DEPENDENT", "levels": [1]},
                {"name": "PL_INGEST_SUBDEPENDENT", "dependency_type": "SUBDEPENDENT", "levels": sublevels},
            ],
            "invoke_activity": "Resolve current Fabric Invoke pipeline schema and external connection reference; do not use legacy ADF JSON.",
        },
        "bronze_copy_data_activity_templates": [
            {
                "name": sanitize_activity_name(table["source_table"], table["lookup_key"]),
                "activity_type": "Copy",
                "fabric_activity": "Copy Data",
                "definition_status": "CONNECTOR_SPECIFIC_PROPERTIES_AND_CONNECTION_REFERENCES_REQUIRED",
                "source": {
                    "connector_route": table.get("source_connector_route", "ROUTE_TO_BE_CONFIRMED"),
                    "connection_alias": table.get("source_connection_alias"),
                    "connection_id": doc.get("connections", {}).get(table.get("source_connection_alias"), {}).get("connection_id"),
                    "object": table.get("source_table"),
                    "schema": table.get("source_schema"),
                    "table_or_query_mode": "USER_CONFIRMATION_REQUIRED",
                    "additional_columns": copy_lineage_columns(table),
                    "batch_id_parameter": (table.get("bronze_processing") or {}).get("pipeline_parameter", "BRONZE_BATCH_ID"),
                    "additional_columns_note": "Confirm this Copy connector/activity supports Additional columns and map them to the Lakehouse sink. The run ID expression must resolve to the shared BRONZE_BATCH_ID passed by PL_INGEST_MAIN, not a per-child pipeline RunId. If unsupported, use an approved run-scoped landing path or staging mechanism; do not silently omit batch lineage.",
                },
                "sink": {
                    "type": "Lakehouse",
                    "lakehouse": doc["fabric"]["bronze_lakehouse"],
                    "table_or_path": table.get("bronze_table"),
                    "write_behavior": "USER_CONFIRMATION_REQUIRED",
                },
                "copy_settings": {
                    "partitioning": "CONNECTOR_SPECIFIC_AND_OPTIONAL",
                    "parallelism": "CONSERVATIVE_USER_APPROVED_LIMIT",
                    "retry_policy": "TRANSIENT_FAILURES_ONLY_WITH_BOUNDED_BACKOFF",
                },
                "note": "Logical Copy Data activity template only; not a deployable activity JSON until current Fabric connector schema and user-created connection are resolved.",
            }
            for table in tables
            if table.get("is_active", True) and table["lookup_key"] not in blocked_keys
        ],
        "pipeline_blueprints": {
            "PL_INGEST_MAIN": {"definition_status": "LOGICAL_BLUEPRINT_NOT_FABRIC_ITEM_JSON", "activities": main_activities},
            "PL_INGEST_INDEPENDENT": {
                "definition_status": "LOGICAL_BLUEPRINT_NOT_FABRIC_ITEM_JSON",
                "filter": {"dependency_type": "INDEPENDENT", "dependency_level": 0, "is_active": True},
                "steps": ["read active lookup rows", "run Fabric Copy Data activity with approved source connection and Bronze Lakehouse sink", "reconcile",
                          "update raw watermark after success", "append ingestion_log"],
            },
            "PL_INGEST_DEPENDENT": {
                "definition_status": "LOGICAL_BLUEPRINT_NOT_FABRIC_ITEM_JSON",
                "filter": {"dependency_type": "DEPENDENT", "dependency_level": 1, "is_active": True},
                "steps": ["check all parent lookup_keys and run statuses", "apply approved parent-child scope",
                          "run Fabric Copy Data activity with approved source connection and Bronze Lakehouse sink", "reconcile", "update raw watermark after success",
                          "append ingestion_log"],
            },
            "PL_INGEST_SUBDEPENDENT": {
                "definition_status": "LOGICAL_BLUEPRINT_NOT_FABRIC_ITEM_JSON",
                "parameters": ["dependency_level"],
                "filter": {"dependency_type": "SUBDEPENDENT", "is_active": True},
                "steps": ["check all parent lookup_keys and run statuses", "apply approved parent-child scope",
                          "run Fabric Copy Data activity with approved source connection and Bronze Lakehouse sink", "reconcile", "update raw watermark after success",
                          "append ingestion_log"],
            },
        },
        "tables_by_dependency_level": {
            level: sorted(names) for level, names in sorted(
                levels.items(), key=lambda item: (not item[0].isdigit(), int(item[0]) if item[0].isdigit() else 10**9)
            )
        },
        "tables": [
            {"lookup_key": table["lookup_key"], "lookup_id": table.get("lookup_id"),
             "source": table.get("source"), "source_table": table["source_table"],
             "table_type": table["table_type"], "load_type": table["load_type"],
             "dependency_type": table["dependency_type"], "dependency_level": table["dependency_level"],
             "parents": table.get("parent_lookup_keys", []), "key_columns": table["key_columns"],
             "delta_column_1": table.get("delta_column_1"), "delta_column_2": table.get("delta_column_2"),
             "primary_date_column": table.get("primary_date_column"),
             "update_date_column": table.get("update_date_column"), "bronze_table": table["bronze_table"],
             "enrich_table": table["enrich_table"], "source_connection_alias": table["source_connection_alias"],
             "is_active": table.get("is_active", True),
             "scheduled": table.get("is_active", True) and table["lookup_key"] not in blocked_keys,
             "runnable_after_review": table.get("is_active", True) and not readiness_by_key[table["lookup_key"]] and table["lookup_key"] not in blocked_keys,
             "review_warnings": table.get("review_warnings", []),
             "catalog_suggestions": table.get("catalog_suggestions", {}),
             "suggested_defaults": table.get("suggested_defaults", {})}
            for table in tables
        ],
        "enrich_stage": {
            "user_column_approval_required": True,
            "notebook": "NB_BRONZE_TO_ENRICH_<TABLE>",
            "notebook_source_format": "FabricGitSource notebook-content.py with PARAMETERS CELL marker",
            "parameter_mapping": {
                "BRONZE_RUN_ID": "BRONZE_BATCH_ID",
                "BACKFILL_MODE": "IS_BACKFILL",
                "BRONZE_INGESTION_DATE": "BRONZE_INGESTION_DATE (only when partition_date_column is configured)",
                "ENRICH_LAST_PROCESSED_AT": "Enrich checkpoint lookup value (only in INGESTED_AT mode)",
            },
            "parameter_mapping_notes": {
                "BRONZE_RUN_ID": "Pass the shared BRONZE_BATCH_ID generated by PL_INGEST_MAIN to the child pipeline and then to the notebook Base parameters.",
                "BACKFILL_MODE": "Pass IS_BACKFILL from PL_INGEST_MAIN; the notebook normalizes it into _BACKFILL_MODE without reassigning the parameter variable.",
                "BRONZE_INGESTION_DATE": "Required only when the table config enables Bronze partition-date filtering.",
                "ENRICH_LAST_PROCESSED_AT": "Read the current checkpoint from the approved ingestion_lookup row; required only in INGESTED_AT mode.",
            },
            "steps": ["receive BRONZE_BATCH_ID from the parent run", "filter Bronze by run ID/checkpoint before projection and deduplication",
                      "CREATE TABLE IF NOT EXISTS USING DELTA", "project approved columns",
                      "deduplicate deterministically", "MERGE on confirmed keys",
                      "use verified source sequence for backfills; never INGESTED_AT alone",
                      "update only when source version is newer", "reconcile and append log",
                      "advance checkpoint after commit"],
        },
        "approval_gates": {
            "A": "Approve inventory/dependencies/targets/connections",
            "B": "Approve exact artifacts to create/update",
            "C": "Separate approval before run/schedule",
        },
        "note": "Logical plan blueprint only. Not deployed and not a Fabric REST Create Item payload.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--artifacts-dir", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    errors = validate(manifest, allow_incomplete=True)
    if errors:
        raise SystemExit("\n".join(errors))
    plan = build(manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    if args.artifacts_dir:
        args.artifacts_dir.mkdir(parents=True, exist_ok=True)
        (args.artifacts_dir / "connection_map.json").write_text(json.dumps(plan["connection_map"], indent=2) + "\n")
        (args.artifacts_dir / "dependency_graph.json").write_text(json.dumps(plan["dependency_graph"], indent=2) + "\n")
        (args.artifacts_dir / "fabric_ingestion_plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    print("Created", args.output)


if __name__ == "__main__":
    main()
