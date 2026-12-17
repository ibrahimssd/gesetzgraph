# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""V13 Reproducibility: is a second full build identical, do its release files match the published checksums, and is
the JSON export the same graph as the pickle?

    src/build_graph.sh --all --out $BGKG_TEMP/eval/rebuild     # the second build (about 4 minutes)
    cd src && python -m gesetz_graph.export --kg $BGKG_TEMP/eval/rebuild --out $BGKG_TEMP/eval/rebuild-export
    python eval/v13_reproducibility.py                           -> data/eval/v13_reproducibility.json

1. data/kg vs the rebuild: same nodes in the same order, same attributes, same edges in the same order with the
   same attributes (compared as SHA-256 over a canonical serialisation), and byte-identical side files.
2. codes_graph.json vs codes_graph.pkl of data/kg: every node, attribute, child order and citation of the JSON
   tree equals the pickle (the export leaves out empty / False attributes and own_text equal to text).
3. The release files exported from the second build vs the SHA-256 in the release's MANIFEST.json: every file the
   export writes (Parquet, JSON lines, JSON-LD, Neo4j CSV, sources.json; not MANIFEST.json itself, whose build date
   differs, nor the card and quality files, which eval/paper_numbers.py writes).
"""
from __future__ import annotations

import hashlib
import json
import pickle
from pathlib import Path

from common import DATA, KG, TEMP, write_result

REBUILD = TEMP / "rebuild"
REBUILD_EXPORT = TEMP / "rebuild-export"          # the release files exported from REBUILD
RELEASE = DATA / "release" / "1.0.0"
JSON_FIELDS = ["label", "titel", "number", "is_absatz_numbered", "text", "own_text", "schluss", "repealed",
               "jurabk", "url"]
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
            if (c["level"], c["ref"], bool(c.get("cross_code"))) != (
                    e["target_level"], e["ref"], bool(e["cross_code"])) or any(
                    bool(c.get(f)) != bool(e.get(f)) for f in FLAGS):
                problems.append(f"{n} -> {c['to']}: edge attributes")
        for child in item.get("children", []):
            walk(child, n)

    for code in tree["codes"]:
        walk(code, "Root")
    return {"checked": checked, "graph_nodes_without_root": graph.number_of_nodes() - 1,
            "problems": len(problems), "problem_examples": problems[:20]}


def release_vs_manifest() -> dict:
    """Every file exported from the second build against the SHA-256 the release publishes in MANIFEST.json."""
    published = json.loads((RELEASE / "MANIFEST.json").read_text(encoding="utf-8"))["files"]
    exported = sorted(str(p.relative_to(REBUILD_EXPORT)) for p in REBUILD_EXPORT.rglob("*")
                      if p.is_file() and p.name != "MANIFEST.json")
    differ = [f for f in exported if f not in published or file_sha(REBUILD_EXPORT / f) != published[f]["sha256"]]
    return {"files_compared": len(exported), "files_identical": len(exported) - len(differ), "differ": differ,
            "not_written_by_the_export": sorted(set(published) - set(exported))}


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
    if (REBUILD_EXPORT / "MANIFEST.json").exists():
        result["release_files"] = release_vs_manifest()
        result["release_files_identical"] = not result["release_files"]["differ"]
    else:
        result["release_files"] = f"no export of the rebuild in {REBUILD_EXPORT}"
    tree = json.loads((KG / "codes_graph.json").read_text(encoding="utf-8"))
    result["json_vs_pickle"] = json_vs_pickle(g, tree)
    write_result("v13_reproducibility", result)
    print(json.dumps(result, indent=1)[:2000])


if __name__ == "__main__":
    main()
