# SAP table dependency starter catalogue

This is a **starting reference**, not a guaranteed dependency map for every SAP ECC, S/4HANA, BW, or customer system. Confirm table availability, key definitions, extensions, client handling, and join semantics from SAP DDIC/CDS/BW metadata and the data owner before classifying or filtering a load.

A table is not automatically `DEPENDENT` just because it has a foreign-key-like relationship. Mark it dependent in the ingestion DAG only when its extraction, correctness, or approved child-scope logic requires the parent to be loaded first. If both can be independently extracted in full, they may be independent for ingestion scheduling even though a relationship exists for downstream modeling.

## Common relational SAP patterns

| Parent / common anchor | Child / related object | Common join | Likely graph relationship when parent-scoped extraction is required | Notes |
|---|---|---|---|---|
| `MARA` (material general data) | `MAKT` (material descriptions) | `MATNR`; language key `SPRAS` distinguishes descriptions | `MAKT` depends on `MARA` | Master/text pattern. Include language in the text-table business key. |
| `MARA` | `MARM` (units of measure) | `MATNR` | `MARM` depends on `MARA` | Material-specific units. Confirm alternative units and conversion fields. |
| `MARA` | `MARC` (plant data) | `MATNR`; `WERKS` is plant dimension | `MARC` depends on `MARA` and plant context | Composite business semantics; plant-level data. |
| `MARA` | `MVKE` (sales data) | `MATNR`; sales area `VKORG`, `VTWEG` | `MVKE` depends on `MARA` and sales-area context | A parent-child map can have more than one parent dimension. |
| `KNA1` (customer general) | `KNB1` (company-code data) | `KUNNR`; `BUKRS` is company code | `KNB1` depends on `KNA1` | Customer master by company code. |
| `KNA1` | `KNVV` (sales-area data) | `KUNNR`; `VKORG`, `VTWEG`, `SPART` | `KNVV` depends on `KNA1` and sales-area context | Composite business key typically includes customer and sales-area fields. |
| `LFA1` (vendor general) | `LFB1` (company-code data) | `LIFNR`; `BUKRS` | `LFB1` depends on `LFA1` | Vendor master by company code. |
| `LFA1` | `LFM1` (purchasing-org data) | `LIFNR`; `EKORG` | `LFM1` depends on `LFA1` | Vendor master by purchasing organization. |
| `EKKO` (purchasing document header) | `EKPO` (purchasing document item) | `EBELN` | `EKPO` depends on `EKKO` | Header/item. Item key generally includes `EBELN`, `EBELP`. |
| `VBAK` (sales document header) | `VBAP` (sales document item) | `VBELN` | `VBAP` depends on `VBAK` | Header/item. Item key generally includes `VBELN`, `POSNR`. |
| `VBAP` | `VBEP` (schedule lines) | `VBELN`, `POSNR` | `VBEP` is subdependent on `VBAP` | Composite parent key; schedule-line key also includes schedule-line number. |
| `LIKP` (delivery header) | `LIPS` (delivery item) | `VBELN` | `LIPS` depends on `LIKP` | Item key includes delivery and item number. |
| `VBRK` (billing header) | `VBRP` (billing item) | `VBELN` | `VBRP` depends on `VBRK` | Item key includes billing document and item number. |
| `BKPF` (accounting header) | `BSEG` (accounting line item) | `BUKRS`, `BELNR`, `GJAHR` | `BSEG` depends on `BKPF` | Composite document identity; validate ledger-specific data model in S/4HANA. |

These are familiar patterns, but system releases, append structures, CDS views, custom tables, and extraction objects can change the appropriate mapping. Always inspect actual metadata.

## Example default classification for selected tables

If the source is a relational SAP database and the user chooses these objects for a parent-first extraction:

```text
Level 0 — INDEPENDENT
  MARA
  KNA1
  LFA1
  EKKO
  VBAK
  LIKP
  VBRK
  BKPF

Level 1 — DEPENDENT
  MAKT  -> MARA
  MARM  -> MARA
  MARC  -> MARA
  MVKE  -> MARA
  KNB1  -> KNA1
  KNVV  -> KNA1
  LFB1  -> LFA1
  LFM1  -> LFA1
  EKPO  -> EKKO
  VBAP  -> VBAK
  LIPS  -> LIKP
  VBRP  -> VBRK
  BSEG  -> BKPF

Level 2 — SUBDEPENDENT
  VBEP  -> VBAP
```

This graph is illustrative. It does not imply that all listed tables must be sequentially loaded in every project. For full-table extracts that don't depend on parent keys, the tables can be loaded independently and relationships are validated later in Enrich.

## S/4HANA differences to check

- The inventory management material document model changed in S/4HANA. `MATDOC` is central; old `MKPF`/`MSEG` access may be through compatibility views or depend on release/configuration. Do not assume ECC physical-table behavior in S/4HANA.
- Some classic status tables such as `VBUK` and `VBUP` have changed in S/4HANA; status may be represented differently or exposed through compatibility mechanisms.
- Financial data models may use `ACDOCA` as the Universal Journal line-item table. Do not force a classic `BKPF`/`BSEG` ingestion model without confirming the reporting/extraction requirement and system release.
- Prefer released CDS views or approved extraction interfaces where required by the user's SAP architecture and licensing.

## SAP BW is a different dependency model

Do not treat BW InfoProviders as a flat list of HANA tables by default.

The logical flow may be:

```text
Source System / DataSource
  -> Transformation
  -> Data Transfer Process (DTP)
  -> ADSO
  -> CompositeProvider (join/union / virtual layer)
  -> BW Query
  -> Open Hub Destination (if used for extraction)
```

Important distinctions:
- An ADSO is a BW persistence/modeling object; its physical activation/request tables are implementation details and can vary.
- A CompositeProvider is a virtual modeling layer that can combine providers by joins or unions; it does not necessarily persist a separate dataset.
- A BW Query is a semantic/reporting object, not the same as an extractable relational table.
- An Open Hub Destination is an intentional outbound extraction interface. Capture its provider lineage, delta behavior, request handling, and deletion semantics.
- The skill should model BW logical dependencies based on BW metadata/lineage, not infer them from generated `/BIC/*` or `/BI0/*` physical table names.

For BW, ask which logical object or Open Hub destination is the source, whether the extract is full or delta, how requests are identified, and whether the source can expose deletes/record mode.

## Questions before finalizing any SAP graph

1. ECC, S/4HANA on-premise, S/4HANA Cloud, BW, or BW/4HANA? Exact release?
2. Is extraction from HANA SQL tables/views, SAP Table connector, BW Application Server, or BW Open Hub?
3. Are the listed tables full-extracted or parent-key-filtered?
4. Are relationships from DDIC, CDS associations, BW lineage, or data-owner confirmation?
5. Do joins include client (`MANDT`), company code, plant, sales org, language, fiscal year, or other context keys?
6. Are custom `Z*` tables and appended fields involved?
7. Which columns capture change events, and how are deletes represented?

## References

- Microsoft SAP data extraction routes: https://learn.microsoft.com/en-us/azure/sap/workloads/extract-sap-data
- SAP BW modeling flow (InfoObjects, ADSOs, CompositeProviders, queries): https://learning.sap.com/courses/getting-started-building-an-on-premise-data-warehouse-using-sap-bw-4hana/outlining-the-data-flow_e7ca1018-af16-4f69-ba13-ca8e5f420f65
- SAP S/4HANA inventory data model note for MATDOC: https://help.sap.com/docs/SAP_S4HANA_ON-PREMISE/8308e6d301d54584a33cd04a9861bc52/75bcb6531de6b64ce10000000a174cb4.html


## How the Skill uses the default catalogue

The public `catalogs/sap-default-catalog.json` includes common keys, date-field candidates, and parent-child suggestions for standard SAP tables and selected text tables. Relationship confidence is labelled; the catalogue never overwrites the user's lookup. For a text table such as `MAKT` or `T005T`, the suggested parent relationship is for lookup and optional parent-scoped scheduling. A full text-table refresh may be more correct than changed-parent-only loading if text rows can change independently.

BW customer-generated names from an actual workspace (for example `/BIC/A...` or `/B1H/AD...`) are deliberately not published as catalogue entries. Keep those in a private local manifest or tenant metadata discovery result, and confirm ADSO role, request semantics, keys, and delta behavior from BW metadata.
