# Bronze ingestion using Fabric Copy Data activity

## Core rule

For source-to-Bronze movement, the default activity is the native Microsoft Fabric Data Factory pipeline **Copy Data** activity. Do not require a separate custom data-ingestion connector or a separate agent-side connector. The source connector is selected inside the Copy Data activity and is backed by a Fabric Connection that the user creates or selects.

There are two different connections that must not be confused:
- **Fabric MCP connection:** lets Claude Code/Codex inspect or operate Fabric items, if supported by the agent.
- **Copy Data source connection:** the user's secure Fabric connection to SAP/database/cloud source, selected in the activity.

The user normally creates/selects this connection in Fabric UI. The Skill may guide the setup and use an existing connection discovered through approved MCP read operations, but it must never ask for source credentials in chat.

## Source and destination mapping

For each Copy Data activity, confirm:
- source connector/route, source connection, source object or query;
- on-premises gateway or cloud/private-network path;
- query/table mode and source filters;
- source column projection/mapping;
- destination Lakehouse connection/item, Tables vs Files, table/folder name;
- sink write behavior (append/overwrite or supported alternative);
- partition strategy, degree of copy parallelism and concurrency budget;
- timeout, retry and failure behavior.

The Fabric Copy Data UI may ask for a destination connection as well as a destination Lakehouse item. Use the actual current UI/API schema rather than assuming a universal connection-reference format.

## On-premises vs cloud setup

Ask the user whether each source is:
- on-premises in a data center;
- cloud-hosted with public endpoint;
- cloud-hosted inside a private network/VNet;
- reached through a gateway or private connectivity service.

Then consult the exact connector's Fabric setup documentation. Some SAP source connectors require an on-premises gateway and client drivers even though the destination is a cloud Lakehouse. Cloud-hosted does not automatically mean no gateway; network/private-endpoint requirements are connector-specific.

Guide the user through: create/select connection, choose authentication type, select gateway if the connector requires it, test connection, then select it in Copy Data. Credentials must stay in Fabric's secure connection store.

## Supported capability validation

Use `docs/sap-connector-capabilities.md` and the current Fabric connector matrix. For example:
- SAP HANA Database Copy Data source uses an SAP HANA connection; current Fabric guidance requires an on-premises gateway and SAP HANA ODBC driver on the gateway machine.
- SAP Table Application Server route supports Pipeline Copy activity through an on-premises gateway in the current connector matrix.
- SAP BW Application Server is currently Dataflow Gen2-oriented; SAP BW Open Hub is a distinct Pipeline Copy route.

If the requested source is not supported by Copy Data in Fabric, explain and offer a supported alternate route. Do not fabricate a Copy Data activity schema.

## Data copy vs transformations

Bronze Copy Data should land source data with minimal transformation. Use source-side query/filter only when approved and supported. Do not put business/reporting logic (e.g. MB52/SQ00 report calculations) into this ingestion Skill. Transformations from Bronze to Enrich belong in Stage 9–10 notebooks.

Do not assume Copy Data will do a Delta `MERGE`. If replay-safe Bronze semantics require merge/upsert, land to a run-scoped staging object and use a separate approved Spark notebook to commit idempotently.

## Copy activity JSON

Generate the activity only after source connector type, destination type, and connection references are known. `source` and `sink` `type` values and `typeProperties` differ by connector. Do not reuse legacy ADF JSON properties or unsupported Fabric connector fields. In chat mode, unresolved fields must remain explicit placeholders and the output must be marked as a blueprint, not deployable JSON.

## Official references

- Copy Data activity: https://learn.microsoft.com/en-us/fabric/data-factory/copy-data-activity
- Connector overview: https://learn.microsoft.com/en-us/fabric/data-factory/connector-overview
- SAP HANA Copy activity: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-hana-copy-activity
- SAP Table Application Server: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-table-application-server-overview
- Copy performance guide: https://learn.microsoft.com/en-us/fabric/data-factory/copy-activity-performance-and-scalability-guide

## Shared batch lineage for downstream Enrich

`PL_INGEST_MAIN` should create one logical `BRONZE_BATCH_ID` at the beginning of the run (for example with a pipeline GUID expression) and pass it as a parameter to every invoked child pipeline. Each Copy Data activity stamps that same value into Bronze as `_IA_COPY_RUN_ID` using Additional columns where the selected connector supports it. Also stamp `INGESTED_AT` for operational lineage and normal-arrival tie-breaking. Pass the same batch ID to the Enrich notebook.

Do not use each child pipeline's own `@pipeline().RunId` as the row batch marker: those IDs differ by child and the Enrich notebook would have to know all child run IDs. If Additional columns are unsupported for the chosen connector, pause and design a run-scoped staging path/table or another supported batch-identification mechanism. Do not generate a notebook that assumes a marker which Copy Data never writes.


## Ingestion timestamp is batch metadata, not a unique row sequence

A Copy Data Additional column value such as `@utcNow()` may be evaluated once per activity execution and reused for all rows copied by that activity. Therefore, multiple row versions for the same key in one batch can share the same `INGESTED_AT`. Use it for lineage and current-arrival tie-breaking only when one payload per key/version is expected. If CDC, change packets, or lookback reads may contain multiple source versions for a key, require a source-provided sequence/version (such as ODP request/packet/record ordering or a CDC log sequence) and project it into Bronze and Enrich.

Prefer the shared `BRONZE_BATCH_ID` / `_IA_COPY_RUN_ID` filter for Enrich. Avoid strict `INGESTED_AT > last_checkpoint` as the default: long-running Copy activities and late commits can land after the next checkpoint has moved. If timestamp checkpointing is unavoidable, require an inclusive lookback/overlap sized above the maximum Copy duration plus source commit/visibility delay, deduplicate/MERGE idempotently, and perform periodic reconciliation/backfill. A finite overlap is not a lossless guarantee when lateness is unbounded.
