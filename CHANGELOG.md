# Changelog

## 0.6.0

- Isolate missing-parent branches instead of misreporting them as cycles.
- Require Enrich projection invariants and explicit data types.
- Filter Bronze input by shared batch/checkpoint before expensive operations.
- Require verified source version ordering for historical backfills.
- Sanitize SAP BW Copy Data activity names.
- Block keyless/unresolved tables from scheduling and Copy generation.
- Keep cross-workspace Spark DDL/MERGE behind an explicit DEV validation gate.
- Add regression coverage; 51 tests pass locally.

## 0.6.1

- Generate Fabric Git source `.py` notebooks with a dedicated parameter cell and separate runtime code cell.
- Remove sentinel parameter defaults and avoid overwriting injected pipeline values.
- Add parameter-cell injection simulation regression coverage.
- Allow dangling parents/cycles in discovery validation as warnings; the planner blocks only affected components and descendants.
- Document Copy activity `INGESTED_AT` batch semantics and required overlap/lookback for timestamp checkpoint mode.
