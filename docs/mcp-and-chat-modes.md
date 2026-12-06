# Chat-only vs MCP-backed execution

## Chat-only
Generate:
- project manifest;
- connection map with placeholders;
- dependency graph and table groups;
- pipeline plan JSON;
- resolved Fabric `pipeline-content.json` where schema is known;
- optional REST Create Item wrapper using Base64 InlineBase64;
- control-table Spark SQL and Enrich notebook source.

Mark all outputs `DRAFT_NOT_DEPLOYED`. A blueprint is not automatically a valid Fabric item definition.

## MCP-backed
Microsoft has multiple Fabric MCP endpoints. Fabric Core MCP focuses on workspace/items/permissions; the local Fabric MCP provides API specs, OneLake and Data Factory tools; DataFactory MCP provides connection and pipeline management. The actual connected agent may expose only a subset, so discover exact tool names and schemas at runtime.

Reference: https://learn.microsoft.com/en-us/rest/api/fabric/articles/mcp-servers/fabric-mcp-servers-list

Sequence:
1. Read-only discovery.
2. Connection and graph review.
3. Approval Gate A.
4. Create items/tables/notebooks (Gate B).
5. Read back and verify definitions.
6. Ask separately before running/scheduling (Gate C).

## JSON layers
A DataPipeline item definition has `pipeline-content.json` as its content. The Create Item REST body wraps that content as a Base64 `InlineBase64` part. Notebook item definitions have a different structure. Never send a pipeline definition to the Notebook API or assume that a generic plan blueprint can be deployed directly.

References:
- https://learn.microsoft.com/en-us/fabric/data-factory/pipeline-rest-api-capabilities
- https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/definitions/datapipeline-definition
- https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/definitions/notebook-definition
