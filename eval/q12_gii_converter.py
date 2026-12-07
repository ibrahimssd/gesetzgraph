# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Q12 GII converter: does src/preprocess/gii_to_records.py parse the official XML as the bundesrecht corpus does?

    python -I eval/q12_gii_converter.py              -> data/eval/q12_gii_converter.json

The release's records are converted by gii_to_records.py from the official XML (common.GII_SNAPSHOT). The bundesrecht
corpus (snapshot common.REFERENCE_SNAPSHOT, kept as common.REFERENCE_CORPUS) parsed the same XML independently. This
experiment converts the XML of every law that did not change after the corpus snapshot (GII `standangabe`, as in Q1)
and compares the result with the corpus record of that law, field by field:

- sections: the same section labels (`paragraf`) in the same order;
- per § / Art. section, the structure the builder reads: number of blocks, list items per level, closing texts;
- per § / Art. section, the text of every field (`absatz`, item texts, `listenende`), whitespace normalised;
  "identical" = every field equal; otherwise token recall and precision against the corpus.
- the graph built from both records (tree.add_code): the same node IDs and texts.
"""
from __future__ import annotations

import ast
import random
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "preprocess"))

import networkx as nx                                                                       # noqa: E402

from common import (REFERENCE_SNAPSHOT, gii_xml_path, law_records, norm_space, overlap, pct, reference_records,  # noqa: E402
                    tokens, write_result)
from q01_official_xml import parse_gii                                                       # noqa: E402
from gesetz_graph.legal_text_segmenter import LegalTextSegmenter                            # noqa: E402
from gesetz_graph.tree import add_code, unit_label                                          # noqa: E402
from gii_to_records import record_from_xml                                                  # noqa: E402


def content_of(section: dict) -> list:
    c = section.get("content") or []
    if isinstance(c, str):
        try:
            c = ast.literal_eval(c)
        except (ValueError, SyntaxError):
            c = []
    return c


def fields(section: dict) -> list[tuple[str, str]]:
    """(field path, normalised text) of every text field of one section, in reading order."""
    out = []
    for i, b in enumerate(content_of(section)):
        out.append((f"b{i}.absatz", norm_space(b.get("absatz"))))
        for j, n in enumerate(b.get("nummer") or []):
            out.append((f"b{i}.n{j}", norm_space(n.get("text"))))
            for k, bu in enumerate(n.get("buchstaben") or []):
                out.append((f"b{i}.n{j}.b{k}", norm_space(bu.get("text"))))
                for m, ub in enumerate(bu.get("unterbuchstaben") or []):
                    out.append((f"b{i}.n{j}.b{k}.u{m}", norm_space(ub.get("text"))))
                for e in bu.get("listenende") or []:
                    out.append((f"b{i}.n{j}.b{k}.end", norm_space(e.get("text"))))
            for e in n.get("listenende") or []:
                out.append((f"b{i}.n{j}.end", norm_space(e.get("text"))))
        for e in b.get("listenende") or []:
            out.append((f"b{i}.end{e.get('start')}", norm_space(e.get("text"))))
    return out


def graph_of(record: dict) -> nx.DiGraph:
    g = nx.DiGraph()
    add_code(g, record, "X", LegalTextSegmenter())
    return g


def main() -> None:
    rng = random.Random(7)
    res, examples, tok = Counter(), {"section_differs": [], "text_differs": [], "graph_differs": []}, Counter()
    graph_sample = []
    reference = reference_records()
    for rec in law_records():
        if rec["folder"] != "complete":
            continue
        corpus = reference.get(rec["jurabk"])
        if corpus is None:
            res["laws_not_in_corpus"] += 1               # published after the corpus snapshot
            continue
        path = gii_xml_path(rec)
        if not path.exists():
            res["laws_without_xml"] += 1
            continue
        gii = parse_gii(path)
        if gii["latest_change"] and gii["latest_change"] > REFERENCE_SNAPSHOT:
            res["laws_changed_after_snapshot"] += 1
            continue
        conv = record_from_xml(path, rec["slug"])
        res["laws_compared"] += 1
        c_labels = [s.get("paragraf") for s in corpus["sections"]]
        x_labels = [s.get("paragraf") for s in conv["sections"]]
        same_labels = [norm_space(x) for x in c_labels] == [norm_space(x) for x in x_labels]
        res["laws_same_section_labels"] += same_labels
        res["law_same_jurabk"] += conv["jurabk"] == corpus["jurabk"]
        res["law_same_amtabk"] += (conv["metadaten"]["amtabk"] or "") == ((corpus["metadaten"] or {}).get("amtabk") or "")
        if not same_labels and len(examples["section_differs"]) < 10:
            examples["section_differs"].append({"law": rec["jurabk"], "corpus": c_labels[:8], "converted": x_labels[:8]})
        x_by = {}
        for s in conv["sections"]:
            x_by.setdefault(norm_space(s["paragraf"]), []).append(s)
        for s in corpus["sections"]:
            if unit_label(s.get("paragraf")) is None:
                continue
            res["units"] += 1
            cands = x_by.get(norm_space(s["paragraf"])) or []
            if not cands:
                res["units_missing_in_conversion"] += 1
                continue
            x = cands.pop(0)
            cf, xf = fields(s), fields(x)
            nospace = lambda fs: [(p, re.sub(r"\s+", "", t)) for p, t in fs]
            if cf == xf:
                res["units_identical"] += 1
                res["units_identical_ignoring_spaces"] += 1
            elif nospace(cf) == nospace(xf):
                res["units_identical_ignoring_spaces"] += 1   # the corpus runs table cells together ("198112 DM")
                res["units_spacing_only"] += 1
            else:
                res["units_text_differs"] += 1
                if [p for p, _ in cf] == [p for p, _ in xf]:
                    res["units_same_structure_text_differs"] += 1
                if True:
                    diff = next(((p, a, b) for (p, a), (q, b) in zip(cf, xf) if (p, a) != (q, b)),
                                ("length", len(cf), len(xf)))
                    examples["text_differs"].append({"unit": f"{rec['jurabk']} {s['paragraf']}", "field": diff[0],
                                                     "corpus": str(diff[1])[:200], "converted": str(diff[2])[:200]})
            common, gold, test = overlap(tokens(" ".join(t for _, t in cf)), tokens(" ".join(t for _, t in xf)))
            tok["common"] += common
            tok["corpus"] += gold
            tok["converted"] += test
        if rng.random() < 0.05:
            graph_sample.append((rec["jurabk"], corpus, conv))

    # the graph built from both records (a 5% sample of the laws)
    for jurabk, corpus, conv in graph_sample:
        a, b = graph_of(corpus), graph_of(conv)
        res["graph_laws"] += 1
        ta = {n: norm_space(d.get("text")) for n, d in a.nodes(data=True)}
        tb = {n: norm_space(d.get("text")) for n, d in b.nodes(data=True)}
        res["graph_nodes_corpus"] += len(ta)
        res["graph_nodes_same_id"] += len(ta.keys() & tb.keys())
        res["graph_nodes_same_id_and_text"] += sum(1 for n in ta.keys() & tb.keys() if ta[n] == tb[n])
        if ta != tb:
            res["graph_laws_differ"] += 1
            if len(examples["graph_differs"]) < 10:
                only_a = sorted(ta.keys() - tb.keys())[:3]
                only_b = sorted(tb.keys() - ta.keys())[:3]
                text = next((n for n in sorted(ta.keys() & tb.keys()) if ta[n] != tb[n]), None)
                examples["graph_differs"].append({"law": jurabk, "only_corpus": only_a, "only_converted": only_b,
                                                  "text": text and {"node": text, "corpus": ta[text][:160],
                                                                    "converted": tb[text][:160]}})

    all_diffs = examples["text_differs"]
    examples["text_differs"] = all_diffs[:25]
    examples["text_differs_random_40"] = random.Random(11).sample(all_diffs, min(40, len(all_diffs)))
    result = {
        "counts": dict(res),
        "rates_pct": {
            "laws_same_section_labels": pct(res["laws_same_section_labels"], res["laws_compared"]),
            "units_identical": pct(res["units_identical"], res["units"]),
            "units_identical_ignoring_spaces": pct(res["units_identical_ignoring_spaces"], res["units"]),
            "units_missing_in_conversion": pct(res["units_missing_in_conversion"], res["units"]),
            "token_recall": pct(tok["common"], tok["corpus"]),
            "token_precision": pct(tok["common"], tok["converted"]),
            "graph_nodes_same_id": pct(res["graph_nodes_same_id"], res["graph_nodes_corpus"]),
            "graph_nodes_same_id_and_text": pct(res["graph_nodes_same_id_and_text"], res["graph_nodes_corpus"]),
        },
        "tokens": dict(tok),
        "examples": examples,
    }
    write_result("q12_gii_converter", result)
    print(result["counts"])
    print(result["rates_pct"])


if __name__ == "__main__":
    main()
