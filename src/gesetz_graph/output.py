# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Write the built graph and its report to disk.

    codes_graph.pkl            the networkx DiGraph, lossless (load with pickle)
    codes_graph.json           the same graph as a readable, indented tree (see `graph_to_tree`)
    codes_graph_structure.md   node counts per code + one example tree
    00_REPORT.md               what was built, what was linked, and every conflict with examples
    citation_spans.jsonl       every citation found in a text, where it is and what became of it (explorer)
    temporal_spans.jsonl       every dated expression in a text or footnote (dates.py)
    definitions.jsonl          every legal definition marked in the text (definitions.py)

Example of one node in codes_graph.json:

    {
      "id": "STVO2013::§ 2::Abs 3a::Satz 2",
      "type": "Satz",
      "number": "2",
      "text": "Satz 1 gilt nicht für",
      "cites": [
        {"to": "STVO2013::§ 2::Abs 3a::Satz 1", "level": "Satz", "ref": "§ 2 Abs. 3a Satz 1 StVO 2013"}
      ]
    }
"""
from __future__ import annotations

import json
import pickle
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import networkx as nx

from .citations import FROM_GRAPH, NOT_LINKED_REASONS, CitationStats
from .tree import ABSATZ, CITES, CONTAINS, PARAGRAF, REPAIRS

TYPES_IN_ORDER = ["Root", "Code", "Titel", "Paragraf", "Einheit", "Anlage", "Absatz", "Satz", "Nummer", "Buchstabe",
                  "Unterbuchstabe"]
# Node attributes written to JSON, in this order ("type" and "code" are implied by the tree).
JSON_FIELDS = ["label", "titel", "number", "numbered", "text", "own_text", "marker", "schluss", "repealed",
               "text_omitted", "zu", "text_source", "jurabk", "amtabk", "kurztitel", "url", "level", "source",
               "successor_of", "superseded_by", "fussnoten",
               # the law's dates (Code nodes, dates.py)
               "ausfertigung_datum", "fundstelle", "last_amended", "neugefasst", "text_valid_from", "abrufdatum", "stand"]


# ----------------------------------------------------------------------------- graph files
def _children(graph: nx.DiGraph, node: str, relation: str) -> list[str]:
    """Successors via one relation, in the order they were added (= reading order of the law)."""
    return [c for c in graph.successors(node) if graph.edges[node, c]["relation"] == relation]


def _node_to_dict(graph: nx.DiGraph, node: str) -> dict:
    """One node with its attributes, its citations and (recursively) its children."""
    d = graph.nodes[node]
    item = {"id": node, "type": d["type"]}
    for key in JSON_FIELDS:
        value = d.get(key)
        if value in (None, "", False) or (key == "own_text" and value == d.get("text")):
            continue                                 # leave out empty or repeated attributes (readability)
        item[key] = value
    cites = []
    for target in _children(graph, node, CITES):
        e = graph.edges[node, target]
        cite = {"to": target, "level": e["target_level"], "ref": e["ref"]}
        if e.get("cross_code"):
            cite["cross_code"] = True
        for flag in FROM_GRAPH:                      # absatz_from_graph, satz_from_graph, nummer_from_graph
            if e.get(flag):
                cite[flag] = True
        if e.get("bundesrecht_note"):
            cite["bundesrecht_note"] = e["bundesrecht_note"]
        if e.get("reference_function"):              # "gilt entsprechend", "im Sinne des" … (functions.py)
            cite["reference_function"] = e["reference_function"]
        if e.get("version_clause"):                  # "in der Fassung … vom …" etc. after the cited law (dates.py)
            cite["version_clause"] = e["version_clause"]
            if e.get("version_date"):
                cite["version_date"] = e["version_date"]
        cites.append(cite)
    if cites:
        item["cites"] = cites
    children = [_node_to_dict(graph, c) for c in _children(graph, node, CONTAINS)]
    if children:
        item["children"] = children
    return item


def graph_to_tree(graph: nx.DiGraph, codes: list[str]) -> dict:
    """The whole graph as one nested dict: Code -> Titel -> Paragraf -> Absatz -> Satz/Nummer -> ..."""
    types = Counter(d["type"] for _, d in graph.nodes(data=True))
    return {
        "about": "Statute knowledge graph built from the bundesrecht corpus by gesetz_graph. Each node lists its "
                 "children (the 'contains' hierarchy) and its outgoing citations ('cites').",
        "built": f"{datetime.now():%Y-%m-%d %H:%M}",
        "counts": {t: types[t] for t in TYPES_IN_ORDER if types[t]},
        "citations": sum(1 for _, _, d in graph.edges(data=True) if d["relation"] == CITES),
        "codes": [_node_to_dict(graph, c) for c in codes],
    }


def save_graph(graph: nx.DiGraph, codes: list[str], out: Path) -> None:
    """codes_graph.pkl (lossless networkx graph) and codes_graph.json (readable nested tree)."""
    with (out / "codes_graph.pkl").open("wb") as f:
        pickle.dump(graph, f)
    (out / "codes_graph.json").write_text(json.dumps(graph_to_tree(graph, codes), ensure_ascii=False, indent=2),
                                          encoding="utf-8")


def save_spans(spans: list[dict], out: Path) -> None:
    """citation_spans.jsonl: one line per citation found in a text node, e.g.

    {"node": "STVO2013::§ 2::Abs 3a::Satz 1", "field": "own_text", "start": 150, "end": 201,
     "text": "§ 36 Absatz 4 der Straßenverkehrs-Zulassungs-Ordnung",
     "refs": [{"ref": "§ 36 Abs. 4 StVZO 2012", "outcome": "linked", "target": "STVZO2012::§ 36::Abs 4", ...}]}

    `outcome` is "linked", "already_linked" (same target linked before from this node), "self", or the reason it
    was not linked (citations.NOT_LINKED_REASONS). Offsets are in characters of the node's `field`.
    """
    with (out / "citation_spans.jsonl").open("w", encoding="utf-8") as f:
        for span in spans:
            f.write(json.dumps(span, ensure_ascii=False) + "\n")


# ----------------------------------------------------------------------------- structure
def _tree_lines(graph: nx.DiGraph, node: str, depth: int, max_depth: int, lines: list, limit: int) -> None:
    if len(lines) >= limit:
        return
    d = graph.nodes[node]
    text = (d.get("text") or d.get("label") or "")[:70]
    lines.append(f"{'  ' * depth}- `{node.split('::')[-1]}` ({d['type']}) {text}")
    if depth < max_depth:
        for child in _children(graph, node, CONTAINS):
            _tree_lines(graph, child, depth + 1, max_depth, lines, limit)


def write_structure(graph: nx.DiGraph, codes: list[str], out: Path) -> None:
    """codes_graph_structure.md: node counts per code and one example tree (the first Paragraf with more than one
    Absatz)."""
    by_code = _nodes_by_code(graph)
    lines = ["# Graph structure", "", "Node counts per code and the first Paragraf with more than one Absatz.", ""]
    for code_id in codes:
        counts = Counter(graph.nodes[n]["type"] for n in by_code[code_id])
        lines += [f"## {code_id} – {graph.nodes[code_id]['label']}", "",
                  ", ".join(f"{t}: {counts[t]:,}" for t in TYPES_IN_ORDER if counts[t]), ""]
        example = next((n for n in by_code[code_id] if graph.nodes[n]["type"] == PARAGRAF
                        and sum(1 for c in graph.successors(n) if graph.nodes[c]["type"] == ABSATZ) > 1), None)
        if example:
            _tree_lines(graph, example, 0, 4, lines, 30)
            lines.append("")
    (out / "codes_graph_structure.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _nodes_by_code(graph: nx.DiGraph) -> dict[str, list[str]]:
    """Code ID -> its nodes, in the order they were added (one pass over the graph)."""
    by_code = defaultdict(list)
    for n, d in graph.nodes(data=True):
        by_code[d.get("code")].append(n)
    return by_code


# ----------------------------------------------------------------------------- report
def _cell(text: str, width: int = 120) -> str:
    """Make text safe for one Markdown table cell."""
    text = " ".join(str(text).split()).replace("|", "\\|")
    return text if len(text) <= width else text[:width - 1] + "…"


def _short(node: str) -> str:
    """'STVO2013::§ 2::Abs 3a::Satz 1' -> 'STVO2013 § 2 Abs 3a Satz 1'."""
    return node.replace("::", " ")


def save_temporal_spans(spans: list[dict], out: Path) -> None:
    """temporal_spans.jsonl: one line per dated expression (dates.node_temporal_spans), e.g.

    {"node": "WISSFG::§ 3::Abs 2::Satz 2", "field": "own_text", "start": 184, "end": 279,
     "text": "zuletzt durch Artikel 10 des Gesetzes vom 9. Dezember 2010 (BGBl. I S. 1885) geändert worden ist",
     "kind": "zuletzt_geaendert", "date": "2010-12-09"}
    """
    with (out / "temporal_spans.jsonl").open("w", encoding="utf-8") as f:
        for span in spans:
            f.write(json.dumps(span, ensure_ascii=False) + "\n")


def save_definitions(definitions: list[dict], out: Path) -> None:
    """definitions.jsonl: one line per legal definition (definitions.graph_definitions), e.g.

    {"node": "BGB::§ 13::Abs 1::Satz 1", "field": "own_text", "term": "Verbraucher", "term_key": "verbraucher",
     "start": 0, "end": 11, "pattern": "titled", "scope": "law"}
    """
    with (out / "definitions.jsonl").open("w", encoding="utf-8") as f:
        for d in definitions:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")


def write_report(graph: nx.DiGraph, built: list[str], failed: dict, check_problems: dict, cites: CitationStats,
                 satz: Counter, satz_examples: list, repairs: Counter, repair_examples: dict,
                 seconds: float, out: Path, temporal: list | None = None, definitions: list | None = None) -> None:
    """00_REPORT.md, one section after the other (each section function returns its Markdown lines)."""
    sections = [
        _summary(graph, built, failed, check_problems, cites, satz, repairs, seconds),
        _per_code(graph, built, cites),
        _citations_linked(cites),
        _not_linked(cites),
        _less_deep(cites),
        _taken_from_graph(cites),
        _satz_differences(satz, satz_examples),
        _layout_repairs(repairs, repair_examples),
        _dates(graph, built, cites, temporal or []),
        _definitions(definitions or []),
        _checks(check_problems, failed),
    ]
    lines = [line for section in sections for line in section]
    (out / "00_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _summary(graph, built, failed, check_problems, cites, satz, repairs, seconds) -> list[str]:
    types = Counter(d["type"] for _, d in graph.nodes(data=True))
    relations = Counter(d["relation"] for _, _, d in graph.edges(data=True))
    not_linked = sum(cites.not_linked.values())
    satz_total = max(1, sum(satz.values()))
    return ["# Knowledge graph report", "",
            f"Built {datetime.now():%Y-%m-%d %H:%M} by `gesetz_graph` from the bundesrecht corpus in {seconds:.0f} s. "
            f"Codes built: {len(built)}, failed: {len(failed)}.", "",
            "## Summary", "",
            "| | |", "|---|---|",
            f"| Nodes | {graph.number_of_nodes():,} ({', '.join(f'{t} {types[t]:,}' for t in TYPES_IN_ORDER[3:] if types[t])}) |",
            f"| Edges | {', '.join(f'`{r}` {n:,}' for r, n in relations.most_common())} |",
            f"| Citations | {cites.found:,} found in the text → {cites.references:,} single references → "
            f"**{cites.linked:,} linked** ({cites.cross_code:,} to another code), {not_linked:,} not linked |",
            f"| Linked less deep than cited | {sum(cites.fallbacks.values()):,} |",
            f"| Taken from the graph (bundesrecht could not resolve it) | "
            f"{', '.join(f'{level} {cites.from_graph[level]:,}' for level in FROM_GRAPH.values())} |",
            f"| Satz agreement with bundesrecht | {100 * satz['same'] / satz_total:.1f} % "
            f"({satz['different']:,} of {sum(satz.values()):,} Sätze differ) |",
            f"| Layout repairs | {', '.join(f'{k} {n:,}' for k, n in repairs.most_common()) or '–'} |",
            f"| Self-check | {'all codes passed' if not check_problems else f'{len(check_problems)} code(s) with problems'} |",
            ""]


def _per_code(graph, built, cites) -> list[str]:
    by_code = _nodes_by_code(graph)
    lines = ["## Per code", "",
             "| Code | Paragrafen | Absätze | Sätze | Nummern | Citations linked | not linked |",
             "|---|---|---|---|---|---|---|"]
    for code_id in built:
        c = Counter(graph.nodes[n]["type"] for n in by_code[code_id])
        lines.append(f"| {code_id} | {c['Paragraf']:,} | {c['Absatz']:,} | {c['Satz']:,} | {c['Nummer']:,} "
                     f"| {cites.linked_by_code[code_id]:,} | {cites.not_linked_by_code[code_id]:,} |")
    return lines + [""]


def _citations_linked(cites) -> list[str]:
    return ["## Citations linked", "",
            "Only references that bundesrecht resolves are linked, and only as deep as it resolves them.", "",
            "| Target level | Edges |", "|---|---|",
            *[f"| {t} | {n:,} |" for t, n in cites.by_target.most_common()], ""]


def _not_linked(cites) -> list[str]:
    lines = ["## Conflicts: citations not linked", "",
             "| Reason | Count | What it means |", "|---|---|---|",
             *[f"| `{r}` | {n:,} | {NOT_LINKED_REASONS.get(r, '')} |" for r, n in cites.not_linked.most_common()], ""]
    for reason, n in cites.not_linked.most_common():
        lines += [f"### `{reason}` – {n:,}", "", NOT_LINKED_REASONS.get(reason, ""), "",
                  "| Source node | Text around the citation | Reference | bundesrecht note |", "|---|---|---|---|",
                  *[f"| {_cell(_short(e['source']), 60)} | {_cell(e['text'])} | `{_cell(e['ref'], 70)}` | {_cell(e['note'], 70)} |"
                    for e in cites.examples[reason]], ""]
    if cites.laws_not_in_graph:
        lines += ["**Laws cited most often that are not in this build** (add them to link these citations): "
                  + ", ".join(f"{law} ({n})" for law, n in cites.laws_not_in_graph.most_common(20)), ""]
    return lines


def _less_deep(cites) -> list[str]:
    lines = ["## Conflicts: linked less deep than cited", "",
             "bundesrecht resolved the reference, but not down to the cited level (e.g. its sentence splitter finds no "
             "'Satz 3'). The edge points to the deepest level it confirmed; bundesrecht's note is kept on the edge "
             "(`bundesrecht_note`).", ""]
    if not cites.fallbacks:
        return lines + ["None.", ""]
    lines += ["| Kind | Count |", "|---|---|", *[f"| {k} | {n:,} |" for k, n in cites.fallbacks.most_common()], ""]
    for kind, _ in cites.fallbacks.most_common():
        lines += [f"### {kind}", "", "| Source node | Linked to | Reference | bundesrecht note |", "|---|---|---|---|",
                  *[f"| {_cell(_short(e['source']), 60)} | {_cell(_short(e['target']), 60)} | `{_cell(e['ref'], 60)}` "
                    f"| {_cell(e['note'], 80)} |" for e in cites.fallback_examples[kind]], ""]
    return lines


def _taken_from_graph(cites) -> list[str]:
    lines = ["## Taken from the graph", "",
             "bundesrecht resolved the law and the §, but not the cited Absatz, Satz or lettered Nummer, while the graph "
             "(built from the same corpus) has it. The edge points to the graph's node, and to every cited level below "
             "it, which must exist too. `bundesrecht_note` says what bundesrecht alone would have linked.", "",
             f"- **Absatz** ({cites.from_graph['Absatz']:,} links, `absatz_from_graph=True`): bundesrecht does not know "
             "the Absatz. The corpus stores it as a closing text of the Absatz before (SGB 5 § 342 Abs. 2a after the "
             "list of Abs. 2), and bundesrecht keeps it inside that Absatz.",
             f"- **Satz** ({cites.from_graph['Satz']:,} links, `satz_from_graph=True`): bundesrecht's simpler sentence "
             "splitter numbers the Sätze differently (it never starts a sentence with \"Satz 1 gilt …\" or \"§ …\") and "
             "reported the cited Satz as not found or standalone.",
             f"- **Nummer** ({cites.from_graph['Nummer']:,} links, `nummer_from_graph=True`): the text writes a Nummer "
             "with its letter (\"§ 308 Nummer 1a\"), which bundesrecht reads as \"Nr. 1 Buchst. a\"; the graph has "
             "Nummer 1a. Where the graph has no Nummer 1a, bundesrecht's reading stands (older laws write \"Nr. 3b\" "
             "for \"Nr. 3 Buchstabe b\").", ""]
    examples = [(level, e) for level in FROM_GRAPH.values() for e in cites.from_graph_examples[level]]
    if examples:
        lines += ["| Level | Source node | Linked to | Reference | bundesrecht note |", "|---|---|---|---|---|",
                  *[f"| {level} | {_cell(_short(e['source']), 60)} | {_cell(_short(e['target']), 60)} | "
                    f"`{_cell(e['ref'], 60)}` | {_cell(e['note'], 80)} |" for level, e in examples], ""]
    return lines


def _satz_differences(satz, satz_examples) -> list[str]:
    return ["## Conflicts: Sätze that differ from bundesrecht", "",
            f"For numbered Absätze, each Satz of the graph was compared with bundesrecht's `get_satz()`: "
            f"{satz['same']:,} same, {satz['different']:,} different. The graph splits sentences with an "
            "abbreviation-aware splitter, uses explicit Satz numbers and joins text that continues after a list; "
            "bundesrecht uses a simpler splitter. Examples:", "",
            "| Satz node | Graph text | bundesrecht text |", "|---|---|---|",
            *[f"| {_cell(_short(n), 50)} | {_cell(ours, 90)} | {_cell(theirs or '(none)', 90)} |"
              for n, ours, theirs in satz_examples], ""]


def _layout_repairs(repairs, repair_examples) -> list[str]:
    return ["## Layout repairs", "",
            "Places where the corpus layout was adjusted while building the tree (no text is lost).", "",
            "| Repair | Count | What it means | Examples |", "|---|---|---|---|",
            *[f"| `{k}` | {n:,} | {REPAIRS.get(k, '')} | {', '.join(f'`{_short(x)}`' for x in repair_examples.get(k, [])[:3])} |"
              for k, n in repairs.most_common()], ""]


def _dates(graph, built, cites, temporal) -> list[str]:
    """How many laws carry each date, and the dated expressions found in the texts (dates.py)."""
    laws = [graph.nodes[c] for c in built]
    fields = ["ausfertigung_datum", "fundstelle", "last_amended", "neugefasst", "text_valid_from", "abrufdatum"]
    kinds = Counter(s["kind"] for s in temporal)
    by_field = Counter(s["field"] for s in temporal)
    return ["## Dates", "",
            "The law's own dates (Code nodes) and every dated expression in the texts and footnotes "
            "(`temporal_spans.jsonl`).", "",
            "| Law date | Laws with it |", "|---|---|",
            *[f"| `{f}` | {sum(1 for d in laws if d.get(f)):,} of {len(laws):,} |" for f in fields],
            f"| status notes (`stand`) | {sum(len(d.get('stand') or []) for d in laws):,} in "
            f"{sum(1 for d in laws if d.get('stand')):,} laws |",
            f"| Paragraf/Einheit/Anlage with footnotes | "
            f"{sum(1 for _, d in graph.nodes(data=True) if d.get('fussnoten') and d['type'] != 'Code'):,} |", "",
            "| Kind of dated expression | Count |", "|---|---|",
            *[f"| `{k}` | {n:,} |" for k, n in kinds.most_common()],
            f"| (in field: {', '.join(f'{f} {n:,}' for f, n in by_field.most_common())}) | |", "",
            "Reference functions on `cites` edges (the words around the citation, functions.py): "
            + (", ".join(f"`{k}` {n:,}" for k, n in cites.reference_functions.most_common()) or "none") + ".", "",
            "Version clauses on `cites` edges (right after the cited law): "
            + (", ".join(f"`{k}` {n:,}" for k, n in cites.version_clauses.most_common()) or "none") + ".", ""]


def _definitions(definitions) -> list[str]:
    """How many legal definitions each pattern found, with an example each (definitions.py)."""
    patterns = Counter(d["pattern"] for d in definitions)
    example = {}
    for d in definitions:
        example.setdefault(d["pattern"], d)
    return ["## Legal definitions", "",
            f"{len(definitions):,} definitions of {len({d['term_key'] for d in definitions}):,} distinct terms "
            f"(`definitions.jsonl`), only where the text marks them.", "",
            "| Pattern | Count | Example |", "|---|---|---|",
            *[f"| `{k}` | {n:,} | \"{example[k]['term']}\" in `{_short(example[k]['node'])}` |"
              for k, n in patterns.most_common()],
            f"| (scope: {', '.join(f'{s} {n:,}' for s, n in Counter(d['scope'] for d in definitions).most_common())}) | | |",
            ""]


def _checks(check_problems, failed) -> list[str]:
    return ["## Self-check", "",
            ("All codes passed: every corpus item was read once, node counts match, the hierarchy is a tree."
             if not check_problems else "\n".join(f"- **{c}**: {'; '.join(p)}" for c, p in check_problems.items())), "",
            "## Failed codes", "",
            ("None." if not failed else "\n".join(f"- **{c}**: {e}" for c, e in failed.items())), ""]
