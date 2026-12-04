# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""What changed between two snapshots of the graph (2019-06-10 -> 2026-05-01): changes.parquet and eval/evolution_study.py.

    python -m gesetz_graph.changes OLD_KG NEW_KG [--out DIR]
        OLD_KG, NEW_KG: folders with codes_graph.pkl (e.g. data/kg-2019 and data/kg)
    -> DIR (default $BGKG_DATA/changes/): changes.parquet, edges_changed.parquet, REPORT.json

Laws are aligned by their document number (BJNR…, from the gesetze-im-internet URL), because an abbreviation can change
between snapshots; a law without a match in the other snapshot is `added` or `removed` as a whole. Within a law,
units are aligned by their path below the law (`§ 2::Abs 3a::Satz 1`), at three levels: Paragraf (and Textabschnitt,
Anlage), Absatz and Satz. Each unit gets one status, from its text with spaces normalised:

    unchanged   the same text in both snapshots
    changed     present in both, different text (`similarity`: share of words kept, 0-1)
    added       only in the new snapshot          removed   only in the old one
    moved       removed, but the exact same text is a new unit of the same law at the same level (`moved_to`);
                renumbering ("§ 5a becomes § 6") with any change in the text stays removed + added

For each changed or removed Paragraf: the citations into it (or its parts) in the new snapshot, from how many laws -
the provisions a change may affect (amendment impact). Edges are compared as (source path, target path) pairs.
Nothing is inferred about versions between the two snapshots.
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
LEVELS = {"Paragraf": "unit", "Textabschnitt": "unit", "Anlage": "unit", "Absatz": "Absatz", "Satz": "Satz"}
BJNR_RE = re.compile(r"(BJNR\w{9}|BJNE\w+)")


def _norm(text: str | None) -> str:
    return " ".join((text or "").split())


def similarity(a: str, b: str) -> float:
    """Share of the words of the longer text that the other keeps (bag of words, 0-1)."""
    ca, cb = Counter(a.split()), Counter(b.split())
    n = max(sum(ca.values()), sum(cb.values()))
    return round(sum((ca & cb).values()) / n, 4) if n else 1.0


def load(kg: Path):
    with (kg / "codes_graph.pkl").open("rb") as f:
        return pickle.load(f)


def law_keys(g) -> dict[str, str]:
    """Code node -> its document number (BJNR…) or, if the URL has none, its jurabk."""
    out = {}
    for c in g.successors("Root"):
        d = g.nodes[c]
        m = BJNR_RE.search(d.get("url") or "")
        out[c] = m.group(1) if m else f"jurabk:{d.get('jurabk')}"
    return out


def units(g) -> dict[tuple[str, str], dict]:
    """(law key, path below the law) -> {"id", "level", "text"} for every Paragraf/Textabschnitt/Anlage, Absatz, Satz.
    A Paragraf's text is the text of its Absätze (it has none of its own)."""
    keys = law_keys(g)
    out, para_text = {}, defaultdict(list)
    for n, d in g.nodes(data=True):
        level = LEVELS.get(d.get("type"))
        if not level or not d.get("code") or d["code"] not in keys:
            continue
        path = "::".join(p for p in n.split("::")[1:] if not p.startswith("Titel"))
        out[(keys[d["code"]], path)] = {"id": n, "level": level, "text": _norm(d.get("text"))}
        if d["type"] == "Absatz":
            para_text[(keys[d["code"]], path.split("::Abs")[0])].append(_norm(d.get("text")))
    for k, texts in para_text.items():
        if k in out and not out[k]["text"]:
            out[k]["text"] = " ".join(texts)
    return out


def cites_into(g) -> dict[str, tuple[int, set]]:
    """Paragraf/Textabschnitt/Anlage id -> (citations into it or its parts, the laws they come from)."""
    unit_of = {}
    for n, d in g.nodes(data=True):
        if d.get("type") in ("Paragraf", "Textabschnitt", "Anlage"):
            unit_of[n] = n
    count, laws = Counter(), defaultdict(set)
    for s, t, d in g.edges(data=True):
        if d.get("relation") != "cites":
            continue
        u, p = None, t
        parts = t.split("::")
        for i in range(len(parts), 1, -1):                # the nearest Paragraf above the target
            cand = "::".join(parts[:i])
            if cand in unit_of:
                u = cand
                break
        if u:
            count[u] += 1
            laws[u].add(g.nodes[s]["code"])
    return {u: (count[u], laws[u]) for u in count}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("old_kg", type=Path)
    ap.add_argument("new_kg", type=Path)
    ap.add_argument("--out", type=Path, default=DATA / "changes")
    args = ap.parse_args()
    t0 = time.time()
    g_old, g_new = load(args.old_kg), load(args.new_kg)
    u_old, u_new = units(g_old), units(g_new)
    laws_old, laws_new = set(law_keys(g_old).values()), set(law_keys(g_new).values())

    rows = []
    added_text = defaultdict(dict)                         # (law, level) -> text -> new path (for `moved`)
    for k, v in u_new.items():
        if k not in u_old and v["text"]:
            added_text[(k[0], v["level"])].setdefault(v["text"], k[1])
    moved_targets = set()
    for k in sorted(set(u_old) | set(u_new)):
        o, n = u_old.get(k), u_new.get(k)
        row = {"law": k[0], "path": k[1], "level": (n or o)["level"], "id_old": o["id"] if o else None,
               "id_new": n["id"] if n else None, "status": None, "similarity": None, "moved_to": None}
        if o and n:
            row["status"] = "unchanged" if o["text"] == n["text"] else "changed"
            row["similarity"] = 1.0 if row["status"] == "unchanged" else similarity(o["text"], n["text"])
        elif o:
            to = added_text.get((k[0], o["level"]), {}).get(o["text"]) if o["text"] else None
            if to and k[0] in laws_new:
                row["status"], row["moved_to"] = "moved", u_new[(k[0], to)]["id"]
                moved_targets.add((k[0], to))
            else:
                row["status"] = "removed" if k[0] in laws_new else "removed_with_law"
        else:
            row["status"] = "added" if k[0] in laws_old else "added_with_law"
        rows.append(row)
    for r in rows:                                         # the new end of a move is not "added"
        if r["status"] == "added" and (r["law"], r["path"]) in moved_targets:
            r["status"] = "moved_here"

    # amendment impact: citations (2026) into each changed / removed unit
    into = cites_into(g_new)
    for r in rows:
        r["cited_by_new"] = r["cited_by_laws_new"] = None
        if r["level"] == "unit" and r["status"] in ("changed", "unchanged") and r["id_new"] in into:
            r["cited_by_new"], laws = into[r["id_new"]]
            r["cited_by_laws_new"] = len(laws)

    # edges as (law key + path) pairs
    def edge_keys(g):
        keys = law_keys(g)
        def k(n):
            c = g.nodes[n].get("code")
            return (keys.get(c), "::".join(p for p in n.split("::")[1:] if not p.startswith("Titel")))
        return {(k(s), k(t)) for s, t, d in g.edges(data=True) if d.get("relation") == "cites"}
    e_old, e_new = edge_keys(g_old), edge_keys(g_new)
    cross = lambda es: sum(1 for (a, b) in es if a[0] != b[0])

    args.out.mkdir(parents=True, exist_ok=True)
    cols = [("law", pa.string()), ("path", pa.string()), ("level", pa.string()), ("id_old", pa.string()),
            ("id_new", pa.string()), ("status", pa.string()), ("similarity", pa.float32()), ("moved_to", pa.string()),
            ("cited_by_new", pa.int32()), ("cited_by_laws_new", pa.int32())]
    pq.write_table(pa.Table.from_pylist(rows, schema=pa.schema(cols)), args.out / "changes.parquet", compression="zstd")
    ech = [{"source": f"{a[0]}::{a[1]}", "target": f"{b[0]}::{b[1]}", "change": c}
           for c, es in (("added", e_new - e_old), ("removed", e_old - e_new)) for a, b in sorted(es)]
    pq.write_table(pa.Table.from_pylist(ech), args.out / "edges_changed.parquet", compression="zstd")

    status = defaultdict(Counter)
    for r in rows:
        status[r["level"]][r["status"]] += 1
    changed_units = [r for r in rows if r["level"] == "unit" and r["status"] == "changed"]
    impact = sorted((r["cited_by_new"] or 0 for r in changed_units), reverse=True)
    by_law = Counter(r["law"] for r in changed_units)
    report = {
        "seconds": round(time.time() - t0),
        "laws": {"old": len(laws_old), "new": len(laws_new), "both": len(laws_old & laws_new),
                 "only_old": len(laws_old - laws_new), "only_new": len(laws_new - laws_old)},
        "units_by_level_and_status": {k: dict(v.most_common()) for k, v in status.items()},
        "edges": {"old": len(e_old), "new": len(e_new), "both": len(e_old & e_new), "added": len(e_new - e_old),
                  "removed": len(e_old - e_new), "cross_law_old": cross(e_old), "cross_law_new": cross(e_new)},
        "changed_paragrafen_cited": sum(1 for x in impact if x), "changed_paragrafen": len(impact),
        "citations_into_changed_paragrafen": sum(impact),
        "most_changed_laws": by_law.most_common(20),
    }
    (args.out / "REPORT.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
