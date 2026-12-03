"""Write a graph made by `build_graph` to CSV files and a Cypher import
script for Neo4j."""
import csv
import json
import os
from typing import Any

import networkx as nx


IMPORT_SCRIPT_NAME = "import.cypher"


def _to_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set, dict)):
        return json.dumps(sorted(value) if isinstance(value, set) else value)
    return str(value)


def _write_csv(path: str, rows: list[dict[str, Any]]) -> list[str]:
    columns: list[str] = []
    for row in rows:
        for col in row:
            if col not in columns:
                columns.append(col)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({c: _to_cell(row.get(c)) for c in columns})
    return columns


def _set_clause(var: str, columns: list[str], skip: set[str]) -> str:
    parts = [f"{var}.{c} = row.{c}" for c in columns if c not in skip]
    return ("SET " + ", ".join(parts)) if parts else ""


def export_neo4j_csv(graph: nx.MultiDiGraph, output_dir: str) -> str:
    """Writes one CSV per node label and per relationship type, plus a
    Cypher script that loads them with `LOAD CSV`.

    Copy the CSV files into Neo4j's import folder and run the script
    (e.g with `cypher-shell -f import.cypher`).

    Args:
        graph (nx.MultiDiGraph): A graph made by `build_graph`.
        output_dir (str): The folder to write the files to.

    Returns:
        str: The path to the Cypher import script.
    """
    os.makedirs(output_dir, exist_ok=True)
    nodes: dict[str, list[dict[str, Any]]] = {}
    for nid, data in graph.nodes(data=True):
        row = {"id": nid}
        row.update({k: v for k, v in data.items() if k != "label"})
        nodes.setdefault(data["label"], []).append(row)
    rels: dict[str, list[dict[str, Any]]] = {}
    rel_labels: dict[str, tuple[str, str]] = {}
    for src, dst, data in graph.edges(data=True):
        row = {"source": src, "target": dst}
        row.update({k: v for k, v in data.items() if k != "type"})
        rels.setdefault(data["type"], []).append(row)
        rel_labels.setdefault(data["type"], (
            graph.nodes[src]["label"], graph.nodes[dst]["label"]))

    statements: list[str] = []
    for label in sorted(nodes):
        file_name = f"nodes_{label.lower()}.csv"
        cols = _write_csv(os.path.join(output_dir, file_name), nodes[label])
        statements.append(
            f"CREATE CONSTRAINT {label.lower()}_id IF NOT EXISTS "
            f"FOR (n:{label}) REQUIRE n.id IS UNIQUE;")
        statements.append(
            f"LOAD CSV WITH HEADERS FROM 'file:///{file_name}' AS row "
            f"MERGE (n:{label} {{id: row.id}}) "
            f"{_set_clause('n', cols, {'id'})};")
    for rel_type in sorted(rels):
        file_name = f"rels_{rel_type.lower()}.csv"
        cols = _write_csv(os.path.join(output_dir, file_name), rels[rel_type])
        src_label, dst_label = rel_labels[rel_type]
        statements.append(
            f"LOAD CSV WITH HEADERS FROM 'file:///{file_name}' AS row "
            f"MATCH (a:{src_label} {{id: row.source}}) "
            f"MATCH (b:{dst_label} {{id: row.target}}) "
            f"CREATE (a)-[r:{rel_type}]->(b) "
            f"{_set_clause('r', cols, {'source', 'target'})};")
    script_path = os.path.join(output_dir, IMPORT_SCRIPT_NAME)
    with open(script_path, "w", encoding="utf-8") as f:
        f.write("\n".join(statements) + "\n")
    return script_path
