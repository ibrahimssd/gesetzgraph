# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""E10a The items the LLM judges see: a precision sample of citation edges and a calibration set from human gold.

    python -I eval/q14_judge_sets.py     -> data/eval/judge/sample.jsonl, calibration.jsonl, strata.json

Precision sample
  - the edges of data/eval/annotation/citations.csv (Q14, about 1,000: strata = target level x same/other law x rule,
    each in proportion to its size, so the sample stands for all edges; `population` gives each stratum's size);
  - 100 edges each for what v1.0 added (reported apart, not mixed into the overall number): an edge cited from an
    annex text (source Anlage), a link to an annex (rule anlage_from_graph), an edge from a text section (source in a
    Textabschnitt). (Until the release was parsed from the official XML, a fourth stratum held the laws published
    after the bundesrecht snapshot; now every law comes from the XML.)
Calibration set (how good is each judge?), from the human annotations of PaDaS-Lab (as used in Q11):
  - 500 positives: a reference ("§ 14 Abs. 1 SchVG") with its gold provision in the graph;
  - 500 negatives: another reference with a near miss: a sibling of the gold node (another Absatz, Satz or Nummer
    of the same parent) or, without one, another § of the same law.

Every item is shown to a judge in the same form (eval/judge_prompt.md): where the citation stands and its text with
the citation marked [[…]], and where the link goes and that provision's text. Our resolver's reading of the
reference is never shown, so the judges cannot simply agree with it.
"""
from __future__ import annotations

import csv
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import KG, OUT, children, law_records, load_graph   # noqa: E402
from q11_external_gold import first, gold_node, padas_rows      # noqa: E402

DIR = OUT / "judge"
NEW_STRATUM_SIZE = 100        # was 40 until 2026-12-03
CALIBRATION_SIZE = 500        # positives, and as many negatives (was 150; fewer if PaDaS has too few usable golds)
CITING_WINDOW = 700            # characters of citing text kept on each side of the citation
TARGET_CHARS = 1500
LEVEL_WORDS = {"Abs": "Abs.", "Satz": "Satz", "Nr": "Nr.", "Buchst": "Buchst.", "Doppelbuchst": "Doppelbuchst."}
FLAGS = ("absatz_from_graph", "satz_from_graph", "nummer_from_graph", "anlage_from_graph")


def location(g, node: str) -> str:
    """'STVO2013::§ 2::Abs 3a::Satz 2' -> 'StVO 2013 (Straßenverkehrs-Ordnung), § 2 Abs. 3a Satz 2'."""
    parts = node.split("::")
    code = g.nodes[parts[0]]
    names = code["jurabk"] + (f" = {code['amtabk']}" if code.get("amtabk") and code["amtabk"] != code["jurabk"] else "")
    law = names + (f" ({code['label']})" if code.get("label") and code["label"] != code["jurabk"] else "")
    out = []
    for p in parts[1:]:
        kind, _, rest = p.partition(" ")
        if kind in LEVEL_WORDS:
            out.append(f"{LEVEL_WORDS[kind]} {rest}")
        elif kind == "Textabschnitt":
            out.append("untitled text" if rest.startswith("(") else f"part {rest}")
        else:
            out.append(p)                       # "§ 2", "Art 3", "Anlage 2"
    return f"{law}, {' '.join(out)}" if out else law


def node_text(g, node: str) -> str:
    """The text a judge needs to see of a provision (a § has no text itself: its heading and its Absätze)."""
    d = g.nodes[node]
    if d["type"] == "Paragraf":
        body = " ".join(g.nodes[c].get("text") or "" for c in children(g, node))
        text = " ".join(x for x in (d.get("titel"), body) if x)
    else:
        text = d.get("text") or d.get("titel") or ""
    text = " ".join(text.split())
    return text[:TARGET_CHARS] + (" …" if len(text) > TARGET_CHARS else "")


def marked_text(g, spans: dict, source: str, target: str) -> str | None:
    """The citing text with the citation that produced this edge marked [[…]], cut to a window around it."""
    d = g.nodes[source]
    own = d.get("own_text", d.get("text")) or ""
    for s in spans.get(source, []):
        if any(x.get("target") == target for x in s["refs"]):
            field = own if s["field"] != "schluss" else (d.get("schluss") or "")
            a, b = s["start"], s["end"]
            left, right = max(0, a - CITING_WINDOW), min(len(field), b + CITING_WINDOW)
            return (("… " if left else "") + field[left:a] + "[[" + field[a:b] + "]]" + field[b:right]
                    + (" …" if right < len(field) else ""))
    return None


def item(g, spans, source: str, target: str, **extra) -> dict | None:
    text = marked_text(g, spans, source, target)
    if text is None:
        return None
    return {"source": source, "target": target, "citing_location": location(g, source), "citing_text": text,
            "target_location": location(g, target), "target_text": node_text(g, target), **extra}


def precision_sample(g, spans, rng) -> tuple[list[dict], dict]:
    edges = [(s, t, e) for s, t, e in g.edges(data=True) if e["relation"] == "cites"]
    # population of Q14's strata (same key as eval/q14_judge_sample.py)
    population = Counter()
    for s, t, e in edges:
        flag = next((f for f in FLAGS[:3] if e.get(f)), "")
        population[" / ".join((e["target_level"], "other_law" if e["cross_code"] else "same_law",
                               flag or "bundesrecht"))] += 1
    items = []
    with (OUT / "annotation" / "citations.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            it = item(g, spans, row["source_node"], row["target_node"], set="edges", stratum=row["stratum"],
                      q14_row=int(row["row"]))
            if it:
                items.append(it)
    new = {
        "v1: from annex text": lambda s, t, e: g.nodes[s]["type"] == "Anlage" and not e.get("anlage_from_graph"),
        "v1: link to an annex": lambda s, t, e: bool(e.get("anlage_from_graph")),
        "v1: from a text section": lambda s, t, e: s.split("::")[1].startswith("Textabschnitt"),
    }
    for name, keep in new.items():
        pool = [(s, t) for s, t, e in edges if keep(s, t, e)]
        population[name] = len(pool)
        rng.shuffle(pool)
        got = 0
        for s, t in pool:
            it = item(g, spans, s, t, set="v1", stratum=name)
            if it:
                items.append(it)
                got += 1
            if got == NEW_STRATUM_SIZE:
                break
    return items, dict(population)


def near_miss(g, gold: str, rng) -> str | None:
    """A plausible wrong target: a sibling of the gold node of the same type, else another § of the same law."""
    parent = next((p for p in g.predecessors(gold) if g.edges[p, gold]["relation"] == "contains"), None)
    kind = g.nodes[gold]["type"]
    if parent is not None:
        sibs = [c for c in children(g, parent) if c != gold and g.nodes[c]["type"] == kind
                and (g.nodes[c].get("text") or children(g, c))]
        if sibs:
            return rng.choice(sibs)
    par = next((a for a in [gold] + ancestors(g, gold) if g.nodes[a]["type"] == "Paragraf"), None)
    if par:
        code = g.nodes[par]["code"]
        others = [c for c in g.nodes if g.nodes[c].get("code") == code and g.nodes[c]["type"] == "Paragraf"
                  and c != par and not g.nodes[c].get("repealed")]
        if others:
            return rng.choice(others)
    return None


def ancestors(g, node: str) -> list[str]:
    out = []
    while True:
        node = next((p for p in g.predecessors(node) if g.edges[p, node]["relation"] == "contains"), None)
        if node is None or node == "Root":
            return out
        out.append(node)


def calibration_set(g, rng) -> list[dict]:
    slug_to_code = {r["slug"]: r["graph_id"] for r in law_records()}
    golds = []
    for r in padas_rows():
        m = re.search(r"gesetze-im-internet\.de/([^/\s]+)/", f"{r['Online Link Exakt'] or ''} {r['Online Link Gesetzbuch'] or ''}")
        code = slug_to_code.get(m.group(1).lower()) if m else None
        if not code or code not in g:
            continue
        if any("," in str(r[k] or "") for k in ("Artikel", "Absatz", "Satz", "Nummer", "Buchstabe", "Buchstabe ")):
            continue
        if re.search(r"\bff?\.", r["Referenz"] or ""):     # "§ 68 ff.": a later § is not a clear near miss
            continue
        node, _, why = gold_node(g, code, r)
        if why == "ok" and node_text(g, node):
            golds.append((r["Referenz"].strip(), node))
    rng.shuffle(golds)
    size = min(CALIBRATION_SIZE, len(golds) // 2)           # as many negatives as positives
    out = []
    for i, (ref, node) in enumerate(golds[:2 * size]):
        positive = i < size
        target = node if positive else near_miss(g, node, rng)
        if target is None:
            continue
        out.append({"source": None, "target": target, "set": "calibration",
                    "stratum": "positive" if positive else "negative", "gold": node, "expected": "correct" if positive else "wrong",
                    "citing_location": "(a citation on its own, without its sentence)",
                    "citing_text": f"[[{ref}]]",
                    "target_location": location(g, target), "target_text": node_text(g, target)})
    return out


def main() -> None:
    rng = random.Random(10)
    g = load_graph()
    spans = defaultdict(list)
    with (KG / "citation_spans.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            spans[r["node"]].append(r)
    DIR.mkdir(parents=True, exist_ok=True)
    sample, population = precision_sample(g, spans, rng)
    calibration = calibration_set(g, rng)
    for name, rows in (("sample", sample), ("calibration", calibration)):
        with (DIR / f"{name}.jsonl").open("w", encoding="utf-8") as f:
            for i, r in enumerate(rows, 1):
                f.write(json.dumps({"id": f"{name[0]}{i:04d}", **r}, ensure_ascii=False) + "\n")
    (DIR / "strata.json").write_text(json.dumps(
        {"population": population, "sample": Counter(r["stratum"] for r in sample),
         "calibration": Counter(r["stratum"] for r in calibration)}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"sample {len(sample)} ({Counter(r['set'] for r in sample)}), calibration {len(calibration)} "
          f"({Counter(r['stratum'] for r in calibration)}) -> {DIR}")


if __name__ == "__main__":
    main()
