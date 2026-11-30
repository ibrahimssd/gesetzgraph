# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""E15 Statistics of the release (RQ2): structure, functions, time and courts, from the release files only.

    python eval/e15_statistics.py [--release DIR]      -> data/eval/e15_statistics.json

Everything is computed from the published files (nodes/cites/laws/definitions.parquet, decisions/, changes/,
amendments/), so anyone with the release gets the same numbers. Dates and versions (the laws' dates, version clauses,
dates in the texts) are not in release 1.0.0; they come with the next release, and their statistics with it. The
reference functions also come with the next release: their statistics are read from the build's citation_spans.jsonl.

- corpus: documents by kind (Gesetz, Verordnung, Bekanntmachung, Vertrag, other: from the title); sizes (§ per law,
  Absätze per §, Sätze per Absatz, words per Satz).
- network: edges within the §, within the law, across laws; by source and target level; in-degree of provisions and
  of laws (from other laws); the 25 most cited provisions and laws; the 30 largest law -> law flows; at law level:
  reciprocity, strongly connected components, PageRank; at § level: citation closure (how many §§ and laws one needs
  to read a § completely, following citations transitively) on a sample of 2,000 §§, and the longest chains.
- functions: edges per reference function; chains of `entsprechend` (a § applied analogously that itself applies
  another analogously); the most-used `im_sinne` targets; definitions per pattern and the terms defined most often.
- time (if changes/ or amendments/ are in the release): 2019 -> 2026 and amendment events per year.
- courts: links by jurisdiction and level; depth of court citations vs statute citations; Spearman correlation of a
  provision's statutory in-degree with its court citations; §§ never cited by a court; links per decision year.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA, KG, pct, write_result   # noqa: E402

KINDS = [("Vertrag", r"Abkommen|Übereinkommen|Vertrag|Protokoll|Konvention|Notenwechsel"),
         ("Bekanntmachung", r"Bekanntmachung"), ("Verordnung", r"[Vv]erordnung|Anordnung"),
         ("Gesetz", r"[Gg]esetz|[Gg]esetzbuch|Ordnung")]


def kind_of(title: str) -> str:
    return next((k for k, rx in KINDS if re.search(rx, title or "")), "andere")


def unit_of(node: str) -> str | None:
    """'STVO2013::§ 2::Abs 3a::Satz 1' -> 'STVO2013::§ 2' (IDs are paths: law::unit::…; Titel are not in them)."""
    parts = (node or "").split("::")
    return "::".join(parts[:2]) if len(parts) >= 2 else None


def quantiles(values: list[float]) -> dict:
    if not values:
        return {}
    v = sorted(values)
    q = lambda p: v[min(len(v) - 1, int(p * len(v)))]
    return {"n": len(v), "median": q(.5), "p90": q(.9), "p99": q(.99), "max": v[-1], "mean": round(sum(v) / len(v), 2)}


def pagerank(g, damping: float = 0.85, iterations: int = 100) -> dict:
    """Weighted PageRank by power iteration (networkx's version needs scipy); dangling nodes spread evenly."""
    nodes = list(g.nodes)
    n = len(nodes)
    rank = dict.fromkeys(nodes, 1 / n)
    out_w = {u: sum(d["weight"] for _, _, d in g.out_edges(u, data=True)) for u in nodes}
    for _ in range(iterations):
        dangling = damping * sum(rank[u] for u in nodes if not out_w[u]) / n
        new = dict.fromkeys(nodes, (1 - damping) / n + dangling)
        for u, v, d in g.edges(data=True):
            new[v] += damping * rank[u] * d["weight"] / out_w[u]
        if sum(abs(new[u] - rank[u]) for u in nodes) < 1e-10:
            return new
        rank = new
    return rank


def spearman(x: list[float], y: list[float]) -> float:
    """Spearman's rank correlation: Pearson's r of the average ranks (ties share their rank); no scipy needed."""
    import numpy as np
    import pandas as pd
    rx, ry = pd.Series(x).rank(method="average").to_numpy(), pd.Series(y).rank(method="average").to_numpy()
    return round(float(np.corrcoef(rx, ry)[0, 1]), 4)


def main() -> None:
    import networkx as nx
    import pyarrow.parquet as pq
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--release", type=Path, default=DATA / "release" / "1.0.0")
    args = ap.parse_args()
    R = args.release
    res = {}

    nodes = pq.read_table(R / "nodes.parquet", columns=["id", "type", "code", "parent_id", "text", "own_text"]).to_pandas()
    laws = pq.read_table(R / "laws.parquet").to_pandas()
    cites = pq.read_table(R / "cites.parquet").to_pandas()

    # ---------------------------------------------------------------- corpus
    laws["kind"] = laws.title.map(kind_of)
    types = nodes.type.value_counts()
    child_counts = nodes.groupby("parent_id").size()
    absaetze_per_par = child_counts[child_counts.index.isin(nodes[nodes.type == "Paragraf"].id)]
    saetze_per_abs = nodes[nodes.type == "Satz"].groupby("parent_id").size()
    words = nodes[nodes.type == "Satz"].own_text.fillna(nodes.text).fillna("").str.split().str.len()
    res["corpus"] = {
        "documents_by_kind": laws.kind.value_counts().to_dict(),
        "node_types": types.to_dict(),
        "paragrafen_per_law": quantiles(laws.paragrafen.tolist()),
        "absaetze_per_paragraf": quantiles(absaetze_per_par.tolist()),
        "saetze_per_absatz": quantiles(saetze_per_abs.tolist()),
        "words_per_satz": quantiles(words.tolist()),
    }

    # ---------------------------------------------------------------- network
    cites["su"], cites["tu"] = cites.source.map(unit_of), cites.target.map(unit_of)
    scope = Counter("cross_law" if r.cross_code else ("within_unit" if r.su == r.tu else "same_law")
                    for r in cites.itertuples())
    indeg = cites.groupby("target").size()
    unit_in = cites[cites.su != cites.tu].groupby("tu").size()
    law_in_other = cites[cites.cross_code].groupby("target_code").size()
    flows = cites[cites.cross_code].groupby(["source_code", "target_code"]).size().sort_values(ascending=False)
    jurabk = dict(zip(laws.id, laws.jurabk))
    lg = nx.DiGraph()
    for (s, t), n in flows.items():
        lg.add_edge(s, t, weight=int(n))
    sccs = sorted(nx.strongly_connected_components(lg), key=len, reverse=True)
    pr = pagerank(lg)
    res["network"] = {
        "edges": len(cites), "by_scope": dict(scope), "pct_by_scope": {k: pct(v, len(cites)) for k, v in scope.items()},
        "by_target_level": cites.target_level.value_counts().to_dict(),
        "by_source_type": cites.source_type.value_counts().to_dict(),
        "pct_below_paragraf": pct(int((cites.target_level != "Paragraf").sum()), len(cites)),
        "node_in_degree": quantiles(indeg.tolist()),
        "unit_in_degree_from_other_units": quantiles(unit_in.tolist()),
        "top_cited_units": [(u, int(n)) for u, n in unit_in.sort_values(ascending=False).head(25).items()],
        "top_cited_laws_from_other_laws": [(jurabk.get(c, c), int(n)) for c, n in
                                           law_in_other.sort_values(ascending=False).head(25).items()],
        "top_law_flows": [(jurabk.get(s, s), jurabk.get(t, t), int(n)) for (s, t), n in flows.head(30).items()],
        "law_graph": {"laws": lg.number_of_nodes(), "edges": lg.number_of_edges(),
                      "reciprocity": round(nx.reciprocity(lg), 4), "largest_scc": len(sccs[0]) if sccs else 0,
                      "sccs_with_2_or_more": sum(1 for c in sccs if len(c) > 1),
                      "pagerank_top": [(jurabk.get(c, c), round(v, 5)) for c, v in
                                       sorted(pr.items(), key=lambda x: -x[1])[:15]]},
    }
    # citation closure at § level, on a sample
    ug = nx.DiGraph()
    ug.add_edges_from(set(zip(cites.su, cites.tu)) - {(u, u) for u in cites.su})
    rnd = random.Random(15)
    sample = rnd.sample(sorted(n for n in ug.nodes if ug.out_degree(n)), min(2000, ug.number_of_nodes()))
    closure_units, closure_laws, depth = [], [], []
    for u in sample:
        dist = nx.single_source_shortest_path_length(ug, u)
        reach = [v for v in dist if v != u]
        closure_units.append(len(reach))
        closure_laws.append(len({v.split("::")[0] for v in reach} - {u.split("::")[0]}))
        depth.append(max(dist.values()))
    res["network"]["closure_sample"] = {"units": quantiles(closure_units), "other_laws": quantiles(closure_laws),
                                        "longest_shortest_chain": quantiles(depth)}

    # ---------------------------------------------------------------- functions and definitions
    # the function of each edge, from the build's spans (not in release 1.0.0); an edge keeps the last one, as in the build
    edge_fn = {}
    with (KG / "citation_spans.jsonl").open(encoding="utf-8") as f:
        for line in f:
            sp = json.loads(line)
            if sp.get("reference_function"):
                for r in sp["refs"]:
                    if r.get("outcome") == "linked":
                        edge_fn[sp["node"], r["target"]] = sp["reference_function"]
    import pandas as pd
    funcs = pd.DataFrame([(s, t, v) for (s, t), v in edge_fn.items()], columns=["source", "target", "reference_function"])
    funcs["su"], funcs["tu"] = funcs.source.map(unit_of), funcs.target.map(unit_of)
    fn = funcs.reference_function.value_counts().to_dict()
    ent = funcs[funcs.reference_function == "entsprechend"]
    eg = nx.DiGraph()
    eg.add_edges_from(set(zip(ent.su, ent.tu)) - {(u, u) for u in ent.su})
    chain = [max(nx.single_source_shortest_path_length(eg, u).values()) for u in eg.nodes]
    im = funcs[funcs.reference_function == "im_sinne"].groupby("tu").size().sort_values(ascending=False)
    defs = pq.read_table(R / "definitions.parquet").to_pandas()
    res["functions"] = {
        "edges_by_function": fn, "edges_with_function": len(funcs),
        "entsprechend_units": eg.number_of_nodes(), "entsprechend_chain_length": quantiles(chain),
        "entsprechend_units_in_chains_of_3_or_more": sum(1 for c in chain if c >= 3),
        "im_sinne_top_targets": [(u, int(n)) for u, n in im.head(15).items()],
        "definitions_by_pattern": defs.pattern.value_counts().to_dict(), "definitions": len(defs),
        "terms_defined_in_most_laws": defs.groupby("term_key").code.nunique().sort_values(ascending=False).head(20).to_dict(),
    }

    # ---------------------------------------------------------------- time
    res["time"] = {}
    if (R / "changes" / "changes.parquet").exists():
        ch = pq.read_table(R / "changes" / "changes.parquet").to_pandas()
        res["time"]["changes_2019_2026"] = {lv: g.status.value_counts().to_dict() for lv, g in ch.groupby("level")}
    if (R / "amendments" / "amendments.parquet").exists():
        am = pq.read_table(R / "amendments" / "amendments.parquet").to_pandas()
        u = am[am.level == "unit"]
        res["time"]["amendments"] = {
            "events": len(am), "unit_events": len(u), "unit_events_by_year": u.window_to.str[:4].value_counts().sort_index().to_dict(),
            "pct_unit_events_with_single_act": pct(int(u.single_act.sum()), len(u)),
            "most_changed_units": [(f"{s} {p}", int(n)) for (s, p), n in
                                   u[u.change == "changed"].groupby(["jurabk", "path"]).size().sort_values(ascending=False).head(15).items()],
            "laws_added": int((am.change == "law_added").sum()), "laws_removed": int((am.change == "law_removed").sum())}

    # ---------------------------------------------------------------- courts
    D = R / "decisions"
    if (D / "decision_cites.parquet").exists():
        dec = pq.read_table(D / "decisions.parquet", columns=["decision_id", "jurisdiction", "level_of_appeal", "date"]).to_pandas()
        dc = pq.read_table(D / "decision_cites.parquet", columns=["decision_id", "target", "target_level"]).to_pandas()
        dc = dc.merge(dec, on="decision_id", how="left")
        dc["tu"] = dc.target.map(unit_of)
        court_in = dc.groupby("tu").size()
        units = sorted(set(unit_in.index) | set(court_in.index))
        paragrafen = set(nodes[nodes.type == "Paragraf"].id)
        res["courts"] = {
            "links": len(dc), "decisions": int(dec.decision_id.nunique()),
            "by_jurisdiction": dc.jurisdiction.fillna("?").value_counts().to_dict(),
            "by_level": dc.level_of_appeal.fillna("?").value_counts().to_dict(),
            "pct_below_paragraf_courts": pct(int((dc.target_level != "Paragraf").sum()), len(dc)),
            "pct_below_paragraf_statutes": res["network"]["pct_below_paragraf"],
            "by_target_level": dc.target_level.value_counts().to_dict(),
            "spearman_statutory_vs_court_in_degree": spearman([float(unit_in.get(u, 0)) for u in units],
                                                              [float(court_in.get(u, 0)) for u in units]),
            "pct_paragrafen_never_cited_by_courts": pct(len(paragrafen - set(court_in.index)), len(paragrafen)),
            "top_court_cited_units": [(u, int(n)) for u, n in court_in.sort_values(ascending=False).head(25).items()],
            "links_by_year": dc.date.fillna("????").str[:4].value_counts().sort_index().to_dict(),
        }
    print(json.dumps({k: (v if k != "network" else {kk: vv for kk, vv in v.items() if "top" not in kk})
                      for k, v in res.items()}, ensure_ascii=False, indent=1, default=str)[:6000])
    write_result("e15_statistics", res)


if __name__ == "__main__":
    main()
