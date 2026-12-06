# Connection approval matrix

Present this matrix and ask for approval before generating or creating activities.

| Logical role | Candidate display name | Connection ID | Gateway | Identity/auth | Activities |
|---|---|---|---|---|---|
| SAP HANA source | `<candidate>` | `<guid>` | `<gateway>` | `<auth kind>` | Copy/Lookup |
| SAP Table/BW Open Hub source | `<candidate>` | `<guid>` | `<gateway>` | `<auth kind>` | Copy/Lookup |
| Bronze sink | `<candidate>` | `<guid>` | N/A | `<identity>` | Copy |
| Enrich Lakehouse | `<candidate>` | `<guid>` | N/A | `<identity>` | Notebook |
| Control Lakehouse | `<candidate>` | `<guid>` | N/A | `<identity>` | Bootstrap/logging |
| Invoke pipeline | `<candidate>` | `<guid>` | N/A | Org account/SP/WI | Parent-child |
| Notebook execution | `<identity>` | `<id>` | N/A | Workspace identity/user | Notebook activity |

Rules:
- Candidate names and IDs must be discovered from the current Fabric tenant, never guessed.
- Credentials remain in the Fabric secure connection store.
- Confirm workspace/environment and gateway for each source connection.
- Confirm notebook execution identity has access to the three Lakehouses.
- The newer Fabric Invoke pipeline activity requires a Fabric connection object. Confirm which identity should own/use it.
- If a connection is absent, pause and provide setup instructions; never ask user to paste secrets.
