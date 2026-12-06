-- Execute in a Fabric Spark notebook attached to the approved Control Lakehouse.
-- Confirm Lakehouse schema support and adjust dbo if necessary.
-- Delta DDL/DML is performed through Spark, not the read-only SQL analytics endpoint.

CREATE SCHEMA IF NOT EXISTS dbo;

CREATE TABLE IF NOT EXISTS dbo.ingestion_lookup (
  lookup_key STRING,                  -- stable identity: SOURCE:INSTANCE:TABLE
  lookup_id BIGINT,                   -- legacy source-local ID; not globally unique
  source STRING,
  source_instance STRING,
  source_table STRING,
  table_type STRING,                 -- Master / Transactional / Text etc.
  load_type STRING,                  -- Full / Delta / Dependent Delta etc.
  key_column STRING,                 -- legacy comma-separated representation
  key_columns_json STRING,           -- normalized composite key list
  delta_column_1 STRING,
  delta_column_2 STRING,
  delta_column_1_role STRING,
  delta_column_2_role STRING,
  delta_tracking_mode STRING,
  delta_watermark_json STRING,
  primary_date_column STRING,        -- business/event/posting date
  update_date_column STRING,         -- source update/version field; confirm semantics
  watermark_strategy STRING,
  watermark_value STRING,
  watermark_precision STRING,
  timezone STRING,
  lookback_minutes INT,
  master_table_name STRING,
  master_column STRING,
  dependent_delta_column STRING,
  dependencies_json STRING,          -- multiple parents and composite key pairs
  dependency_type STRING,            -- INDEPENDENT / DEPENDENT / SUBDEPENDENT / NEEDS_CONFIRMATION
  dependency_level INT,
  source_schema STRING,
  source_connector_route STRING,
  source_connection_alias STRING,
  source_connection_id STRING,       -- ID only; never credentials
  gateway_name STRING,
  sink_table STRING,
  bronze_lakehouse STRING,
  bronze_schema STRING,
  raw_last_refresh_date TIMESTAMP,
  raw_execution_flag INT,
  is_active BOOLEAN,
  enrich_lakehouse STRING,
  enrich_schema STRING,
  enrich_table STRING,
  enrich_columns_json STRING,
  delete_policy STRING,
  enrich_execution_flag INT,
  enrich_last_refresh_date TIMESTAMP,
  schema_hash STRING,
  manifest_version STRING,
  config_hash STRING,
  last_successful_run_id STRING,
  last_successful_activity_run_id STRING,
  created_at TIMESTAMP,
  updated_at TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS dbo.ingestion_log (
  log_id STRING,
  run_id STRING,
  activity_run_id STRING,
  retry_of_run_id STRING,
  lookup_key STRING,                  -- stable reference to ingestion_lookup
  lookup_id BIGINT,                   -- legacy source-local ID for traceability
  parent_run_id STRING,
  pipeline_name STRING,
  activity_name STRING,
  source STRING,
  source_table STRING,
  dependency_type STRING,
  dependency_level INT,
  manifest_version STRING,
  config_hash STRING,
  source_connection_alias STRING,
  sink_connection_alias STRING,
  status STRING,
  start_time TIMESTAMP,
  end_time TIMESTAMP,
  rows_read BIGINT,
  rows_written BIGINT,
  rows_inserted BIGINT,
  rows_updated BIGINT,
  rows_deleted BIGINT,
  rows_rejected BIGINT,
  rows_deduplicated BIGINT,
  watermark_start STRING,
  watermark_end STRING,
  partition_id STRING,
  partition_start STRING,
  partition_end STRING,
  checkpoint_before STRING,
  checkpoint_after STRING,
  target_commit_status STRING,
  retry_attempt INT,
  error_code STRING,
  error_message STRING,
  event_timestamp TIMESTAMP
) USING DELTA;

-- Optional: create a view that explodes dependencies_json if graph queries need a row per edge.
-- Do not create a third physical dependency table unless the user chooses that model.
-- Seed/update lookup records from the approved manifest using stable-key MERGE.
-- Never drop/recreate an existing control table during schema migration.
