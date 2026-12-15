# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""V3 External gold: references written by others, resolved against the graph.

    python eval/q04_external_gold.py        -> data/eval/q04_external_gold.json

A. PaDaS-Lab legal-reference-annotations (Darji et al. 2023; HF cache): 2,944 references with gold components
   (§/Art., Abs., Satz, Nr., Buchst.), two alternative spellings ("§ 11 (1)", "§ 11 I") and the cited Absatz's
   text. Only references whose law link points to gesetze-im-internet.de are federal law; they are mapped to the
   graph by that link's slug.
   (a) does the gold node exist in the graph, and down to which level?
   (b) gold Absatz text vs. the graph's Absatz text (token recall / precision);
   (c) GraphAPI.resolve_citation (the explorer's lookup) on the reference and both spellings, only where the
       explorer folder is present: it is not in the public code before the ICAIL demo, and no reported number uses it;
   (d) the build's own pipeline (find_citations -> bundesrecht normalise / query_canonical -> target_node).
   Outcomes: exact | ancestor (right place, less deep) | descendant | wrong | none.
B. BGH decisions (~/RAG-KG/data/experiment/cases.jsonl, `refs_law`): every court citation resolved by the
   pipeline: law in the graph? § found? cited depth reached? And resolve_citation compared with the pipeline.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import random
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx

from common import DATA, KG, children, law_records, load_graph, overlap, pct, tokens, wilson, write_result
from q03_citations import parse_ref

HF_CACHE = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface"))
BGH_CASES = Path(os.environ.get("BGH_CASES", Path.home() / "RAG-KG" / "data" / "experiment" / "cases.jsonl"))
LEVELS = ["Paragraf", "Absatz", "Satz", "Nummer", "Buchstabe", "Unterbuchstabe"]


# ------------------------------------------------------------------------------------------- the graph
class Graph:
    """The built graph and each node's parent; with the explorer present, also its citation lookup for (c)."""

    def __init__(self) -> None:
        try:
            from graph_api import GraphAPI                     # explorer/, not public before the ICAIL demo
        except ImportError:
            GraphAPI = None
        if GraphAPI is not None:
            api = GraphAPI.load(KG)
            self.graph, self.parent, self.resolve_citation = api.graph, api.parent, api.resolve_citation
        else:
            self.graph = load_graph()
            self.parent = {v: u for u, v, d in self.graph.edges(data=True) if d.get("relation") == "contains"}
            self.resolve_citation = None


# ------------------------------------------------------------------------------------------- the pipeline
class Pipeline:
    """The build's citation resolution, run on any text (no edges are added)."""

    def __init__(self, api) -> None:
        from bundesrecht import Bundesrecht
        from gesetz_graph import build_graph as bg
        from gesetz_graph.citations import law_name_index
        logging.getLogger("kg").setLevel(logging.WARNING)
        records = bg.load_law_list()
        built = set(api.graph.successors("Root"))
        self.tree, run = nx.DiGraph(), bg.Run()
        start = time.time()
        bg.build_trees(self.tree, [r for r in records if r["graph_id"] in built], run)
        print(f"trees rebuilt in memory: {self.tree.number_of_nodes():,} nodes, {time.time() - start:.0f} s")
        self.absatz_index = run.absatz_index
        self.graph_ids = {self.tree.nodes[c]["jurabk"]: c for c in run.built}
        self.names = law_name_index(records)
        self.lib = Bundesrecht(local_path=bg.CORPUS)

    def resolve(self, text: str) -> list[tuple[str, str | None, str]]:
        """[(canonical reference, target node or None, outcome)] for every reference found in `text`."""
        from bundesrecht import normalise
        from gesetz_graph.citations import DOTTED_PARAGRAF_RE, find_citations, lettered_nummern, target_node
        out = []
        for raw in find_citations(text, "UNBEKANNT", "§ 1", None, False, self.names):
            if raw is None:
                out.append(("", None, "law_named_but_unknown"))
                continue
            if DOTTED_PARAGRAF_RE.search(raw):
                out.append((raw, None, "dotted_paragraf"))
                continue
            lettered = lettered_nummern(raw)
            try:
                canonicals = normalise(raw) or [raw]
            except Exception:                                   # noqa: BLE001
                out.append((raw, None, "parse_error"))
                continue
            for canonical in canonicals:
                try:
                    results = self.lib.query_canonical(canonical)
                except Exception:                               # noqa: BLE001
                    out.append((canonical, None, "parse_error"))
                    continue
                if not results:
                    out.append((canonical, None, "not_found_by_bundesrecht"))
                for result in results:
                    target, reason = target_node(self.tree, result, self.graph_ids, self.absatz_index, lettered)
                    out.append((canonical, target, "linked" if target else reason))
        return out


# ------------------------------------------------------------------------------------------- helpers
def compare(pred: str | None, gold: str) -> str:
    if not pred:
        return "none"
    if pred == gold:
        return "exact"
    if gold.startswith(pred + "::"):
        return "ancestor"
    if pred.startswith(gold + "::"):
        return "descendant"
    return "wrong"


def depth(node: str) -> int:
    return len(node.split("::")) - 1


def padas_rows() -> list[dict]:
    import pyarrow.ipc as ipc
    files = glob.glob(str(HF_CACHE / "datasets" / "PaDaS-Lab___legal-reference-annotations" / "**" / "*.arrow"),
                      recursive=True)
    rows = ipc.open_stream(files[0]).read_all().to_pylist()
    return [r for r in rows if not (r["Referenz"] or "").startswith("Automatisch")]


def first(value) -> str | None:
    v = str(value or "").strip()
    return None if not v or v == "None" or "," in v else v.rstrip(".").strip()


def gold_node(g, code: str, row: dict) -> tuple[str | None, int, str]:
    """(deepest existing gold node, cited depth, why it stops) for a PaDaS row with single-valued components."""
    unit = "Art" if row["Referenz"].strip().startswith("Art") else "§"
    num = re.sub(r"\s+", "", str(row["Artikel"]).strip().rstrip("."))
    par = f"{code}::{unit} {num}"
    want = [("Abs", first(row["Absatz"])), ("Satz", first(row["Satz"])), ("Nr", first(row["Nummer"])),
            ("Buchst", first(row["Buchstabe "]) or first(row["Buchstabe"]))]
    want = [(k, v) for k, v in want if v]
    cited = 1 + len(want)
    if par not in g:
        return None, cited, "paragraf_missing"
    node = par
    for kind, value in want:
        found = None
        if kind == "Abs":
            found = f"{node}::Abs {value}" if f"{node}::Abs {value}" in g else None
        elif kind == "Satz":
            found = f"{node}::Satz {value}" if f"{node}::Satz {value}" in g else None
        else:                                   # Nr / Buchst: directly below, or below the node's (first) Satz
            direct = f"{node}::{kind} {value}"
            if direct in g:
                found = direct
            else:
                for c in children(g, node):
                    if f"{c}::{kind} {value}" in g:
                        found = f"{c}::{kind} {value}"
                        break
        if kind != "Abs" and found is None and g.nodes[node]["type"] == "Paragraf":
            only = [c for c in children(g, node) if g.nodes[c]["type"] == "Absatz"]
            if len(only) == 1:                  # a § with one Absatz, cited without "Abs."
                node = only[0]
                return gold_node_rest(g, node, [(k, v) for k, v in want if k != "Abs"], cited)
        if found is None:
            return node, cited, f"{kind}_missing"
        node = found
    return node, cited, "ok"


def gold_node_rest(g, node: str, want: list, cited: int) -> tuple[str | None, int, str]:
    for kind, value in want:
        direct = f"{node}::{kind} {value}"
        found = direct if direct in g else next((f"{c}::{kind} {value}" for c in children(g, node)
                                                 if f"{c}::{kind} {value}" in g), None)
        if found is None:
            return node, cited, f"{kind}_missing"
        node = found
    return node, cited, "ok"


# ------------------------------------------------------------------------------------------- A. PaDaS
def eval_padas(api, pipe: Pipeline) -> dict:
    g = api.graph
    slug_to_code = {r["slug"]: r["graph_id"] for r in law_records()}
    rows = padas_rows()
    res = Counter()
    exist = Counter()
    text_cmp = Counter()
    resolver = {k: Counter() for k in ("Referenz", "Alternative Schreibeweise 1", "Alternative Schreibeweise 2")}
    pipe_out = Counter()
    pipe_reasons = Counter()
    examples = defaultdict(list)
    for r in rows:
        link = f"{r['Online Link Exakt'] or ''} {r['Online Link Gesetzbuch'] or ''}"
        m = re.search(r"gesetze-im-internet\.de/([^/\s]+)/", link)
        res["rows"] += 1
        if not m:
            res["not_federal_gii_link"] += 1
            continue
        code = slug_to_code.get(m.group(1).lower())
        res["federal"] += 1
        if not code or code not in g:
            res["federal_law_not_in_graph"] += 1
            if len(examples["law_not_in_graph"]) < 15:
                examples["law_not_in_graph"].append(f"{r['Referenz']} ({m.group(1)})")
            continue
        multi = any("," in str(r[k] or "") for k in ("Artikel", "Absatz", "Satz", "Nummer", "Buchstabe", "Buchstabe "))
        if multi:
            res["multi_valued_skipped"] += 1
            continue
        res["evaluated"] += 1
        node, cited, why = gold_node(g, code, r)
        exist[why] += 1
        exist[f"cited_depth_{cited}"] += 1
        if why != "ok" and len(examples[f"gold_{why}"]) < 12:
            examples[f"gold_{why}"].append({"ref": r["Referenz"], "law": code, "deepest": node})
        if why != "ok":
            continue
        # (b) Absatz text
        abs_node = next((a for a in [node, *_ancestors(api, node)] if g.nodes[a]["type"] == "Absatz"), None)
        if abs_node and r.get("absatz_text"):
            full = " ".join(g.nodes[c].get("text", "") for c in children(g, abs_node)) or g.nodes[abs_node].get("text", "")
            c_full, n_gold_full, n_full = overlap(tokens(r["absatz_text"]), tokens(full))
            text_cmp["full_common"] += c_full
            text_cmp["full_graph_tokens"] += n_full
            if n_gold_full and c_full / n_gold_full >= .99 and n_full and c_full / n_full >= .99:
                text_cmp["full_same_text_99"] += 1
            common, n_gold, n_graph = overlap(tokens(r["absatz_text"]), tokens(g.nodes[abs_node].get("text", "")))
            text_cmp["absaetze"] += 1
            text_cmp["gold_tokens"] += n_gold
            text_cmp["graph_tokens"] += n_graph
            text_cmp["common"] += common
            if n_gold and common / n_gold >= .99 and n_graph and common / n_graph >= .99:
                text_cmp["same_text_99"] += 1
            elif len(examples["absatz_text_differs"]) < 12:
                examples["absatz_text_differs"].append({"ref": r["Referenz"], "node": abs_node,
                                                        "recall": round(common / max(n_gold, 1), 3),
                                                        "precision": round(common / max(n_graph, 1), 3),
                                                        "historic": "histor" in (r.get("law_title") or "").lower()})
        # (c) resolver on three spellings
        for key, counter in (resolver.items() if api.resolve_citation else ()):
            text = r.get(key) or ""
            outcome = compare(api.resolve_citation(text), node) if text else "no_spelling"
            counter[outcome] += 1
            if outcome in ("wrong", "none") and len(examples[f"resolver_{key}_{outcome}"]) < 10:
                examples[f"resolver_{key}_{outcome}"].append({"text": text, "gold": node,
                                                              "got": api.resolve_citation(text)})
        # (d) the build's pipeline
        found = pipe.resolve(r["Referenz"])
        targets = [t for _, t, _ in found if t]
        if not targets:
            outcome = "none"
            pipe_reasons[found[0][2] if found else "no_citation_found"] += 1
        else:
            outs = [compare(t, node) for t in targets]
            outcome = next((o for o in ("exact", "ancestor", "descendant", "wrong") if o in outs), "wrong")
        pipe_out[outcome] += 1
        if outcome in ("wrong", "none", "descendant") and len(examples[f"pipeline_{outcome}"]) < 12:
            examples[f"pipeline_{outcome}"].append({"ref": r["Referenz"], "gold": node, "got": targets[:3],
                                                    "outcomes": [o for _, _, o in found][:3]})
    n = res["evaluated"]
    return {
        "rows": dict(res), "gold_node_exists": dict(exist),
        "gold_exists_pct": pct(exist["ok"], n), "gold_exists_ci95": wilson(exist["ok"], n),
        "absatz_text": {**text_cmp, "token_recall_pct": pct(text_cmp["common"], text_cmp["gold_tokens"]),
                        "token_precision_pct": pct(text_cmp["common"], text_cmp["graph_tokens"]),
                        "same_text_99_pct": pct(text_cmp["same_text_99"], text_cmp["absaetze"]),
                        "full_text_token_recall_pct": pct(text_cmp["full_common"], text_cmp["gold_tokens"]),
                        "full_text_token_precision_pct": pct(text_cmp["full_common"], text_cmp["full_graph_tokens"]),
                        "full_text_same_99_pct": pct(text_cmp["full_same_text_99"], text_cmp["absaetze"])},
        "resolver": ({k: {**dict(v), "exact_pct": pct(v["exact"], exist["ok"])} for k, v in resolver.items()}
                     if api.resolve_citation else {"skipped": "the explorer is not present"}),
        "pipeline": {**dict(pipe_out), "exact_pct": pct(pipe_out["exact"], exist["ok"]),
                     "exact_ci95": wilson(pipe_out["exact"], exist["ok"]), "none_reasons": dict(pipe_reasons)},
        "examples": examples,
    }


def _ancestors(api, node: str):
    while node in api.parent and api.graph.nodes[node]["type"] != "Code":
        node = api.parent[node]
        yield node


# ------------------------------------------------------------------------------------------- B. BGH
def eval_bgh(api, pipe: Pipeline) -> dict:
    g = api.graph
    counts = Counter()
    with BGH_CASES.open(encoding="utf-8") as f:
        for line in f:
            counts.update(json.loads(line).get("refs_law") or [])
    res = Counter()
    depth_cmp = Counter()
    reasons = Counter()
    missing_laws = Counter()
    resolver = Counter()
    by_law = Counter()
    examples = defaultdict(list)
    start = time.time()
    for text, k in counts.items():
        res["strings"] += 1
        res["citations"] += k
        found = pipe.resolve(text)
        if not found:
            res["no_reference_found"] += k
            reasons["no_reference_found"] += k
            continue
        for canonical, target, outcome in found:
            res["references"] += k
            if target:
                res["linked"] += k
                p = parse_ref(canonical)
                cited = 1 + len(p["levels"]) if p else None
                reached = depth(target)
                if cited is not None:
                    depth_cmp["full_depth" if reached >= cited else f"short_by_{min(cited - reached, 3)}"] += k
                by_law[target.split("::")[0]] += k
            else:
                reasons[outcome] += k
                if outcome in ("not_found_by_bundesrecht", "law_named_but_unknown", "law_not_in_graph"):
                    law = (parse_ref(canonical) or {}).get("law") or (canonical.split()[-1] if canonical else "?")
                    missing_laws[law] += k
                    if law == "UNBEKANNT":              # the court wrote no law ("§ 1906" alone)
                        reasons["no_law_named"] += k
                        reasons[outcome] -= k
                if len(examples[outcome]) < 12:
                    examples[outcome].append(canonical or text)
        single = [t for _, t, _ in found]
        if len(found) == 1 and single[0] and api.resolve_citation:
            got = api.resolve_citation(text)
            outcome = compare(got, single[0])
            resolver[outcome] += k
            if outcome in ("wrong", "none") and len(examples[f"resolver_{outcome}"]) < 12:
                examples[f"resolver_{outcome}"].append({"text": text, "pipeline": single[0], "resolver": got})
    refs = res["references"]
    linked_with_depth = sum(depth_cmp.values())
    return {
        "counts": dict(res), "linked_pct": pct(res["linked"], refs), "linked_ci95": wilson(res["linked"], refs),
        "unlinked_reasons": dict(reasons.most_common()), "missing_laws_top": missing_laws.most_common(25),
        "depth_of_linked": dict(depth_cmp),
        "full_depth_pct_of_linked": pct(depth_cmp["full_depth"], linked_with_depth),
        "most_cited_laws": by_law.most_common(15),
        "resolver_vs_pipeline": ({**dict(resolver), "exact_pct": pct(resolver["exact"], sum(resolver.values()))}
                                 if api.resolve_citation else {"skipped": "the explorer is not present"}),
        "seconds": round(time.time() - start),
        "examples": examples,
    }


def main() -> None:
    random.seed(0)
    api = Graph()
    pipe = Pipeline(api)
    padas = eval_padas(api, pipe)
    print("PaDaS rows", padas["rows"], "| gold exists", padas["gold_exists_pct"], padas["gold_node_exists"])
    print("  Absatz text", {k: v for k, v in padas["absatz_text"].items() if "pct" in k})
    print("  resolver", {k: v for k, v in padas["resolver"].items()})
    print("  pipeline", padas["pipeline"])
    bgh = eval_bgh(api, pipe) if BGH_CASES.exists() else {"skipped": f"{BGH_CASES} not found"}
    print("BGH", bgh.get("counts"), "| linked %", bgh.get("linked_pct"), "| full depth %",
          bgh.get("full_depth_pct_of_linked"))
    print("  unlinked", bgh.get("unlinked_reasons"), "\n  resolver vs pipeline", bgh.get("resolver_vs_pipeline"))
    write_result("q04_external_gold", {"padas": padas, "bgh": bgh})


if __name__ == "__main__":
    main()
