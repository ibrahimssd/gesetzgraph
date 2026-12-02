# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Compare two builds of the graph: what was added, removed or changed, by node type and by reason.

    python -I eval/diff_builds.py OLD_KG_DIR [NEW_KG_DIR]      -> data/eval/diff_builds.json

Used for the v1.0 release (old = the build of 2026-11-09, new = with the fixes and additions of 2026-11). A node
change is put into the first class that explains it:
    added / removed                     node only in one build (by type; new codes and units counted apart)
    absatz_text_full                    Absatz.text now includes its list items (and own_text was added)
    repealed_flag                       the § flag
    satz_text                           a Satz, Nummer, … text changed (splitter: gazette citations, short pieces)
    code_attributes                     Code: amtabk, kurztitel, source
Edges: added / removed `cites` edges by flag (anlage_from_graph …) and by the source's node type.
"""
from __future__ import annotations

import pickle
import sys
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import KG, write_result   # noqa: E402

NEW_TYPES = {"Anlage", "Textabschnitt"}


def load(folder: Path):
    with (folder / "codes_graph.pkl").open("rb") as f:
        graph = pickle.load(f)
    return rename_einheit(graph)


def rename_einheit(graph):
    """Builds before 2026-12 (release 1.0.0) call Textabschnitt "Einheit": rename type and IDs so both builds compare."""
    ids = {n: n.replace("::Einheit ", "::Textabschnitt ") for n in graph if "::Einheit " in n}
    if not ids:
        return graph
    graph = nx.relabel_nodes(graph, ids)
    for n, d in graph.nodes(data=True):
        if d.get("type") == "Einheit":
            d["type"] = "Textabschnitt"
    return graph


def main() -> None:
    old_dir = Path(sys.argv[1])
    new_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else KG
    old, new = load(old_dir), load(new_dir)
    old_codes, new_codes = set(old.successors("Root")), set(new.successors("Root"))
    res, examples = defaultdict(Counter), defaultdict(list)

    def ex(kind, item):
        if len(examples[kind]) < 8:
            examples[kind].append(item)

    for n, d in new.nodes(data=True):
        if n not in old:
            code = d.get("code") or n
            why = ("new_code_gii_xml" if new.nodes.get(code, {}).get("source") == "gii_xml" else
                   "new_code" if code not in old_codes else
                   "new_type" if d["type"] in NEW_TYPES or any(p.startswith(("Textabschnitt", "Anlage"))
                                                                 for p in n.split("::")[1:2]) else "other")
            res["added"][f"{why}:{d['type']}"] += 1
            if why == "other":
                ex("added_other", n)
            continue
        o = old.nodes[n]
        if d["type"] == "Absatz" and (d.get("text") != o.get("text") or d.get("own_text") != o.get("own_text")):
            res["changed"]["absatz_text_full"] += 1
        elif d["type"] == "Paragraf" and (bool(d.get("repealed")) != bool(o.get("repealed"))):
            res["changed"]["repealed_flag"] += 1
            ex("repealed_flag", {"node": n, "titel": d.get("titel", "")})
        elif d["type"] in ("Satz", "Nummer", "Buchstabe", "Unterbuchstabe") and (
                d.get("text") != o.get("text") or d.get("own_text") != o.get("own_text")):
            res["changed"]["satz_text"] += 1
            ex("satz_text", {"node": n, "old": (o.get("text") or "")[-90:], "new": (d.get("text") or "")[-90:]})
        elif d["type"] == "Code" and any(d.get(k) for k in ("amtabk", "kurztitel", "source")):
            res["changed"]["code_attributes"] += 1
        else:
            res["unchanged"][d["type"]] += 1
    for n, d in old.nodes(data=True):
        if n not in new:
            res["removed"][d["type"]] += 1
            ex("removed", {"node": n, "text": (d.get("text") or "")[:90]})

    def cites(g):
        return {(s, t): d for s, t, d in g.edges(data=True) if d["relation"] == "cites"}

    oc, nc = cites(old), cites(new)
    for (s, t), d in nc.items():
        if (s, t) not in oc:
            flag = next((f for f in ("anlage_from_graph", "absatz_from_graph", "satz_from_graph", "nummer_from_graph")
                         if d.get(f)), "resolver")
            src_type = new.nodes[s]["type"]
            scope = ("from_gii_xml_code" if new.nodes[new.nodes[s]["code"]].get("source") == "gii_xml" else
                     "from_anlage" if src_type == "Anlage" else
                     "from_textabschnitt" if s.split("::")[1].startswith("Textabschnitt") else
                     "from_new_node" if s not in old else "from_existing_node")
            res["edges_added"][f"{scope}:{flag}"] += 1
            if scope in ("from_existing_node",) and flag == "resolver":
                ex("edge_added_existing", {"source": s, "target": t, "ref": d.get("ref")})
    for (s, t), d in oc.items():
        if (s, t) not in nc:
            why = "source_gone" if s not in new else "target_gone" if t not in new else "relinked"
            res["edges_removed"][why] += 1
            ex(f"edge_removed_{why}", {"source": s, "target": t, "ref": d.get("ref")})

    result = {"old": str(old_dir), "new": str(new_dir),
              "nodes": {"old": old.number_of_nodes(), "new": new.number_of_nodes()},
              "codes": {"old": len(old_codes), "new": len(new_codes), "removed": sorted(old_codes - new_codes)},
              "cites": {"old": len(oc), "new": len(nc)},
              **{k: dict(v) for k, v in res.items()}, "examples": examples}
    write_result("diff_builds", result)
    for k in ("nodes", "codes", "cites", "added", "removed", "changed", "edges_added", "edges_removed"):
        v = result.get(k)
        print(k, {a: b for a, b in v.items() if a != "removed"} if isinstance(v, dict) else v)


if __name__ == "__main__":
    main()
