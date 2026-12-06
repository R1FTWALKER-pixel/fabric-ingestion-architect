# Pipeline definition payloads

A pipeline plan blueprint is not automatically a deployable Fabric item definition. A DataPipeline definition content document contains `properties.activities`; the REST Create Item body wraps that content as Base64 `InlineBase64`. Connector-specific source/sink properties and external connection references must be resolved against current Fabric item schemas or actual MCP tool schemas before packaging.

Use `scripts/package_pipeline_definition.py` only for a resolved `pipeline-content.json`.
