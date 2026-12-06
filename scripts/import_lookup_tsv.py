#!/usr/bin/env python3
"""Import a user's private tab-separated ingestion_lookup export into a normalized manifest.

Legacy numeric lookup_id values are preserved, but are not assumed globally unique.
A new lookup_key scopes the row by source, source instance, and source table.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "catalogs/sap-default-catalog.json").read_text(encoding="utf-8"))
NULLS = {"", "NULL", "NONE", "N/A"}


def val(value):
    value = (value or "").strip()
    return None if value.upper() in NULLS else value


def splitcols(value):
    value = val(value)
    return [part.strip() for part in value.split(",") if part.strip()] if value else []


def truth(value):
    return str(value or "0").strip().lower() in {"1", "true", "yes", "y"}


def int_flag(value):
    try:
        return int(str(value or "0").strip())
    except ValueError:
        return 1 if truth(value) else 0


def business_type(raw):
    value = (raw or "").strip().lower()
    if value in {"master", "mater"}:
        warning = "Normalized probable typo 'Mater' to 'Master'." if value == "mater" else None
        return "Master", warning
    if value == "transactional":
        return "Transactional", None
    if value in {"text", "reference", "organizational", "hierarchy"}:
        return value.title(), None
    return "NEEDS_CONFIRMATION", f"Unrecognized table_type={raw!r}"


def load_type(raw):
    value = (raw or "").strip().lower()
    mapping = {
        "full": "FULL",
        "delta": "DELTA",
        "dependent delta": "DEPENDENT_DELTA",
        "cdc": "CDC",
        "snapshot": "SNAPSHOT",
    }
    return mapping.get(value), None if value in mapping else f"Unrecognized load_type={raw!r}"


def field_role(field):
    return CATALOG.get("field_semantics", {}).get((field or "").upper(), "UNKNOWN_REVIEW")


def make_lookup_key(source, instance, table):
    return f"{source.upper()}:{instance.upper()}:{table.upper()}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tsv", type=Path, help="Private TSV export using the legacy lookup column names")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workspace", default="<FABRIC_WORKSPACE>")
    parser.add_argument("--bronze", default="<BRONZE_LAKEHOUSE>")
    parser.add_argument("--enrich", default="<ENRICH_LAKEHOUSE>")
    parser.add_argument("--control", default="<CONTROL_LAKEHOUSE>")
    args = parser.parse_args()

    if not args.tsv.exists():
        print(f"Not found: {args.tsv}", file=sys.stderr)
        return 2

    with args.tsv.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    if not rows:
        print("No rows found", file=sys.stderr)
        return 1

    normalized = []
    warnings = []
    for row_number, raw in enumerate(rows, start=2):
        raw_lookup_id = val(raw.get("lookup_id"))
        if raw_lookup_id is None:
            print(f"ERROR: line {row_number}: lookup_id is blank", file=sys.stderr)
            return 1
        try:
            legacy_id = int(raw_lookup_id)
        except (TypeError, ValueError):
            print(f"ERROR: line {row_number}: lookup_id must be an integer; got {raw_lookup_id!r}", file=sys.stderr)
            return 1
        source = (raw.get("source") or "").strip()
        table = (raw.get("source_table") or "").strip()
        if not source:
            print(f"ERROR: line {row_number}: source is blank", file=sys.stderr)
            return 1
        if not table:
            print(f"ERROR: line {row_number}: source_table is blank", file=sys.stderr)
            return 1
        instance = val(raw.get("source_instance")) or val(raw.get("source_environment")) or "DEFAULT"
        lookup_key = make_lookup_key(source, instance, table)

        business, business_warning = business_type(raw.get("table_type"))
        load, load_warning = load_type(raw.get("load_type"))
        keys = splitcols(raw.get("key_column"))
        parent = val(raw.get("master_table_name"))
        parent_columns = splitcols(raw.get("master_column"))
        child_columns = splitcols(raw.get("dependent_delta_column"))
        row_warnings = [warning for warning in (business_warning, load_warning) if warning]

        if parent and len(parent_columns) != len(child_columns):
            row_warnings.append("Parent/child join column lists have different lengths; dependency mapping needs correction.")
        if source.upper() == "SAP" and "MANDT" not in [key.upper() for key in keys]:
            row_warnings.append("MANDT/client absent from key_column; confirm one-client filtering or include client in the composite key.")
        delta_1 = val(raw.get("delta_column_1"))
        delta_2 = val(raw.get("delta_column_2"))
        if delta_1 and delta_1 == delta_2:
            row_warnings.append("delta_column_1 and delta_column_2 are identical; confirm intentional configuration or metadata duplication.")
        if table.upper() == "BKPF" and [delta_1, delta_2] == ["CPUDT", "CPUDT"]:
            row_warnings.append("CPUDT is document-entry date, not a general last-modified field. Review AEDAT/UPDDT; keep BUDAT separate as posting date.")
        if table.upper() == "VTTK" and [delta_1, delta_2] == ["ERDAT", "ERDAT"]:
            row_warnings.append("ERDAT is record creation date. Review AEDAT/AEZET for subsequent changes rather than using ERDAT twice as a change watermark.")
        if table.upper() == "PRCD_ELEMENTS" and (delta_1 or "").upper() == "KDATU":
            row_warnings.append("KDATU is pricing date/time, not generic row last-modified time. Confirm CDC/source version or another update mechanism.")
        if table.upper() == "KNB1" and any(key.upper() == "BURKS" for key in keys):
            row_warnings.append("BURKS may be a typo for BUKRS; verify the DDIC field before changing it.")
        if table.upper() == "VBPA" and parent and parent.upper() == "VBRK":
            row_warnings.append("VBRK parent is valid only for billing-document partner rows; confirm document scope/category and client join.")
        if source.upper() == "SAPBW":
            row_warnings.append("BW physical object role, technical keys, request/package semantics and delta behavior require actual BW/ADSO metadata.")
            if not keys:
                row_warnings.append("No key columns supplied for this BW object; retrieve its actual BW/ADSO/InfoObject key before generating MERGE or delta logic.")
        if source.upper() == "SAPBW" and any((field or "").upper() == "UPD_DATE" for field in (delta_1, delta_2)):
            row_warnings.append("UPD_DATE is a custom/BW object field; verify its derivation and update semantics in the BW model.")
        checkpoint_date = val(raw.get("raw_last_refresh_date"))
        if checkpoint_date and len(checkpoint_date) == 10:
            row_warnings.append("raw_last_refresh_date is date-only; confirm whether it is a run date or a source watermark and whether timestamp precision is required.")
        if table.upper() == "MATDOC" and not any(key.upper() == "MANDT" for key in keys):
            row_warnings.append("MATDOC key is missing MANDT in the lookup; verify S/4HANA split key components and source view.")
        if source.upper() == "SAPBW" and any(key.upper() == "NULL" for key in keys):
            row_warnings.append("BW key_column is NULL; retrieve the real business/technical key from BW metadata before MERGE generation.")

        catalog_entry = CATALOG["tables"].get(table.upper(), {}) if source.upper() == "SAP" else {}
        if catalog_entry.get("business_type") and business != catalog_entry.get("business_type"):
            row_warnings.append(
                f"Configured table_type={business} differs from public catalogue suggestion={catalog_entry.get('business_type')}; retain the configured value unless the owner approves a change."
            )
        if not parent and catalog_entry.get("parents"):
            row_warnings.append("Public catalogue has possible parent relationship(s); suggestion not applied because user lookup has no parent mapping.")
        role_1 = field_role(delta_1)
        role_2 = field_role(delta_2)
        date_suggestions = {}
        if role_1 == "CREATION_DATE":
            date_suggestions["creation_date_candidate"] = delta_1
        if role_2 == "CREATION_DATE":
            date_suggestions.setdefault("creation_date_candidates", []).append(delta_2)
        if role_1 in {"LAST_CHANGE_DATE_CANDIDATE", "LAST_UPDATE_DATE_CANDIDATE"}:
            date_suggestions["update_date_candidate"] = delta_1
        if role_2 in {"LAST_CHANGE_DATE_CANDIDATE", "LAST_UPDATE_DATE_CANDIDATE"}:
            date_suggestions["update_date_candidate"] = delta_2
        if role_1 in {"BUSINESS_DATE", "POSTING_DATE", "FISCAL_PERIOD"}:
            date_suggestions["primary_date_candidate"] = delta_1
        if role_2 in {"BUSINESS_DATE", "POSTING_DATE", "FISCAL_PERIOD"}:
            date_suggestions["primary_date_candidate"] = delta_2

        suggested_mode = None
        if load == "DEPENDENT_DELTA" and not delta_1 and not delta_2:
            row_warnings.append(
                "Dependent Delta has no child-side delta field. Parent-key scoping alone can miss child-row changes when the parent itself does not change; define child CDC/change capture or a periodic full refresh."
            )
        if parent and load == "DEPENDENT_DELTA":
            suggested_mode = "PARENT_KEY_SCOPE"
        elif role_1 == "CREATION_DATE" and role_2 in {"LAST_CHANGE_DATE_CANDIDATE", "LAST_UPDATE_DATE_CANDIDATE"}:
            suggested_mode = "CREATE_OR_CHANGE"
        elif role_1 in {"LAST_CHANGE_DATE_CANDIDATE", "LAST_UPDATE_DATE_CANDIDATE"} and role_2 in {"BUSINESS_DATE", "POSTING_DATE", "FISCAL_PERIOD"}:
            suggested_mode = "BUSINESS_DATE_FILTER"
        elif delta_1 and delta_2 and delta_1 == delta_2:
            suggested_mode = "NEEDS_REVIEW_DUPLICATE_FIELDS"
        elif delta_1 and not delta_2:
            suggested_mode = "SINGLE_FIELD_REQUIRES_SEMANTIC_CONFIRMATION"

        suggested_defaults = {
            "status": "SUGGESTION_NOT_APPLIED",
            "business_type": catalog_entry.get("business_type"),
            "key_columns": catalog_entry.get("key_columns"),
            "parent_relationships": catalog_entry.get("parents", []),
            "creation_date_column": catalog_entry.get("creation_date_candidate"),
            "update_date_candidates": catalog_entry.get("update_date_candidates", []),
            "primary_date_column": catalog_entry.get("primary_date_candidate"),
            "delta_tracking_mode": suggested_mode,
            "catalog_warning": catalog_entry.get("warning"),
        }

        # Do not infer the Fabric connector from a generic SAP source label.
        # SAP may mean SAP Table, SAP HANA, SAP CDC, or another route; BW may mean
        # BW Application Server or BW Open Hub. Resolve the exact route with the user.
        source_alias = (
            "sap_source_route_to_confirm" if source.upper() == "SAP"
            else "sapbw_route_to_confirm" if source.upper() == "SAPBW"
            else "source_" + str(legacy_id)
        )
        dependencies = []
        if parent:
            dependencies.append({
                "master_table_name": parent,
                "master_columns": parent_columns,
                "dependent_columns": child_columns,
                "scope_mode": "CHANGED_PARENT_KEYS" if load == "DEPENDENT_DELTA" else ("FULL_CHILD_LOAD" if load == "FULL" else "ALL_CHILD_ROWS"),
                "scope_status": "DEFAULT_PROPOSAL_REQUIRES_APPROVAL",
                "status": "FROM_USER_LOOKUP",
            })
        extra_dependencies = val(raw.get("dependencies_json"))
        if extra_dependencies:
            try:
                dependencies = json.loads(extra_dependencies)
            except json.JSONDecodeError:
                row_warnings.append("dependencies_json is not valid JSON.")

        record = {
            "lookup_key": lookup_key,
            "lookup_id": legacy_id,
            "legacy_lookup_id": legacy_id,
            "source": source,
            "source_system": source,
            "source_instance": instance,
            "source_type": "ROUTE_TO_BE_CONFIRMED",
            "source_connector_route": val(raw.get("source_connector_route")) or "ROUTE_TO_BE_CONFIRMED",
            "source_schema": val(raw.get("source_schema")) or "<SOURCE_SCHEMA_TO_CONFIRM>",
            "source_table": table,
            "table_type": business,
            "raw_table_type": val(raw.get("table_type")),
            "load_type": load or "NEEDS_CONFIRMATION",
            "raw_load_type": val(raw.get("load_type")),
            "dependency_type": "DEPENDENT" if parent else ("NEEDS_CONFIRMATION" if load == "DEPENDENT_DELTA" else "INDEPENDENT"),
            "dependency_level": None,
            "parent_lookup_keys": [],
            "parent_lookup_ids": [],  # legacy numeric IDs; may repeat across source families
            "key_column": val(raw.get("key_column")),
            "key_columns": keys,
            "delta_column_1": delta_1,
            "delta_column_2": delta_2,
            "delta_column_1_role": None,
            "delta_column_2_role": None,
            "delta_column_role_suggestions": {"delta_column_1": role_1, "delta_column_2": role_2},
            "date_role_suggestions": date_suggestions,
            "delta_tracking_mode": None,
            "delta_watermark_json": None,
            "merge_tiebreaker_columns": [],
            "source_sequence_columns": [],
            "source_sequence_verified": False,
            # Copy Data should stamp each Bronze row with a batch ID and arrival time
            # (via Additional columns where supported, or an approved run-scoped landing path).
            "bronze_processing": {
                "mode": "RUN_ID",
                "run_id_column": "_IA_COPY_RUN_ID",
                "pipeline_parameter": "BRONZE_BATCH_ID",
                "partition_date_column": None,
                "partition_date_parameter": "BRONZE_INGESTION_DATE",
                "additional_columns": [
                    {"name": "_IA_COPY_RUN_ID", "value": "@pipeline().parameters.BRONZE_BATCH_ID", "value_type": "Expression"},
                    {"name": "INGESTED_AT", "value": "@utcNow()", "value_type": "Expression"},
                ],
                "backfill_pipeline_parameter": "IS_BACKFILL",
                "full_refresh_approved": False,
            },
            "primary_date_column": None,
            "update_date_column": None,
            "master_table_name": parent,
            "master_column": val(raw.get("master_column")),
            "master_columns": parent_columns,
            "dependent_delta_column": val(raw.get("dependent_delta_column")),
            "dependent_columns": child_columns,
            "dependencies_json": dependencies,
            "sink_table": val(raw.get("sink_table")),
            "bronze_table": val(raw.get("sink_table")) or table,
            "enrich_table": (val(raw.get("sink_table")) or table) + "_ENRICH",
            "enrich_columns": [],
            "source_connection_alias": source_alias,
            "raw_last_refresh_date": val(raw.get("raw_last_refresh_date")),
            "raw_execution_flag": int_flag(raw.get("raw_execution_flag")),
            "is_active": truth(raw.get("is_active")),
            "enrich_execution_flag": int_flag(raw.get("enrich_execution_flag")),
            "enrich_last_refresh_date": val(raw.get("enrich_last_refresh_date")),
            "catalog_suggestions": catalog_entry,
            "suggested_defaults": suggested_defaults,
            "review_warnings": row_warnings,
        }
        normalized.append(record)
        for warning in row_warnings:
            warnings.append({"lookup_key": lookup_key, "lookup_id": legacy_id, "table": table, "warning": warning})

    # Resolve parent references by source + source instance + table, not numeric lookup_id.
    # SAP and SAPBW can both reuse numeric IDs; the stable lookup_key prevents collisions.
    by_source_table = {
        (row["source"].upper(), row["source_instance"].upper(), row["source_table"].upper()): row
        for row in normalized
    }
    by_name = {}
    for row in normalized:
        by_name.setdefault(row["source_table"].upper(), []).append(row)

    for row in normalized:
        dependency_rows = row.get("dependencies_json", [])
        parent_specs = []
        for dep in dependency_rows:
            parent_name = dep.get("master_table_name") or dep.get("parent_table")
            if parent_name:
                parent_source = (dep.get("parent_source") or row["source"]).upper()
                parent_instance = (dep.get("parent_source_instance") or row["source_instance"]).upper()
                parent_specs.append((parent_source, parent_instance, str(parent_name).upper(), dep))
        if not parent_specs and row.get("master_table_name"):
            parent_specs.append((row["source"].upper(), row["source_instance"].upper(), row["master_table_name"].upper(), {}))

        parent_keys = []
        parent_legacy_ids = []
        resolved_dependency_rows = []
        for parent_source, parent_instance, parent_name, dep in parent_specs:
            parent_row = by_source_table.get((parent_source, parent_instance, parent_name))
            if parent_row is None:
                candidates = by_name.get(parent_name, [])
                if candidates:
                    row["dependency_type"] = "NEEDS_CONFIRMATION"
                    row["review_warnings"].append(
                        f"Parent {parent_name} exists under a different or ambiguous source/instance; add parent_source/parent_source_instance to dependencies_json to bind it explicitly."
                    )
                else:
                    row["dependency_type"] = "NEEDS_CONFIRMATION"
                    row["review_warnings"].append(
                        f"Configured parent {parent_name} is not present in the same source/instance lookup; resolve external parent or add its lookup row."
                    )
                continue

            parent_key = parent_row["lookup_key"]
            parent_keys.append(parent_key)
            parent_legacy_ids.append(parent_row["lookup_id"])
            resolved_dependency_rows.append({
                **dep,
                "master_table_name": parent_row["source_table"],
                "master_lookup_key": parent_key,
                "master_lookup_id": parent_row["lookup_id"],
                "master_columns": dep.get("master_columns", row.get("master_columns", [])),
                "dependent_columns": dep.get("dependent_columns", row.get("dependent_columns", [])),
            })
            if row["is_active"] and not parent_row["is_active"]:
                row["review_warnings"].append(f"Active child depends on inactive parent {parent_name}; decide whether to activate parent or change dependency policy.")

        row["parent_lookup_keys"] = sorted(set(parent_keys))
        row["parent_lookup_ids"] = sorted(set(parent_legacy_ids))
        if resolved_dependency_rows:
            row["dependencies_json"] = resolved_dependency_rows

    by_key = {row["lookup_key"]: row for row in normalized}
    unresolved = set(by_key)
    for _ in range(len(by_key) + 1):
        changed = False
        for key in list(unresolved):
            row = by_key[key]
            parents = row["parent_lookup_keys"]
            if not parents:
                if row["dependency_type"] != "NEEDS_CONFIRMATION":
                    row["dependency_level"] = 0
                unresolved.remove(key)
                changed = True
            elif all(by_key[parent]["dependency_level"] is not None for parent in parents):
                row["dependency_level"] = 1 + max(by_key[parent]["dependency_level"] for parent in parents)
                row["dependency_type"] = "DEPENDENT" if row["dependency_level"] == 1 else "SUBDEPENDENT"
                unresolved.remove(key)
                changed = True
        if not changed:
            break
    for key in unresolved:
        by_key[key]["dependency_type"] = "NEEDS_CONFIRMATION"
        by_key[key]["review_warnings"].append("Dependency depth unresolved (missing parent or cycle).")

    manifest = {
        "schema_version": "0.4",
        "project": {"name": "fabric-ingestion-from-user-lookup", "environment": "DEV"},
        "fabric": {
            "workspace": args.workspace, "workspace_id": None,
            "bronze_lakehouse": args.bronze, "enrich_lakehouse": args.enrich,
            "control_lakehouse": args.control, "schema_enabled": True,
            "bronze_mode": "LAKEHOUSE_TABLES",
        },
        "connections": {
            "sap_source_route_to_confirm": {"display_name": "<CONFIRM_SAP_CONNECTOR_ROUTE_AND_CONNECTION>", "connection_id": None, "approved": False},
            "sapbw_route_to_confirm": {"display_name": "<CONFIRM_SAPBW_CONNECTOR_ROUTE_AND_CONNECTION>", "connection_id": None, "approved": False},
        },
        "tables": normalized,
        "import_warnings": warnings,
        "note": "Generated from the user's legacy ingestion_lookup layout. Numeric legacy lookup_id values are not globally unique; use lookup_key for relationships. Verify all warnings, connector routes, key/date roles and dependencies before use. Connection aliases are placeholders and are not approved.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Imported {len(normalized)} rows to {args.output}; {len(warnings)} review warnings.")
    print("Do not commit the source TSV or environment-specific manifest to a public repository without data-owner approval.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
