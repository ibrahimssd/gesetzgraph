# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Load and query the GesetzGraph release files (nodes.parquet, cites.parquet, laws.parquet).

    import gesetzgraph as gg
    kg = gg.load("path/to/release")                    # the folder with nodes.parquet …

    kg.node("STGB::§ 5::Abs 1::Satz 1::Nr 3")          # one node as a dict
    kg.lookup("§ 5 Abs. 1 Nr. 3 StGB")                 # {'status': 'exact', 'node': 'STGB::§ 5::Abs 1::Satz 1::Nr 3', …}
    kg.cites("STGB::§ 5::Abs 1::Satz 1::Nr 3")         # what it cites (DataFrame)
    kg.cited_by("STGB::§ 86", within=True)             # what cites § 86 or any part of it
    kg.closure("BGB::§ 433::Abs 1::Satz 1", hops=2)    # provisions reached in at most 2 citation steps
    g = kg.to_networkx()                               # the full graph (needs networkx)

    kg.court_citations("STVO2013::§ 2", within=True)   # court decisions citing § 2 StVO or a part of it
    kg.history("STVO2013::§ 2", within=True)           # amendment events of § 2 StVO since 2019
    kg.layer("definitions")                            # a layer as a DataFrame (see LAYERS)

Only pandas and pyarrow are needed (networkx for to_networkx). Node IDs, columns and the meaning of each field are
described in the dataset card.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import pandas as pd

__version__ = "1.0.0"
__all__ = ["load", "GesetzGraph"]

FILES = ("nodes.parquet", "cites.parquet", "laws.parquet")
LAYERS = {"definitions": "definitions.parquet", "decisions": "decisions/decisions.parquet",
          "decision_cites": "decisions/decision_cites.parquet", "changes": "changes/changes.parquet",
          "edges_changed": "changes/edges_changed.parquet", "amendments": "amendments/amendments.parquet"}


def load(path: str | Path, texts: bool = True) -> "GesetzGraph":
    """Load the release from a folder. texts=False skips the text columns (much less memory)."""
    path = Path(path)
    missing = [f for f in FILES if not (path / f).exists()]
    if missing:
        raise FileNotFoundError(f"{path} lacks {missing}; download the release files first")
    columns = None if texts else ["id", "type", "code", "parent", "seq", "depth", "label", "titel", "number",
                                  "repealed", "jurabk", "amtabk", "source"]
    nodes = pd.read_parquet(path / "nodes.parquet", columns=columns)
    cites = pd.read_parquet(path / "cites.parquet")
    laws = pd.read_parquet(path / "laws.parquet")
    return GesetzGraph(nodes, cites, laws, path)


class GesetzGraph:
    """The graph as three tables, with the lookups most uses need. `nodes` is indexed by node ID."""

    CITATION_RE = re.compile(r"(?P<unit>§|Art\.?|Artikel)\s*(?P<num>\d+(?:\.\d+)*\s?[a-z]?)\b(?P<rest>.*)", re.I)
    LEVEL_RE = re.compile(r"(Abs(?:atz|\.)?|Satz|S\.|Nr\.?|Nummer|Doppelbuchst(?:abe|\.)?|Buchst(?:abe|\.)?|lit\.?|\()"
                          r"\s*(\d+[a-z]?|[a-z]{1,3})\b\)?", re.I)
    LEVEL_PART = {"abs": "Abs", "(": "Abs", "satz": "Satz", "s": "Satz", "nr": "Nr", "nummer": "Nr",
                  "buchst": "Buchst", "lit": "Buchst", "doppelbuchst": "Doppelbuchst"}

    def __init__(self, nodes: pd.DataFrame, cites: pd.DataFrame, laws: pd.DataFrame, path: Path | None = None):
        self.path, self._layers = path, {}
        self.nodes = nodes.set_index("id", drop=False).sort_values("seq")
        self.cites_df = cites
        self.laws = laws.set_index("id", drop=False)
        self._children = defaultdict(list)
        for nid, parent in zip(self.nodes["id"], self.nodes["parent"]):
            if parent is not None:
                self._children[parent].append(nid)
        self._out = cites.groupby("source").indices
        self._in = cites.groupby("target").indices
        self._law_by_name = {}
        for col in ("id", "jurabk", "amtabk"):
            for code, name in zip(self.laws["id"], self.laws[col]):
                if isinstance(name, str) and name:
                    self._law_by_name.setdefault(name.lower(), code)
                    self._law_by_name.setdefault(name.lower().replace(" ", ""), code)
        for code, name in zip(self.laws["id"], self.laws["jurabk"]):       # "StVO" for "StVO 2013"
            self._law_by_name.setdefault(re.sub(r"\s+\d{4}$", "", name.lower()), code)

    # ------------------------------------------------------------------ nodes
    def __contains__(self, node_id: str) -> bool:
        return node_id in self.nodes.index

    def node(self, node_id: str) -> dict:
        """One node with all its columns (None where a field does not apply)."""
        row = self.nodes.loc[node_id]
        return {k: (None if (isinstance(v, float) and pd.isna(v)) else v) for k, v in row.items()}

    def children(self, node_id: str) -> list[str]:
        """The node's children in reading order."""
        return list(self._children.get(node_id, []))

    def descendants(self, node_id: str) -> list[str]:
        out, stack = [], [node_id]
        while stack:
            n = stack.pop()
            kids = self._children.get(n, [])
            out.extend(kids)
            stack.extend(reversed(kids))
        return out

    def path(self, node_id: str) -> list[str]:
        """The node and its ancestors up to the Code: ['BGB', …, 'BGB::§ 433', 'BGB::§ 433::Abs 1']."""
        out, n = [], node_id
        while n is not None and n != "Root":
            out.append(n)
            n = self.nodes.at[n, "parent"]
        return out[::-1]

    def law(self, name: str) -> dict | None:
        """A law by graph ID, jurabk or official abbreviation ('BPolG' -> BGSG 1994 in the snapshot)."""
        code = self._law_by_name.get(name.lower()) or self._law_by_name.get(name.lower().replace(" ", ""))
        return None if code is None else self.laws.loc[code].to_dict()

    # ------------------------------------------------------------------ citations
    def cites(self, node_id: str) -> pd.DataFrame:
        """The citation edges that start at this node."""
        return self.cites_df.iloc[self._out.get(node_id, [])]

    def cited_by(self, node_id: str, within: bool = False) -> pd.DataFrame:
        """The citation edges that end at this node (within=True: at this node or anything below it)."""
        targets = [node_id] + (self.descendants(node_id) if within else [])
        idx = [i for t in targets for i in self._in.get(t, [])]
        return self.cites_df.iloc[sorted(idx)]

    def closure(self, node_id: str, hops: int = 2, rules: tuple[str, ...] | None = None) -> dict[str, int]:
        """Nodes reached from node_id (and the text below it) in at most `hops` citation steps -> the step count.
        Keep hops small: 27% of the citing nodes reach more than 1,000 §§ when followed without a bound.
        rules: only follow edges with these `rule` values (e.g. ("resolver",))."""
        seen, frontier = {}, [node_id]
        for step in range(1, hops + 1):
            nxt = []
            for n in frontier:
                for src in [n] + self.descendants(n):
                    edges = self.cites(src)
                    if rules:
                        edges = edges[edges["rule"].isin(rules)]
                    for t in edges["target"]:
                        if t not in seen and t != node_id:
                            seen[t] = step
                            nxt.append(t)
            frontier = nxt
        return seen

    def lookup(self, citation: str, law: str | None = None) -> dict:
        """Find the node a citation names, strictly.

        Returns {"status": "exact" | "partial" | "missing", "node", "levels", "missing"}. 'partial': the law and §
        exist but a lower level does not; `node` is the deepest node found and `missing` names the first level not
        in the graph. A verifier should accept only 'exact'. Levels the citation leaves out are skipped
        ("§ 2 Nr. 18 FZV" -> § 2 › Abs 1 › Satz 1 › Nr 18). law: the law, if the citation does not name it.
        """
        m = self.CITATION_RE.search(citation)
        if not m:
            return {"status": "missing", "node": None, "levels": [], "missing": "no § or Art. in the citation"}
        code = self._law_in(citation[:m.start()] + " " + m.group("rest")) or (self._law_in(law) if law else None)
        if code is None:
            return {"status": "missing", "node": None, "levels": [], "missing": "law"}
        unit = "§" if m.group("unit") == "§" else "Art"
        node = f"{code}::{unit} {m.group('num').replace(' ', '')}"
        if node not in self:
            return {"status": "missing", "node": None, "levels": [], "missing": node.split("::", 1)[1]}
        levels = [node.split("::", 1)[1]]
        for word, number in self.LEVEL_RE.findall(m.group("rest")):
            w = word.lower().rstrip(".")
            key = "(" if w == "(" else next(k for k in ("doppelbuchst", "buchst", "nummer", "abs", "satz", "nr", "lit", "s")
                                            if w.startswith(k))
            part = f"{self.LEVEL_PART[key]} {number}"
            found = self._below(node, part)
            if found is None:
                return {"status": "partial", "node": node, "levels": levels, "missing": part}
            node = found
            levels.append(part)
        return {"status": "exact", "node": node, "levels": levels, "missing": None}

    def _law_in(self, text: str) -> str | None:
        words = re.findall(r"[\wÄÖÜäöüß-]+", text or "")
        for size in (3, 2, 1):
            for i in range(len(words) - size + 1):
                code = self._law_by_name.get(" ".join(words[i:i + size]).lower())
                if code:
                    return code
        return None

    def _below(self, node: str, part: str, depth: int = 3) -> str | None:
        frontier = [node]
        for _ in range(depth):
            nxt = []
            for n in frontier:
                for c in self._children.get(n, []):
                    if c.rsplit("::", 1)[-1] == part:
                        return c
                    nxt.append(c)
            frontier = nxt
        return None

    # ------------------------------------------------------------------ linked layers (read when first used)
    def _layer_file(self, name: str) -> Path:
        if name not in LAYERS:
            raise KeyError(f"unknown layer {name!r}; one of {sorted(LAYERS)}")
        f = Path(self.path or ".") / LAYERS[name]
        if not f.exists():
            raise FileNotFoundError(f"{f} is missing; download the release folder {LAYERS[name].split('/')[0]}")
        return f

    def layer(self, name: str) -> pd.DataFrame:
        """A whole layer table (definitions, decisions, changes, edges_changed, amendments; decision_cites has ~10M
        rows: use court_citations)."""
        if name not in self._layers:
            self._layers[name] = pd.read_parquet(self._layer_file(name))
        return self._layers[name]

    def court_citations(self, node_id: str, within: bool = False) -> pd.DataFrame:
        """The court citations linked to this node (within=True: or to anything below it), with the decision's court,
        date, file number and ECLI. Offsets refer to the decision text in the Open Legal Data dump."""
        targets = [node_id] + (self.descendants(node_id) if within else [])
        cites = pd.read_parquet(self._layer_file("decision_cites"), filters=[("target", "in", targets)])
        meta = self.layer("decisions")[["decision_id", "court", "date", "file_number", "ecli", "type"]]
        return cites.merge(meta, on="decision_id", how="left").sort_values(["date", "decision_id", "start"],
                                                                         ignore_index=True)

    def history(self, node_id: str, within: bool = False) -> pd.DataFrame:
        """The amendment events of this node (within=True: and of everything below it) since 2019-06-10: change,
        time window, the amending act when one is named. Events are matched by node ID."""
        targets = [node_id] + (self.descendants(node_id) if within else [])
        ev = pd.read_parquet(self._layer_file("amendments"), filters=[("id", "in", targets)])
        return ev.sort_values(["window_to", "id"], ignore_index=True)

    # ------------------------------------------------------------------ export
    def to_networkx(self):
        """The full graph as a networkx.DiGraph with `contains` and `cites` edges (as built)."""
        import networkx as nx
        g = nx.DiGraph()
        cols = [c for c in self.nodes.columns if c not in ("id", "parent", "seq", "depth")]
        for row in self.nodes[["id", *cols]].itertuples(index=False):
            d = row._asdict()
            nid = d.pop("id")
            g.add_node(nid, **{k: v for k, v in d.items() if v is not None and not (isinstance(v, float) and pd.isna(v))})
        for nid, parent in zip(self.nodes["id"], self.nodes["parent"]):
            if parent is not None:
                g.add_edge(parent, nid, relation="contains")
        for row in self.cites_df.itertuples(index=False):
            g.add_edge(row.source, row.target, relation="cites", target_level=row.target_level,
                       cross_code=row.cross_code, ref=row.ref, rule=row.rule)
        return g
