# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Everything the explorer asks of the statute graph, as plain functions over the networkx graph (no HTTP here;
server.py only turns these results into JSON). Tested in tests/test_explorer.py.

    g = GraphAPI.load(Path("bundesrecht-kg/data/kg"))     # codes_graph.pkl (+ citation_spans.jsonl if present)
    g.laws()                     every law: id, abbreviation, title, size, citations in/out
    g.children("BGB::§ 433")     the child nodes in the order of the law, with short labels
    g.node("BGB::§ 433::Abs 1")  everything about one node: path, texts, citation spans, citations in/out
    g.visible_edges([...])       the citations between the nodes currently drawn, lifted to visible ancestors
    g.search("§ 433 BGB")        a citation or a text -> nodes
    g.dashboard()                the numbers of the whole graph, for the start page

Node IDs are the graph's own ("BGB::§ 433::Abs 1::Satz 2"). Only `contains` edges form the tree; `cites`
edges go from a text node to any node from Paragraf down.

Between the Root and the 4,740 laws the explorer adds groups that are not part of the graph: the kind of law
(Gesetze, Verordnungen, …, read from the title) and, for the two large kinds, the initial letter. Their IDs
contain "/" ("Root/Gesetz", "Root/Gesetz/B"), which no graph ID does:  Root › Gesetze › B › BGB › § 433 › …
"""
from __future__ import annotations

import json
import pickle
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx

CONTAINS, CITES = "contains", "cites"
FROM_GRAPH_FLAGS = ("absatz_from_graph", "satz_from_graph", "nummer_from_graph")
TEXT_FIELDS = ("text", "own_text", "schluss")
MAX_LIST = 200          # citations listed per direction in the inspector
MAX_EXAMPLES = 10       # underlying citations listed for one drawn (aggregated) edge
MAX_HITS = 50           # search results
ROOT = "Root"
LETTER_LIMIT = 150      # a kind with more laws than this is split by initial letter

# The kind of a law, from its title: the keyword that comes first wins ("Bürgerliches Gesetzbuch" -> Gesetz,
# "Verordnung zur Durchführung des …gesetzes" -> Verordnung). A title that is only "…ordnung" is ambiguous:
# the Zivilprozessordnung is a Gesetz, the Straßenverkehrs-Ordnung a Verordnung. Then the opening formula
# (Eingangsformel) decides ("… verordnet" / "… das folgende Gesetz beschlossen"); without one the law is put in
# the group "Ordnungen" instead of being guessed.
KINDS = {
    "Gesetz": (r"gesetz", "Gesetze"),
    "Verordnung": (r"verordnung|ordnung\b", "Verordnungen"),
    "Abkommen": (r"abkommen|vertrag|übereinkommen|protokoll|vereinbarung|notenwechsel", "Abkommen und Verträge"),
    "Bekanntmachung": (r"bekanntmachung|erlass|erlaß|anordnung|richtlinie|bestimmung|satzung|geschäftsordnung",
                       "Bekanntmachungen und Erlasse"),
    "Ordnung": (None, "Ordnungen (Gesetz oder Verordnung)"),
    "Sonstige": (None, "Sonstige"),
}
ORDNUNG_ONLY = re.compile(r"ordnung\b")
SAYS_VERORDNUNG = re.compile(r"verordne[tn]|\bverordnung\b|erl(ä|a)ss?t", re.I)
SAYS_GESETZ = re.compile(r"folgende[sn]?\s+gesetz|gesetz\s+beschlossen", re.I)
EXAMPLES = [("BGB::§ 433", "Purchase contract (BGB § 433)"),
            ("STVO2013::§ 2::Abs 3a::Satz 1", "Winter tyres, citing another law (StVO § 2 Abs. 3a)"),
            ("GG::Art 1", "Human dignity (GG Art. 1)"),
            ("STGB::§ 5::Abs 1::Satz 1::Nr 3::Buchst a", "A Buchstabe citing two Absätze (StGB § 5)"),
            ("ESTG::§ 10::Abs 1::Satz 1::Nr 2::Buchst b::Doppelbuchst aa", "A Doppelbuchstabe (EStG § 10)"),
            ("SGB5::§ 342::Abs 2a", "An Absatz taken from the graph (SGB 5 § 342)")]


def law_kind(title: str, formula: str | None = None) -> str:
    """'Bürgerliches Gesetzbuch' -> 'Gesetz'; 'Zivilprozessordnung' -> 'Ordnung' (ambiguous, see KINDS), or
    'Verordnung' / 'Gesetz' if the opening formula `formula` says so."""
    t = (title or "").lower()
    hits = [(m.start(), kind) for kind, (pattern, _) in KINDS.items() if pattern for m in [re.search(pattern, t)] if m]
    kind = min(hits)[1] if hits else "Sonstige"
    if kind == "Verordnung" and "verordnung" not in t:               # only "…ordnung": the formula decides
        if formula and SAYS_VERORDNUNG.search(formula):
            return "Verordnung"
        if formula and SAYS_GESETZ.search(formula):
            return "Gesetz"
        return "Ordnung"
    return kind


def needs_formula(title: str) -> bool:
    """True if the title alone does not tell whether the law is a Gesetz or a Verordnung."""
    return law_kind(title) == "Ordnung"


def opening_formula(record: dict) -> str:
    """The text of a corpus record's Eingangsformel ('' if it has none)."""
    for section in record.get("sections", []):
        if (section.get("paragraf") or "").strip().lower().startswith("eingangsformel"):
            return str(section.get("content"))[:3000]
    return ""


def _initial(jurabk: str) -> str:
    c = (jurabk or "?")[0].upper()
    c = {"Ä": "A", "Ö": "O", "Ü": "U"}.get(c, c)
    return c if c.isalpha() else "0–9"


@dataclass
class GraphAPI:
    graph: nx.DiGraph
    spans: dict = field(default_factory=dict)            # node -> [citation span records]
    parent: dict = field(default_factory=dict)           # node -> its contains parent
    cites_out: dict = field(default_factory=dict)        # code -> [(src, tgt)] citations from this law
    cites_in: dict = field(default_factory=dict)         # code -> [(src, tgt)] citations into this law
    law_pairs: Counter = field(default_factory=Counter)  # (code, code) -> citations from one law into another
    code_by_name: dict = field(default_factory=dict)     # lower-case abbreviation / graph ID -> code ID
    size: Counter = field(default_factory=Counter)       # code -> number of nodes
    paragrafen: Counter = field(default_factory=Counter)  # code -> number of §§ / Art.
    groups: dict = field(default_factory=dict)           # Root and group ID -> {label, kind, children, laws}
    enacted: dict = field(default_factory=dict)          # code -> date of enactment (law_codes.json), if known
    formulas: dict = field(default_factory=dict)         # code -> opening formula, for "…ordnung" titles only
    _dashboard: dict | None = None

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, folder: Path) -> "GraphAPI":
        """Load codes_graph.pkl (and citation_spans.jsonl, written by the build since the explorer exists)."""
        with (folder / "codes_graph.pkl").open("rb") as f:
            graph = pickle.load(f)
        spans = defaultdict(list)
        span_file = folder / "citation_spans.jsonl"
        if span_file.exists():
            with span_file.open(encoding="utf-8") as f:
                for line in f:
                    record = json.loads(line)
                    spans[record["node"]].append(record)
        enacted, formulas = {}, {}
        law_file = folder.parent / "law_codes.json"                 # data/kg -> data/law_codes.json
        if law_file.exists():
            for r in json.loads(law_file.read_text(encoding="utf-8"))["codes"]:
                enacted[r["graph_id"]] = r.get("ausfertigung_datum") or ""
                title = r.get("langtitel") or r.get("kurztitel") or r["jurabk"]
                record_file = folder.parent / r["code_file"]
                if r["graph_id"] in graph and needs_formula(title) and record_file.exists():
                    formulas[r["graph_id"]] = opening_formula(json.loads(record_file.read_text(encoding="utf-8")))
        return cls.from_graph(graph, spans, enacted, formulas)

    @classmethod
    def from_graph(cls, graph: nx.DiGraph, spans: dict | None = None, enacted: dict | None = None,
                   formulas: dict | None = None) -> "GraphAPI":
        api = cls(graph, dict(spans or {}), enacted=dict(enacted or {}), formulas=dict(formulas or {}))
        out, inc = defaultdict(list), defaultdict(list)
        for s, t, d in graph.edges(data=True):
            if d["relation"] == CONTAINS:
                api.parent[t] = s
            else:
                cs, ct = graph.nodes[s]["code"], graph.nodes[t]["code"]
                out[cs].append((s, t))
                inc[ct].append((s, t))
                if cs != ct:
                    api.law_pairs[cs, ct] += 1
        api.cites_out, api.cites_in = dict(out), dict(inc)
        for n, d in graph.nodes(data=True):
            code = d.get("code")
            if code:
                api.size[code] += 1
                api.paragrafen[code] += d["type"] == "Paragraf"
            if d["type"] == "Code":
                api.code_by_name[d["jurabk"].lower()] = n
                api.code_by_name[d["jurabk"].lower().replace(" ", "")] = n
                api.code_by_name[n.lower()] = n
        # "FZV" for "FZV 2023", "StVO" for "StVO 2013": the abbreviation without its year, where that is unique
        without_year = defaultdict(list)
        for n in api._codes():
            short = re.sub(r"\s+\d{4}$", "", graph.nodes[n]["jurabk"].lower())
            without_year[short].append(n)
        for short, codes in without_year.items():
            if len(codes) == 1:
                api.code_by_name.setdefault(short, codes[0])
        # The official abbreviation ("BPolG" for BGSG 1994, "BauGB" for BBauG), where it names exactly one law and
        # is not already the jurabk of another law (the jurabk wins).
        by_amtabk = defaultdict(list)
        for n in api._codes():
            amtabk = (graph.nodes[n].get("amtabk") or "").lower()
            if amtabk:
                by_amtabk[amtabk].append(n)
        for amtabk, codes in by_amtabk.items():
            if len(codes) == 1:
                api.code_by_name.setdefault(amtabk, codes[0])
                api.code_by_name.setdefault(amtabk.replace(" ", ""), codes[0])
        api._build_groups()
        return api

    def _build_groups(self) -> None:
        """Root -> kind of law -> (initial letter, for large kinds) -> law. The groups become the parents of the
        laws in `parent`, so citations of hidden laws can be lifted to a drawn group."""
        by_kind = defaultdict(list)
        for c in self._codes():
            title = self.graph.nodes[c].get("label") or self.graph.nodes[c]["jurabk"]
            by_kind[law_kind(title, self.formulas.get(c))].append(c)
        abbr = lambda c: self.graph.nodes[c]["jurabk"].lower()
        kinds = [k for k in KINDS if k in by_kind]
        self.groups[ROOT] = {"label": f"Bundesrecht · {len(self._codes()):,} laws", "kind": None,
                             "children": [f"{ROOT}/{k}" for k in kinds], "laws": self._codes()}
        for kind in kinds:
            gid, laws = f"{ROOT}/{kind}", sorted(by_kind[kind], key=abbr)
            self.parent[gid] = ROOT
            children = laws
            if len(laws) > LETTER_LIMIT:
                letters = defaultdict(list)
                for c in laws:
                    letters[_initial(self.graph.nodes[c]["jurabk"])].append(c)
                children = []
                for letter in sorted(letters, key=lambda x: (x == "0–9", x)):
                    lid = f"{gid}/{letter}"
                    self.groups[lid] = {"label": f"{letter} · {len(letters[letter])}", "kind": kind,
                                        "children": letters[letter], "laws": letters[letter]}
                    self.parent[lid] = gid
                    children.append(lid)
                    for c in letters[letter]:
                        self.parent[c] = lid
            else:
                for c in laws:
                    self.parent[c] = gid
            self.groups[gid] = {"label": f"{KINDS[kind][1]} · {len(laws):,}", "kind": kind,
                                "children": children, "laws": laws}

    # ------------------------------------------------------------------ laws and overview
    def laws(self) -> list[dict]:
        """Every law of the graph, for the law picker (sorted by abbreviation)."""
        rows = []
        for code in self._codes():
            d = self.graph.nodes[code]
            rows.append({"id": code, "jurabk": d["jurabk"], "amtabk": d.get("amtabk", ""),
                         "title": d.get("label", ""), "url": d.get("url", ""),
                         "kind": self.groups[self._group_chain(code)[1]]["kind"] if self.groups else "",
                         "paragrafen": self.paragrafen[code], "nodes": self.size[code],
                         "cites_out": len(self.cites_out.get(code, [])), "cites_in": len(self.cites_in.get(code, []))})
        return sorted(rows, key=lambda r: r["jurabk"].lower())

    def overview(self, codes: list[str] | None = None, limit: int = 300) -> dict:
        """Laws as nodes, citations between laws as edges. `codes` None = all laws; then only the `limit`
        strongest law-to-law flows and the laws they connect are returned, so the picture stays readable."""
        if codes:
            chosen = set(codes)
            pairs = [(p, n) for p, n in self.law_pairs.items() if p[0] in chosen and p[1] in chosen]
            pairs.sort(key=lambda x: -x[1])
            nodes = [c for c in codes if c in self.graph]
        else:
            pairs = self.law_pairs.most_common(limit)
            nodes = sorted({c for (a, b), _ in pairs for c in (a, b)})
        return {"nodes": [self._card(c) for c in nodes],
                "edges": [{"source": a, "target": b, "count": n, "cross_code": True} for (a, b), n in pairs],
                "total_laws": len(self._codes()), "total_pairs": len(self.law_pairs)}

    # ------------------------------------------------------------------ tree
    def children(self, node: str) -> list[dict]:
        """The children of a node: for the Root and the groups their groups or laws, otherwise the `contains`
        children in the order of the law (as output._children)."""
        if node in self.groups:
            return [self._card(c) for c in self.groups[node]["children"]]
        g = self.graph
        return [self._card(c) for c in g.successors(node) if g.edges[node, c]["relation"] == CONTAINS]

    def path(self, node: str) -> list[str]:
        """Ancestors from the law down to the node itself (the Root and the groups are left out, so following a
        citation opens only the law, not a list of 2,000 laws)."""
        out = [node]
        while out[-1] in self.parent and self.graph.nodes[out[-1]]["type"] != "Code":
            out.append(self.parent[out[-1]])
        return out[::-1]

    def _group_chain(self, code: str) -> list[str]:
        """Root, kind and letter group above a law: ['Root', 'Root/Gesetz', 'Root/Gesetz/B']."""
        chain, cur = [], self.parent.get(code)
        while cur is not None:
            chain.append(cur)
            cur = self.parent.get(cur)
        return chain[::-1]

    def node(self, node: str) -> dict:
        """Everything the inspector shows about one node."""
        if node in self.groups:
            return self.group(node)
        g = self.graph
        if node not in g:
            raise KeyError(node)
        d = g.nodes[node]
        out = [(t, e) for _, t, e in g.out_edges(node, data=True) if e["relation"] == CITES]
        inc = [(s, e) for s, _, e in g.in_edges(node, data=True) if e["relation"] == CITES]
        return {
            **self._card(node),
            "attributes": {k: v for k, v in d.items() if k not in TEXT_FIELDS},
            "texts": {k: d[k] for k in TEXT_FIELDS if d.get(k)},
            "path": [self._card(p) for p in self.path(node)],
            "groups": [self._card(p) for p in self._group_chain(self.path(node)[0])] if d["type"] != "Root" else [],
            "spans": self.spans.get(node, []),
            "cites_out": [self._citation(t, e) for t, e in out[:MAX_LIST]], "cites_out_total": len(out),
            "cites_in": [self._citation(s, e) for s, e in inc[:MAX_LIST]], "cites_in_total": len(inc),
        }

    # ------------------------------------------------------------------ edges between what is drawn
    def visible_edges(self, visible: list[str]) -> list[dict]:
        """The citations among the drawn nodes. Each citation is lifted at both ends to the nearest drawn ancestor
        (a Satz citing a Satz in a collapsed § shows as an edge to that §); citations whose other end is not drawn
        at all are left out. Edges with the same ends are merged and counted."""
        shown = set(visible)
        codes = {self.graph.nodes[n].get("code") for n in shown if n in self.graph} - {None}
        any_group = any(n in self.groups for n in shown)
        if shown and not any_group and all(self.graph.nodes[n]["type"] == "Code" for n in shown if n in self.graph):
            return [{"source": a, "target": b, "count": n, "cross_code": True, "from_graph": 0, "examples": []}
                    for (a, b), n in self.law_pairs.items() if a in shown and b in shown]
        merged: dict = {}
        seen = set()
        for code in codes:
            for s, t in self.cites_out.get(code, []) + self.cites_in.get(code, []):
                if (s, t) in seen:
                    continue
                seen.add((s, t))
                a, b = self._lift(s, shown), self._lift(t, shown)
                if a is None or b is None or a == b:
                    continue
                e = self.graph.edges[s, t]
                m = merged.setdefault((a, b), {"source": a, "target": b, "count": 0, "cross_code": e["cross_code"],
                                               "from_graph": 0, "examples": []})
                m["count"] += 1
                m["from_graph"] += any(e.get(f) for f in FROM_GRAPH_FLAGS)
                if len(m["examples"]) < MAX_EXAMPLES:
                    m["examples"].append({"source": s, "target": t, "ref": e.get("ref", ""),
                                          "note": e.get("bundesrecht_note", "")})
        if any_group:                       # laws hidden inside drawn groups: their law-to-law counts, lifted
            for (a, b), n in self.law_pairs.items():
                if a in codes or b in codes:
                    continue                # already counted edge by edge above
                la, lb = self._lift(a, shown), self._lift(b, shown)
                if la is None or lb is None or la == lb:
                    continue
                m = merged.setdefault((la, lb), {"source": la, "target": lb, "count": 0, "cross_code": True,
                                                 "from_graph": 0, "examples": []})
                m["count"] += n
        return list(merged.values())

    def _lift(self, node: str, shown: set) -> str | None:
        while node not in shown:
            node = self.parent.get(node)
            if node is None:
                return None
        return node

    # ------------------------------------------------------------------ groups and the whole graph
    def group(self, gid: str) -> dict:
        """The inspector for the Root or a group: its laws, the largest and most cited ones, flows to other groups."""
        grp = self.groups[gid]
        laws = grp["laws"]
        cited_by = self._citing_laws()
        flows = Counter()
        mine = set(laws)
        for (a, b), n in self.law_pairs.items():
            if a in mine and b not in mine:
                flows["out", self._kind_of(b)] += n
            elif b in mine and a not in mine:
                flows["in", self._kind_of(a)] += n
        return {**self._card(gid), "group": True, "groups": [self._card(p) for p in self._group_chain(gid)],
                "laws": len(laws), "paragrafen": sum(self.paragrafen[c] for c in laws),
                "largest": [self._law_row(c) for c in sorted(laws, key=lambda c: -self.paragrafen[c])[:8]],
                "most_cited": [self._law_row(c) for c in sorted(laws, key=lambda c: -len(cited_by[c]))[:8]],
                "flows": [{"direction": d, "kind": KINDS[k][1], "count": n} for (d, k), n in flows.most_common()]}

    def dashboard(self) -> dict:
        """The numbers of the whole graph for the start page (computed once)."""
        if self._dashboard is not None:
            return self._dashboard
        g = self.graph
        types = Counter(d["type"] for _, d in g.nodes(data=True))
        relations = Counter(d["relation"] for _, _, d in g.edges(data=True))
        cross = sum(self.law_pairs.values())
        outcomes = Counter(r["outcome"] for spans in self.spans.values() for s in spans for r in s.get("refs", []))
        laws = self._codes()
        net = nx.Graph()
        net.add_nodes_from(laws)
        net.add_edges_from(self.law_pairs)
        components = sorted((len(c) for c in nx.connected_components(net)), reverse=True)
        cited_by = self._citing_laws()
        in_degree = Counter(t for edges in self.cites_in.values() for _, t in edges)
        decades = Counter((self.enacted.get(c) or "")[:3] + "0s" for c in laws if self.enacted.get(c))
        self._dashboard = {
            "laws": len(laws), "laws_without_sections": sum(1 for c in laws if not self.paragrafen[c]),
            "nodes": g.number_of_nodes(), "levels": [{"type": t, "count": types[t]} for t in
                                                    ("Paragraf", "Absatz", "Satz", "Nummer", "Buchstabe", "Unterbuchstabe")],
            "contains": relations[CONTAINS], "cites": relations[CITES], "cross_law": cross,
            "outcomes": dict(outcomes),
            "network": {"giant": components[0] if components else 0, "isolated": sum(1 for c in components if c == 1),
                        "components": len(components), "pairs": len(self.law_pairs)},
            "kinds": [{"id": f"{ROOT}/{k}", "label": KINDS[k][1], "count": len(self.groups[f"{ROOT}/{k}"]["laws"])}
                      for k in KINDS if f"{ROOT}/{k}" in self.groups],
            "decades": [{"label": d, "count": n} for d, n in sorted(decades.items())],
            "largest": [self._law_row(c) for c in sorted(laws, key=lambda c: -self.paragrafen[c])[:10]],
            "most_cited_laws": [self._law_row(c) for c in sorted(laws, key=lambda c: -len(cited_by[c]))[:10]],
            "most_cited_provisions": [{**self._card(n), "cited": k} for n, k in in_degree.most_common(10)],
            "examples": [{"id": n, "label": label} for n, label in EXAMPLES if n in g],
        }
        return self._dashboard

    def _citing_laws(self) -> dict:
        """law -> the set of other laws that cite it (computed once)."""
        if "_cited_by" not in self.__dict__:
            out = defaultdict(set)
            for a, b in self.law_pairs:
                out[b].add(a)
            self.__dict__["_cited_by"] = out
        return self.__dict__["_cited_by"]

    def _kind_of(self, code: str) -> str:
        chain = self._group_chain(code)
        return self.groups[chain[1]]["kind"] if len(chain) > 1 else "Sonstige"

    def _law_row(self, code: str) -> dict:
        d = self.graph.nodes[code]
        return {"id": code, "jurabk": d["jurabk"], "title": d.get("label", ""), "paragrafen": self.paragrafen[code],
                "cites_in": len(self.cites_in.get(code, [])), "citing_laws": len(self._citing_laws()[code])}

    # ------------------------------------------------------------------ search
    CITATION_RE = re.compile(r"(?P<unit>§|Art\.?|Artikel)\s*(?P<num>\d+(?:\.\d+)*\s?[a-z]?)\b(?P<rest>.*)", re.I)
    LEVEL_RE = re.compile(r"(Abs(?:atz|\.)?|Satz|S\.|Nr\.?|Nummer|Doppelbuchst(?:abe|\.)?|Buchst(?:abe|\.)?|lit\.?|\()"
                          r"\s*(\d+[a-z]?|[IVX]{1,5}(?![a-z])|[a-z]{1,3})\b\)?", re.I)
    LEVEL_PART = {"abs": "Abs", "satz": "Satz", "s": "Satz", "nr": "Nr", "nummer": "Nr", "buchst": "Buchst",
                  "lit": "Buchst", "doppelbuchst": "Doppelbuchst", "(": "Abs"}
    ROMAN = {"I": 1, "V": 5, "X": 10}

    def lookup_citation(self, query: str, codes: list[str] | None = None) -> dict:
        """Look up a typed citation strictly, for tools that must not accept a unit that does not exist.

        Returns {"status", "node", "levels", "missing"}:
          exact    every level the citation names was found; `node` is the cited node
          partial  the law and § exist, but a lower level does not; `node` is the deepest node found and
                   `missing` the first level that is not in the graph ("Abs 9")
          missing  no citation, no law, or no such § / Art. (`node` is None)
        `levels` lists the levels found, top down. Reads "Abs. 1", "(1)", "Abs. II", "Nr. 3", "Buchst. a",
        "lit. a" and "Doppelbuchst. aa".
        """
        m = self.CITATION_RE.search(query)
        if not m:
            return {"status": "missing", "node": None, "levels": [], "missing": "no § or Art. in the query"}
        rest_of_query = query[:m.start()] + " " + m.group("rest")
        code = self._law_in(rest_of_query) or (codes[0] if codes and len(codes) == 1 else None)
        if not code:
            return {"status": "missing", "node": None, "levels": [], "missing": "law"}
        unit = "§" if m.group("unit") == "§" else "Art"
        node = f"{code}::{unit} {m.group('num').replace(' ', '')}"
        if node not in self.graph:
            return {"status": "missing", "node": None, "levels": [], "missing": node.split("::", 1)[1]}
        levels = [node.split("::", 1)[1]]
        for level, number in self.LEVEL_RE.findall(m.group("rest")):
            key = self._level(level)
            if key in ("abs", "(") and re.fullmatch(r"[IVX]+", number):
                number = str(self._roman(number))
            part = f"{self.LEVEL_PART[key]} {number}"
            found = self._descendant_with_part(node, part)
            if not found:
                return {"status": "partial", "node": node, "levels": levels, "missing": part}
            node = found
            levels.append(part)
        return {"status": "exact", "node": node, "levels": levels, "missing": None}

    def _roman(self, s: str) -> int:
        values = [self.ROMAN[c] for c in s.upper()]
        return sum(-v if i + 1 < len(values) and v < values[i + 1] else v for i, v in enumerate(values))

    def search(self, query: str, codes: list[str] | None = None) -> list[dict]:
        """"§ 433 BGB", "BGB § 433 Abs. 1 Satz 2", "Art 3 GG" -> that node; anything else: nodes whose text
        contains the query (in `codes`, or in all laws), at most MAX_HITS."""
        node = self.resolve_citation(query, codes)
        if node:
            return [self._card(node)]
        q = query.strip().lower()
        if len(q) < 3:
            return []
        wanted = set(codes or [])
        hits = []
        for n, d in self.graph.nodes(data=True):
            if wanted and d.get("code") not in wanted:
                continue
            if q in (d.get("text") or d.get("titel") or d.get("label") or "").lower():
                hits.append(self._card(n))
                if len(hits) >= MAX_HITS:
                    break
        return hits

    def resolve_citation(self, query: str, codes: list[str] | None = None, strict: bool = False) -> str | None:
        """The node a typed citation names, or None. The law is a word of the query that is a law's abbreviation
        (or the only chosen law); levels the query leaves out are skipped ("§ 2 Nr. 18 FZV" -> Satz 1 Nr 18).

        By default a level that does not exist stops the lookup at the deepest node found (convenient for
        browsing). strict=True returns None instead; lookup_citation says which level is missing.
        """
        r = self.lookup_citation(query, codes)
        if r["status"] == "partial" and strict:
            return None
        return r["node"]

    def _level(self, word: str) -> str:
        """'Absatz', 'Abs.', '(', 'Nr.', 'Nummer', 'S.', 'lit.', 'Doppelbuchst.' -> the key of LEVEL_PART."""
        w = word.lower().rstrip(".")
        if w == "(":
            return "("
        for key in ("doppelbuchst", "buchst", "nummer", "abs", "satz", "nr", "lit", "s"):
            if w.startswith(key):
                return key
        return w

    def _law_in(self, text: str) -> str | None:
        words = re.findall(r"[\wÄÖÜäöüß-]+", text)
        for size in (3, 2, 1):                         # "SGB 5", "StVO 2013", "BImSchV 13 2021"
            for i in range(len(words) - size + 1):
                name = " ".join(words[i:i + size]).lower()
                if name in self.code_by_name:
                    return self.code_by_name[name]
        return None

    def _descendant_with_part(self, node: str, part: str, depth: int = 3) -> str | None:
        """The first node below `node`, in reading order and at most `depth` levels down, whose last ID part is
        `part`: levels a citation leaves out are skipped ("§ 2 Nr. 18" -> § 2 › Abs 1 › Satz 1 › Nr 18)."""
        frontier = [node]
        for _ in range(depth):
            nxt = []
            for n in frontier:
                for c in self.graph.successors(n):
                    if self.graph.edges[n, c]["relation"] != CONTAINS:
                        continue
                    if c.rsplit("::", 1)[-1] == part:
                        return c
                    nxt.append(c)
            frontier = nxt
        return None

    # ------------------------------------------------------------------ helpers
    def _codes(self) -> list[str]:
        return [n for n in self.graph.successors("Root")] if "Root" in self.graph else \
               [n for n, d in self.graph.nodes(data=True) if d["type"] == "Code"]

    def _card(self, node: str) -> dict:
        """What the canvas needs to draw a node: id, type, a short label, a snippet, number of children."""
        if node in self.groups:
            grp = self.groups[node]
            return {"id": node, "type": "Root" if node == ROOT else "Group", "code": "", "label": grp["label"],
                    "snippet": f"{len(grp['laws']):,} laws" + (f" ({KINDS[grp['kind']][1]})" if grp["kind"] else ""),
                    "children": len(grp["children"])}
        d = self.graph.nodes[node]
        kids = sum(1 for c in self.graph.successors(node) if self.graph.edges[node, c]["relation"] == CONTAINS)
        return {"id": node, "type": d["type"], "code": d.get("code", ""), "label": short_label(node, d),
                "snippet": snippet(d), "children": kids}

    def _citation(self, other: str, e: dict) -> dict:
        return {**self._card(other), "ref": e.get("ref", ""), "note": e.get("bundesrecht_note", ""),
                "target_level": e.get("target_level", ""), "cross_code": e.get("cross_code", False),
                "from_graph": [f.split("_")[0] for f in FROM_GRAPH_FLAGS if e.get(f)]}


def short_label(node: str, d: dict) -> str:
    """The label drawn on a node: 'BGB', '§ 433', 'Abs 1', 'Satz 2', 'Nr 3', 'Buchst a', 'aa', or the heading."""
    kind = d["type"]
    if kind == "Code":
        return d.get("jurabk", node)
    if kind == "Titel":
        return d.get("label", "")[:40]
    if kind in ("Paragraf", "Anlage"):
        return d.get("label", node.rsplit("::", 1)[-1])
    if kind == "Einheit":                       # "I.", "Regel 1", or "(ohne Bezeichnung)" for untitled text
        return d.get("label", node.rsplit("::", 1)[-1])[:40]
    part = node.rsplit("::", 1)[-1]
    return part.replace("Doppelbuchst ", "")


def snippet(d: dict, width: int = 160) -> str:
    """A short readable text for tooltips and lists."""
    if d["type"] == "Code":
        return d.get("label", "")
    if d["type"] == "Paragraf":
        return d.get("titel", "") or ("(weggefallen)" if d.get("repealed") else "")
    text = " ".join((d.get("text") or d.get("label") or "").split())
    return text if len(text) <= width else text[:width - 1] + "…"
