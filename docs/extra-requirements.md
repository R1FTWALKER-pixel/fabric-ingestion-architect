# Additional design details to capture

The initial requirements often omit operational facts. Ask for them before a production design:
- exact SAP product/version, client, environment, source object type, and extraction route;
- table schemas, primary/composite keys, source version/change sequence, nullability;
- whether timestamps are UTC/local, their precision and late-arrival bound;
- how deletes are represented;
- source volume, growth, frequency, source/gateway throttling and parallel-copy ceiling;
- initial load strategy and incremental transition;
- source query/CDC retention and outage recovery/backfill window;
- Bronze table vs Files, file format, partitioning and naming;
- schema evolution and incompatible row policy;
- dependency joins, composite joins, multi-parent relations, child extraction scope;
- partial-success versus fail-fast;
- retry/timeout, concurrency, run identifiers and monitoring;
- data sensitivity/PII, retention, access model and environment separation;
- control-table owner, seed/upsert behavior and migration policy;
- Enrich target projection, transformations, dedup order, delete semantics, history/SCD needs;
- downstream refresh dependencies and SLA.

Do not present a table dependency as confirmed until a user or reliable source metadata validates it.
