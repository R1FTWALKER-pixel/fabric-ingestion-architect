from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_entry_routing_has_fast_paths():
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    for phrase in (
        "Full new ingestion setup",
        "Only create/check control tables",
        "Only create an Enrich notebook",
        "Only review dependencies",
        "Skip earlier stages only",
    ):
        assert phrase in skill


def test_skill_excludes_non_ingestion_use_cases():
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "Do not use for Power BI/DAX modeling" in skill
    assert "report-level SQL views" in skill
    assert "SQ00/MB52" in skill
    for word in ("Lakehouse", "watermark", "incremental load", "Bronze/Silver"):
        assert word.casefold() in skill.casefold()


def test_copy_data_is_the_bronze_ingestion_mechanism():
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "Copy Data activity" in skill
    assert "separate custom extraction connector" in skill
    assert "user creates/selects" in skill


def test_outputs_are_required_only_for_full_setup():
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "required only for a full new ingestion setup" in skill
    assert "For a narrow request" in skill


def test_stage_specific_reference_map_is_exact():
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "Stage 3 / SAP types, client keys and field meaning: `references/sap-semantics.md`" in skill
    assert "Stage 10 / keys, batch filtering, backfill and date semantics: `references/merge-rules.md`" in skill
    assert "Stage 7 / Copy Data and large SAP tables: `docs/copy-data-activity.md`" in skill
    assert "Stage 8 / retry, restart and recovery: `docs/rerun-recovery.md`" in skill
