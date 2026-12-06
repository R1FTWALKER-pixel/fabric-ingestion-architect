# SAP table semantics and field interpretation

This is reference material for dependency design and field interpretation. It is not a substitute for the actual SAP DDIC/CDS/BW metadata of the connected system. Verify release, client, append structures, custom fields, and extraction object before applying any default.

## Table classification vs dependency

- `Master` / `Transactional` / `Text` describe the business role (`table_type`).
- `INDEPENDENT` / `DEPENDENT` / `SUBDEPENDENT` describe orchestration dependency (`dependency_type`).
- A relational parent-child relationship does not automatically require sequential ingestion. If both objects can be full-extracted independently, they can run in parallel; parent-first ordering is required only where the approved extraction/filter logic requires it.
- Do not infer relationships from table names alone. Verify DDIC foreign keys, CDS associations, BW lineage, functional documentation, or data-owner confirmation.

## Keys and SAP client semantics

Many SAP tables are client-dependent. If `MANDT` is absent from the configured key, ask whether the source is filtered to exactly one client. If multiple clients can coexist in Bronze/Enrich, client context usually belongs in the row key and parent-child joins.

Common candidate relationships (validate actual DDIC keys and join columns):

| Parent | Child | Candidate join | Notes |
|---|---|---|---|
| MARA | MAKT | MANDT, MATNR | Language key `SPRAS` also belongs to the text row key. |
| MARA | MARM | MANDT, MATNR | Unit key `MEINH` distinguishes units of measure. |
| MARA | MARC | MANDT, MATNR | Plant `WERKS` is part of plant-level identity. |
| KNA1 | KNB1 | MANDT, KUNNR | Company code `BUKRS` differentiates company-code segments. |
| KNA1 | KNVV | MANDT, KUNNR | Sales area adds VKORG, VTWEG, SPART. |
| LFA1 | LFB1 | MANDT, LIFNR | Company code `BUKRS`. |
| EKKO | EKPO | MANDT, EBELN | Item number `EBELP` differentiates item rows. |
| VBAK | VBAP | MANDT, VBELN | Item number `POSNR`. |
| VBAP | VBEP | MANDT, VBELN, POSNR | Schedule-line number completes child identity. |
| LIKP | LIPS | MANDT, VBELN | Delivery item number `POSNR`. |
| VBRK | VBRP | MANDT, VBELN | Billing item number `POSNR`. |
| BKPF | BSEG | MANDT, BUKRS, BELNR, GJAHR | Accounting document identity is composite. |

These are suggestions only. Check whether parent-first extraction is actually needed and whether the selected SAP connector supports the proposed child filter.

## SAP field types and preservation

- `NUMC`: preserve leading zeros; do not automatically cast to integer.
- `DATS`: interpret as SAP date, validate sentinel/initial values and convert under an explicit rule.
- `TIMS`: interpret as SAP time; combine with date only when source semantics justify it.
- `CURR`: preserve the amount together with the related currency key (for example `WAERS`).
- `QUAN`: preserve the quantity together with its unit key.
- `DEC` / packed decimals: maintain precision/scale; do not cast financial amounts to floating point without an explicit tolerance policy.
- Language-dependent text tables require language in the key or a confirmed language filter.
- BW technical fields such as `REQTSN`, `DATAPAKID`, `RECORD`, `RECORDMODE`, `UPD_DATE`, `CALDAY`, `PSTNG_DATE` and `FISCPER` are object-specific. Do not assume they are universal business keys or watermarks.

## Delta field interpretation examples

| Field | Common meaning | Ingestion implication |
|---|---|---|
| ERDAT / ERSDA | Creation date on relevant objects | Captures creation; does not necessarily detect later updates. |
| AEDAT | Change date on relevant objects | Candidate change indicator, but table-specific reliability must be verified. |
| LAEDA | Material last-change date in common material context | Candidate update indicator; date precision may be coarse. |
| UPDDT | Update-date field in certain document structures | Verify object-specific semantics and update coverage. |
| CPUDT / CPUTM | Entry date/time | Entry ordering, not a general row-modification timestamp. |
| BUDAT / PSTNG_DATE | Posting/business date | Event date; not automatically a change watermark. |
| KDATU | Pricing date/time in pricing context | Not a generic last-modified timestamp. |
| FISCPER | Fiscal period | Reporting period; not a row-change token by itself. |

A pair of `delta_column_1` and `delta_column_2` is ambiguous until the user tells you whether it means creation/change alternatives, two independent cursors, a composite cursor, or a delta field plus business-date filter. Never invent an OR predicate.

## SAP change-document and ODP/CDC routes

If date-based fields do not reliably represent all relevant mutations, ask whether the source has:
- change documents via `CDHDR` / `CDPOS` for the relevant object classes and fields;
- ODP extraction / DataSources / BW delta queue;
- a supported CDC connector or log-based change stream;
- an explicit application change log or source-provided sequence.

`CDHDR`/`CDPOS` are not universal CDC for every table. They capture changes only where the relevant SAP application/object is configured to write change documents, and object IDs/field names need correct interpretation. Verify coverage of inserts, updates, deletes and all required fields before treating it as complete.

ODP/CDC is connector- and system-specific. Do not assume that an Azure Data Factory SAP CDC route is automatically available as a native Fabric Copy Data source. Verify the currently supported Fabric connector route and offer a supported intermediate integration route if necessary.

## S/4HANA cautions

- `MATDOC` is central to the S/4HANA inventory material document model; old `MKPF`/`MSEG` assumptions may not match the physical extraction object or compatibility view.
- Financial models may use `ACDOCA` as the Universal Journal line-item source. Confirm ledger/company/fiscal-year dimensions and actual technical keys.
- Some classic status and compatibility tables differ from ECC physical-table behavior.
- Prefer approved released CDS views or sanctioned extraction interfaces when required by the SAP architecture.

## Further table catalogue

See `docs/sap-table-dependency-starter.md` and `catalogs/sap-default-catalog.json` for starter suggestions. Do not silently overwrite a user lookup with catalogue values.
