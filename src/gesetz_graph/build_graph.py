# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Build the statute knowledge graph from a corpus of records in the bundesrecht format.

Release 1.0.0's corpus is the official XML of gesetze-im-internet.de of 3 Dec 2026, converted by
preprocess/gii_to_records.py --standalone; the bundesrecht library resolves the references against it.

Usage: bundesrecht-kg/src/build_graph.sh [args] (sources env.sh), or from bundesrecht-kg/src/ after `source ../../env.sh`:

    python -m gesetz_graph.build_graph                    # default codes: StVO and BGB
    python -m gesetz_graph.build_graph StVO BGB           # these codes (abbreviation, graph id or slug)
    python -m gesetz_graph.build_graph --all              # every document of codes/complete/ (and codes/gii_new/)
    python -m gesetz_graph.build_graph --all 100          # ... only the first 100
    python -m gesetz_graph.build_graph StVO --out /tmp/kg # other output folder

Writes to $BGKG_DATA/kg/ (default):
    codes_graph.pkl             networkx DiGraph (lossless, for code)
    codes_graph.json            same graph as a readable, indented tree with citations on each node
    codes_graph_structure.md    counts per code + a small example tree
    00_REPORT.md                summary, per-code table, citations, every conflict with examples, checks
    citation_spans.jsonl        every citation found in a text, its position and what became of it (explorer)
    temporal_spans.jsonl        every dated expression in a text or footnote (dates.py)
    definitions.jsonl           every legal definition marked in the text: term, node, pattern, scope (definitions.py)
and a log to $BGKG_DATA/logs/build_graph_<time>.log.

A build has four phases:
    1. trees      every code: corpus record -> nodes + `contains` edges (tree.py), then the self-check
    2. citations  every code: `cites` edges (citations.py), then the Satz cross-check against bundesrecht's get_satz()
    3. dates      every text node and footnote: its dated expressions (dates.py)
    4. definitions  every Satz and list item: the legal definitions it marks (definitions.py)
A failing code is logged and listed in the report; the run continues.

References are resolved against the corpus the trees are built from, so an abbreviation means what it means on the
corpus's day. A corpus can also be extended with laws published after it (codes/gii_new/, gii_to_records.py without
--standalone): those laws are resolved against the extended corpus (gesetze_extended.jsonl), the others against the
corpus, so an abbreviation in an older law keeps naming the act it meant then.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import traceback
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import networkx as nx
from bundesrecht import Bundesrecht

from .citations import CitationStats, add_citation_edges, law_name_index
from .dates import node_temporal_spans
from .definitions import graph_definitions
from .legal_text_segmenter import LegalTextSegmenter
from .output import save_definitions, save_graph, save_spans, save_temporal_spans, write_report, write_structure
from .tree import ABSATZ, CONTAINS, SATZ, add_code, corpus_counts

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
LAW_LIST = DATA / "law_codes.json"
CORPUS = DATA / "hf" / "bundesrecht" / "gesetze.jsonl"
CORPUS_EXTENDED = DATA / "hf" / "bundesrecht" / "gesetze_extended.jsonl"   # + the laws of codes/gii_new/
ANNEX_TEXTS = DATA / "codes" / "annex_texts.json"   # annex texts from the official XML (only for builds from the bundesrecht corpus)
BUILDABLE_FOLDERS = ("complete", "gii_new")
DEFAULT_CODES = ["StVO 2013", "BGB"]   # built when no code is named; use --all or name codes for more
MAX_SATZ_EXAMPLES = 10

log = logging.getLogger("kg")


# ----------------------------------------------------------------------------- choosing codes
def load_law_list() -> list[dict]:
    """Records of law_codes.json (written by src/preprocess/extract_law_codes.py)."""
    if not LAW_LIST.exists():
        sys.exit(f"{LAW_LIST} not found - run `python src/preprocess/extract_law_codes.py` first")
    return json.loads(LAW_LIST.read_text(encoding="utf-8"))["codes"]


def find_code(records: list[dict], name: str) -> dict:
    """Find a law by jurabk, graph_id or slug (exact, case-insensitive), else by its official abbreviation."""
    key = name.strip().lower()
    for fields in (("jurabk", "graph_id", "slug"), ("amtabk",)):
        hits = [r for r in records if any((r.get(f) or "").lower() == key for f in fields)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            sys.exit(f"code {name!r} is ambiguous: {[h['jurabk'] for h in hits]}")
    sys.exit(f"unknown code {name!r} - see {LAW_LIST}")


def choose_codes(records: list[dict], names: list[str], all_limit: int | None) -> list[dict]:
    """The codes to build: named ones, every buildable one (--all), or the defaults.

    Buildable: a document with sections, from the corpus (codes/complete/) or published later (codes/gii_new/).
    Documents without § / Art. are built with text sections (Textabschnitt); documents whose sections are only formulas
    or a table of contents give no node below the Code and are left out (see build_trees)."""
    if all_limit is not None:
        chosen = [r for r in records if r["folder"] in BUILDABLE_FOLDERS]
        return chosen[:all_limit] if all_limit > 0 else chosen
    chosen = [find_code(records, n) for n in (names or DEFAULT_CODES)]
    for r in chosen:
        if r["folder"] not in BUILDABLE_FOLDERS:
            sys.exit(f"{r['jurabk']!r} has no sections (folder {r['folder']}) - nothing to build")
    return chosen


# ----------------------------------------------------------------------------- checks
def code_nodes(graph: nx.DiGraph, code_id: str) -> list[str]:
    """All nodes of one code, in the order they were added (a full scan; the build itself records them)."""
    return [n for n, d in graph.nodes(data=True) if d.get("code") == code_id]


def self_check(graph: nx.DiGraph, record: dict, code_id: str, tally, nodes: list[str] | None = None) -> list[str]:
    """Problems found after building one code (empty list = all good).

    - every corpus item (block, Nummer, Buchstabe, Unterbuchstabe) was read exactly once
    - the nodes created per type equal the nodes of this code in the graph
    - every node of the code has exactly one `contains` parent (the hierarchy is a tree)
    nodes: the code's nodes, if known (else the graph is scanned)
    """
    problems = []
    expected = corpus_counts(record)
    for item in ("block", "nummer", "buchstabe", "unterbuchstabe"):
        if tally.read[item] != expected[item]:
            problems.append(f"{item}: read {tally.read[item]}, corpus has {expected[item]}")
    nodes = code_nodes(graph, code_id) if nodes is None else nodes
    in_graph = Counter(graph.nodes[n]["type"] for n in nodes)
    if in_graph != +tally.created:
        problems.append(f"node counts differ: graph {dict(in_graph)} vs created {dict(tally.created)}")
    for n in nodes:
        parents = [p for p in graph.predecessors(n) if graph.edges[p, n]["relation"] == CONTAINS]
        if len(parents) != 1:
            problems.append(f"{n} has {len(parents)} parents")
            break
    return problems


def satz_cross_check(graph: nx.DiGraph, lib, code_id: str, jurabk: str, examples: list,
                     nodes: list[str] | None = None) -> Counter:
    """Compare the graph's Sätze with bundesrecht's get_satz() for numbered Absätze that bundesrecht has.

    Only reported, never changes the graph: the two use different sentence splitters, so a small
    share of disagreement is expected (see README "Limitations"). Differences are appended to
    `examples` as (Satz node, graph text, bundesrecht text), up to MAX_SATZ_EXAMPLES.
    nodes: the code's nodes, if known (else the graph is scanned)
    """
    result = Counter()
    law = lib.get_law(jurabk)
    if law is None:
        return result
    for abs_node in (code_nodes(graph, code_id) if nodes is None else nodes):
        d = graph.nodes[abs_node]
        if d.get("type") != ABSATZ or not d.get("is_absatz_numbered"):
            continue
        par_label = abs_node.split("::")[1]
        para_key = par_label[2:] if par_label.startswith("§") else "art_" + par_label[4:]
        try:
            if law.get_absatz(para_key, d["number"]) is None:   # e.g. "(2a)" that bundesrecht keeps inside Abs. 2
                continue
        except Exception:
            continue
        saetze = [n for n in graph.successors(abs_node) if graph.nodes[n]["type"] == SATZ]
        for s in saetze:
            ours = " ".join(graph.nodes[s]["text"].split())
            try:
                theirs = " ".join((law.get_satz(para_key, d["number"], int(graph.nodes[s]["number"])) or "").split())
            except Exception:
                theirs = ""
            same = bool(theirs) and (ours == theirs or ours.startswith(theirs) or theirs.startswith(ours))
            result["same" if same else "different"] += 1
            if not same and len(examples) < MAX_SATZ_EXAMPLES:
                examples.append((s, ours, theirs))
    return result


# ----------------------------------------------------------------------------- main
def prepare_output(out: Path) -> Path:
    """Create the output folder and check it is writable *before* anything is built.

    A relative path is taken from the folder the command was started in. Exits with a clear
    message instead of failing after the whole build (e.g. "/data/..." is the root /data, not ./data).
    """
    out = out.expanduser().resolve()
    try:
        out.mkdir(parents=True, exist_ok=True)
        probe = out / ".write_test"
        probe.touch()
        probe.unlink()
    except OSError as e:
        hint = (f" (note: '{out}' is an absolute path; for a folder in the project use e.g. "
                f"'{DATA / out.name}')") if str(out).startswith("/data") else ""
        sys.exit(f"cannot write to output folder {out}: {e.strerror}{hint}")
    return out


@dataclass
class Run:
    """What one build collects on its way: for the next phase and for the report."""
    built: list = field(default_factory=list)            # code IDs that were built, in order
    failed: dict = field(default_factory=dict)            # jurabk -> error
    empty: list = field(default_factory=list)             # documents left out: no node below the Code (formulas only)
    check_problems: dict = field(default_factory=dict)    # jurabk -> problems found by the self-check
    nodes_by_code: dict = field(default_factory=dict)     # code ID -> its node IDs (so no phase scans the graph)
    absatz_index: dict = field(default_factory=dict)      # (Paragraf ID, Absatz text) -> Absatz node, all codes
    repairs: Counter = field(default_factory=Counter)     # layout repairs made by tree.py (tree.REPAIRS)
    repair_examples: dict = field(default_factory=dict)   # repair -> up to 5 node IDs
    cites: CitationStats = field(default_factory=CitationStats)
    satz: Counter = field(default_factory=Counter)        # Satz cross-check: "same" / "different"
    satz_examples: list = field(default_factory=list)


def build(records: list[dict], out: Path, all_records: list[dict]) -> int:
    """Build the graph for `records`, write all outputs, return the exit code (0 = everything ok).

    `all_records` is the full law list; it is used to recognise laws written out in full in citations.
    """
    start = time.time()
    log.info("loading bundesrecht with the local corpus %s", CORPUS)
    libs = {"bundesrecht": Bundesrecht(local_path=CORPUS)}
    if any(r.get("source") == "gii_xml" for r in records):
        if CORPUS_EXTENDED.exists():          # the corpus followed by the laws of codes/gii_new/
            log.info("loading bundesrecht with the extended corpus %s", CORPUS_EXTENDED)
            libs["gii_xml"] = Bundesrecht(local_path=CORPUS_EXTENDED)
        else:                                 # the corpus itself was converted from the official XML (--standalone)
            libs["gii_xml"] = libs["bundesrecht"]
    graph, run = nx.DiGraph(), Run()
    annex_texts = json.loads(ANNEX_TEXTS.read_text(encoding="utf-8")) if ANNEX_TEXTS.exists() else {}

    build_trees(graph, records, run, annex_texts)
    snapshot = [r for r in all_records if r.get("source", "bundesrecht") == "bundesrecht"]
    later = [r for r in all_records if not r.get("superseded_by")]     # the newer law takes over its names
    names = {"bundesrecht": law_name_index(snapshot), "gii_xml": law_name_index(later)}
    link_citations(graph, libs, names, run)
    temporal = [s for c in run.built for n in run.nodes_by_code[c] for s in node_temporal_spans(n, graph.nodes[n])]
    definitions = [d for c in run.built for d in graph_definitions(graph, run.nodes_by_code[c])]

    out.mkdir(parents=True, exist_ok=True)
    save_graph(graph, run.built, out)
    save_spans(run.cites.spans, out)
    save_temporal_spans(temporal, out)
    save_definitions(definitions, out)
    write_structure(graph, run.built, out)
    write_report(graph, run.built, run.failed, run.check_problems, run.cites, run.satz, run.satz_examples,
                 run.repairs, run.repair_examples, time.time() - start, out, temporal, definitions)
    log.info("graph: %d nodes, %d edges (%d citations) -> %s", graph.number_of_nodes(), graph.number_of_edges(),
             run.cites.linked, out)
    return 1 if run.failed or run.check_problems else 0


def build_trees(graph: nx.DiGraph, records: list[dict], run: Run, annex_texts: dict | None = None) -> None:
    """Phase 1: the tree of every code (sorted by abbreviation, so two runs give the same graph), self-checked.
    A document that gives no node below its Code (only formulas) is left out and counted in run.empty."""
    segmenter = LegalTextSegmenter()
    for i, rec in enumerate(sorted(records, key=lambda r: r["jurabk"].lower()), 1):
        code_id, before = rec["graph_id"], graph.number_of_nodes()
        try:
            record = json.loads((DATA / rec["code_file"]).read_text(encoding="utf-8"))
            source = rec.get("source", "bundesrecht")
            tally, code_index = add_code(graph, record, code_id, segmenter, (annex_texts or {}).get(code_id), source)
            if not any(True for _ in graph.successors(code_id)):
                graph.remove_node(code_id)
                run.empty.append(rec["jurabk"])
                continue
            nodes = _added_nodes(graph, before, code_id)
            problems = self_check(graph, record, code_id, tally, nodes)
            if problems:
                run.check_problems[rec["jurabk"]] = problems
                log.error("%s: self-check failed: %s", rec["jurabk"], problems)
            run.built.append(code_id)
            run.nodes_by_code[code_id] = nodes
            run.absatz_index.update(code_index)
            run.repairs.update(tally.notes)
            for kind, where in tally.examples.items():
                kept = run.repair_examples.setdefault(kind, [])
                kept.extend(where[:5 - len(kept)])
            log.info("[%d/%d] %s: %s", i, len(records), rec["jurabk"],
                     ", ".join(f"{t} {n}" for t, n in tally.created.items()))
        except Exception as e:
            run.failed[rec["jurabk"]] = f"{type(e).__name__}: {e}"
            log.error("%s failed:\n%s", rec["jurabk"], traceback.format_exc())
            graph.remove_nodes_from(_added_nodes(graph, before, code_id))


def link_citations(graph: nx.DiGraph, libs: dict, names: dict[str, dict], run: Run) -> None:
    """Phase 2: the citations of every code (they may point into any code built in phase 1), and the
    Satz cross-check against bundesrecht. libs / names: per source ("bundesrecht", "gii_xml"), the resolver and the
    name index of that point in time (module docstring)."""
    graph_ids = {graph.nodes[c]["jurabk"]: c for c in run.built}
    for i, code_id in enumerate(run.built, 1):
        jurabk, nodes = graph.nodes[code_id]["jurabk"], run.nodes_by_code[code_id]
        source = graph.nodes[code_id].get("source", "bundesrecht")
        lib = libs.get(source, libs["bundesrecht"])
        try:
            add_citation_edges(graph, lib, code_id, jurabk, graph_ids, run.absatz_index, names[source], run.cites,
                               nodes)
            run.satz += satz_cross_check(graph, lib, code_id, jurabk, run.satz_examples, nodes)
        except Exception as e:
            run.failed[jurabk] = f"citations: {type(e).__name__}: {e}"
            log.error("%s citations failed:\n%s", jurabk, traceback.format_exc())
        if i % 100 == 0:
            log.info("citations: %d/%d codes done", i, len(run.built))


def _added_nodes(graph: nx.DiGraph, before: int, code_id: str) -> list[str]:
    """The nodes of `code_id` added since the graph had `before` nodes (networkx keeps the order nodes were added).
    The Root node, added with the first code, belongs to no code."""
    return [n for n in list(graph.nodes)[before:] if graph.nodes[n].get("code") == code_id]


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the statute knowledge graph from a corpus of records in the bundesrecht format.",
                                 epilog="Examples: StVO BGB | --all | --all 100 | StVO --out /tmp/kg")
    ap.add_argument("codes", nargs="*", help="codes to build (abbreviation, graph id or slug); default: StVO and BGB")
    ap.add_argument("--all", nargs="?", type=int, const=0, default=None, metavar="N",
                    help="build every code with § / Art. units (or only the first N)")
    ap.add_argument("--out", type=Path, default=DATA / "kg", help="output folder (default: $BGKG_DATA/kg)")
    args = ap.parse_args()

    log_file = DATA / "logs" / f"build_graph_{datetime.now():%Y%m%d_%H%M%S}.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler()])
    out = prepare_output(args.out)
    all_records = load_law_list()
    records = choose_codes(all_records, args.codes, args.all)
    log.info("building %d code(s) -> %s (log: %s)", len(records), out, log_file)
    sys.exit(build(records, out, all_records))


if __name__ == "__main__":
    main()
