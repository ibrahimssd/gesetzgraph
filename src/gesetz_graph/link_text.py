# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Link the citations in any text (a court decision, a benchmark question) to graph nodes, as the build does.

    from gesetz_graph.link_text import TextLinker
    linker = TextLinker()                                    # builds the trees of all laws in memory (~2 min)
    linker.link("… gemäß § 62 Abs. 3 Satz 1 Nr. 5 i.V.m. § 2 Abs. 14 Nr. 5 AufenthG …")
    -> [{"start": 8, "end": 34, "text": "§ 62 Abs. 3 Satz 1 Nr. 5", "refs": [{"ref": "§ 62 Abs. 3 Satz 1 Nr. 5
        AufenthG", "target": "AUFENTHG2004::§ 62::Abs 3::Satz 1::Nr 5", "outcome": "linked", …}]}, …]

The same steps as citations.add_citation_edges (finder → law → rewrite → bundesrecht → node), on the same trees and
with the same resolver, so a court's "§ 13 BGB" lands on the node a statute's "§ 13 BGB" lands on. What differs is
the text's context: it belongs to no law and no §.
- A § group without a law ("nach § 5") cannot be attributed and gets the outcome `no_law_named`; relative references
  ("Absatz 2", "Satz 1") are not searched at all.
- References are resolved against the snapshot corpus (1 May 2026), so an abbreviation means what it meant then
  ("BPolG" -> BGSG 1994).
Nothing is added to a graph: the result lists every citation with the outcome of each of its references, in the
format of citation_spans.jsonl.
"""
from __future__ import annotations

import json
import logging

import networkx as nx

from .citations import ANNEX_MARK, DOTTED_PARAGRAF_RE, find_citations, law_name_index, lettered_nummern, target_node
from .tree import ANLAGE, node_id

NO_LAW = "UNBEKANNT"          # the "own law" of a text that belongs to none; references ending in it are not linked


class TextLinker:
    """The build's citation resolution for texts outside the graph (module docstring)."""

    def __init__(self, records: list[dict] | None = None, quiet: bool = True) -> None:
        from bundesrecht import Bundesrecht

        from . import build_graph as bg
        if quiet:
            logging.getLogger("kg").setLevel(logging.WARNING)
        all_records = bg.load_law_list()
        records = records or [r for r in all_records if r["folder"] in bg.BUILDABLE_FOLDERS]
        annex_texts = json.loads(bg.ANNEX_TEXTS.read_text(encoding="utf-8")) if bg.ANNEX_TEXTS.exists() else {}
        self.tree, run = nx.DiGraph(), bg.Run()
        bg.build_trees(self.tree, records, run, annex_texts)
        self.absatz_index = run.absatz_index
        self.graph_ids = {self.tree.nodes[c]["jurabk"]: c for c in run.built}
        self.names = law_name_index([r for r in all_records if r.get("source", "bundesrecht") == "bundesrecht"])
        self.lib = Bundesrecht(local_path=bg.CORPUS)

    def link(self, text: str) -> list[dict]:
        """Every citation in `text`: {"start", "end", "text", "refs": [{"ref", "target", "outcome", "note",
        "from_graph"}]}; `outcome` is "linked" or the reason it is not (citations.NOT_LINKED_REASONS, or
        "no_law_named")."""
        spans: list = []
        find_citations(text, NO_LAW, None, None, False, self.names, None, spans)
        return [{"start": s, "end": e, "text": matched, "refs": [r for raw in raws for r in self.resolve(raw)]}
                for s, e, matched, raws in sorted(spans)]

    def resolve(self, raw: str | None) -> list[dict]:
        """The outcome of each single reference in one citation string (as find_citations gives it)."""
        from bundesrecht import normalise
        if raw is None:
            return [{"ref": None, "outcome": "law_named_but_unknown"}]
        if raw.startswith(ANNEX_MARK):
            return [self._annex(raw)]
        if raw.rstrip().endswith(NO_LAW):
            return [{"ref": raw, "outcome": "no_law_named"}]
        if DOTTED_PARAGRAF_RE.search(raw):
            return [{"ref": raw, "outcome": "dotted_paragraf"}]
        lettered = lettered_nummern(raw)
        try:
            canonicals = normalise(raw) or [raw]
        except Exception:                                   # noqa: BLE001 - never let one odd string stop a run
            return [{"ref": raw, "outcome": "parse_error"}]
        out = []
        for canonical in canonicals:
            try:
                results = self.lib.query_canonical(canonical)
            except Exception:                               # noqa: BLE001
                out.append({"ref": canonical, "outcome": "parse_error"})
                continue
            if not results:
                out.append({"ref": canonical, "outcome": "not_found_by_bundesrecht"})
            for result in results:
                target, reason = target_node(self.tree, result, self.graph_ids, self.absatz_index, lettered)
                note = result.resolution_note or ""
                if target is None:
                    out.append({"ref": canonical, "outcome": reason, "note": note})
                else:
                    out.append({"ref": canonical, "target": target, "outcome": "linked", "note": note,
                                "from_graph": reason if reason.endswith("_from_graph") else ""})
        return out

    def _annex(self, raw: str) -> dict:
        """An annex citation: bundesrecht confirms the law, the tree must have the annex (as in the build)."""
        _, label, law, zu = raw.split("\x1f")[1:]
        ref = " ".join(p for p in (label, zu, law) if p)
        if law == NO_LAW:
            return {"ref": ref, "outcome": "no_law_named"}
        law_data = self.lib.get_law(law)
        if law_data is None:
            return {"ref": ref, "outcome": "not_found_by_bundesrecht"}
        gid = self.graph_ids.get(law_data.jurabk)
        if gid is None:
            return {"ref": ref, "outcome": "law_not_in_graph"}
        target = node_id(gid, label) if label else None
        if label == "Anlage" or not label:
            annexes = [n for n in self.tree.successors(gid) if self.tree.nodes[n]["type"] == ANLAGE]
            target = annexes[0] if len(annexes) == 1 else node_id(gid, "Anlage")
        if target not in self.tree:
            return {"ref": ref, "outcome": "anlage_not_in_graph"}
        return {"ref": ref, "target": target, "outcome": "linked", "note": "", "from_graph": "anlage_from_graph"}
