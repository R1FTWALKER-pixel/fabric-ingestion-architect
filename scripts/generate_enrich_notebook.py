#!/usr/bin/env python3
"""Generate a Fabric Git source .py notebook with parameter-cell-safe Enrich processing."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SAFE_FIELD = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*|/(?:BIC|B1H)/[A-Za-z0-9_]+)$", re.IGNORECASE)
SAFE_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9]*(?:\([0-9]+(?:\s*,\s*[0-9]+)?\))?$")
INGESTION_ORDER_COLUMNS = {"INGESTED_AT", "_INGESTED_AT", "BRONZE_INGESTED_AT"}


def qi(value: str) -> str:
    if not isinstance(value, str) or not SAFE_FIELD.fullmatch(value):
        raise ValueError(f"Unsafe SQL identifier: {value!r}")
    return f"`{value}`"


def qcatalog(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or any(ch in value for ch in ("`", ".", "\n", "\r")):
        raise ValueError(f"Invalid Fabric workspace/Lakehouse name: {value!r}")
    return f"`{value.strip().replace('`', '``')}`"


def _table_parts(value: str, schema_enabled: bool) -> list[str]:
    parts = [part.strip() for part in str(value).split(".") if part.strip()]
    if schema_enabled:
        if len(parts) == 1:
            parts = ["dbo", parts[0]]
        if len(parts) != 2:
            raise ValueError(f"Schema-enabled Lakehouse table must be 'schema.table' or 'table'; got {value!r}")
        qi(parts[0]); qi(parts[1])
        return parts
    if len(parts) == 2 and parts[0].casefold() == "dbo":
        parts = [parts[1]]
    if len(parts) != 1:
        raise ValueError(f"Non-schema-enabled Lakehouse table must be 'table' (or legacy 'dbo.table'); got {value!r}")
    qi(parts[0])
    return parts


def fully_qualified_table(fabric: dict[str, Any], layer: str, object_name: str) -> str:
    default_workspace = fabric.get("workspace")
    workspace = fabric.get(f"{layer}_workspace") or default_workspace
    lakehouse = fabric.get(f"{layer}_lakehouse")
    if not workspace or not lakehouse:
        raise ValueError(f"fabric.{layer}_workspace/workspace and {layer}_lakehouse are required")
    parts = _table_parts(object_name, bool(fabric.get("schema_enabled", True)))
    qualified_parts = [qcatalog(lakehouse)]
    if str(workspace).strip().casefold() != str(default_workspace).strip().casefold():
        qualified_parts.insert(0, qcatalog(workspace))
    qualified_parts.extend(qi(part) for part in parts)
    return ".".join(qualified_parts)


def validate_distinct_lakehouses(fabric: dict[str, Any]) -> None:
    bronze_workspace = fabric.get("bronze_workspace") or fabric.get("workspace")
    enrich_workspace = fabric.get("enrich_workspace") or fabric.get("workspace")
    bronze_lakehouse = fabric.get("bronze_lakehouse")
    enrich_lakehouse = fabric.get("enrich_lakehouse")
    if not bronze_lakehouse or not enrich_lakehouse:
        raise ValueError("Both fabric.bronze_lakehouse and fabric.enrich_lakehouse are required")
    same_workspace = str(bronze_workspace).strip().casefold() == str(enrich_workspace).strip().casefold()
    same_lakehouse = str(bronze_lakehouse).strip().casefold() == str(enrich_lakehouse).strip().casefold()
    if same_workspace and same_lakehouse:
        raise ValueError("Bronze and Enrich resolve to the same Lakehouse. Configure distinct Lakehouses.")


def _python_literal(value: Any) -> str:
    return repr(value)


def generate(table: dict[str, Any], fabric: dict[str, Any] | None = None) -> str:
    if fabric is None:
        raise ValueError("fabric configuration is required to generate fully qualified Lakehouse table names")

    keys = table.get("key_columns") or []
    update_column = table.get("update_date_column")
    columns = table.get("enrich_columns")
    if not isinstance(columns, list) or not columns:
        raise ValueError("No approved enrich_columns list configured; inspect Bronze schema and obtain the user's Enrich column selection first.")
    if not keys:
        raise ValueError("No approved key_columns configured")
    missing_keys = [key for key in keys if key not in columns]
    if missing_keys:
        raise ValueError(f"Key columns must be in approved Enrich columns: {missing_keys}")
    if not update_column:
        raise ValueError("No update_date_column configured: choose a source version/sequence or explicit full-refresh/snapshot policy.")
    if update_column not in columns:
        raise ValueError(f"update_date_column {update_column!r} must be in approved Enrich columns")

    explicit_ties = table.get("merge_tiebreaker_columns") or []
    default_tie_candidates = ("INGESTED_AT", "_INGESTED_AT", "BRONZE_INGESTED_AT")
    tie_breakers = list(explicit_ties)
    if not tie_breakers:
        tie_breakers = [candidate for candidate in default_tie_candidates if candidate in columns][:1]
    if not tie_breakers:
        raise ValueError("A deterministic merge_tiebreaker_columns field is required when update timestamps can tie. Add a source sequence or approved ingestion timestamp.")
    missing_ties = [column for column in tie_breakers if column not in columns]
    if missing_ties:
        raise ValueError(f"Merge tie-breaker columns must be in approved Enrich columns: {missing_ties}")

    source_sequence_columns = list(table.get("source_sequence_columns") or [])
    source_sequence_verified = bool(table.get("source_sequence_verified", False))
    missing_sequences = [column for column in source_sequence_columns if column not in columns]
    if missing_sequences:
        raise ValueError(f"Source sequence columns must be in approved Enrich columns: {missing_sequences}")

    bronze_processing = table.get("bronze_processing") or {}
    read_mode = str(bronze_processing.get("mode", "")).upper()
    if read_mode not in {"RUN_ID", "INGESTED_AT", "FULL"}:
        raise ValueError("bronze_processing.mode must be explicitly configured as RUN_ID, INGESTED_AT, or FULL; incremental Enrich must not scan the full Bronze table by default.")
    load_type = str(table.get("load_type", "")).upper()
    if read_mode == "FULL" and load_type not in {"FULL", "SNAPSHOT"} and not bronze_processing.get("full_refresh_approved", False):
        raise ValueError("FULL Bronze read is allowed only for FULL/SNAPSHOT loads or an explicitly approved full_refresh_approved configuration.")

    run_id_column = bronze_processing.get("run_id_column") if read_mode == "RUN_ID" else None
    ingested_at_column = bronze_processing.get("ingested_at_column") if read_mode == "INGESTED_AT" else None
    if read_mode == "RUN_ID" and not run_id_column:
        raise ValueError("bronze_processing.run_id_column is required for RUN_ID mode")
    if read_mode == "INGESTED_AT" and not ingested_at_column:
        raise ValueError("bronze_processing.ingested_at_column is required for INGESTED_AT mode")

    # Ensure Copy Data (or an explicitly documented pre-existing Bronze contract) actually writes
    # every technical field that the downstream notebook filters on.
    additional_columns = bronze_processing.get("additional_columns", [])
    additional_names = {
        item.get("name") for item in additional_columns
        if isinstance(item, dict) and item.get("name")
    }
    declared_source_names = {
        item.get("name") for item in table.get("columns", [])
        if isinstance(item, dict) and item.get("name")
    }
    if read_mode == "RUN_ID" and run_id_column not in additional_names | declared_source_names:
        raise ValueError(
            f"Bronze batch column {run_id_column!r} is not declared in bronze_processing.additional_columns "
            "or source columns; configure Copy Data to stamp it before generating Enrich."
        )
    if read_mode == "INGESTED_AT" and ingested_at_column not in additional_names | declared_source_names:
        raise ValueError(
            f"Bronze ingestion timestamp {ingested_at_column!r} is not declared in "
            "bronze_processing.additional_columns or source columns."
        )

    partition_date_column = bronze_processing.get("partition_date_column")
    if read_mode == "RUN_ID" and partition_date_column and not bronze_processing.get("partition_date_parameter"):
        raise ValueError("bronze_processing.partition_date_parameter is required when partition_date_column is configured")
    if partition_date_column and partition_date_column not in additional_names | declared_source_names:
        raise ValueError(
            f"Bronze partition/filter column {partition_date_column!r} is not declared in "
            "bronze_processing.additional_columns or source columns."
        )
    missing_tie_bronze = [column for column in tie_breakers if column not in additional_names | declared_source_names]
    if missing_tie_bronze:
        raise ValueError(
            f"Merge tie-breaker column(s) are not present in the Bronze source contract or Copy Data Additional columns: {missing_tie_bronze}"
        )

    for column in keys + [update_column] + tie_breakers + columns + source_sequence_columns:
        qi(column)
    for column in [run_id_column, ingested_at_column, partition_date_column]:
        if column:
            qi(column)

    validate_distinct_lakehouses(fabric)
    bronze_table = fully_qualified_table(fabric, "bronze", table["bronze_table"])
    enrich_table = fully_qualified_table(fabric, "enrich", table["enrich_table"])
    quarantine_table = fully_qualified_table(fabric, "enrich", table["quarantine_table"]) if table.get("quarantine_table") else None
    if quarantine_table and quarantine_table in {enrich_table, bronze_table}:
        raise ValueError("quarantine_table must be different from both bronze_table and enrich_table")

    on_clause = " AND ".join(f"t.{qi(key)} = s.{qi(key)}" for key in keys)
    assignments = ",\n        ".join(f"t.{qi(column)} = s.{qi(column)}" for column in columns if column not in keys)
    if not assignments:
        raise ValueError("Enrich projection contains only key columns; no columns are available to update")
    insert_columns = ", ".join(qi(column) for column in columns)
    insert_values = ", ".join(f"s.{qi(column)}" for column in columns)

    type_map = {col["name"]: col["type"] for col in table.get("columns", [])}
    type_map.setdefault("INGESTED_AT", "TIMESTAMP")
    type_map.setdefault("_INGESTED_AT", "TIMESTAMP")
    type_map.setdefault("BRONZE_INGESTED_AT", "TIMESTAMP")
    type_map.setdefault("SOURCE_SYSTEM", "STRING")
    type_map.setdefault("SOURCE_OBJECT", "STRING")
    type_map.setdefault("RUN_ID", "STRING")
    missing_types = [column for column in columns if column not in type_map]
    if missing_types:
        raise ValueError(f"Approved Bronze/Enrich data types are missing for selected columns: {missing_types}. Add explicit types to the manifest.")
    definitions = []
    for column in columns:
        data_type = type_map[column]
        if not isinstance(data_type, str) or not SAFE_TYPE.fullmatch(data_type.strip()):
            raise ValueError(f"Unsafe or unsupported Spark SQL type for {column}: {data_type!r}")
        definitions.append(f"{qi(column)} {data_type.strip().upper()}")

    lookup_key = table.get("lookup_key", table.get("lookup_id"))
    primary_date = table.get("primary_date_column")
    bronze_parameter = bronze_processing.get("pipeline_parameter", "BRONZE_BATCH_ID")
    checkpoint_parameter = bronze_processing.get("checkpoint_parameter", "ENRICH_LAST_PROCESSED_AT")
    partition_parameter = bronze_processing.get("partition_date_parameter", "BRONZE_INGESTION_DATE")
    backfill_parameter = bronze_processing.get("backfill_pipeline_parameter", "IS_BACKFILL")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(backfill_parameter)):
        raise ValueError(f"Invalid backfill pipeline parameter name: {backfill_parameter!r}")
    if read_mode == "RUN_ID" and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(bronze_parameter)):
        raise ValueError(f"Invalid pipeline parameter name: {bronze_parameter!r}")
    if read_mode == "INGESTED_AT" and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(checkpoint_parameter)):
        raise ValueError(f"Invalid checkpoint parameter name: {checkpoint_parameter!r}")

    normal_version_columns = list(dict.fromkeys([update_column] + tie_breakers))
    source_backfill_version_columns = list(dict.fromkeys([update_column] + source_sequence_columns))
    batch_required_columns = [run_id_column] if run_id_column else []
    if ingested_at_column:
        batch_required_columns.append(ingested_at_column)
    if partition_date_column:
        batch_required_columns.append(partition_date_column)
    required_bronze_columns = list(dict.fromkeys(keys + columns + normal_version_columns + source_sequence_columns + batch_required_columns))
    bronze_workspace = fabric.get("bronze_workspace") or fabric.get("workspace")
    enrich_workspace = fabric.get("enrich_workspace") or fabric.get("workspace")
    cross_workspace = str(bronze_workspace).strip().casefold() != str(enrich_workspace).strip().casefold()
    cross_workspace_validated = bool(fabric.get("cross_workspace_runtime_validated", False))

    # Fabric's Git source notebook format uses explicit cell markers. The pipeline
    # execution engine injects base-parameter assignments into a new cell directly
    # after the PARAMETERS CELL. Keep defaults ONLY in that cell: never reassign
    # these variables in any subsequent code cell.
    parameter_cell = [
        "# Fabric notebook source",
        "",
        "# METADATA ********************",
        "# META {",
        '# META   "kernel_info": {',
        '# META     "name": "synapse_pyspark"',
        "# META   },",
        '# META   "dependencies": {}',
        "# META }",
        "",
        "# PARAMETERS CELL ********************",
        "BRONZE_RUN_ID = ''",
        "BACKFILL_MODE = False",
        "BRONZE_INGESTION_DATE = ''",
        "ENRICH_LAST_PROCESSED_AT = ''",
        "",
        "# METADATA ********************",
        "# META {",
        '# META   "language": "python",',
        '# META   "language_group": "synapse_pyspark"',
        "# META }",
        "",
    ]

    lines = [
        f"# Generated Bronze -> Enrich notebook for {table['source_table']}",
        "# Review data types, Copy Data lineage columns, source sequence, delete policy and operational hooks before production.",
        "from pyspark.sql import functions as F",
        "from pyspark.sql.window import Window",
        "from uuid import uuid4",
        "",
        "RUN_ID = str(uuid4())  # this Enrich execution; distinct from the shared Bronze batch ID",
        f"LOOKUP_KEY = {_python_literal(lookup_key)}",
        f"LOOKUP_ID = {_python_literal(table.get('lookup_id'))}  # source-local legacy ID; not globally unique",
        f"BRONZE_TABLE = {_python_literal(bronze_table)}  # fully qualified; independent of notebook default Lakehouse",
        f"ENRICH_TABLE = {_python_literal(enrich_table)}  # fully qualified; independent of notebook default Lakehouse",
        f"QUARANTINE_TABLE = {_python_literal(quarantine_table)}  # only if explicitly approved",
        f"KEY_COLUMNS = {_python_literal(keys)}",
        f"UPDATE_DATE_COLUMN = {_python_literal(update_column)}",
        f"MERGE_TIEBREAKER_COLUMNS = {_python_literal(tie_breakers)}",
        f"SOURCE_SEQUENCE_COLUMNS = {_python_literal(source_sequence_columns)}",
        f"SOURCE_SEQUENCE_VERIFIED = {source_sequence_verified!r}  # true only after confirming source semantics",
        f"NORMAL_VERSION_COLUMNS = {_python_literal(normal_version_columns)}",
        f"BACKFILL_VERSION_COLUMNS = {_python_literal(source_backfill_version_columns)}",
        f"BACKFILL_PARAMETER_NAME = {_python_literal(backfill_parameter)}",
        f"PRIMARY_DATE_COLUMN = {_python_literal(primary_date)}  # business/event date; not automatically a MERGE key",
        f"SELECTED_COLUMNS = {_python_literal(columns)}",
        f"BRONZE_READ_MODE = {_python_literal(read_mode)}",
        f"BRONZE_RUN_ID_COLUMN = {_python_literal(run_id_column)}",
        f"BRONZE_INGESTED_AT_COLUMN = {_python_literal(ingested_at_column)}",
        f"BRONZE_PARTITION_DATE_COLUMN = {_python_literal(partition_date_column)}",
        f"FULL_REFRESH_APPROVED = {bool(bronze_processing.get('full_refresh_approved', False))!r}",
        f"CROSS_WORKSPACE_OPERATIONS = {cross_workspace!r}",
        f"CROSS_WORKSPACE_RUNTIME_VALIDATED = {cross_workspace_validated!r}",
        "",
        "# Normalize the injected boolean into a separate variable; do not overwrite the parameter itself.",
        "if isinstance(BACKFILL_MODE, str):",
        "    _BACKFILL_MODE = BACKFILL_MODE.strip().lower() in {'1', 'true', 'yes'}",
        "else:",
        "    _BACKFILL_MODE = bool(BACKFILL_MODE)",
        "",
        "# Cross-workspace Spark names are documented, but execution still depends on runtime,",
        "# permissions, default Lakehouse/schema mode, and workspace outbound-access protection.",
        "if CROSS_WORKSPACE_OPERATIONS and not CROSS_WORKSPACE_RUNTIME_VALIDATED:",
        "    raise RuntimeError('Cross-workspace Bronze-to-Enrich operation is not marked DEV-validated. Run the documented read/CREATE/MERGE smoke test first, then set fabric.cross_workspace_runtime_validated=true only after success.')",
        "",
        "# 1. Choose source-version semantics. Ingestion time is safe for ordinary arrivals,",
        "# but must not order historical replays: backfills require verified source sequencing.",
        "if _BACKFILL_MODE:",
        "    if not SOURCE_SEQUENCE_COLUMNS or not SOURCE_SEQUENCE_VERIFIED:",
        "        raise ValueError('Backfill blocked: configure verified source_sequence_columns (for example a source change sequence) before replaying historical data.')",
        "    VERSION_COLUMNS = BACKFILL_VERSION_COLUMNS",
        "else:",
        "    VERSION_COLUMNS = NORMAL_VERSION_COLUMNS",
        "",
        "# 2. Read the explicitly named Bronze Lakehouse table, then filter to this shared batch/checkpoint.",
        "# PL_INGEST_MAIN generates BRONZE_BATCH_ID once and passes it to all child Copy pipelines and this notebook.",
        "# BEFORE projection, conflict checks, counts, or shuffles. The predicate narrows logical rows;",
        "# physical file pruning depends on Bronze partitioning/clustering and Delta data-skipping stats.",
        "bronze_source_df = spark.table(BRONZE_TABLE)",
        f"_required_bronze_columns = set({_python_literal(required_bronze_columns)})",
        "_missing_bronze = _required_bronze_columns - set(bronze_source_df.columns)",
        "if _missing_bronze:",
        "    raise ValueError(f'Missing required Bronze columns: {sorted(_missing_bronze)}')",
    ]

    if read_mode == "RUN_ID":
        lines.extend([
            "if BRONZE_RUN_ID is None or not str(BRONZE_RUN_ID).strip():",
            f"    raise ValueError('Supply {bronze_parameter} in the Fabric Notebook activity Base parameters.')",
            "bronze_batch_df = bronze_source_df.filter(F.col(BRONZE_RUN_ID_COLUMN) == F.lit(BRONZE_RUN_ID))",
        ])
        if partition_date_column:
            lines.extend([
                "if BRONZE_INGESTION_DATE is None or not str(BRONZE_INGESTION_DATE).strip():",
                f"    raise ValueError('Supply {partition_parameter} in the Fabric Notebook activity Base parameters for partition pruning.')",
                "bronze_batch_df = bronze_batch_df.filter(F.to_date(F.col(BRONZE_PARTITION_DATE_COLUMN)) == F.to_date(F.lit(BRONZE_INGESTION_DATE)))",
            ])
    elif read_mode == "INGESTED_AT":
        lines.extend([
            "if ENRICH_LAST_PROCESSED_AT is None or not str(ENRICH_LAST_PROCESSED_AT).strip():",
            f"    raise ValueError('Supply {checkpoint_parameter} in the Fabric Notebook activity Base parameters.')",
            "bronze_batch_df = bronze_source_df.filter(F.col(BRONZE_INGESTED_AT_COLUMN) > F.to_timestamp(F.lit(ENRICH_LAST_PROCESSED_AT)))",
        ])
    else:
        lines.extend([
            "if not FULL_REFRESH_APPROVED:",
            "    raise ValueError('Full Bronze scan blocked: set FULL_REFRESH_APPROVED only for an approved FULL/SNAPSHOT or reviewed rebuild.')",
            "bronze_batch_df = bronze_source_df",
        ])

    lines.extend([
        "",
        "# 3. Apply the user-approved projection only to the current batch/checkpoint slice.",
        "projected = bronze_batch_df.select(*SELECTED_COLUMNS)",
        "null_key_condition = None",
        "for key in KEY_COLUMNS:",
        "    condition = F.col(key).isNull()",
        "    null_key_condition = condition if null_key_condition is None else (null_key_condition | condition)",
        "invalid_key_rows = projected.filter(null_key_condition)",
        "invalid_key_count = invalid_key_rows.count()",
        "if invalid_key_count:",
        "    if QUARANTINE_TABLE is None:",
        "        raise ValueError(f'{invalid_key_count} rows have null business keys. Configure and approve quarantine_table, then regenerate this notebook.')",
        "    (invalid_key_rows",
        "        .withColumn('_IA_REJECTION_REASON', F.lit('NULL_BUSINESS_KEY'))",
        "        .withColumn('_IA_QUARANTINED_AT', F.current_timestamp())",
        "        .withColumn('_IA_RUN_ID', F.lit(RUN_ID))",
        "        .write.format('delta').mode('append').option('mergeSchema', 'true').saveAsTable(QUARANTINE_TABLE))",
        "valid = projected.filter(~null_key_condition)",
        "",
        "# 4. Deduplicate and detect conflicts using the SAME version tuple as the MERGE.",
        "_group_columns = list(dict.fromkeys(KEY_COLUMNS + VERSION_COLUMNS))",
        "_payload_hash = F.sha2(F.to_json(F.struct(*[F.col(c) for c in SELECTED_COLUMNS])), 256)",
        "_ambiguous = (valid.withColumn('_payload_hash', _payload_hash)",
        "    .groupBy(*_group_columns).agg(F.countDistinct('_payload_hash').alias('_payload_variants'))",
        "    .filter(F.col('_payload_variants') > 1))",
        "if _ambiguous.limit(1).count():",
        "    raise ValueError('Conflicting payloads share the same key and version tuple. Add a verified source sequence/change ID.')",
        "_order_exprs = [F.col(c).desc_nulls_last() for c in VERSION_COLUMNS]",
        "_window = Window.partitionBy(*KEY_COLUMNS).orderBy(*_order_exprs)",
        "staged = valid.withColumn('_rn', F.row_number().over(_window)).filter(F.col('_rn') == 1).drop('_rn')",
        "staged.createOrReplaceTempView('staged_enrich_source')",
        "",
        "# 5. Build a null-safe lexicographic source-version predicate at runtime.",
        "def _qi_runtime(name):",
        "    return '`' + name.replace('`', '``') + '`'",
        "def _newer_predicate(version_columns):",
        "    alternatives = []",
        "    equal_prefix = []",
        "    for column in version_columns:",
        "        source_col = 's.' + _qi_runtime(column)",
        "        target_col = 't.' + _qi_runtime(column)",
        "        greater = f'(({target_col} IS NULL AND {source_col} IS NOT NULL) OR ({source_col} > {target_col}))'",
        "        alternatives.append('(' + ' AND '.join(equal_prefix + [greater]) + ')')",
        "        equal_prefix.append(f'({source_col} <=> {target_col})')",
        "    return '(' + ' OR '.join(alternatives) + ')'",
        "_update_condition = _newer_predicate(VERSION_COLUMNS)",
        "",
        "# 6. Create Enrich target, then MERGE only the current Bronze batch.",
        "spark.sql(\"\"\"",
        f"CREATE TABLE IF NOT EXISTS {enrich_table} (",
        "    " + ",\n    ".join(definitions),
        ") USING DELTA",
        "\"\"\")",
        "_merge_sql = f\"\"\"",
        f"MERGE INTO {enrich_table} AS t",
        "USING staged_enrich_source AS s",
        f"ON {on_clause}",
        "WHEN MATCHED AND {_update_condition} THEN UPDATE SET",
        "        " + assignments,
        f"WHEN NOT MATCHED THEN INSERT ({insert_columns}) VALUES ({insert_values})",
        "\"\"\"",
        "spark.sql(_merge_sql)",
        "",
        "# TODO: append STARTED/SUCCESS/FAILED events to ingestion_log and reconcile counts/key-level differences.",
        "# TODO: checkpoint the processed Bronze batch/run ID only after Delta commit and validation succeed.",
        "# TODO: implement only the user-approved delete/tombstone policy.",
    ])

    # Use Fabric's Git source notebook format, not a flat Python script. The parameters
    # marker is the key contract: Fabric inserts pipeline Base parameters in a new cell
    # immediately after this cell, preserving the injected values for all later cells.
    fabric_source = [
        *parameter_cell,
        "# CELL ********************",
        *lines,
        "",
        "# METADATA ********************",
        "# META {",
        '# META   "language": "python",',
        '# META   "language_group": "synapse_pyspark"',
        "# META }",
        "",
    ]
    return "\n".join(fabric_source)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--table", required=True, help="source_table, lookup_key, or unique legacy lookup_id")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        document = json.loads(args.manifest.read_text(encoding="utf-8"))
        matches = [table for table in document["tables"] if table.get("source_table") == args.table or table.get("lookup_key") == args.table]
        if not matches and args.table.isdigit():
            matches = [table for table in document["tables"] if str(table.get("lookup_id")) == args.table]
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one table matching {args.table!r}; found {len(matches)}. Use source_table/lookup_key if numeric lookup_id is reused across sources.")
        code = generate(matches[0], document["fabric"])
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(code, encoding="utf-8")
    print("Created", args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
