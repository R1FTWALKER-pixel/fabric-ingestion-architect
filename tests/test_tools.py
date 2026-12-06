import json
import sys
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_manifest import validate, dependency_graph_is_acyclic, dependency_graph_diagnostics
from generate_plan import build, sanitize_activity_name
from generate_enrich_notebook import generate


def manifest():
    return json.loads((ROOT / "config/manifest.example.json").read_text())


def test_manifest_valid():
    assert validate(manifest()) == []


def test_plan_respects_dependency_levels():
    plan = build(manifest())
    assert plan["tables_by_dependency_level"]["0"] == ["MARA"]
    assert plan["tables_by_dependency_level"]["1"] == ["MAKT", "MARM"]


def test_cycle_rejected_even_when_levels_are_none():
    data = manifest()
    mara, makt, marm = data["tables"]
    mara["dependency_type"] = "NEEDS_CONFIRMATION"
    mara["dependency_level"] = None
    mara["parent_lookup_keys"] = [makt["lookup_key"]]
    makt["dependency_level"] = None
    makt["parent_lookup_keys"] = [mara["lookup_key"]]
    discovery_errors = validate(data, allow_incomplete=True)
    strict_errors = validate(data, allow_incomplete=False)
    assert not any("NoneType" in error for error in discovery_errors + strict_errors)
    assert any("cycle" in error for error in strict_errors)
    assert dependency_graph_is_acyclic(data) is False


def test_plan_does_not_schedule_unresolved_dependency_rows():
    data = manifest()
    data["tables"][0]["dependency_type"] = "NEEDS_CONFIRMATION"
    data["tables"][0]["dependency_level"] = None
    plan = build(data)
    row = next(x for x in plan["tables"] if x["source_table"] == "MARA")
    assert row["scheduled"] is False
    assert "MARA" in plan["tables_by_dependency_level"]["UNRESOLVED"]
    # Children inherit the parent's blocked status.
    assert all(next(x for x in plan["tables"] if x["source_table"] == child)["scheduled"] is False
               for child in ("MAKT", "MARM"))


def test_plan_acyclic_flag_is_computed_not_hardcoded():
    data = manifest()
    data["tables"][0]["parent_lookup_keys"] = [data["tables"][1]["lookup_key"]]
    plan = build(data)
    assert plan["dependency_graph"]["acyclic"] is False


def test_enrich_notebook_uses_keys_and_fully_qualified_distinct_lakehouses():
    data = manifest()
    table = data["tables"][0]
    code = generate(table, data["fabric"])
    assert "BRONZE_TABLE = '`<BRONZE>`.`dbo`.`MARA_BRONZE`'" in code
    assert "ENRICH_TABLE = '`<ENRICH>`.`dbo`.`MARA_ENRICH`'" in code
    assert code.index("CREATE TABLE IF NOT EXISTS") < code.index("MERGE INTO")
    assert "t.`MANDT` = s.`MANDT`" in code
    assert "t.`MATNR` = s.`MATNR`" in code
    on_clause = code.split("ON ", 1)[1].split("WHEN MATCHED", 1)[0]
    assert "CREATED_ON" not in on_clause
    assert "PRIMARY_DATE_COLUMN = None" in code
    assert "INGESTED_AT" in code
    assert "<=>" in code
    compile(code, "generated_enrich_notebook.py", "exec")


def test_missing_key_in_enrich_projection_fails_generation():
    data = manifest()
    table = data["tables"][0]
    table["enrich_columns"] = ["MATNR", "LAEDA", "INGESTED_AT"]
    with pytest.raises(ValueError, match=r"Key columns must be in approved Enrich columns: \['MANDT'\]"):
        generate(table, data["fabric"])


def test_missing_update_date_in_enrich_projection_fails_generation():
    data = manifest()
    table = data["tables"][0]
    table["enrich_columns"] = ["MANDT", "MATNR", "INGESTED_AT"]
    with pytest.raises(ValueError, match="update_date_column 'LAEDA' must be in approved Enrich columns"):
        generate(table, data["fabric"])


def test_missing_tie_breaker_fails_generation():
    data = manifest()
    table = data["tables"][0]
    table["enrich_columns"] = ["MANDT", "MATNR", "LAEDA"]
    table["merge_tiebreaker_columns"] = []
    with pytest.raises(ValueError, match="deterministic merge_tiebreaker_columns"):
        generate(table, data["fabric"])


def test_tie_breaker_must_be_in_approved_projection():
    data = manifest()
    table = data["tables"][0]
    table["merge_tiebreaker_columns"] = ["SOURCE_CHANGE_SEQ"]
    with pytest.raises(ValueError, match="tie-breaker columns must be in approved Enrich columns"):
        generate(table, data["fabric"])


def test_bronze_and_enrich_same_lakehouse_is_rejected():
    data = manifest()
    data["fabric"]["enrich_lakehouse"] = data["fabric"]["bronze_lakehouse"]
    with pytest.raises(ValueError, match="same Lakehouse"):
        generate(data["tables"][0], data["fabric"])
    assert any("different Lakehouses" in error for error in validate(data))


def test_non_schema_lakehouse_gets_fully_qualified_table_name():
    data = manifest()
    data["fabric"]["schema_enabled"] = False
    code = generate(data["tables"][0], data["fabric"])
    assert "BRONZE_TABLE = '`<BRONZE>`.`MARA_BRONZE`'" in code
    assert "ENRICH_TABLE = '`<ENRICH>`.`MARA_ENRICH`'" in code


def test_incremental_without_delta_rejected():
    data = manifest()
    data["tables"][0]["update_date_column"] = None
    data["tables"][0]["delta_column_1"] = None
    data["tables"][0]["delta_column_2"] = None
    assert any("incremental load requires" in error.lower() for error in validate(data))


def test_unknown_load_type_allowed_only_in_discovery_mode():
    data = manifest()
    data["tables"][0]["load_type"] = "NEEDS_CONFIRMATION"
    assert not any("invalid load_type" in error for error in validate(data, allow_incomplete=True))
    assert any("load_type requires confirmation" in error for error in validate(data, allow_incomplete=False))


def test_plan_contains_pipeline_blueprints_and_dependency_edges():
    plan = build(manifest())
    assert "PL_INGEST_MAIN" in plan["pipeline_blueprints"]
    assert len(plan["dependency_graph"]["edges"]) == 2
    assert plan["pipeline_blueprints"]["PL_INGEST_SUBDEPENDENT"]["parameters"] == ["dependency_level"]


def test_inactive_parent_blocks_active_child():
    data = manifest()
    data["tables"][0]["is_active"] = False
    plan = build(data)
    assert "MARA" in plan["inactive_tables"]
    assert {row["source_table"] for row in plan["blocked_tables"]} == {"MAKT", "MARM"}
    assert plan["review_required"] is True


def test_sap_bw_namespaced_field_identifier_is_allowed():
    from validate_manifest import SAFE
    assert SAFE.fullmatch("/BIC/ZITEM_NUM")
    assert SAFE.fullmatch("/B1H/ZFIELD")
    assert not SAFE.fullmatch("/BAD/ZFIELD")


def test_plan_marks_unresolved_connection_and_key_as_blocked():
    data = manifest()
    data["tables"][0]["key_columns"] = []
    data["tables"][0]["source_type"] = "ROUTE_TO_BE_CONFIRMED"
    plan = build(data)
    readiness = next(x for x in plan["table_readiness"] if x["lookup_key"] == data["tables"][0]["lookup_key"])
    assert readiness["status"] == "BLOCKED_NEEDS_REVIEW"
    assert any("business/technical key" in item for item in readiness["issues"])


def test_plan_uses_fabric_copy_data_activity_for_bronze():
    plan = build(manifest())
    activities = plan["bronze_copy_data_activity_templates"]
    assert activities
    assert all(item["activity_type"] == "Copy" for item in activities)
    assert all(item["fabric_activity"] == "Copy Data" for item in activities)
    assert all(item["definition_status"].startswith("CONNECTOR_SPECIFIC") for item in activities)



def test_approved_quarantine_target_is_fully_qualified_and_written():
    data = manifest()
    table = data["tables"][0]
    table["quarantine_table"] = "dbo.MARA_ENRICH_QUARANTINE"
    code = generate(table, data["fabric"])
    assert "QUARANTINE_TABLE = '`<ENRICH>`.`dbo`.`MARA_ENRICH_QUARANTINE`'" in code
    assert ".saveAsTable(QUARANTINE_TABLE)" in code
    assert "_IA_REJECTION_REASON" in code
    assert "_IA_RUN_ID" in code


def test_quarantine_target_cannot_alias_bronze_or_enrich():
    data = manifest()
    table = data["tables"][0]
    table["quarantine_table"] = table["enrich_table"]
    with pytest.raises(ValueError, match="different from both"):
        generate(table, data["fabric"])


def test_cross_workspace_names_are_fully_qualified():
    data = manifest()
    data["fabric"]["bronze_workspace"] = "BronzeWorkspace"
    data["fabric"]["enrich_workspace"] = "EnrichWorkspace"
    code = generate(data["tables"][0], data["fabric"])
    assert "`BronzeWorkspace`.`<BRONZE>`.`dbo`.`MARA_BRONZE`" in code
    assert "`EnrichWorkspace`.`<ENRICH>`.`dbo`.`MARA_ENRICH`" in code
    assert "CROSS_WORKSPACE_RUNTIME_VALIDATED = False" in code
    assert "Cross-workspace Bronze-to-Enrich operation is not marked DEV-validated" in code


def test_copy_data_templates_exclude_unresolved_dependency_rows():
    data = manifest()
    data["tables"][0]["dependency_type"] = "NEEDS_CONFIRMATION"
    data["tables"][0]["dependency_level"] = None
    plan = build(data)
    copied = {item["source"]["object"] for item in plan["bronze_copy_data_activity_templates"]}
    assert "MARA" not in copied
    assert all(not row["scheduled"] for row in plan["tables"] if row["dependency_type"] == "NEEDS_CONFIRMATION")


def test_generated_notebook_contains_null_safe_date_tie_logic():
    data = manifest()
    code = generate(data["tables"][0], data["fabric"])
    assert "target_col} IS NULL AND {source_col} IS NOT NULL" in code
    assert "<=>" in code
    assert "VERSION_COLUMNS = NORMAL_VERSION_COLUMNS" in code
    assert "NORMAL_VERSION_COLUMNS = ['LAEDA', 'INGESTED_AT']" in code
    assert "_newer_predicate(VERSION_COLUMNS)" in code
    assert "desc_nulls_last()" in code
    assert "bronze_source_df.filter(F.col(BRONZE_RUN_ID_COLUMN) == F.lit(BRONZE_RUN_ID))" in code
    assert code.index("bronze_batch_df = bronze_source_df.filter") < code.index("projected = bronze_batch_df.select")



def test_missing_business_column_type_fails_generation():
    data = manifest()
    table = data["tables"][0]
    table["columns"] = [column for column in table["columns"] if column["name"] != "MATNR"]
    with pytest.raises(ValueError, match=re.escape("data types are missing for selected columns: ['MATNR']")):
        generate(table, data["fabric"])


def test_load_type_needs_confirmation_is_not_scheduled():
    data = manifest()
    data["tables"][0]["load_type"] = "NEEDS_CONFIRMATION"
    plan = build(data)
    row = next(item for item in plan["tables"] if item["source_table"] == "MARA")
    assert row["scheduled"] is False
    assert "MARA" not in plan["scheduled_lookup_keys"]



def test_empty_enrich_projection_requires_user_selection():
    data = manifest()
    data["tables"][0]["enrich_columns"] = []
    with pytest.raises(ValueError, match="No approved enrich_columns list configured"):
        generate(data["tables"][0], data["fabric"])


def test_missing_parent_blocks_only_that_branch_not_entire_plan():
    data = manifest()
    orphan = dict(data["tables"][1])
    orphan.update({
        "lookup_id": 90,
        "lookup_key": "SAP:DEFAULT:ORPH",
        "source_table": "ORPH",
        "bronze_table": "dbo.ORPH_BRONZE",
        "enrich_table": "dbo.ORPH_ENRICH",
        "dependency_type": "DEPENDENT",
        "dependency_level": 1,
        "parent_lookup_keys": ["SAP:DEFAULT:GHOST"],
        "master_table_name": "GHOST",
        "enrich_columns": ["MANDT", "ID"],
        "key_columns": ["MANDT", "ID"],
    })
    orphan_child = dict(orphan)
    orphan_child.update({
        "lookup_id": 91,
        "lookup_key": "SAP:DEFAULT:ORPH_CHILD",
        "source_table": "ORPH_CHILD",
        "bronze_table": "dbo.ORPH_CHILD_BRONZE",
        "enrich_table": "dbo.ORPH_CHILD_ENRICH",
        "dependency_type": "SUBDEPENDENT",
        "dependency_level": 2,
        "parent_lookup_keys": ["SAP:DEFAULT:ORPH"],
        "master_table_name": "ORPH",
    })
    data["tables"].extend([orphan, orphan_child])

    diagnostics = dependency_graph_diagnostics(data)
    assert diagnostics["acyclic"] is True
    assert diagnostics["missing_parent_refs"] == [
        {"child_lookup_key": "SAP:DEFAULT:ORPH", "parent_lookup_key": "SAP:DEFAULT:GHOST"}
    ]

    plan = build(data)
    assert plan["dependency_graph"]["acyclic"] is True
    assert plan["dependency_graph"]["complete"] is False
    assert plan["scheduled_lookup_keys"] == ["SAP:DEFAULT:MARA", "SAP:DEFAULT:MAKT", "SAP:DEFAULT:MARM"]
    assert {x["source_table"] for x in plan["blocked_tables"]} == {"ORPH", "ORPH_CHILD"}
    assert "missing from manifest" in " ".join(
        next(x for x in plan["table_readiness"] if x["source_table"] == "ORPH")["issues"]
    )


def test_missing_parent_does_not_mark_unrelated_tables_as_cycle():
    data = manifest()
    data["tables"][1]["parent_lookup_keys"] = ["SAP:DEFAULT:GHOST"]
    plan = build(data)
    assert plan["dependency_graph"]["acyclic"] is True
    assert "SAP:DEFAULT:MARA" in plan["scheduled_lookup_keys"]
    assert "SAP:DEFAULT:MARM" in plan["scheduled_lookup_keys"]
    assert "SAP:DEFAULT:MAKT" not in plan["scheduled_lookup_keys"]


def test_cycle_blocks_only_cycle_component_and_descendants():
    data = manifest()
    mara, makt, marm = data["tables"]
    # Create a cycle between MAKT and a new synthetic table; MARA and MARM remain outside it.
    child = dict(makt)
    child.update({
        "lookup_id": 99,
        "lookup_key": "SAP:DEFAULT:CYCLE_CHILD",
        "source_table": "CYCLE_CHILD",
        "bronze_table": "dbo.CYCLE_CHILD_BRONZE",
        "enrich_table": "dbo.CYCLE_CHILD_ENRICH",
        "dependency_type": "SUBDEPENDENT",
        "dependency_level": 2,
        "parent_lookup_keys": [makt["lookup_key"]],
    })
    makt["dependency_level"] = 1
    makt["parent_lookup_keys"] = [child["lookup_key"]]
    data["tables"].append(child)
    plan = build(data)
    assert plan["dependency_graph"]["acyclic"] is False
    assert plan["scheduled_lookup_keys"] == ["SAP:DEFAULT:MARA", "SAP:DEFAULT:MARM"]
    assert {x["source_table"] for x in plan["blocked_tables"]} == {"MAKT", "CYCLE_CHILD"}


def test_keyless_bw_table_is_not_scheduled_or_copied():
    data = manifest()
    keyless = dict(data["tables"][0])
    keyless.update({
        "lookup_id": 77, "lookup_key": "SAPBW:DEFAULT:/BIC/AZSALES2",
        "source": "SAPBW", "source_table": "/BIC/AZSALES2",
        "table_type": "Transactional", "dependency_type": "INDEPENDENT",
        "dependency_level": 0, "key_columns": [], "key_column": None,
        "bronze_table": "dbo.AZSALES2_BRONZE", "enrich_table": "dbo.AZSALES2_ENRICH",
    })
    data["tables"].append(keyless)
    plan = build(data)
    row = next(t for t in plan["tables"] if t["source_table"] == "/BIC/AZSALES2")
    assert row["scheduled"] is False
    assert "/BIC/AZSALES2" not in {t["source"]["object"] for t in plan["bronze_copy_data_activity_templates"]}


def test_sapbw_copy_activity_name_is_sanitized_and_stable():
    first = sanitize_activity_name("/BIC/AZSALES2", "SAPBW:DEFAULT:/BIC/AZSALES2")
    second = sanitize_activity_name("/BIC/AZSALES2", "SAPBW:DEFAULT:/BIC/AZSALES2")
    assert first == second
    assert first.startswith("COPY_BIC_AZSALES2_TO_BRONZE_")
    assert re.fullmatch(r"[A-Z0-9_]+", first)


def test_unconfigured_bronze_batch_lineage_blocks_copy_template():
    data = manifest()
    table = data["tables"][0]
    table["bronze_processing"]["additional_columns"] = []
    plan = build(data)
    assert table["lookup_key"] not in plan["scheduled_lookup_keys"]
    assert "MARA" not in {item["source"]["object"] for item in plan["bronze_copy_data_activity_templates"]}
    assert any("run_id_column" in issue for issue in next(x for x in plan["table_readiness"] if x["source_table"] == "MARA")["issues"])


def test_copy_template_requests_run_id_and_ingested_at_lineage_columns():
    plan = build(manifest())
    template = next(x for x in plan["bronze_copy_data_activity_templates"] if x["source"]["object"] == "MARA")
    additions = {x["name"]: x["value"] for x in template["source"]["additional_columns"]}
    assert additions["_IA_COPY_RUN_ID"] == "@pipeline().parameters.BRONZE_BATCH_ID"
    assert additions["INGESTED_AT"] == "@utcNow()"
    assert template["source"]["batch_id_parameter"] == "BRONZE_BATCH_ID"
    assert "not a per-child pipeline RunId" in template["source"]["additional_columns_note"]
    main = plan["pipeline_blueprints"]["PL_INGEST_MAIN"]["activities"]
    assert main[0]["name"] == "SET_BRONZE_BATCH_ID"
    assert "pipeline().RunId" in main[0]["value"]
    assert main[2]["parameters"]["BRONZE_BATCH_ID"] == "@variables('BRONZE_BATCH_ID')"
    assert main[2]["parameters"]["IS_BACKFILL"] == "@pipeline().parameters.IS_BACKFILL"
    assert plan["pipeline_parameters"]["IS_BACKFILL"]["default"] is False
    assert plan["enrich_stage"]["parameter_mapping"]["BACKFILL_MODE"] == "IS_BACKFILL"
    deeper = manifest()
    child = dict(deeper["tables"][1])
    child.update({
        "lookup_id": 30,
        "lookup_key": "SAP:DEFAULT:MAKT_SUB",
        "source_table": "MAKT_SUB",
        "bronze_table": "dbo.MAKT_SUB_BRONZE",
        "enrich_table": "dbo.MAKT_SUB_ENRICH",
        "dependency_type": "SUBDEPENDENT",
        "dependency_level": 2,
        "parent_lookup_keys": ["SAP:DEFAULT:MAKT"],
    })
    deeper["tables"].append(child)
    deeper_plan = build(deeper)
    sub_main = deeper_plan["pipeline_blueprints"]["PL_INGEST_MAIN"]["activities"]
    subdependent = next(x for x in sub_main if x["name"] == "PL_INGEST_SUBDEPENDENT_L2")
    assert subdependent["parameters"]["BRONZE_BATCH_ID"] == "@variables('BRONZE_BATCH_ID')"
    assert subdependent["parameters"]["IS_BACKFILL"] == "@pipeline().parameters.IS_BACKFILL"


def test_enrich_read_is_batch_filtered_before_project_and_conflict_checks():
    data = manifest()
    code = generate(data["tables"][0], data["fabric"])
    filter_index = code.index("bronze_source_df.filter(F.col(BRONZE_RUN_ID_COLUMN) == F.lit(BRONZE_RUN_ID))")
    projection_index = code.index("projected = bronze_batch_df.select")
    conflict_index = code.index("_ambiguous =")
    assert filter_index < projection_index < conflict_index
    assert "BRONZE_READ_MODE = 'RUN_ID'" in code
    assert "BRONZE_RUN_ID = ''" in code
    assert "SET_FROM_PIPELINE_PARAMETER:BRONZE_BATCH_ID" not in code


def test_backfill_with_ingestion_timestamp_requires_verified_source_sequence():
    data = manifest()
    code = generate(data["tables"][0], data["fabric"])
    assert "# PARAMETERS CELL ********************" in code
    assert "BACKFILL_MODE = False" in code
    assert "if _BACKFILL_MODE:" in code
    assert "Backfill blocked: configure verified source_sequence_columns" in code
    assert "VERSION_COLUMNS = BACKFILL_VERSION_COLUMNS" in code


def test_backfill_uses_source_sequence_not_ingestion_order():
    data = manifest()
    table = data["tables"][0]
    table["enrich_columns"].append("SOURCE_CHANGE_SEQ")
    table["columns"].append({"name": "SOURCE_CHANGE_SEQ", "type": "BIGINT"})
    table["source_sequence_columns"] = ["SOURCE_CHANGE_SEQ"]
    table["source_sequence_verified"] = True
    code = generate(table, data["fabric"])
    assert "BACKFILL_VERSION_COLUMNS = ['LAEDA', 'SOURCE_CHANGE_SEQ']" in code
    assert "SOURCE_SEQUENCE_VERIFIED = True" in code



def test_generator_rejects_unstamped_run_id_column():
    data = manifest()
    table = data["tables"][0]
    table["bronze_processing"]["additional_columns"] = [
        item for item in table["bronze_processing"]["additional_columns"]
        if item["name"] != "_IA_COPY_RUN_ID"
    ]
    with pytest.raises(ValueError, match="Bronze batch column '_IA_COPY_RUN_ID'.*Copy Data to stamp it"):
        generate(table, data["fabric"])


def test_generator_rejects_tie_breaker_not_stamped_in_bronze():
    data = manifest()
    table = data["tables"][0]
    table["bronze_processing"]["additional_columns"] = [
        item for item in table["bronze_processing"]["additional_columns"]
        if item["name"] != "INGESTED_AT"
    ]
    with pytest.raises(ValueError, match="Merge tie-breaker column.*not present in the Bronze source contract"):
        generate(table, data["fabric"])


def test_partition_date_column_is_filtered_before_projection():
    data = manifest()
    table = data["tables"][0]
    table["bronze_processing"]["partition_date_column"] = "INGESTION_DATE"
    table["bronze_processing"]["additional_columns"].append({
        "name": "INGESTION_DATE", "value": "@formatDateTime(utcNow(),'yyyy-MM-dd')", "value_type": "Expression"
    })
    code = generate(table, data["fabric"])
    assert "BRONZE_PARTITION_DATE_COLUMN = 'INGESTION_DATE'" in code
    assert "F.to_date(F.col(BRONZE_PARTITION_DATE_COLUMN)) == F.to_date(F.lit(BRONZE_INGESTION_DATE))" in code
    assert code.index("BRONZE_INGESTION_DATE)))") < code.index("projected = bronze_batch_df.select")


def test_backfill_mode_is_wired_to_pipeline_parameter():
    data = manifest()
    code = generate(data["tables"][0], data["fabric"])
    assert "# PARAMETERS CELL ********************" in code
    assert "BACKFILL_MODE = False" in code
    assert "BACKFILL_PARAMETER_NAME = 'IS_BACKFILL'" in code
    assert "# CELL ********************" in code


def test_copy_data_additional_columns_are_manifest_driven():
    data = manifest()
    table = data["tables"][0]
    table["bronze_processing"]["additional_columns"].append({
        "name": "INGESTION_DATE", "value": "@formatDateTime(utcNow(),'yyyy-MM-dd')", "value_type": "Expression"
    })
    plan = build(data)
    template = next(x for x in plan["bronze_copy_data_activity_templates"] if x["source"]["object"] == "MARA")
    names = {x["name"] for x in template["source"]["additional_columns"]}
    assert names == {"_IA_COPY_RUN_ID", "INGESTED_AT", "INGESTION_DATE"}


def _fabric_notebook_cells(source):
    """Extract the parameters cell and first following Python cell from Fabric .py source."""
    parameter_marker = "# PARAMETERS CELL ********************"
    code_marker = "# CELL ********************"
    metadata_marker = "# METADATA ********************"
    p_start = source.index(parameter_marker) + len(parameter_marker)
    p_end = source.index(metadata_marker, p_start)
    c_start = source.index(code_marker, p_end) + len(code_marker)
    # Strip the per-cell language metadata after the cell source, if present.
    c_end = source.find(metadata_marker, c_start)
    if c_end == -1:
        c_end = len(source)
    return source[p_start:p_end], source[c_start:c_end]


def test_generated_notebook_is_fabric_git_source_with_parameters_cell():
    data = manifest()
    code = generate(data["tables"][0], data["fabric"])
    assert code.startswith("# Fabric notebook source")
    assert "# PARAMETERS CELL ********************" in code
    assert "# CELL ********************" in code
    parameter_cell, runtime_cell = _fabric_notebook_cells(code)
    assert "BRONZE_RUN_ID = ''" in parameter_cell
    assert "BACKFILL_MODE = False" in parameter_cell
    assert "BRONZE_INGESTION_DATE = ''" in parameter_cell
    assert "ENRICH_LAST_PROCESSED_AT = ''" in parameter_cell
    compile(code, "fabric_notebook_content.py", "exec")


def test_pipeline_parameter_injection_is_not_overwritten_by_runtime_cell():
    data = manifest()
    code = generate(data["tables"][0], data["fabric"])
    parameter_cell, runtime_cell = _fabric_notebook_cells(code)

    namespace = {}
    exec(parameter_cell, namespace)
    # Simulate Fabric inserting a base-parameter cell immediately after PARAMETERS CELL.
    exec("BRONZE_RUN_ID = 'abc-123'\nBACKFILL_MODE = True", namespace)

    import ast
    tree = ast.parse(runtime_cell)
    parameter_names = {"BRONZE_RUN_ID", "BACKFILL_MODE", "BRONZE_INGESTION_DATE", "ENRICH_LAST_PROCESSED_AT"}
    later_assignments = {
        node.id for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))
    }
    assert not (parameter_names & later_assignments)
    assert namespace["BRONZE_RUN_ID"] == "abc-123"
    assert namespace["BACKFILL_MODE"] is True
    assert "SET_FROM_PIPELINE_PARAMETER:" not in code
    assert "startswith('SET_FROM_PIPELINE_PARAMETER:'" not in code


def test_parameter_guards_use_empty_value_checks():
    data = manifest()
    code = generate(data["tables"][0], data["fabric"])
    assert "if BRONZE_RUN_ID is None or not str(BRONZE_RUN_ID).strip():" in code
    assert "if ENRICH_LAST_PROCESSED_AT is None or not str(ENRICH_LAST_PROCESSED_AT).strip():" not in code  # RUN_ID mode
    assert "if isinstance(BACKFILL_MODE, str):" in code
    assert "_BACKFILL_MODE = BACKFILL_MODE.strip().lower()" in code


def test_discovery_cli_allows_missing_parent_then_plan_blocks_only_branch(tmp_path):
    import subprocess
    data = manifest()
    orphan = dict(data["tables"][0])
    orphan.update({
        "lookup_id": 9999,
        "lookup_key": "SAP:DEFAULT:ORPH",
        "source_table": "ORPH",
        "dependency_type": "DEPENDENT",
        "dependency_level": 1,
        "parent_lookup_keys": ["SAP:DEFAULT:GHOST"],
    })
    data["tables"].append(orphan)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(data), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validate_manifest.py"), str(manifest_path), "--allow-incomplete"],
        capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "parent lookup_key SAP:DEFAULT:GHOST not found" in result.stdout

    plan_path = tmp_path / "plan.json"
    plan_result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate_plan.py"), str(manifest_path), "--output", str(plan_path)],
        capture_output=True, text=True
    )
    assert plan_result.returncode == 0, plan_result.stdout + plan_result.stderr
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert "SAP:DEFAULT:ORPH" not in plan["scheduled_lookup_keys"]
    assert "SAP:DEFAULT:MARA" in plan["scheduled_lookup_keys"]
    blocked = next(x for x in plan["blocked_tables"] if x["lookup_key"] == "SAP:DEFAULT:ORPH")
    assert "Missing required parent" in blocked["reason"]


def test_discovery_cli_allows_cycle_and_plan_blocks_cycle_component_only(tmp_path):
    import subprocess
    data = manifest()
    mara, makt, marm = data["tables"]
    mara["dependency_type"] = "DEPENDENT"
    mara["dependency_level"] = None
    mara["parent_lookup_keys"] = [makt["lookup_key"]]
    makt["dependency_level"] = None
    makt["parent_lookup_keys"] = [mara["lookup_key"]]
    marm["dependency_type"] = "INDEPENDENT"
    marm["dependency_level"] = 0
    marm["parent_lookup_keys"] = []
    manifest_path = tmp_path / "cycle-manifest.json"
    manifest_path.write_text(json.dumps(data), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validate_manifest.py"), str(manifest_path), "--allow-incomplete"],
        capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "dependency graph contains a cycle" in result.stdout

    plan_path = tmp_path / "cycle-plan.json"
    plan_result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate_plan.py"), str(manifest_path), "--output", str(plan_path)],
        capture_output=True, text=True
    )
    assert plan_result.returncode == 0, plan_result.stdout + plan_result.stderr
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["dependency_graph"]["acyclic"] is False
    assert "SAP:DEFAULT:MARA" not in plan["scheduled_lookup_keys"]
    assert "SAP:DEFAULT:MAKT" not in plan["scheduled_lookup_keys"]
    assert "SAP:DEFAULT:MARM" in plan["scheduled_lookup_keys"]
