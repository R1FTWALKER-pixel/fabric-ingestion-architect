# Mandatory control tables: consolidated lookup + append-only log

The user's established layout already contains the parent/child fields. Therefore the default implementation uses **two physical control tables**, not three:

1. `ingestion_lookup` — one row per source table, including load config, dependency relationship(s), Bronze state, and Enrich state.
2. `ingestion_log` — append-only run/activity history.

A separate `ingestion_dependency` bridge table is optional, not compulsory. The Skill can derive dependency edges from `ingestion_lookup.master_table_name`, `master_column`, `dependent_delta_column`, and `dependencies_json`. If many-to-many relationship reporting or independently versioned edges later becomes important, create a view or optional bridge table.

## Stable row identity: do not use legacy lookup_id globally

The supplied SAP and SAPBW lists reuse numeric IDs (for example both have lookup_id 1, 2, and 3). Preserve the numeric `lookup_id`, but do not make it the global primary key. Add `lookup_key`, for example `SAP:DEFAULT:VBAK` or `SAPBW:DEFAULT:/BIC/AZFIACDOCA2`, based on source family, source instance/environment, and source table. Use `lookup_key` in parent references, pipeline parameters, run logs, and dependency lookups. If the same source table exists in DEV and PROD, include the source instance/environment in the key.

## Preserve the user's existing fields

| Existing field | Meaning / implementation |
|---|---|
| `lookup_id` | Legacy source-local numeric ID; preserve it but it may repeat across SAP/SAPBW |
| `lookup_key` | Globally stable key such as `SAP:DEFAULT:VBAK`; use as logical primary key and foreign reference |
| `source_instance` | SAP/BW system or environment identity; `DEFAULT` only when the lookup is scoped to one instance |
| `source` | Logical source family, e.g. `SAP`, `SAPBW` |
| `source_table` | Actual source object/table name |
| `table_type` | Business classification: `Master`, `Transactional`, `Text`, etc. **Not** independent/dependent |
| `load_type` | Extract mode: `Full`, `Delta`, `Dependent Delta` |
| `key_column` | Comma-separated legacy key list; preserve for compatibility |
| `delta_column_1`, `delta_column_2` | Raw configured change/date columns; their semantics must be confirmed |
| `master_table_name` | Parent/master table for the single-parent legacy case |
| `master_column` | Parent-side join columns (comma-separated for composite mapping) |
| `dependent_delta_column` | Child-side join columns corresponding by position |
| `sink_table` | Bronze target table/object name |
| `raw_last_refresh_date` | Most recently committed raw checkpoint date/time |
| `raw_execution_flag` | Legacy execution status/flag; define values consistently |
| `is_active` | Whether this table participates in orchestration |
| `enrich_execution_flag` | Enrich state/status flag |
| `enrich_last_refresh_date` | Most recently committed Enrich checkpoint |

## Add these fields to make the model production-capable

- `dependency_type`: `INDEPENDENT`, `DEPENDENT`, `SUBDEPENDENT`, `NEEDS_CONFIRMATION`.
- `lookup_key`: stable globally unique identity; numeric `lookup_id` remains legacy/source-local.
- `dependency_level`: computed topological depth, not a manually assumed value.
- `dependencies_json`: JSON array for multiple parents and composite join pairs, e.g. `[ {"master_table_name":"EKKO","master_columns":["MANDT","EBELN"],"dependent_columns":["MANDT","EBELN"],"scope_mode":"CHANGED_PARENT_KEYS"} ]`.
- `key_columns_json`: normalized JSON array of single/composite keys.
- `primary_date_column`: business/event/posting date; not automatically a MERGE key.
- `update_date_column`: source change/update version candidate, confirmed separately.
- `watermark_strategy`, `watermark_value`, `watermark_precision`, `timezone`, and optional `lookback_minutes`.
- `source_connection_alias`, non-secret `source_connection_id`, `source_connector_route`, `gateway_name`.
- `source_schema`, `bronze_lakehouse`, `bronze_schema`, `enrich_lakehouse`, `enrich_schema`, `enrich_table`.
- `enrich_columns_json`, `schema_hash`, `delete_policy`, `created_at`, `updated_at`.

## Critical semantic distinction

The user's original `table_type` values (Master/Transactional) and `load_type` values (Full/Delta/Dependent Delta) must be preserved. The orchestration group is a separate `dependency_type` field. For example, a `Transactional` table can be `INDEPENDENT`, `DEPENDENT`, or `SUBDEPENDENT` depending on the ingestion dependency graph.

## ingestion_log

Append-only run/activity events. At minimum:
- `log_id`, `run_id`, `parent_run_id`, pipeline/activity;
- `lookup_key` as the stable row reference; retain `lookup_id` only for traceability;
- source/system/table and dependency level;
- source/sink connection aliases only (never secrets);
- status, start/end/event time;
- rows read/written/inserted/updated/deleted/rejected/deduplicated;
- start/end watermark or CDC offset;
- retry attempt, error code and sanitized error message.

Write `STARTED`, `SUCCESS`, `FAILED`, `RETRY`, `SKIPPED`, and `RECONCILED` events. A mutable status flag in the lookup row is for current state, not a replacement for audit history.

## Existing row upgrades

Do not drop/recreate the established lookup table. Inspect its schema first, add new columns non-destructively, backfill them, and keep the legacy columns during migration. Normalize values such as `Mater` to `Master` in a proposed migration, not silently in source data. Keep a migration report.
