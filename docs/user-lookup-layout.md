# Mapping the user's existing ingestion lookup rows

The user has supplied this established layout:

`lookup_id, source, source_table, table_type, load_type, key_column, delta_column_1, delta_column_2, master_table_name, master_column, dependent_delta_column, sink_table, raw_last_refresh_date, raw_execution_flag, is_active, enrich_execution_flag, enrich_last_refresh_date`

This is the canonical import source. Keep these fields and their meaning. Do **not** overload `table_type` with dependency grouping. The SAP and SAPBW sections reuse numeric `lookup_id` values, so add a stable `lookup_key` using `source + source_instance + source_table`; use that for dependencies and logs while preserving the original numeric ID.

## Normalization rules

| Input `table_type` | Normalized business type | Note |
|---|---|---|
| `Master` | `Master` | preserve |
| `Transactional` | `Transactional` | preserve |
| `Mater` | `Master` | probable typo; record normalization warning |
| blank/other | `NEEDS_CONFIRMATION` | don't silently guess |

| Input `load_type` | Normalized `load_type` | Derived dependency hint |
|---|---|---|
| `Full` | `FULL` | no watermark implied |
| `Delta` | `DELTA` | source delta semantics still need review |
| `Dependent Delta` | `DEPENDENT_DELTA` | parent mapping is required; if absent, mark `NEEDS_CONFIRMATION` |

`dependency_type` is calculated separately:
- no parent mapping + Full/Delta -> candidate `INDEPENDENT`;
- parent mapping resolves to a source table -> `DEPENDENT` or `SUBDEPENDENT` according to computed graph depth;
- dependent-delta with missing/unresolved parent -> `NEEDS_CONFIRMATION`;
- unresolved parent cycle -> invalid manifest.

The fields `master_column` and `dependent_delta_column` are a parent-child join mapping, not change date columns. Split comma-separated values positionally and require equal lengths. For multiple parents, preserve the legacy single-parent fields and add `dependencies_json` with an array of mappings.

## `delta_column_1` and `delta_column_2` are not self-describing

Keep the original names, but ask the user or inspect SAP DDIC/BW metadata to assign their roles. Do not silently assume the first field is creation date and second is update date.

Candidate field semantics:

| Field | Candidate meaning | Incremental warning |
|---|---|---|
| `ERDAT` | record/document creation date | captures inserts; does not necessarily capture later changes |
| `ERSDA` | material creation date | creation date, not last change |
| `AEDAT` | last change date for relevant SAP objects | candidate change indicator; verify table-specific semantics |
| `LAEDA` | material last-change date | candidate change indicator; date precision may be coarse |
| `UPDDT` | document last-update date in BKPF | candidate; verify applicable process/system |
| `UPDAT` | KNA1 date on which changes were confirmed | not a generic update timestamp; verify its use for extraction |
| `CPUDT` | date accounting document was entered | not by itself a last-modified date; pair with `CPUTM` only for creation ordering |
| `CPUTM` | time of accounting document entry | not a change timestamp |
| `KDATU` | pricing date/time in PRCD_ELEMENTS | not a row last-modified timestamp |
| `CALDAY`, `PSTNG_DATE`, `BUDAT` | business/calendar/posting date | business date, not automatically source update time |
| `FISCPER` | fiscal period | reporting period, not a watermark by itself |
| `REQTSN` | BW request technical identifier | meaningful only with BW object/request semantics |
| `DATAPAKID`, `RECORD` | BW request package/record technical identifiers | technical row identity in certain ADSO tables, not universal business keys |

## Issues flagged from the supplied sample rows

These are review flags, not automatic corrections:

1. `BKPF` has `CPUDT` in both delta columns. CPUDT is document-entry date. Review `AEDAT` and `UPDDT` as candidate update fields and keep `BUDAT` as the separate posting/business date. The correct field depends on what mutations the pipeline must capture.
2. `PRCD_ELEMENTS.delta_column_1 = KDATU` should not be assumed to be a last-modified field: KDATU is a pricing date/time. Confirm CDC or another source version/change mechanism. The pricing document number KNUMV may be related to different business document types; VBAK is only a valid parent for sales-document pricing rows.
3. `VBPA -> VBRK` is valid only when the extracted VBPA rows are specifically billing-document partners. VBPA is a general SD document partner table; confirm document category/scope and include client context.
4. `KNB1.key_column` includes `BURKS`; check whether this is a typo for `BUKRS`. KNB1 commonly uses `MANDT,KUNNR,BUKRS`; KNA1 is a plausible parent through `MANDT,KUNNR`, but the current lookup does not configure that dependency.
5. `KNVV -> KNA1`, `VBAP -> VBAK`, `VBRP -> VBRK`, `MAKT -> MARA`, `MARM -> MARA`, and `PRPS -> PROJ` are plausible standard relationships. Verify actual column names and whether parent-first child scoping is needed.
6. `VBFA` represents document flow and includes both predecessor/successor document references and document categories. Keep the configured composite key for review, add `MANDT` unless one-client filtered, and validate the exact DDIC key for the release.
7. `VTTK` commonly uses `MANDT,TKNUM`. The supplied delta columns both contain `ERDAT`, which is a creation date; review `AEDAT`/`AEZET` for subsequent changes.
8. `VTFA` is shipment document flow with a composite key including `TKNUM`, predecessor/successor document IDs, item numbers and document categories. Since your load type is Full, it can remain independent unless you intentionally choose shipment-key scoped extraction from VTTK.
9. `VFKP` is shipment-cost item data with key `MANDT,FKNUM,FKPOS`; its likely header parent is `VFKK` (`MANDT,FKNUM`), which is not in the supplied lookup. Treat VFKK as an external-parent suggestion, not an applied dependency.
10. `MATDOC` in S/4HANA commonly uses `MANDT` plus split key fields `KEY1` through `KEY6` in the underlying table. Confirm the exact source view and key representation. Do not trust `KEY1...KEY6` without confirming client and DDIC metadata.
11. `TCURR` is a reference/rate table with a compound key including `KURST,FCURR,TCURR,GDATU` and client. `GDATU` has SAP-specific inverted-date conversion semantics; it is an effective-from key, not automatically a row-update watermark.
12. `TVKTT` and `T171T` are language-dependent text tables; include `MANDT` and `SPRAS` in the real key unless extraction is explicitly client/language-scoped. The same general check applies to `T005T`, `T005U`, `T023T`, `T134T`, `TVTWT`, `TVKOT`, `TVGRT`, `TVKBT`, `TVV1T`, `TWEWT`, `TSPAT` and other text tables.
13. Many standard SAP keys are client-dependent. If `MANDT` is absent from the lookup, confirm whether the source query filters to exactly one client. If data from multiple clients is combined, client normally belongs in the key and parent-child join.
14. `is_active=0` rows remain in the configuration inventory but are excluded from default scheduling. An active child with an inactive required parent must be blocked pending user decision.
15. `raw_last_refresh_date` and `enrich_last_refresh_date` are supplied state values, not necessarily the exact persisted cursor. Ask whether they represent run dates, source watermark values, or calendar dates.
16. For `SAPBW`, custom `/BIC/` and `/B1H/` objects must be described from the actual BW metadata. `REQTSN`, `DATAPAKID`, `RECORD`, `RECORDMODE`, `UPD_DATE`, `CALDAY`, `PSTNG_DATE` and `FISCPER` have object-specific roles. Do not treat them as generic SAP database watermarks or business keys.
17. For BW ADSO-generated tables, suffix patterns such as `1`, `2`, and `3` can indicate inbound, active data and change log in some generated layouts, but confirm the ADSO technical name and physical mapping in BW metadata. Inspect request, activation and record-mode semantics.
18. `MATDOC` and other S/4HANA structures can differ from ECC physical tables and compatibility views. Confirm the actual system release and extraction object before applying a public catalogue default.

## Source precedence for defaults

Use this order:
1. User-approved current `ingestion_lookup` configuration.
2. Actual source metadata discovered from SAP DDIC/CDS/BW metadata or a Fabric source schema query.
3. Curated public SAP reference catalog included with this Skill.
4. Explicitly labelled suggestion requiring user confirmation.

Never overwrite a user's configured parent, key, load type or delta column with a public catalogue guess. Offer a comparison and ask before applying a suggestion.


## Sources for high-value SAP defaults

- BKPF field references identify `CPUDT` as the date an accounting document was entered, `AEDAT` as last document change by transaction, and `UPDDT` as last document update. `CPUDT` alone is therefore not a generic update watermark. See [BKPF field reference](https://erpsap.com/tables/bkpf/) and [BKPF technical fields](https://datapanda.eu/en/sap/table/BKPF).
- MARA references identify keys `MANDT, MATNR`, `ERSDA` as created-on, and `LAEDA` as last-change date. See [MARA table reference](https://erpsap.com/tables/mara/).
- PRCD_ELEMENTS references identify key fields including `KNUMV, KPOSN, STUNR, ZAEHK` and describe `KDATU` as a pricing timestamp. See [PRCD_ELEMENTS reference](https://www.erpexplorer.com/sap/s4/table/PRCD_ELEMENTS).
- VBPA references identify the composite key `MANDT, VBELN, POSNR, PARVW`. Its document key is not necessarily exclusive to billing documents. See [VBPA reference](https://datapanda.eu/en/sap/table/VBPA).
- KNB1 references identify `MANDT, KUNNR, BUKRS`; `BURKS` in the supplied metadata should be checked. See [KNB1 reference](https://datapanda.eu/en/sap/table/knb1).
- BW/4HANA ADSO guidance describes inbound, active-data, and change-log tables, including technical request/package/record fields in inbound and change-log structures. See [SAP Learning: ADSO tables](https://learning.sap.com/courses/upgrading-your-sap-bw-skills-to-sap-bw-4hana/working-with-the-datastore-object-advanced-_b1fbbc9a-e6ad-44bf-bfce-d5b2defa3ccb).


## Two delta columns need an explicit tracking mode

The legacy lookup has two fields, but it does not state how the extraction predicate combines them. Before building a source query, ask whether they mean:
- `CREATE_OR_CHANGE`: a created-on field and a changed-on field; often a union/OR condition with independently maintained checkpoints;
- `SEPARATE_WATERMARKS`: each field has its own persisted high-water mark;
- `COMPOSITE_CURSOR`: one lexicographic cursor with a stable tie-breaker;
- `BUSINESS_DATE_FILTER`: one field is an incremental signal and the other is only a requested business-date filter;
- `PARENT_KEY_SCOPE`: dependent delta is driven by changed parent keys, not by child timestamps;
- `CDC` or `FULL_SNAPSHOT`.

The importer preserves both configured columns and suggests semantic roles without choosing a tracking mode. Store checkpoints per field in `delta_watermark_json` when necessary. One `raw_last_refresh_date` is not enough to represent two independent watermarks.

For a child loaded using changed-parent-key scope, check whether changes to the child row itself are also captured. For example, if a text/lookup row changes without the parent master row changing, a changed-parent-only extract can miss it. Define a periodic full refresh, source change log/CDC, or another child-specific change mechanism.

## SAP value-type rules for Enrich

- Keep SAP `NUMC` identifiers as strings so leading zeros are retained.
- Convert `DATS` deliberately to a date and `TIMS` to a time; handle initial values such as `00000000`/`000000` explicitly.
- Preserve decimal precision for `CURR` and pair amounts with currency key; pair `QUAN` with its unit field before casting/aggregation.
- Treat language (`SPRAS`), client (`MANDT`), company code (`BUKRS`), plant (`WERKS`), sales area, and fiscal year as dimensions that may be part of the real key or dependency mapping.


## Additional references for supplied logistics and text tables

- `TVKTT` key fields include `MANDT`, `SPRAS`, and `KTGRD`: [TVKTT](https://datapanda.eu/en/sap/table/TVKTT).
- `T171T` key fields include `MANDT`, `SPRAS`, and `BZIRK`: [T171T](https://datapanda.eu/en/sap/table/T171T).
- `VTTK` key fields are `MANDT`, `TKNUM`; the table includes creation and last-change date/time fields: [VTTK](https://datapanda.eu/en/sap/table/VTTK).
- `VTFA` contains shipment/document-flow keys including shipment, predecessor/successor documents, item numbers and document categories: [VTFA](https://datapanda.eu/en/sap/table/VTFA).
- `VFKP` key fields are `MANDT`, `FKNUM`, `FKPOS`; `VFKK` is the shipment-cost header: [VFKP](https://datapanda.eu/en/sap/table/VFKP), [VFKK](https://datapanda.eu/en/sap/table/VFKK).
- S/4HANA `MATDOC` commonly includes client and split key components `KEY1` through `KEY6`; verify the selected table/view: [MATDOC](https://docsfortec.com/sap/S4/tables/MATDOC/).


## Reused lookup IDs across SAP and SAPBW

Your pasted SAP and SAPBW lookup sets both contain numeric IDs such as `1`, `2`, and `3`. When combined into a single Delta `ingestion_lookup`, numeric `lookup_id` is not a globally unique identity. The importer therefore preserves it as `lookup_id`/`legacy_lookup_id` and creates a stable `lookup_key` such as `SAP:DEFAULT:VBAK` or `SAPBW:DEFAULT:/BIC/AZFIACDOCA2`. Parent references, run logs, and pipeline parameters must use `lookup_key`. Add a `source_instance` value (for example DEV, QA, PROD, client/system alias) to distinguish multiple SAP landscapes.
