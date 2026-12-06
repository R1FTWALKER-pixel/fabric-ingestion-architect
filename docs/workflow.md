# Workflow and orchestration

## Main/default hierarchy

```text
PL_INGEST_MAIN
  1. NB_BOOTSTRAP_CONTROL_TABLES
  2. PL_INGEST_INDEPENDENT          (dependency level 0)
  3. PL_INGEST_DEPENDENT            (dependency level 1)
  4. PL_INGEST_SUBDEPENDENT         (dependency level 2)
  5. PL_INGEST_SUBDEPENDENT         (dependency level 3 ... maximum DAG depth)
  6. NB_FINALIZE_INGESTION_RUN
```

The main pipeline waits for each required child. A subdependent level starts only when all its required parents are marked Bronze-successful.

## Reusable child design

A parameterized child pipeline can process table metadata from `ingestion_lookup`. Parameters include `lookup_id`, source connection reference, source schema/table, load type, key columns, delta fields, parent scope, Bronze destination, and run ID.

Do not generate one pipeline per table by default. Use a generic child if connector/activity schemas permit parameterization. Generate a dedicated pipeline only when source connectors or per-table settings require structurally different activities.

## Execution behavior

- Independent tables: controlled parallelism, subject to gateway/source limits.
- Dependent tables: only after required parents succeed.
- Subdependent tables: execute by increasing dependency depth.
- Partial success: branch continuation/fail-fast behavior must be user-confirmed.
- A failed parent blocks its descendants; unrelated branches may continue only under approved partial-success policy.

Fabric currently has an Invoke pipeline activity; inspect the current definition and its connection requirements instead of copying legacy ADF syntax.
