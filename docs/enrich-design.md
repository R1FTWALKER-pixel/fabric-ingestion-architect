# Bronze-to-Enrich design

After Bronze ingestion is complete, inspect the Bronze schema and ask the user to approve columns per table.

## Default Enrich projection

Suggest:
- selected business columns;
- all key columns;
- primary/business date if relevant;
- update date/source version;
- approved merge tie-breaker columns (source change sequence preferred; otherwise a reliable Bronze ingestion timestamp);
- `SOURCE_SYSTEM`, `SOURCE_OBJECT`, `INGESTED_AT`, `RUN_ID` where available and approved;
- optional source hash/delete marker where approved.

Do not silently propagate sensitive or irrelevant columns.

## Notebook sequence

1. Read table configuration and parameters.
2. Resolve Bronze and Enrich table names from the manifest using explicit Lakehouse/schema/workspace identifiers; never rely on the notebook's default Lakehouse.
3. Validate that Bronze and Enrich resolve to different workspace/Lakehouse pairs.
4. Validate that all `key_columns`, `update_date_column`, and `merge_tiebreaker_columns` are present in the approved `enrich_columns`. Fail notebook generation if any are missing.
5. Require an explicit approved Spark type for every selected business column; do not silently create business columns as STRING when metadata is missing.
6. Create target schema if supported.
7. Execute `CREATE TABLE IF NOT EXISTS ... USING DELTA` in the fully qualified Enrich Lakehouse.
8. Project/cast selected columns.
9. Write null-key/invalid rows to an explicitly approved `quarantine_table`, including run ID and rejection reason. If none is approved, fail closed rather than silently dropping rows.
10. Detect conflicting payloads with identical key and complete version tuple; fail rather than selecting an arbitrary row.
11. Deterministically deduplicate using the same ordered version tuple as the MERGE.
12. `MERGE INTO` using all approved business keys.
13. Update matched rows only when the incoming version tuple is newer.
14. Insert new rows and apply the agreed soft-delete/physical-delete/tombstone policy.
15. Reconcile and append `ingestion_log` events.
16. Update Enrich checkpoint only after commit and validation.

## Date vs key semantics

- Key columns define `MERGE ON`.
- Primary date is a business/event/partition date; it is not automatically a merge key.
- Update date/version is row freshness.
- If update date is absent, ask for a source version/sequence or explicit full-refresh/snapshot approach.
- If update dates can tie (especially DATE-only fields such as AEDAT), require a source sequence/timestamp or approved Bronze ingestion timestamp as a secondary tie-breaker. Bronze must also re-extract same-day source changes using CDC/ODP/change logs or an overlap/lookback strategy; Enrich cannot process changes Bronze never copied.
- Require the update field and tie-breaker fields in `enrich_columns`; validate this before emitting notebook code.
- Compare the version tuple null-safely so a non-null source version can replace a null target version.
- Use the same ordered version tuple for both staging deduplication and MERGE freshness checks.
- If complete key/version tuples tie but payload differs, stop and request a better source sequence.

Example:

```sql
MERGE INTO target AS t
USING staged_source AS s
ON t.KEY_1 = s.KEY_1 AND t.KEY_2 = s.KEY_2
WHEN MATCHED AND (
    (t.UPDATE_DATE IS NULL AND s.UPDATE_DATE IS NOT NULL)
    OR s.UPDATE_DATE > t.UPDATE_DATE
    OR (s.UPDATE_DATE <=> t.UPDATE_DATE AND s.SOURCE_SEQUENCE > t.SOURCE_SEQUENCE)
) THEN UPDATE SET ...
WHEN NOT MATCHED THEN INSERT (...);
```

Physical deletes are generated only after explicit approval. Do not infer deletes from missing rows.

## Incremental Bronze read and physical pruning

For incremental Enrich, filter Bronze by the shared `BRONZE_BATCH_ID` (`_IA_COPY_RUN_ID`) or a persisted `INGESTED_AT` checkpoint **before** projection, conflict detection, deduplication, and shuffles. The parent pipeline should generate one `BRONZE_BATCH_ID` once, pass it to every independent/dependent/subdependent Copy child, and pass the same value to Enrich. Do not stamp each child with its own `@pipeline().RunId`, or one Enrich batch cannot select all child output.

A DataFrame predicate is a logical row filter; it does not guarantee that every physical Bronze file is skipped. For high-volume tables, inspect the Delta scan plan and file layout. If a suitable low/moderate-cardinality ingestion-date partition has large enough partitions, filter by that date as well. Do not partition by high-cardinality batch/run ID. In current Fabric Runtime 2.0 guidance, liquid clustering is generally preferred for file skipping; use partitioning mainly where concurrent writer isolation is needed and target roughly 1 GB or more per partition. This is workload-dependent; validate on representative data.

References: [Delta table partitioning](https://learn.microsoft.com/en-us/fabric/data-engineering/delta-lake-partitioning), [liquid clustering](https://learn.microsoft.com/en-us/fabric/data-engineering/liquid-clustering).


## Copy Data timestamp semantics and checkpoint overlap

`INGESTED_AT` populated by a Copy Data activity expression such as `@utcNow()` can be constant for every row emitted by that activity execution. Treat it as a batch/arrival timestamp, not a unique per-row change sequence. If one Copy batch can contain multiple versions of the same business key (CDC or overlap extraction), two different payloads may share the same `(update_date, INGESTED_AT)` tuple. In that case the generator's ambiguity guard is correct to fail; configure and project a source-provided commit sequence/change ID (ODP request/packet/record counter, CDC LSN/sequence, or another verified total-order field). Do not manufacture uniqueness from the activity timestamp.

`RUN_ID` mode is the recommended default because it selects the exact shared Copy batch ID and avoids a moving timestamp cursor. `INGESTED_AT` mode with a strict `>` checkpoint is vulnerable to overlapping/long-running Copy activities and late commits: a row written after the Enrich checkpoint advances may carry an ingestion timestamp at or below the next checkpoint boundary. If `INGESTED_AT` mode is unavoidable, use a configurable lookback/overlap window (lower bound inclusive, for example `INGESTED_AT >= last_checkpoint - overlap`) sized above the maximum Copy duration plus expected commit/visibility delay, replay the overlap idempotently, and advance the checkpoint only after Enrich commit and reconciliation. Monitor lag and periodically reconcile/backfill. Do not treat a finite lookback as a lossless guarantee when lateness is unbounded.
