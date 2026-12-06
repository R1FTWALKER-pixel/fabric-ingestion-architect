# Deployment checklist

## Before creating
- [ ] Workspace/environment confirmed.
- [ ] Bronze, Enrich, Control Lakehouses confirmed.
- [ ] Source connector capability checked.
- [ ] Source table inventory validated.
- [ ] Key and delta/update columns confirmed.
- [ ] Table dependency DAG is acyclic and reviewed.
- [ ] Every connection mapping approved.
- [ ] Existing object collisions/overwrite behavior reviewed.
- [ ] Control table schema and seed rows approved.
- [ ] Exact artifact list approved (Gate B).

## Before running
- [ ] Control tables exist and are schema-valid.
- [ ] `ingestion_lookup` contains active approved entries.
- [ ] Parent dependencies and success conditions are wired.
- [ ] Gateway and source connection available.
- [ ] Pipeline concurrency and retry policy confirmed.
- [ ] Watermark checkpoint semantics reviewed.
- [ ] Enrich columns and MERGE behavior approved.
- [ ] User separately approved execution (Gate C).

## Recovery and operations
- [ ] Replays are idempotent.
- [ ] Checkpoint advances only after target commit and validation.
- [ ] Failed parents block descendants.
- [ ] Row counts and reconciliation logged.
- [ ] Schema evolution and delete policy defined.
- [ ] Backfill cannot overwrite newer target versions.
- [ ] Logs avoid secrets and sensitive payloads.
