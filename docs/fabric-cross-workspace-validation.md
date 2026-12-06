# Fabric cross-workspace Lakehouse runtime validation

## Documented Spark table name forms

Microsoft documents these forms:

| Lakehouse mode | Same workspace | Cross workspace |
|---|---|---|
| Schema-enabled | `Lakehouse.schema.table` | `workspace.Lakehouse.schema.table` |
| Non-schema-enabled | `Lakehouse.table` | `workspace.Lakehouse.table` |

A schema-enabled Lakehouse has a default `dbo` schema. For schema-aware notebook code, the notebook's default Lakehouse must be schema-enabled or no default Lakehouse should be selected. Non-schema Lakehouses are referenced without a schema segment; the docs also describe a `dbo` compatibility naming form in some scenarios.

Reference: https://learn.microsoft.com/en-us/fabric/data-engineering/lakehouse-schemas

## Outbound access protection and IDs

Correct namespace construction does not guarantee that cross-workspace DDL/DML succeeds in every tenant. With workspace outbound access protection, cross-workspace DataFrame reads may work while Spark SQL statements can fail. A cross-workspace managed private endpoint may be necessary. For fully qualified OneLake file paths, Microsoft's guidance uses workspace and Lakehouse IDs rather than display names in the cases described by that article.

Reference: https://learn.microsoft.com/en-us/fabric/security/workspace-outbound-access-protection-data-engineering

## Required DEV smoke test

Keep `fabric.cross_workspace_runtime_validated=false` until all steps pass in a disposable DEV workspace with the same runtime, schema mode, permissions, and outbound-access controls:

1. Attach a notebook to the intended Enrich Lakehouse (or no default Lakehouse where schema-mode rules require it).
2. Read a disposable Bronze Delta table by its generated fully qualified identifier.
3. Confirm the read resolved to the intended source workspace and Lakehouse.
4. Create a disposable Enrich table using fully qualified Spark `CREATE TABLE IF NOT EXISTS ... USING DELTA`.
5. Merge synthetic rows: new key, same-day update, null target version, stale replay, and equal-version conflicting payload.
6. Read back the target and verify expected row versions and values.
7. Repeat under the actual workspace outbound-access protection and notebook execution identity.
8. Record workspace/Lakehouse IDs, schema modes, runtime version, permissions, and run ID.
9. Remove disposable test objects only after explicit approval.

Only after success may an operator set `cross_workspace_runtime_validated=true`. This is a human-approved environment gate, not something local code generation can infer.

## What local tests prove

Local tests can verify name construction, distinct Lakehouse checks, guard emission, and generated Python syntax. They cannot prove Fabric Spark catalog resolution, cross-workspace Delta `MERGE`, OneLake permissions, or workspace outbound-access behavior. Do not claim runtime compatibility from unit tests alone.
