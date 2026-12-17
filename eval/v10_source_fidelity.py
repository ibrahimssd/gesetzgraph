# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""V10 Source fidelity: does the graph hold exactly the text of the corpus it was built from? (all laws)

    python eval/v10_source_fidelity.py        -> data/eval/v10_source_fidelity.json

Per law, the §/Art. units of the corpus are matched to the Paragraf nodes (the k-th "§ 5" of a law is
"§ 5", then "§ 5 (2)", ...). Per §, two texts are compared as word tokens (§ signs included, punctuation and
spacing ignored):
  corpus : every string in the section's content (Absätze, list items, closing texts), flattened here,
           independently of the builder;
  graph  : the text partition of the § in reading order - Absatz marker "(n)", each Satz's own words, each
           list item's text and closing text (`schluss`); an Absatz without Sätze gives its own text.
Measured: ordered token sequence identical; token recall (corpus tokens found in the graph) and precision
(graph tokens found in the corpus); list items per §.
"""
from __future__ import annotations

import random
from collections import Counter, defaultdict

from common import (TOKEN_RE, children, corpus_record, law_records, load_graph, overlap, pct, tokens,
                    write_result)
from gesetz_graph.tree import unit_label

LIST_TYPES = ("Nummer", "Buchstabe", "Unterbuchstabe")


# Corpus content: [{absatz, nummer: [{text, buchstaben: [{text, unterbuchstaben: [...], listenende}], listenende}],
# listenende: [{level, start, end, text}]}]. `level` ("absatz", "nummer", ...) is metadata, not law text.
METADATA_KEYS = {"level", "start", "end"}
ITEM_LISTS = {"nummer", "buchstaben", "unterbuchstaben"}


def corpus_strings(value) -> list[str]:
    """All law-text strings in a corpus content value, in order (dicts: values in key order)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() if k not in METADATA_KEYS for s in corpus_strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in corpus_strings(v)]
    return []


def corpus_items(value, key: str = "") -> int:
    """Number of list items (entries of nummer / buchstaben / unterbuchstaben) in a corpus content value."""
    if isinstance(value, dict):
        return sum(corpus_items(v, k) for k, v in value.items())
    if isinstance(value, list):
        return sum((key in ITEM_LISTS and isinstance(v, dict)) + corpus_items(v, key) for v in value)
    return 0


def graph_strings(g, par: str) -> tuple[list[str], int]:
    """The text partition of a Paragraf in reading order, and its number of list items."""
    out, items = [], 0

    def walk(node: str) -> None:
        nonlocal items
        d = g.nodes[node]
        t = d["type"]
        if t == "Absatz":
            if not children(g, node):
                out.append(d.get("text") or "")            # its text, marker included
            elif d.get("is_absatz_numbered"):
                out.append(f"({d['number']})")
        elif t == "Satz":
            out.append(d.get("own_text") or "")
        elif t in LIST_TYPES:
            items += 1
            out.append(d.get("text") or "")
        for c in children(g, node):
            walk(c)
        if t in LIST_TYPES and d.get("schluss"):
            out.append(d["schluss"])

    for c in children(g, par):
        walk(c)
    return out, items


def main() -> None:
    g = load_graph()
    built = set(g.successors("Root"))
    res = Counter()
    hist_recall, hist_prec = Counter(), Counter()
    worst, missing_tokens, extra_tokens, lost_word_units = [], Counter(), Counter(), []
    item_diff = Counter()
    missing_units, extra_units = [], []
    per_law = {}
    for rec in law_records():
        code = rec["graph_id"]
        if code not in built:
            continue
        record = corpus_record(rec)
        seen = Counter()
        mapped = set()
        law_common = law_gold = law_test = 0
        for section in record.get("sections") or []:
            label = unit_label(section.get("paragraf"))
            if not label:
                continue
            seen[label] += 1
            par = f"{code}::{label}" + (f" ({seen[label]})" if seen[label] > 1 else "")
            if par not in g:
                missing_units.append(par)
                res["units_missing_in_graph"] += 1
                continue
            mapped.add(par)
            res["units"] += 1
            gold_strings = corpus_strings(section.get("content") or [])
            test_strings, test_items = graph_strings(g, par)
            gold_seq = TOKEN_RE.findall(" ".join(gold_strings))
            test_seq = TOKEN_RE.findall(" ".join(test_strings))
            common, n_gold, n_test = overlap(Counter(gold_seq), Counter(test_seq))
            law_common, law_gold, law_test = law_common + common, law_gold + n_gold, law_test + n_test
            res["tokens_gold"] += n_gold
            res["tokens_graph"] += n_test
            res["tokens_common"] += common
            if gold_seq == test_seq:
                res["identical_sequence"] += 1
            elif Counter(gold_seq) == Counter(test_seq):
                res["same_tokens_other_order"] += 1
            r = common / n_gold if n_gold else 1.0
            p = common / n_test if n_test else 1.0
            hist_recall["1.0" if r == 1 else ">=0.99" if r >= .99 else ">=0.95" if r >= .95 else "<0.95"] += 1
            hist_prec["1.0" if p == 1 else ">=0.99" if p >= .99 else ">=0.95" if p >= .95 else "<0.95"] += 1
            lost = Counter(gold_seq) - Counter(test_seq)
            lost_words = sum(n for t, n in lost.items() if not t.isdigit())
            if lost_words:
                res["units_losing_words"] += 1
                res["words_lost"] += lost_words
                lost_word_units.append((par, {t: n for t, n in lost.items() if not t.isdigit()}))
            elif lost:
                res["units_losing_only_numbers"] += 1
            if r < 1:
                missing_tokens.update(lost)
            if p < 1:
                extra_tokens.update(Counter(test_seq) - Counter(gold_seq))
            if min(r, p) < 1:
                worst.append((round(min(r, p), 4), par, round(r, 4), round(p, 4), n_gold - common, n_test - common))
            gold_items = corpus_items(section.get("content") or [])
            item_diff["equal" if gold_items == test_items else "graph_fewer" if test_items < gold_items
                      else "graph_more"] += 1
        graph_units = {p for p in children(g, code) if g.nodes[p]["type"] == "Paragraf"}
        graph_units |= {p for t in children(g, code) if g.nodes[t]["type"] == "Titel"
                        for p in _paragrafen_below(g, t)}
        extra = graph_units - mapped
        extra_units.extend(sorted(extra))
        per_law[code] = {"recall": pct(law_common, law_gold, 3), "precision": pct(law_common, law_test, 3)}
    worst.sort()
    random.seed(0)
    imperfect = [w for w in worst if w[0] < 1]
    result = {
        "units_compared": res["units"], "units_missing_in_graph": res["units_missing_in_graph"],
        "units_extra_in_graph": len(extra_units), "missing_examples": missing_units[:20],
        "extra_examples": extra_units[:20],
        "identical_token_sequence": res["identical_sequence"],
        "identical_token_sequence_pct": pct(res["identical_sequence"], res["units"]),
        "same_tokens_other_order": res["same_tokens_other_order"],
        "token_recall_pct": pct(res["tokens_common"], res["tokens_gold"], 4),
        "token_precision_pct": pct(res["tokens_common"], res["tokens_graph"], 4),
        "tokens_corpus": res["tokens_gold"], "tokens_graph": res["tokens_graph"],
        "tokens_lost": res["tokens_gold"] - res["tokens_common"],
        "tokens_added": res["tokens_graph"] - res["tokens_common"],
        "units_by_recall": dict(hist_recall), "units_by_precision": dict(hist_prec),
        "list_items_per_unit": dict(item_diff),
        "most_lost_tokens": missing_tokens.most_common(30), "most_added_tokens": extra_tokens.most_common(30),
        "imperfect_units": len(imperfect),
        "units_losing_words": res["units_losing_words"], "words_lost": res["words_lost"],
        "units_losing_only_numbers": res["units_losing_only_numbers"],
        "lost_word_examples": random.sample(lost_word_units, min(40, len(lost_word_units))),
        "worst_units": [dict(zip(("min", "unit", "recall", "precision", "lost", "added"), w)) for w in worst[:40]],
        "random_imperfect": [dict(zip(("min", "unit", "recall", "precision", "lost", "added"), w))
                             for w in random.sample(imperfect, min(40, len(imperfect)))],
        "laws_below_99_recall": sorted([c for c, v in per_law.items() if v["recall"] < 99]),
    }
    write_result("v10_source_fidelity", result)
    for k in ("units_compared", "units_missing_in_graph", "units_extra_in_graph", "identical_token_sequence_pct",
              "token_recall_pct", "token_precision_pct", "tokens_lost", "tokens_added", "imperfect_units",
              "units_losing_words", "words_lost", "units_losing_only_numbers"):
        print(f"{k:32} {result[k]}")
    print("by recall", result["units_by_recall"], "| by precision", result["units_by_precision"])
    print("list items", result["list_items_per_unit"])


def _paragrafen_below(g, node: str) -> list[str]:
    out = []
    for c in children(g, node):
        t = g.nodes[c]["type"]
        if t == "Paragraf":
            out.append(c)
        elif t == "Titel":
            out.extend(_paragrafen_below(g, c))
    return out


if __name__ == "__main__":
    main()
