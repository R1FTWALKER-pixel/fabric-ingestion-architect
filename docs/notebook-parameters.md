# Fabric notebook parameters and source format

## Use Fabric Git source `.py` notebook format

Generated PySpark notebooks must not be emitted as one flat `.py` script if they are intended to be imported as a Fabric Notebook item or committed in Fabric Git format. Use the Fabric source framing:

```python
# Fabric notebook source

# METADATA ********************
# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   },
# META   "dependencies": {}
# META }

# PARAMETERS CELL ********************
BRONZE_RUN_ID = ''
BACKFILL_MODE = False
BRONZE_INGESTION_DATE = ''
ENRICH_LAST_PROCESSED_AT = ''

# METADATA ********************
# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************
# Runtime imports and processing logic follow here.
```

The Notebook activity looks for the parameter cell and the execution engine inserts a new cell after it containing the values passed in Base parameters. Variables declared in the parameter cell must not be reassigned later, or the generated code can overwrite the injected values. Keep parameter handling in a later cell by deriving new variables (for example `_BACKFILL_MODE`) rather than mutating the parameter itself.

Use an empty string as the default for required string parameters, and fail with a clear message when the injected value remains empty. Do not use sentinel strings like `SET_FROM_PIPELINE_PARAMETER:...`; they are not actual pipeline parameters and can be accidentally overwritten.

Recommended mapping:

| Notebook parameter variable | Pipeline value |
|---|---|
| `BRONZE_RUN_ID` | Shared `BRONZE_BATCH_ID` created in `PL_INGEST_MAIN` |
| `BACKFILL_MODE` | `IS_BACKFILL` pipeline parameter |
| `BRONZE_INGESTION_DATE` | Approved partition date, only when configured |
| `ENRICH_LAST_PROCESSED_AT` | Current Enrich checkpoint, only for `INGESTED_AT` mode |

## Validation

- Parse/compile the `.py` source as Python to ensure the Fabric markers remain comments and code is valid.
- Test the parameter cell independently.
- Simulate Fabric injection by executing assignments into the namespace after the parameter cell.
- Assert the later runtime cells do not assign to any parameter variable.
- In a DEV workspace, attach the generated notebook to the intended default Lakehouse if needed, select it in a Notebook activity, and verify Base parameters auto-populate with the exact names and default types.

## Official documentation

- [Fabric notebook authoring and parameters cell](https://learn.microsoft.com/en-us/fabric/data-engineering/author-execute-notebook)
- [Fabric Notebook activity and auto-populated Base parameters](https://learn.microsoft.com/en-us/fabric/data-factory/notebook-activity)
- [Fabric Notebook item definition and `notebook-content.py` format](https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/definitions/notebook-definition)
