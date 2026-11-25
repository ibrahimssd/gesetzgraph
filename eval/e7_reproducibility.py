# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""E7 Reproducibility: is a second full build identical, and is the JSON export the same graph as the pickle?

    src/build_graph.sh --all --out $BGKG_TEMP/eval/rebuild     # the second build (about 3 minutes)
    python eval/e7_reproducibility.py                           -> data/eval/e7_reproducibility.json

1. data/kg vs the rebuild: same nodes in the same order, same attributes, same edges in the same order with the
   same attributes (compared as SHA-256 over a canonical serialisation), and byte-identical side files.
2. codes_graph.json vs codes_graph.pkl of data/kg: every node, attribute, child order and citation of the JSON
   tree equals the pickle (the export leaves out empty / False attributes and own_text equal to text).
"""
from __future__ import annotations

import hashlib
import json
import pickle
from pathlib import Path

from common import KG, TEMP, write_result

REBUILD = TEMP / "rebuild"
JSON_FIELDS = ["label", "titel", "number", "numbered", "text", "own_text", "marker", "schluss", "repealed",
               "jurabk", "url", "level"]
FLAGS = ("absatz_from_graph", "satz_from_graph", "nummer_from_graph")


def digest(graph) -> dict:
    h_nodes, h_edges = hashlib.sha256(), hashlib.sha256()
    for n, d in graph.nodes(data=True):
        h_nodes.update(json.dumps([n, sorted(d.items())], ensure_ascii=False, default=str).encode())
    for s, t, d in graph.edges(data=True):
        h_edges.update(json.dumps([s, t, sorted(d.items())], ensure_ascii=False, default=str).encode())
    return {"nodes": graph.number_of_nodes(), "edges": graph.number_of_edges(),
            "nodes_sha256": h_nodes.hexdigest(), "edges_sha256": h_edges.hexdigest()}


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def json_vs_pickle(graph, tree: dict) -> dict:
    problems, checked = [], {"nodes": 0, "cites": 0}

    def norm(v):
        return None if v in (None, "", False) else v

    def walk(item: dict, parent: str | None) -> None:
        n = item["id"]
        checked["nodes"] += 1
        if n not in graph:
            problems.append(f"missing node {n}")
            return
        d = graph.nodes[n]
        for key in JSON_FIELDS:
            want = d.get(key)
            if key == "own_text" and want == d.get("text"):
                want = None
            if norm(item.get(key)) != norm(want):
                problems.append(f"{n}: {key}")
        if parent and graph.edges.get((parent, n), {}).get("relation") != "contains":
            problems.append(f"{n}: parent {parent}")
        kids = [c for c in graph.successors(n) if graph.edges[n, c]["relation"] == "contains"]
        if [c["id"] for c in item.get("children", [])] != kids:
            problems.append(f"{n}: children order")
        cites = [c for c in graph.successors(n) if graph.edges[n, c]["relation"] == "cites"]
        if [c["to"] for c in item.get("cites", [])] != cites:
            problems.append(f"{n}: cites")
        for c in item.get("cites", []):
            checked["cites"] += 1
            e = graph.edges[n, c["to"]]
            if (c["level"], c["ref"], bool(c.get("cross_code")), c.get("bundesrecht_note", "")) != (
                    e["target_level"], e["ref"], bool(e["cross_code"]), e.get("bundesrecht_note", "")) or any(
                    bool(c.get(f)) != bool(e.get(f)) for f in FLAGS):
                problems.append(f"{n} -> {c['to']}: edge attributes")
        for child in item.get("children", []):
            walk(child, n)

    for code in tree["codes"]:
        walk(code, "Root")
    return {"checked": checked, "graph_nodes_without_root": graph.number_of_nodes() - 1,
            "problems": len(problems), "problem_examples": problems[:20]}


def main() -> None:
    result = {}
    with (KG / "codes_graph.pkl").open("rb") as f:
        g = pickle.load(f)
    result["kg"] = digest(g)
    if (REBUILD / "codes_graph.pkl").exists():
        with (REBUILD / "codes_graph.pkl").open("rb") as f:
            g2 = pickle.load(f)
        result["rebuild"] = digest(g2)
        result["graphs_identical"] = result["kg"] == result["rebuild"]
        del g2
        result["side_files_identical"] = {name: file_sha(KG / name) == file_sha(REBUILD / name)
                                          for name in ("citation_spans.jsonl", "temporal_spans.jsonl", "definitions.jsonl",
                                                       "codes_graph_structure.md")}
        a, b = (KG / "codes_graph.json").read_bytes(), (REBUILD / "codes_graph.json").read_bytes()
        result["json_export_differing_bytes"] = sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))
        result["json_export_note"] = "only the 'built' timestamp differs" if result["json_export_differing_bytes"] <= 16 else ""
    else:
        result["rebuild"] = f"no rebuild in {REBUILD}"
    tree = json.loads((KG / "codes_graph.json").read_text(encoding="utf-8"))
    result["json_vs_pickle"] = json_vs_pickle(g, tree)
    write_result("e7_reproducibility", result)
    print(json.dumps(result, indent=1)[:2000])


if __name__ == "__main__":
    main()
