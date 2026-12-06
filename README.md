# Fabric Ingestion Architect

**Release:** `0.6.1` · **Local validation:** 56 automated tests passed

A cross-platform Agent Skill for planning and automating metadata-driven ingestion into Microsoft Fabric. It is designed for SAP HANA, SAP BW routes, and other sources.

The workflow is staged but fast-path routed: a full setup starts with discovery; an Enrich-only request starts at the existing Bronze schema; a control-table-only request starts at control bootstrap; and an existing-lookup dependency review starts at graph validation. Bronze movement uses Fabric pipeline **Copy Data activity** and the user's selected Fabric source connection; no separate custom ingestion connector is required.

> All examples are synthetic. This project is independent of Microsoft, SAP, Anthropic, OpenAI, and any employer.


## Release 0.6.1 correctness updates

- Generated Enrich notebooks use Fabric Git source `.py` format with a dedicated `# PARAMETERS CELL ********************` followed by a separate runtime code cell.
- Pipeline-injected `BRONZE_RUN_ID` and `BACKFILL_MODE` are not overwritten by later code; required string parameters use empty-value guards.
- Discovery validation now reports missing parent references/cycles as warnings so the plan generator can block only affected tables and descendants.
- Documented per-Copy `INGESTED_AT` timestamp behavior and overlap/lookback requirements for timestamp checkpointing.

## Previous release 0.6.0 correctness updates

- Missing parent references are distinguished from real dependency cycles; the affected table and descendants are blocked without blocking unrelated branches.
- Enrich generation requires key, update/version, tie-breaker and selected column type metadata before emitting a notebook.
- Bronze reads are filtered by the shared Copy batch ID or approved checkpoint before projection, key validation, conflict checks and deduplication.
- Historical backfills require verified source sequence/version fields; Bronze ingestion time alone cannot promote a replay over newer source data.
- SAP BW Copy activity names are normalized to Fabric-safe identifiers with stable suffixes.
- Keyless or unresolved BW tables are excluded from scheduling and Copy templates.
- Cross-workspace Spark DDL/MERGE remains guarded until a DEV Lakehouse smoke test succeeds.

## Capabilities

- **Dependency-aware ingestion:** independent, dependent, and subdependent table graph, multi-parent relationships, topological order, cycle detection.
- **Connection approval:** the user creates/selects the Copy Data source connection and chooses on-premises/cloud networking; the Skill guides and confirms exact source/destination mappings, gateway and execution identity.
- **Mandatory controls:** consolidated `ingestion_lookup` (including dependencies) and append-only `ingestion_log` Delta tables.
- **Bronze orchestration:** main, independent, dependent, and subdependent pipelines using native Fabric Copy Data activities.
- **Enrich design:** user-confirmed columns, primary/business date, update/change date, keys, type casts, delete policy, schema evolution.
- **Notebook generation:** Spark DDL followed by Delta MERGE using confirmed keys and update version.
- **Two execution modes:** chat-only JSON/artifact generation or MCP-backed Fabric provisioning.

## Entry routing

- Full new ingestion setup → Stage 0.
- Control-table-only → Stage 6.
- Existing Bronze table Enrich notebook → Stages 9–10.
- Existing lookup dependency review → Stages 3–4.
- Failed-run recovery → Stage 8 and `docs/rerun-recovery.md`.

Earlier stages are skipped only when their outputs are already provided and confirmed.

## Install the Skill

### Claude Code

```bash
mkdir -p .claude/skills
cp -R fabric-ingestion-architect .claude/skills/
```

For a user-level installation:

```bash
mkdir -p ~/.claude/skills
cp -R fabric-ingestion-architect ~/.claude/skills/
```

### Codex

For the current repository, install the skill under `.agents/skills/`:

```bash
mkdir -p .agents/skills
cp -R fabric-ingestion-architect .agents/skills/
```

For all Codex projects on your machine, use `~/.agents/skills/`. Codex discovers the `SKILL.md` metadata and loads the full instructions when the skill is selected.

### Claude.ai or another compatible agent

If the client supports Agent Skills, package the directory as a ZIP and import it through the client's Skills interface. Other clients may require a different discovery location or may need `SKILL.md` supplied explicitly. Portable file format does not guarantee that every client supports automatic discovery or script execution.

## Fabric notebook parameter-cell contract

Generated Enrich `.py` files are Fabric Git source notebooks, not plain one-cell Python scripts. They contain a dedicated `# PARAMETERS CELL ********************` with defaults, followed by a separate runtime `# CELL ********************`. Fabric injects Notebook activity Base parameters after the parameter cell; later cells must never assign to those parameter variables. See [`docs/notebook-parameters.md`](docs/notebook-parameters.md).

## Validate and generate artifacts

Python 3.10+; helper scripts use the standard library.

```bash
python scripts/validate_manifest.py config/manifest.example.json
python scripts/generate_plan.py config/manifest.example.json --output build/fabric-ingestion-plan.json --artifacts-dir build/artifacts
python scripts/generate_enrich_notebook.py config/manifest.example.json --table MARA --output build/NB_BRONZE_TO_ENRICH_MARA.py
```

Run tests:

```bash
python -m pip install pytest
python -m pytest
```

## Default orchestration

```mermaid
flowchart TD
  A[PL_INGEST_MAIN] --> B[NB_BOOTSTRAP_CONTROL_TABLES]
  B --> C[PL_INGEST_INDEPENDENT]
  C --> D[PL_INGEST_DEPENDENT - Level 1]
  D --> E[PL_INGEST_SUBDEPENDENT - Level 2+]
  E --> F[NB_FINALIZE_INGESTION_RUN]
  C --> G[(Bronze Lakehouse)]
  D --> G
  E --> G
  B --> H[(Control Lakehouse)]
  F --> H
  G --> I[NB_BRONZE_TO_ENRICH per table]
  I --> J[(Enrich Lakehouse)]
```

`PL_INGEST_SUBDEPENDENT` should be invoked for each dependency depth above 1, in topological order. Do not assume all dependencies fit in exactly three layers.

## Copy Data activity and operational guidance

Bronze ingestion is implemented with Fabric pipeline Copy Data activities using the secure source connection the user creates/selects in Fabric. The Skill does not ask users to provide credentials or require a separate custom ingestion connector. See `docs/copy-data-activity.md` for on-premises/cloud guidance, and `docs/sap-extraction-gotchas.md` for ACDOCA/MATDOC partitioning, throttling and SAP change tracking.

`references/sap-semantics.md` contains SAP type/key semantics and `references/merge-rules.md` contains Enrich key/date/MERGE rules. `docs/rerun-recovery.md` defines how to resume a failed dependency level without blindly reloading successful parents.

## SAP starter dependency catalogue

`catalogs/sap-default-catalog.json` and `docs/sap-table-dependency-starter.md` provide suggested defaults for common SAP tables and relationships (such as MARA→MAKT, EKKO→EKPO, VBAK→VBAP and LIKP→LIPS), and explain how BW logical lineage differs. These are candidate relationships, not an automatic universal load order. The Skill must confirm whether parent-first extraction is actually required.

## Shared Bronze batch identity

`PL_INGEST_MAIN` generates one `BRONZE_BATCH_ID` and passes it to every independent/dependent/subdependent child and the Enrich notebook. Each Copy Data activity stamps that same ID into Bronze (for example `_IA_COPY_RUN_ID`) using connector-supported Additional columns or an approved run-scoped landing mechanism. The Enrich notebook filters to that batch before projection and deduplication. Do not use each child's distinct `@pipeline().RunId` as a shared batch marker.

## Cross-workspace runtime validation

Cross-workspace table identifiers are generated according to Fabric's schema-enabled/non-schema namespace rules, but generated names do not prove DDL/DML will execute in a particular tenant. The notebook refuses cross-workspace operations until `fabric.cross_workspace_runtime_validated=true`. Follow the DEV smoke-test procedure in `docs/fabric-cross-workspace-validation.md`; local tests do not establish runtime compatibility.

## Mandatory control tables

Create these Delta tables in the approved Control Lakehouse using a Spark notebook before any source ingestion:

1. `ingestion_lookup` — one record per source object, load configuration, target, watermarks, and execution state. `lookup_key` is the stable global identity; numeric `lookup_id` remains source-local for compatibility.
2. `ingestion_log` — append-only audit events for each run/activity/table.
There are exactly **two mandatory physical control tables**. A dependency view can be derived from `dependencies_json`; a separate bridge table is optional only.

`ingestion_lookup` includes the requested operational fields (`lookup_id`, `source_table`, `table_type`, `load_type`, `key_column`, `delta_column_1`, `delta_column_2`, `master_table_name`, `master_column`, `dependent_delta_column`, `sink_table`, `raw_last_refresh_date`, `raw_execution_flag`, `is_active`, `enrich_execution_flag`, `enrich_last_refresh_date`) plus composite keys, connection aliases, schema metadata, dependency depth, and Enrich column metadata.

## Enrich notebook safety checks

The generator refuses to emit code when any business key, `update_date_column`, merge tie-breaker, or selected business-column type is missing from the approved Enrich projection/schema metadata. It resolves Bronze and Enrich with explicit Lakehouse-qualified Spark table names and rejects a configuration that points both layers to the same workspace/Lakehouse. For date-only change fields such as `AEDAT`, configure a deterministic secondary version (prefer a verified source sequence; an approved `INGESTED_AT` timestamp can be used for current-state snapshots). Bronze must itself re-extract same-day changes through CDC/ODP/change logs or an approved overlap/lookback strategy. Staging deduplication and the MERGE freshness predicate use the same null-safe version tuple. Conflicting payloads with identical key/version tuples fail instead of being selected arbitrarily.

Null-key rows are written to an explicitly approved `quarantine_table` with run ID and rejection reason. When no quarantine target is configured, the generated notebook fails closed rather than silently dropping records.

## Critical Fabric and SAP constraints

- A Lakehouse SQL analytics endpoint is read-only for Delta data mutations. Use Spark notebooks for Delta table creation and mutation; do not attempt Delta `CREATE TABLE`, `INSERT`, `UPDATE`, `DELETE`, or `MERGE` through the Lakehouse SQL analytics endpoint.
- SAP HANA Database and SAP Table Application Server have Fabric pipeline Copy capabilities, subject to connector prerequisites and gateway.
- SAP BW Application Server and Message Server connector routes currently list Dataflow Gen2, not Pipeline Copy activity.
- SAP BW Open Hub is a separate connector route with pipeline Copy support.
- Use current Fabric item-definition/MCP schemas; don't copy ADF `ExecutePipeline` JSON into Fabric without checking. Fabric's current activity is Invoke pipeline, and it requires a connection.

## Correctness rules

- Never classify SAP tables using table names alone. Use source metadata, SAP/BW object documentation, or user-confirmed relationships.
- A parent-child join key is not the same as a delta watermark.
- `primary_date_column` is a business/event/partition date, not automatically a MERGE key.
- `update_date_column` or source version is used to prevent an older row overwriting a newer row.
- Do not assume `updated_at` is monotonic or unique.
- Do not infer hard deletes from absence in an incremental extract.
- Advance checkpoints only after target write and reconciliation succeed.
- Never store passwords/tokens in manifests or control tables.
- No create/update/delete/run action before its approval gate.

## Important docs

- [Fabric MCP server list](https://learn.microsoft.com/en-us/rest/api/fabric/articles/mcp-servers/fabric-mcp-servers-list)
- [Fabric DataPipeline definition](https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/definitions/datapipeline-definition)
- [Fabric Pipeline REST API capabilities](https://learn.microsoft.com/en-us/fabric/data-factory/pipeline-rest-api-capabilities)
- [Notebook definition](https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/definitions/notebook-definition)
- [Fabric Invoke pipeline](https://learn.microsoft.com/en-us/fabric/data-factory/invoke-pipeline-activity)
- [Notebook activity](https://learn.microsoft.com/en-us/fabric/data-factory/notebook-activity)
- [SAP HANA connector](https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-hana-overview)
- [SAP Table Application Server connector](https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-table-application-server-overview)
- [SAP BW Application Server connector](https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-bw-application-server-overview)
- [SAP BW Open Hub connector](https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-bw-open-hub-message-server-overview)
- [Lakehouse SQL analytics endpoint](https://learn.microsoft.com/en-us/fabric/data-engineering/lakehouse-sql-analytics-endpoint)
- [Cross-workspace Spark DEV smoke-test guide](docs/fabric-cross-workspace-validation.md)


## Import your existing ingestion lookup

The Skill preserves the legacy layout where `table_type` means `Master` / `Transactional` and `load_type` means `Full` / `Delta` / `Dependent Delta`. Dependency grouping is a separate `dependency_type` field.

Save your own tab-separated export privately as `private/source_lookup.tsv` (same column headers as your existing lookup). Do not commit the raw export or any customer/company-specific BW object metadata to a public repository.

```bash
python scripts/import_lookup_tsv.py private/source_lookup.tsv --output private/project-manifest.json
python scripts/validate_manifest.py private/project-manifest.json --allow-incomplete
python scripts/generate_plan.py private/project-manifest.json --output private/fabric-ingestion-plan.json --artifacts-dir private/artifacts
```

The importer preserves raw fields, maps `Full` / `Delta` / `Dependent Delta`, computes dependency depth where parent lookup rows exist, and attaches catalogue suggestions as **unapplied suggestions**. Use `--allow-incomplete` for discovery planning when a BW key or connector route still needs resolving; the generated plan reports blockers and must not be deployed until they are cleared. Because SAP and SAPBW reuse numeric IDs, it adds a stable `lookup_key` (`SOURCE:INSTANCE:TABLE`) for joins and logs while retaining the original `lookup_id`. The current lookup is the first-choice default; online/public SAP catalogues and live DDIC/BW metadata are used to flag possible improvements, not to silently overwrite configuration. The importer does not infer that a generic `SAP` source means SAP HANA: SAP Table, SAP HANA, SAP CDC, BW Application Server and BW Open Hub routes must be explicitly confirmed. Public catalog entries do not contain custom `/BIC/` or `/B1H/` BW objects from a specific company. It flags questionable key/date semantics rather than silently correcting them. In particular, it checks `MANDT`, `BKPF.CPUDT`, `PRCD_ELEMENTS.KDATU`, `KNB1.BURKS`, and the document scope of `VBPA`. It preserves the two delta fields and their semantic role suggestions, but does not assume how the two fields combine into a source predicate.

## Why there are two mandatory control tables

The user's current lookup already includes the parent-child fields `master_table_name`, `master_column`, and `dependent_delta_column`. The default design therefore combines lookup and dependency metadata into one `ingestion_lookup` row per table, with `dependencies_json` for multiple parents/composite joins. `ingestion_log` remains a separate append-only audit table. A physical `ingestion_dependency` bridge is optional only.


## Notebook parameter-cell contract

Generated notebooks use Fabric Git source `.py` format with a dedicated `# PARAMETERS CELL ********************` before runtime code. This is required for Notebook activity Base parameters to be injected correctly. See [`docs/notebook-parameters.md`](docs/notebook-parameters.md).
