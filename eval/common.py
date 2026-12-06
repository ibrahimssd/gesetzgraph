# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Shared helpers for the quality experiments in eval/ (paths, loading, tokens, confidence intervals, output).

    from common import KG, load_graph, load_api, write_result
    g = load_graph()                      # the networkx graph of data/kg/codes_graph.pkl
    write_result("q01_source_fidelity", {...})  -> data/eval/q01_source_fidelity.json
"""
from __future__ import annotations

import json
import math
import os
import pickle
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]                       # bundesrecht-kg/
DATA = Path(os.environ.get("BGKG_DATA", ROOT / "data"))
KG = Path(os.environ.get("EVAL_KG", DATA / "kg"))                # the build under test
OUT = DATA / "eval"                                              # results of the experiments
TEMP = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "eval"   # downloads and rebuilds (large)
GII_XML = TEMP / "gii_xml"                                       # older layout: one file per law (fetched before 2026-12-03)
SNAPSHOT = "2026-12-03"                                          # the day the release's official XML was fetched
GII_SNAPSHOT = TEMP.parent / "gii-snapshots" / SNAPSHOT          # that XML: items/<slug>/<doknr>.xml (fetch_gii_snapshot.py)
REFERENCE_SNAPSHOT = "2026-05-01"                                # the bundesrecht corpus, kept as a reference (Q14)
REFERENCE_CORPUS = DATA / "hf" / f"bundesrecht-corpus-{REFERENCE_SNAPSHOT}" / "gesetze.jsonl"

sys.path[:0] = [str(ROOT / "src"), str(ROOT / "explorer")]       # gesetz_graph and graph_api


PLACEHOLDER_RE = re.compile(r"[-–—]|\(?(?:weggefallen|aufgehoben|gestrichen)\)?\.?", re.I)


def is_placeholder(text: str | None) -> bool:
    """True for the text of a repealed unit kept as a placeholder ("-", "(weggefallen)"): the graph keeps such
    units (they keep the numbering and are cited by name), but they are not counted as sentences."""
    return bool(PLACEHOLDER_RE.fullmatch((text or "").strip()))


def load_graph():
    with (KG / "codes_graph.pkl").open("rb") as f:
        return pickle.load(f)


def load_api():
    from graph_api import GraphAPI
    return GraphAPI.load(KG)


def law_records() -> list[dict]:
    """data/law_codes.json: one record per law (graph_id, jurabk, slug, download_url, code_file, ...)."""
    return json.loads((DATA / "law_codes.json").read_text(encoding="utf-8"))["codes"]


def corpus_record(rec: dict) -> dict:
    return json.loads((DATA / rec["code_file"]).read_text(encoding="utf-8"))


def gii_xml_path(rec: dict) -> Path:
    """The official XML of a law (a record of law_records()): from the release's snapshot (GII_SNAPSHOT, by slug and
    doknr), else from the older one-file-per-law folder (GII_XML). The path may not exist."""
    folder = GII_SNAPSHOT / "items" / (rec.get("slug") or "")
    if rec.get("slug") and folder.is_dir():
        doknr = (rec.get("gesetze_id") or "").split("::")[-1]
        named = folder / f"{doknr}.xml"
        return named if named.exists() else next(iter(sorted(folder.glob("*.xml"))), named)
    return GII_XML / f"{rec['graph_id']}.xml"


def reference_records() -> dict[str, dict]:
    """The records of the bundesrecht corpus (REFERENCE_CORPUS) by jurabk: the reference Q14 compares our converter with."""
    out = {}
    with REFERENCE_CORPUS.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            out.setdefault(r["jurabk"], r)
    return out


TOKEN_RE = re.compile(r"\w+|§", re.U)


def tokens(text: str) -> Counter:
    """Word tokens (letters/digits) and § signs, case kept; punctuation and spacing ignored."""
    return Counter(TOKEN_RE.findall(text or ""))


def overlap(gold: Counter, test: Counter) -> tuple[int, int, int]:
    """(common, gold total, test total) of two token multisets."""
    return sum((gold & test).values()), sum(gold.values()), sum(test.values())


def norm_space(text: str) -> str:
    return " ".join((text or "").replace("\xa0", " ").split())


def wilson(k: int, n: int, z: float = 1.96) -> list[float]:
    """95% Wilson interval of a proportion k/n, in percent."""
    if n == 0:
        return [0.0, 0.0]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(100 * (c - h), 2), round(100 * (c + h), 2)]


def pct(k: int, n: int, digits: int = 2) -> float:
    return round(100 * k / n, digits) if n else 0.0


def write_result(name: str, result: dict) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {path}")
    return path


def children(g, node: str, rel: str = "contains") -> list[str]:
    """The `contains` children of a node in the order of the law."""
    return [c for c in g.successors(node) if g.edges[node, c]["relation"] == rel]
