# Pipeline rerun, resume and recovery design

## Questions to confirm

- Does the user prefer resume from the failed table/dependency level or restart the affected subtree?
- Are source records stable between the original run and rerun?
- Are Copy Data writes append, overwrite, or staged by batch/run ID?
- Does the target write support idempotent replay?
- Did any parent table change after the failed run?
- Are lookup configuration, pipeline definition and connection mappings unchanged?

## Recommended default: resume at the failed table/level when safe

For a failure at dependency level 2:
1. Read the failed parent and child pipeline run IDs from `ingestion_log` and Fabric monitoring.
2. Confirm all required parent tables at levels 0 and 1 have `SUCCESS` for the same logical ingestion batch or an approved reusable prior batch.
3. Confirm their checkpoint/run state and source snapshot assumptions remain valid.
4. Confirm the table manifest/config version, source connection mapping, query/filter, partition plan and sink behavior have not changed.
5. Re-run only failed/incomplete tables from level 2 (and their descendants) if parent data and dependency graph remain valid.
6. If a parent has changed, parent success is missing, the config/graph changed, or the source boundary is no longer trustworthy, rerun the earliest affected parent and its dependent subtree in topological order.

Do not rerun all independent parents by default just because one subdependent table failed. Conversely, do not resume a child on the assumption that old parent data is valid without checking its run/config lineage.

## Copy Data retry and rerun behavior

- Configure bounded retries for transient failures (network interruption, throttling, temporary service outage). Use increasing delay/backoff where suitable; do not retry permanent schema/permission errors indefinitely.
- Fabric Monitoring supports rerunning a pipeline from the whole pipeline, failed activities, or selected activities in the current monitoring experience. Verify the actual available action and use it only when its semantics fit this pipeline.
- Do not assume file-level Copy resume semantics apply to tabular SAP Copy Data. For tabular loads, design around replay from the beginning of that Copy activity unless the connector explicitly documents more granular resume behavior.
- Keep activity configuration and source ranges stable when retrying a run whose partial output is being resumed.

## Idempotent Bronze landing

A Copy Data activity may append duplicate rows if its entire tabular batch is replayed into the same target. The Skill must inspect the chosen Lakehouse sink write behavior and propose one of:
- run-scoped staging table/folder, followed by a validated idempotent commit/merge into the canonical Bronze target;
- deterministic overwrite of an explicitly bounded partition/range, if supported and approved;
- append-only raw batch landing with `run_id`/`batch_id`, plus downstream deduplication and a replay ledger.

Never assume Copy Data itself performs a Delta MERGE. If the required Bronze semantics need `MERGE`, use an approved post-copy Spark notebook and document the staging boundary.

## Run ledger requirements

For each table/activity record at least:
- `run_id`, `parent_run_id`, `activity_run_id` where available;
- `lookup_key`, dependency level, manifest/config version;
- source connection alias and target Lakehouse/table;
- source range, watermark/ODP token, partition range;
- status, start/end, retry attempt;
- rows read/written/rejected, checksum or reconciliation metrics;
- checkpoint before/after and commit status.

Write append-only `STARTED`, `SUCCESS`, `FAILED`, `RETRY`, `SKIPPED`, and `RECONCILED` events. Do not update away the audit trail.

## Checkpoint and exactly-once language

At-least-once extraction plus idempotent target application is the safe default. Advance a source checkpoint only after the Bronze target commit and reconciliation succeed. If target commit succeeded but checkpoint write failed, replay must not duplicate or regress the target. Do not claim end-to-end exactly-once without an atomic source/target/checkpoint protocol.

## When to choose full subtree restart

Restart from the earliest affected ancestor if:
- a parent table's successful output has changed or been replaced;
- dependency graph or join keys changed;
- a source watermark/ODP request expired and must be reinitialized;
- copy query/partition ranges changed and existing partial staging cannot be identified safely;
- the target was manually changed or the prior merge outcome cannot be reconciled;
- control-table state is inconsistent or incomplete.

## References

- Fabric monitor/rerun: https://learn.microsoft.com/en-us/fabric/data-factory/monitor-pipeline-runs-new-monitoring-hub
- Fabric retries: https://learn.microsoft.com/en-us/fabric/data-factory/activity-retries
- Fabric Copy Data activity: https://learn.microsoft.com/en-us/fabric/data-factory/copy-data-activity

## Shared batch ID and retry semantics

Generate a stable `BRONZE_BATCH_ID` once in `PL_INGEST_MAIN` and pass it to every child Copy pipeline and Enrich notebook. The default is the parent pipeline run ID; an explicit `BRONZE_BATCH_ID_OVERRIDE` can be used to deliberately replay the same logical batch. Also propagate `IS_BACKFILL` to child pipelines and the Enrich notebook. If a child Copy activity is retried as part of the same logical run, retain the same batch ID so existing batch rows can be identified and reconciled. If the orchestrator creates a new logical run, generate a new batch ID and let Enrich apply the same key/version MERGE idempotently. Record both Fabric pipeline run IDs and the shared logical batch ID in `ingestion_log`.

A new batch ID does not make Copy Data's append behavior idempotent by itself. Choose/approve append, overwrite, or run-scoped staging behavior and reconcile duplicates explicitly. Never overwrite a Bronze partition/range until its exact scope is known and approved.
