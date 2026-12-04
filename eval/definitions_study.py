# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Legal definitions: how many, which patterns, and do they agree with the citations that point to them?

    python -I eval/definitions_study.py      -> data/eval/definitions_study.json

Reads the build under test (data/kg: definitions.jsonl, citation_spans.jsonl, codes_graph.pkl). No annotation:

1. Counts per pattern and scope; the most defined terms; terms defined in several laws (the same word, different laws).
2. Consistency with the citations. A citation "Verbraucher im Sinne des § 13" ("im Sinne des" / "i. S. d." right
   before the citation, matched here: IM_SINNE_RE) names a
   term and the place that defines it. Two independent parts of the pipeline meet here: the resolver (where the
   citation points) and the definition patterns (what that place defines). For each such citation, with the noun
   right before "im Sinne":
     - target_has_definition: the cited unit (its § / Textabschnitt / Anlage) holds at least one extracted definition;
     - term_found: one of those definitions is the noun (same word up to an inflection ending: "Verbrauchers",
       "Unternehmen" ~ "Unternehmens");
   Measured on the full build (2026-11-24): only about a third of the cited units hold a marked definition. "X im Sinne
   des § Y" mostly points to where X is described or regulated ("Renten im Sinne des § 55 Abs. 1 Satz 2 BeamtVG"),
   not to a definition. So these rates describe how laws use "im Sinne"; they are not a recall measure of the
   definition patterns (their precision is not measured yet; the ICAIL study T6 compares them with LLMs).
"""
from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import KG, load_graph, pct, write_result   # noqa: E402

UNIT_TYPES = ("Paragraf", "Textabschnitt", "Anlage")
# The noun phrase before "im Sinne" (up to five words): "Mehrheitsbeteiligung des Bundes im Sinne des § 393a" ->
# its nouns "Mehrheitsbeteiligung", "Bundes"; any of them may be the defined term.
# "im Sinne des " / "i. S. d. " right before the citation
IM_SINNE_RE = re.compile(r"(?:\bim\s+Sinne|\bi\.\s?S\.(?:\s?[dv]\.)?)\s+(?:(?:des|der|dem|den|von)\s+)?$")
PHRASE_BEFORE_RE = re.compile(r"(?P<phrase>(?:[\wäöüßÄÖÜ-]+\s+){0,4}[\wäöüßÄÖÜ-]+)\s*,?\s*(?:im\s+Sinne|i\.\s?S\.)\s*\S*\s*$")
NOUN_RE = re.compile(r"\b[A-ZÄÖÜ][\wäöüß-]{2,}")
N_EXAMPLES = 20


def stem(word: str) -> str:
    """'Verbrauchers' -> 'verbrauch', 'Unternehmens' -> 'unternehm' (a crude stem: inflection endings removed, so
    singular and plural meet: 'Kaufleute'/'Kaufmann' still differ)."""
    w = word.lower().strip("„“\"")
    for end in ("ern", "ens", "ers", "en", "er", "es", "ns", "n", "s", "e"):
        if w.endswith(end) and len(w) - len(end) >= 4:
            return w[: -len(end)]
    return w


def same_term(noun: str, term: str) -> bool:
    """Does a noun of the citing phrase name the defined term? Same stem as one of the term's words, or one is the
    end of the other (compounds: 'Hauptverwaltung' ~ 'Verwaltung')."""
    n = stem(noun)
    for w in term.split():
        t = stem(w)
        if len(t) >= 4 and (t == n or n.endswith(t) or t.endswith(n)):
            return True
    return False


def unit_of(g, node: str, cache: dict) -> str | None:
    """The § / Textabschnitt / Anlage that contains `node` (or the node itself)."""
    if node in cache:
        return cache[node]
    n = node
    while n is not None and g.nodes[n].get("type") not in UNIT_TYPES:
        n = next((p for p in g.predecessors(n) if g.edges[p, n]["relation"] == "contains"), None)
    cache[node] = n
    return n


def main() -> None:
    defs = [json.loads(line) for line in (KG / "definitions.jsonl").open(encoding="utf-8")]
    g = load_graph()
    cache: dict = {}
    by_unit = defaultdict(list)
    for d in defs:
        by_unit[unit_of(g, d["node"], cache)].append(d)
    laws_per_term = defaultdict(set)
    for d in defs:
        laws_per_term[d["term_key"]].add(d["node"].split("::")[0])

    res, examples = Counter(), defaultdict(list)
    rnd = random.Random(17)
    with (KG / "citation_spans.jsonl").open(encoding="utf-8") as f:
        for line in f:
            s = json.loads(line)
            node = g.nodes[s["node"]]
            text = node.get(s["field"]) or ""
            if not IM_SINNE_RE.search(text[max(0, s["start"] - 40):s["start"]]):
                continue
            m = PHRASE_BEFORE_RE.search(text[:s["start"]])
            nouns = NOUN_RE.findall(m.group("phrase")) if m else []
            targets = [r["target"] for r in s["refs"] if r.get("outcome") in ("linked", "already_linked") and r.get("target")]
            if not targets:
                continue
            res["citations"] += 1
            if not nouns:
                res["no_noun_before"] += 1
                continue
            units = {unit_of(g, t, cache) for t in targets} - {None}
            found = [d for u in units for d in by_unit.get(u, [])]
            res["with_noun"] += 1
            if found:
                res["target_has_definition"] += 1
                if any(same_term(n, d["term"]) for n in nouns for d in found):
                    res["term_found"] += 1
                elif len(examples["term_not_found"]) < N_EXAMPLES and rnd.random() < 0.2:
                    examples["term_not_found"].append({"citing": s["node"], "text": text[max(0, s["start"] - 60):s["end"]],
                                                       "defined_there": sorted({d["term"] for d in found})[:8]})
            elif len(examples["no_definition_at_target"]) < N_EXAMPLES and rnd.random() < 0.05:
                examples["no_definition_at_target"].append({"citing": s["node"], "text": text[max(0, s["start"] - 60):s["end"]],
                                                            "targets": targets[:3]})
    result = {
        "definitions": len(defs), "distinct_terms": len(laws_per_term),
        "by_pattern": dict(Counter(d["pattern"] for d in defs).most_common()),
        "by_scope": dict(Counter(d["scope"] for d in defs).most_common()),
        "laws_with_definitions": len({d["node"].split("::")[0] for d in defs}),
        "most_defined_terms": [(t, len(l)) for t, l in sorted(laws_per_term.items(), key=lambda x: -len(x[1]))[:25]],
        "terms_in_several_laws": sum(1 for l in laws_per_term.values() if len(l) > 1),
        "im_sinne_consistency": {**dict(res),
                                 "pct_target_has_definition": pct(res["target_has_definition"], res["with_noun"]),
                                 "pct_term_found": pct(res["term_found"], res["with_noun"]),
                                 "pct_term_found_where_defined": pct(res["term_found"], res["target_has_definition"])},
        "examples": examples,
    }
    print(json.dumps({k: v for k, v in result.items() if k != "examples"}, ensure_ascii=False, indent=1)[:3000])
    write_result("definitions_study", result)


if __name__ == "__main__":
    main()
