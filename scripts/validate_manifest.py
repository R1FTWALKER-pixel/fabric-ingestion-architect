#!/usr/bin/env python3
"""Validate normalized Fabric ingestion manifest and dependency graph."""
import argparse
import json
import re
import sys
from collections import defaultdict, deque
from pathlib import Path

SAFE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*|/(?:BIC|B1H)/[A-Za-z0-9_]+)$", re.IGNORECASE)
DEP = {"INDEPENDENT", "DEPENDENT", "SUBDEPENDENT", "NEEDS_CONFIRMATION"}
LOAD = {"FULL", "DELTA", "DEPENDENT_DELTA", "CDC", "SNAPSHOT", "NEEDS_CONFIRMATION"}


def validate(doc, allow_incomplete=False):
    errors = []
    for key in ("project", "fabric", "connections", "tables"):
        if key not in doc:
            errors.append(f"missing top-level field {key}")
    if errors:
        return errors

    fabric = doc["fabric"]
    for key in ("workspace", "bronze_lakehouse", "enrich_lakehouse", "control_lakehouse"):
        if not fabric.get(key):
            errors.append(f"fabric.{key} required")
    if fabric.get("bronze_mode") not in {"LAKEHOUSE_TABLES", "FILES"}:
        errors.append("invalid fabric.bronze_mode")
    bronze_workspace = str(fabric.get("bronze_workspace") or fabric.get("workspace") or "").strip().casefold()
    enrich_workspace = str(fabric.get("enrich_workspace") or fabric.get("workspace") or "").strip().casefold()
    bronze_lakehouse = str(fabric.get("bronze_lakehouse") or "").strip().casefold()
    enrich_lakehouse = str(fabric.get("enrich_lakehouse") or "").strip().casefold()
    if bronze_workspace == enrich_workspace and bronze_lakehouse and bronze_lakehouse == enrich_lakehouse:
        errors.append("Bronze and Enrich must resolve to different Lakehouses")

    by_key = {}
    indegree = {}
    edges = defaultdict(list)
    legacy_ids = defaultdict(list)
    for table in doc["tables"]:
        lookup_key = table.get("lookup_key")
        if not lookup_key:
            # Older single-source manifests can still validate by constructing an in-memory key.
            lookup_key = f"{table.get('source', 'SOURCE')}:{table.get('source_table', table.get('lookup_id'))}"
            table["lookup_key"] = lookup_key
        if lookup_key in by_key:
            errors.append(f"duplicate lookup_key {lookup_key}")
        by_key[lookup_key] = table
        indegree[lookup_key] = 0
        legacy_ids[table.get("lookup_id")].append(lookup_key)

        for field in ("source", "source_table", "table_type", "load_type", "dependency_type",
                      "source_connection_alias", "bronze_table", "enrich_table"):
            if table.get(field) is None or table.get(field) == "":
                errors.append(f"{lookup_key}: {field} required")
        if table.get("dependency_type") not in DEP:
            errors.append(f"{lookup_key}: invalid dependency_type")
        if table.get("dependency_type") == "NEEDS_CONFIRMATION":
            message = f"{lookup_key}: unresolved dependency classification"
            (errors if not allow_incomplete else []).append(message)
        if table.get("load_type") not in LOAD:
            errors.append(f"{lookup_key}: invalid load_type")
        elif table.get("load_type") == "NEEDS_CONFIRMATION" and not allow_incomplete:
            errors.append(f"{lookup_key}: load_type requires confirmation")
        has_change_field = bool(
            table.get("delta_column_1") or table.get("delta_column_2") or table.get("update_date_column")
        )
        parent_keys_for_mode = table.get("parent_lookup_keys", [])
        requires_child_change_field = table.get("load_type") in {"DELTA", "CDC"} or (
            table.get("load_type") == "DEPENDENT_DELTA" and not parent_keys_for_mode
        )
        if requires_child_change_field and not has_change_field:
            message = f"{lookup_key}: incremental load requires a configured delta/update field or confirmed parent-key scope"
            (errors if not allow_incomplete else []).append(message)
        if not table.get("key_columns"):
            message = f"{lookup_key}: key_columns required"
            (errors if not allow_incomplete else []).append(message)
        parent_keys = table.get("parent_lookup_keys", [])
        if table.get("dependency_type") == "INDEPENDENT" and parent_keys:
            errors.append(f"{lookup_key}: independent table has parent_lookup_keys")
        if table.get("dependency_type") in {"DEPENDENT", "SUBDEPENDENT"} and not parent_keys:
            message = f"{lookup_key}: dependent table needs parent_lookup_keys"
            (errors if not allow_incomplete else []).append(message)
        level_value = table.get("dependency_level")
        if table.get("dependency_type") == "INDEPENDENT" and (
            not isinstance(level_value, int) or isinstance(level_value, bool) or level_value != 0
        ):
            errors.append(f"{lookup_key}: independent level must be integer 0")
        if table.get("dependency_type") in {"DEPENDENT", "SUBDEPENDENT"} and (
            not isinstance(level_value, int) or isinstance(level_value, bool)
        ):
            if not allow_incomplete:
                errors.append(f"{lookup_key}: dependency_level must be integer")
        for column in table.get("key_columns", []):
            if not SAFE.fullmatch(column):
                errors.append(f"{lookup_key}: unsafe key identifier {column!r}")
        if table.get("source_connection_alias") not in doc["connections"]:
            errors.append(f"{lookup_key}: source connection alias missing from connections")
        for dependency in table.get("dependencies_json", []):
            if len(dependency.get("master_columns", [])) != len(dependency.get("dependent_columns", [])):
                errors.append(f"{lookup_key}: dependencies_json parent/child column counts differ")
        if table.get("load_type") == "DEPENDENT_DELTA" and not parent_keys:
            message = f"{lookup_key}: DEPENDENT_DELTA needs resolved parent mapping"
            (errors if not allow_incomplete else []).append(message)

    for key, table in by_key.items():
        for parent_key in table.get("parent_lookup_keys", []):
            if parent_key not in by_key:
                message = f"{key}: parent lookup_key {parent_key} not found"
                (errors if not allow_incomplete else []).append(message)
                continue
            edges[parent_key].append(key)
            indegree[key] += 1
            parent_level = by_key[parent_key].get("dependency_level")
            child_level = table.get("dependency_level")
            if (
                isinstance(parent_level, int) and not isinstance(parent_level, bool)
                and isinstance(child_level, int) and not isinstance(child_level, bool)
                and parent_level >= child_level
            ):
                errors.append(f"{key}: child level must exceed parent {parent_key}")

    queue = deque(key for key, degree in indegree.items() if degree == 0)
    seen = 0
    while queue:
        key = queue.popleft()
        seen += 1
        for child in edges[key]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if seen != len(by_key) and not allow_incomplete:
        errors.append("dependency graph contains a cycle")

    # Duplicate numeric lookup_id values are permitted; warn only by design, not validation error.
    if any(len(keys) > 1 for keys in legacy_ids.values()):
        pass
    return errors


def dependency_graph_diagnostics(doc):
    """Separate dangling parent references from actual cycles in known graph nodes.

    A missing parent is a table-readiness issue, not evidence that the whole graph
    contains a cycle. The plan builder can then block only the affected child and
    its descendants while allowing unrelated branches to proceed.
    """
    tables = doc.get("tables", [])
    by_key = {}
    for table in tables:
        key = table.get("lookup_key")
        if not key:
            key = f"{table.get('source', 'SOURCE')}:{table.get('source_table', table.get('lookup_id'))}"
        if key in by_key:
            return {
                "acyclic": False,
                "cycle_nodes": [key],
                "missing_parent_refs": [],
                "duplicate_lookup_keys": [key],
            }
        by_key[key] = table

    edges = defaultdict(list)
    missing_parent_refs = []
    for child_key, table in by_key.items():
        for parent_key in table.get("parent_lookup_keys", []):
            if parent_key not in by_key:
                missing_parent_refs.append({"child_lookup_key": child_key, "parent_lookup_key": parent_key})
                continue
            edges[parent_key].append(child_key)

    # Tarjan SCC finds only nodes participating in cycles, not their downstream nodes.
    index = 0
    stack = []
    on_stack = set()
    indices = {}
    lowlinks = {}
    cycle_nodes = set()

    def strongconnect(node):
        nonlocal index
        indices[node] = index
        lowlinks[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)

        for child in edges[node]:
            if child not in indices:
                strongconnect(child)
                lowlinks[node] = min(lowlinks[node], lowlinks[child])
            elif child in on_stack:
                lowlinks[node] = min(lowlinks[node], indices[child])

        if lowlinks[node] == indices[node]:
            component = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                component.append(member)
                if member == node:
                    break
            if len(component) > 1 or node in edges[node]:
                cycle_nodes.update(component)

    for node in by_key:
        if node not in indices:
            strongconnect(node)

    return {
        "acyclic": not cycle_nodes,
        "cycle_nodes": sorted(cycle_nodes),
        "missing_parent_refs": sorted(
            missing_parent_refs,
            key=lambda item: (item["child_lookup_key"], item["parent_lookup_key"]),
        ),
        "duplicate_lookup_keys": [],
    }


def dependency_graph_is_acyclic(doc):
    """Return cycle status for known nodes; dangling parent refs are reported separately."""
    return dependency_graph_diagnostics(doc)["acyclic"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--allow-incomplete", action="store_true", help="Allow missing keys/delta/dependency metadata during discovery only; never means deployable.")
    args = parser.parse_args()
    try:
        document = json.loads(args.manifest.read_text(encoding="utf-8"))
        errors = validate(document, allow_incomplete=args.allow_incomplete)
    except Exception as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 2
    if errors:
        print("\n".join("ERROR: " + error for error in errors))
        return 1
    print("STRUCTURALLY VALID:", args.manifest)
    print("Check generated plan blockers before deployment: connection approval, delta_tracking_mode, unresolved metadata, and table readiness are evaluated at plan level.")
    if args.allow_incomplete:
        diagnostics = dependency_graph_diagnostics(document)
        for item in diagnostics["missing_parent_refs"]:
            print(f"WARNING: {item['child_lookup_key']}: parent lookup_key {item['parent_lookup_key']} not found; this table and its descendants will be blocked in the plan.")
        if diagnostics["cycle_nodes"]:
            print("WARNING: dependency graph contains a cycle among: " + ", ".join(diagnostics["cycle_nodes"]) + "; cycle participants and descendants will be blocked in the plan.")
        print("Discovery mode: incomplete metadata is allowed; this manifest is not deployable until all blockers are resolved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
