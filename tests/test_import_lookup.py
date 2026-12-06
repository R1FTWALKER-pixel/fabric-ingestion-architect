import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_import_legacy_lookup_preserves_business_type_and_separates_dependency(tmp_path):
    source = tmp_path / "lookup.tsv"
    source.write_text(
        "lookup_id\tsource\tsource_table\ttable_type\tload_type\tkey_column\tdelta_column_1\tdelta_column_2\tmaster_table_name\tmaster_column\tdependent_delta_column\tsink_table\traw_last_refresh_date\traw_execution_flag\tis_active\tenrich_execution_flag\tenrich_last_refresh_date\n"
        "1\tSAP\tMARA\tMaster\tDelta\tMATNR\tERSDA\tLAEDA\tNULL\tNULL\tNULL\tMARA\t2026-12-06\t0\t1\t0\t2026-12-06\n"
        "2\tSAP\tMAKT\tMaster\tDependent Delta\tMATNR,SPRAS\tnull\tnull\tMARA\tMATNR\tMATNR\tMAKT\t2026-12-06\t0\t1\t0\t2026-12-06\n",
        encoding="utf-8",
    )
    output = tmp_path / "manifest.json"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/import_lookup_tsv.py"), str(source), "--output", str(output)],
        check=True,
        cwd=ROOT,
    )
    manifest = json.loads(output.read_text())
    mara, makt = manifest["tables"]
    assert mara["table_type"] == "Master"
    assert mara["load_type"] == "DELTA"
    assert mara["dependency_type"] == "INDEPENDENT"
    assert makt["dependency_type"] == "DEPENDENT"
    assert makt["parent_lookup_ids"] == [1]
    assert mara["delta_column_role_suggestions"]["delta_column_2"] == "LAST_CHANGE_DATE_CANDIDATE"
    assert mara["delta_tracking_mode"] is None
    assert mara["lookup_key"] == "SAP:DEFAULT:MARA"
    assert mara["suggested_defaults"]["key_columns"] == ["MANDT", "MATNR"]
    assert mara["bronze_processing"]["mode"] == "RUN_ID"
    assert mara["bronze_processing"]["pipeline_parameter"] == "BRONZE_BATCH_ID"
    assert mara["bronze_processing"]["additional_columns"][0]["value"] == "@pipeline().parameters.BRONZE_BATCH_ID"
    assert mara["bronze_processing"]["backfill_pipeline_parameter"] == "IS_BACKFILL"


def test_duplicate_numeric_lookup_ids_across_source_families_get_distinct_lookup_keys(tmp_path):
    source = tmp_path / "lookup.tsv"
    source.write_text(
        "lookup_id\tsource\tsource_table\ttable_type\tload_type\tkey_column\tdelta_column_1\tdelta_column_2\tmaster_table_name\tmaster_column\tdependent_delta_column\tsink_table\traw_last_refresh_date\traw_execution_flag\tis_active\tenrich_execution_flag\tenrich_last_refresh_date\n"
        "1\tSAP\tMARA\tMaster\tDelta\tMANDT,MATNR\tERSDA\tLAEDA\tNULL\tNULL\tNULL\tMARA\t2026-12-06\t0\t1\t0\t2026-12-06\n"
        "2\tSAP\tMAKT\tMaster\tDependent Delta\tMANDT,MATNR,SPRAS\tnull\tnull\tMARA\tMANDT,MATNR\tMANDT,MATNR\tMAKT\t2026-12-06\t0\t1\t0\t2026-12-06\n"
        "1\tSAPBW\t/BI0/TGL_ACCOUNT\tMaster\tFull\tGL_ACCOUNT,LANGU\tnull\tnull\tNULL\tNULL\tNULL\tTGL_ACCOUNT\t2026-12-06\t0\t1\t0\t2026-12-06\n",
        encoding="utf-8",
    )
    output = tmp_path / "manifest.json"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/import_lookup_tsv.py"), str(source), "--output", str(output)],
        check=True,
        cwd=ROOT,
    )
    manifest = json.loads(output.read_text())
    assert len({row["lookup_key"] for row in manifest["tables"]}) == 3
    assert manifest["tables"][0]["lookup_id"] == manifest["tables"][2]["lookup_id"] == 1
    assert manifest["tables"][1]["parent_lookup_keys"] == ["SAP:DEFAULT:MARA"]
    assert manifest["tables"][2]["lookup_key"] == "SAPBW:DEFAULT:/BI0/TGL_ACCOUNT"
    sys.path.insert(0, str(ROOT / "scripts"))
    from validate_manifest import validate
    assert validate(manifest) == []


def test_blank_lookup_id_returns_clean_error_with_line_number(tmp_path):
    source = tmp_path / "lookup_blank_id.tsv"
    source.write_text(
        "lookup_id\tsource\tsource_table\ttable_type\tload_type\tkey_column\tdelta_column_1\tdelta_column_2\tmaster_table_name\tmaster_column\tdependent_delta_column\tsink_table\traw_last_refresh_date\traw_execution_flag\tis_active\tenrich_execution_flag\tenrich_last_refresh_date\n"
        "\tSAP\tMARA\tMaster\tDelta\tMANDT,MATNR\tERSDA\tLAEDA\tNULL\tNULL\tNULL\tMARA\t2026-12-06\t0\t1\t0\t2026-12-06\n",
        encoding="utf-8",
    )
    output = tmp_path / "manifest.json"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/import_lookup_tsv.py"), str(source), "--output", str(output)],
        cwd=ROOT, text=True, capture_output=True,
    )
    assert result.returncode == 1
    assert "line 2: lookup_id is blank" in result.stderr
    assert "Traceback" not in result.stderr


def test_unknown_load_type_is_discovery_only(tmp_path):
    source = tmp_path / "lookup_unknown_load.tsv"
    source.write_text(
        "lookup_id\tsource\tsource_table\ttable_type\tload_type\tkey_column\tdelta_column_1\tdelta_column_2\tmaster_table_name\tmaster_column\tdependent_delta_column\tsink_table\traw_last_refresh_date\traw_execution_flag\tis_active\tenrich_execution_flag\tenrich_last_refresh_date\n"
        "9\tSAP\tZCUSTOM\tTransactional\tMystery\tMANDT,ID\tNULL\tNULL\tNULL\tNULL\tNULL\tZCUSTOM\t2026-12-06\t0\t1\t0\t2026-12-06\n",
        encoding="utf-8",
    )
    output = tmp_path / "manifest.json"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/import_lookup_tsv.py"), str(source), "--output", str(output)],
        check=True, cwd=ROOT,
    )
    manifest = json.loads(output.read_text())
    assert manifest["tables"][0]["load_type"] == "NEEDS_CONFIRMATION"
    sys.path.insert(0, str(ROOT / "scripts"))
    from validate_manifest import validate
    assert not any("invalid load_type" in error for error in validate(manifest, allow_incomplete=True))
    assert any("load_type requires confirmation" in error for error in validate(manifest, allow_incomplete=False))
