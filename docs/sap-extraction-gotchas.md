# SAP extraction gotchas: high-volume tables and change tracking

## Large tables: ACDOCA and MATDOC

Treat `ACDOCA` and `MATDOC` as potential high-volume, high-impact sources. Before generating the Copy Data activity, ask for estimated row count/size, daily change volume, source release, source query/view, available partition columns, SAP peak windows, and gateway topology.

### Partitioning and parallel copy

Use the native Fabric pipeline **Copy Data activity** for Bronze ingestion. Partitioning is connector-specific:

- **SAP HANA Copy activity:** current Fabric documentation supports physical-table partition detection and dynamic-range partitioning for appropriate query scenarios. When partitioning is enabled, `Degree of copy parallelism` controls concurrent reads. Pick a suitable range column and inspect cardinality/skew before enabling it.
- **SAP Table Application Server:** check the exact Fabric connector UI/version for partitioning properties. Do not inject Azure Data Factory-only `partitionOption`/`parallelCopies` JSON into a Fabric pipeline unless the current Fabric item schema explicitly supports it. If the Fabric UI exposes compatible partition settings, use them with a measured, conservative degree.
- **SAP BW Open Hub:** use the supported Open Hub Copy Data route and its actual capabilities. Partition by request/package or supported Open Hub behavior only when metadata confirms safe boundaries.

For ACDOCA, potential slicing candidates may include fiscal year/period, company code, ledger or a source-supported range field. For MATDOC, candidate slicing may include posting date/material document/year or connector-detected physical partitions. These are not universal recommendations: a skewed partition field, low cardinality, large key gaps or mutable date field can create hot partitions or data gaps. Check the actual source schema and workload before choosing.

Do not confuse a partition column with a delta watermark or business primary date. Partition boundaries determine how a single full/incremental batch is split; watermarks determine which source changes belong to the batch.

### Concurrency and gateway throttling

- Start with conservative parallelism and a small number of concurrent table copies. Establish a source/gateway baseline, then increase gradually with SAP Basis approval and performance evidence.
- Put a maximum concurrency budget per source system/connection/gateway. Do not let `PL_INGEST_INDEPENDENT` launch every large table at maximum parallelism.
- Stagger ACDOCA and MATDOC if they contend for the same HANA/SAP application server or gateway.
- Monitor SAP CPU, database load, RFC/dialog/background work processes, network throughput, gateway CPU/memory, Copy activity throughput, source read latency and failure rates.
- Add backoff for throttling/transient failures; reduce parallelism if latency, RFC errors or gateway saturation rises.
- Use source-owner approved extraction windows for large initial loads. Consider separate initial-load and daily-delta pipeline settings.
- Record partition range, degree, throughput, rows and duration in `ingestion_log` so future runs can tune from evidence.

### Initial load vs delta

For first-time ACDOCA/MATDOC loads, design a bounded, partitioned backfill and a cutover strategy to incremental capture. Avoid running an unbounded full scan every day. For incremental batches, capture a fixed upper source boundary and preserve overlap or source sequence semantics; partition the selected batch only after its logical boundary is defined.

### Examples from common SAP heavy tables

- `ACDOCA`: do not use `FISCPER` as a last-change cursor solely because it is present. It is a fiscal period. Confirm whether a source version, change timestamp, ODP delta, or another supported extract mechanism reflects the required corrections and reversals.
- `MATDOC`: do not assume `CPUDT` and `AEDAT` alone capture every inventory change. Confirm the actual extraction view, S/4HANA release, technical key, reversal semantics and change mechanism.

## Change tracking: dates are not guaranteed CDC

Do not assume `AEDAT`, `LAEDA`, `ERDAT`, `CPUDT` or a custom date changes on every mutation. Ask the user/data owner which business operations update the field, whether deletes are visible, how late a change can arrive, and whether time precision is available.

Consider these options when date fields are insufficient:

1. **SAP change documents (`CDHDR`/`CDPOS`):** use only for object classes/fields confirmed to write change documents. Validate object class, object ID/key conversion, table/field coverage, transaction ordering, deletes and retention. They are not universal CDC for arbitrary tables.
2. **ODP / SAP DataSource delta:** ask whether a supported ODP extraction route or BW delta queue is available and what the request/subscription retention and recovery rules are.
3. **CDC/log-based route:** use only if the exact source, connector and Fabric integration path support it. Do not assume an Azure Data Factory SAP CDC connector is automatically a native Fabric Copy Data source.
4. **Source-maintained change/version field:** use if the application guarantees it updates for every relevant mutation.
5. **Periodic reconciliation/full snapshot:** use when no reliable incremental signal exists and volume/cost permit it.

Capture change operation semantics (insert/update/delete), source sequence, commit boundary, retention and reinitialization requirements before selecting the strategy.

## On-premises vs cloud connection guidance

The user creates or selects the Fabric connection and chooses the hosting/network path. The Skill should:
- ask whether the source is on-premises, cloud-hosted, or private-network hosted;
- check connector-specific gateway/driver requirements;
- for SAP HANA Copy, current Fabric guidance requires an on-premises data gateway and SAP HANA ODBC client on the gateway machine;
- for SAP Table Application Server, use the gateway/authentication route documented for the selected connector;
- for cloud sources, use the connector's supported cloud connection/network setup and do not automatically add an on-prem gateway;
- never ask for credentials in chat; credentials remain in Fabric secure connection management.

## References

- Fabric Copy Data activity: https://learn.microsoft.com/en-us/fabric/data-factory/copy-data-activity
- SAP HANA Copy activity: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-hana-copy-activity
- SAP Table Application Server connector: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-table-application-server-overview
- Copy performance/scalability: https://learn.microsoft.com/en-us/fabric/data-factory/copy-activity-performance-and-scalability-guide
- Activity retries: https://learn.microsoft.com/en-us/fabric/data-factory/activity-retries
- SAP BW Open Hub connector: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-bw-open-hub-message-server-overview
