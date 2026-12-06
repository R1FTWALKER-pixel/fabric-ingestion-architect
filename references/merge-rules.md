# Bronze-to-Enrich merge and date rules

## Distinguish the date fields

- **Business/primary date** (`primary_date_column`): date of the business event, posting, validity, or reporting period. It can be useful for partitioning, filtering and analytics. It is not automatically part of the row identity.
- **Update/change date** (`update_date_column`): field indicating source row freshness. It may be used to prevent an older replay overwriting a newer target row, but only after the source semantics are confirmed.
- **Creation date**: indicates when a row was created. It does not prove when the row was last modified.
- **Delta cursor**: persisted extraction checkpoint. It may be a timestamp, composite token, source sequence or CDC offset; it is not necessarily either date column above.

## MERGE key

Use all user-approved source primary/business key columns in the `MERGE ON` expression. Do not automatically add `primary_date_column`, partition date, delta field or update date to the merge key. Do not remove client (`MANDT`) or language/organizational key fields unless the source filter guarantees a single scope.

## Freshness condition

Preferred matched-row condition:

```sql
WHEN MATCHED AND source.source_version > target.source_version THEN UPDATE
```

If the source exposes only `update_date_column`, use it only if it reliably changes for all mutations that must be propagated. If multiple source versions can share the same timestamp, add a source change sequence, transaction ID or other total-order tie-breaker.

Do not use arbitrary file row order, `dropDuplicates()` without ordering, or a business date as the freshness signal.

## Missing update date/version

Stop and ask for an approved alternative:
- source sequence/version;
- CDC operation/LSN/ODP request token;
- full snapshot comparison;
- explicitly approved replace/reload strategy;
- append-only immutable event contract.

Do not default to unconditional matched-row updates without explaining replay and regression risks.

## Deduplication

Deduplicate staging by all merge keys using a deterministic order:
1. source log sequence/version;
2. transaction/change sequence;
3. update timestamp plus source event ID;
4. if no total order exists, stop and request a tie policy.

## Delete behavior

Do not infer deletes from absence in an incremental batch. Use explicit CDC deletes, tombstones or soft-delete flags, or a deliberate source-target snapshot comparison. Ask whether Enrich should physically delete, soft delete, or retain tombstones.

## CREATE then MERGE

The notebook should create the target with `CREATE TABLE IF NOT EXISTS ... USING DELTA` before performing the first `MERGE INTO`. DDL types should come from the approved Bronze/Enrich column metadata, not inferred blindly from a transient DataFrame and not defaulted silently to STRING. The generator fails if a selected business column has no explicit type. Validate an existing target's schema and propose a migration for differences; do not overwrite it.

## Checkpoint commit

The Enrich checkpoint advances only after Delta commit and reconciliation. If target commit succeeds but log/checkpoint update fails, retry must be safe because the MERGE is idempotent and freshness-guarded.


## Projection invariants (generation-time checks)

Before emitting a notebook, require every `key_columns` entry to be present in `enrich_columns`, and require `update_date_column` to be present in `enrich_columns`. Every `merge_tiebreaker_columns` field must also be selected. Fail generation with a clear error; do not emit a notebook that will fail later after projection.

## Same-day changes and null target versions

A DATE-only update field such as SAP `AEDAT` cannot distinguish two updates on the same day. A secondary Enrich tie-breaker only helps after the Bronze Copy Data process has re-extracted the changed source row. The Bronze extraction must therefore use a source-supported CDC/ODP/change-log route or a safe overlap/lookback window; a downstream `INGESTED_AT` column cannot recover a source mutation that Bronze never copied. Use an approved ordered version tuple:

1. source sequence/change counter (preferred, e.g. a verified time/change-sequence field);
2. source high-precision update timestamp;
3. for current-state ingestion, a Bronze ingestion timestamp such as `INGESTED_AT` as a secondary version, if the Bronze process guarantees it is populated and reflects later observed snapshots.

Persist all version tuple fields in Enrich. Deduplication ordering and MERGE freshness comparison must use exactly the same tuple. Generate a null-safe lexicographic comparison: a non-null incoming version is newer than a null target version; equal update dates fall through to the tie-breaker; equal complete tuples are idempotent no-ops. If different payloads share the same key and full version tuple, fail and request another source sequence instead of selecting an arbitrary row.

`RUN_ID` may help trace a run but should not be treated as chronological ordering unless its format and semantics explicitly guarantee monotonic order. A run identifier alone is not a reliable same-day change clock.

## Lakehouse resolution

Never rely on the notebook's default Lakehouse when Bronze and Enrich are separate. Generate fully qualified Spark table identifiers from the manifest:
- schema-enabled, same workspace: `Lakehouse.schema.table`;
- schema-enabled, cross-workspace: `workspace.Lakehouse.schema.table`;
- non-schema-enabled, same workspace: `Lakehouse.table`;
- non-schema-enabled, cross-workspace: `workspace.Lakehouse.table`.

The Bronze read, Enrich `CREATE TABLE IF NOT EXISTS`, and `MERGE INTO` target must each use their corresponding fully qualified identifier. Validate that Bronze and Enrich resolve to different workspace/Lakehouse pairs. Cross-workspace Spark SQL may still be blocked by workspace outbound access protection even where DataFrame reads work; keep `cross_workspace_runtime_validated=false` until a DEV read/create/merge smoke test succeeds. Follow the runtime gate in `docs/fabric-cross-workspace-validation.md`. References: https://learn.microsoft.com/en-us/fabric/data-engineering/lakehouse-schemas and https://learn.microsoft.com/en-us/fabric/security/workspace-outbound-access-protection-data-engineering.

## Invalid keys and quarantine

If an approved `quarantine_table` is supplied, the generated notebook writes invalid-key rows there with run ID, rejection reason and quarantine timestamp before continuing with valid rows. The quarantine table is Lakehouse-qualified in the Enrich Lakehouse and must be a distinct approved object. If no quarantine destination is configured and approved, the generated notebook fails the batch closed with a clear error. Never silently filter invalid keys and proceed, and never claim rows were quarantined when no write occurred.


## Fabric Notebook activity parameter injection

Generated `.py` artifacts must use Fabric Git source notebook format with a dedicated `# PARAMETERS CELL ********************` before runtime code. Declare `BRONZE_RUN_ID`, `BACKFILL_MODE`, `BRONZE_INGESTION_DATE`, and `ENRICH_LAST_PROCESSED_AT` there. Fabric inserts supplied Base parameters in a new cell immediately after the parameter cell. Never redeclare or reassign those variables in later cells; use derived variables such as `_BACKFILL_MODE`. Required string parameters default to empty strings and are validated with empty-value guards, not sentinel strings.

See `docs/notebook-parameters.md` and the official [Fabric notebook authoring/parameters guide](https://learn.microsoft.com/en-us/fabric/data-engineering/author-execute-notebook).
