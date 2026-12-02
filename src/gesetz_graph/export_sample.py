# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Cut a small sample out of the release files: a few complete laws, in the same format as the full release.

    python -m gesetz_graph.export_sample                     # data/release/1.0.0 -> data/release/1.0.0-sample (+ .zip)
    python -m gesetz_graph.export_sample --laws STVO2013 GG --out DIR

The sample has the same files and columns as the release (export.py), so the `gesetzgraph` loader, pandas and the
Neo4j import work on it unchanged:

- every node of the chosen laws ("full" laws);
- every citation edge that starts or ends in a full law;
- the other end of those edges in other laws, with its ancestors up to the law, so that every edge resolves and
  every node has its parent ("context" laws: only these nodes, not the whole law);
- the footnotes of the sample's units, and the citation spans found in the full laws;
- laws.parquet: one row per full or context law, with an added column `sample` = "full" | "context". Its counts
  (nodes, cites_out, …) are those of the full release.

The default laws show every kind of unit and both sources: road traffic law (StVO, StVG, FeV, FZV, StVZO, BKatV,
OWiG, closely linked to each other), the Grundgesetz (Art. units), UWG (an Anhang), BPolG (published after the corpus
snapshot, built from GII XML) and its predecessor BGSG 1994, and two documents with text sections (Textabschnitt).
"""
from __future__ import annotations

import argparse
import json
import shutil
import zipfile
from collections import Counter
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from gesetz_graph.export import (CITE_COLUMNS, DATA, FOOTNOTE_COLUMNS, LAW_COLUMNS, NODE_COLUMNS, VERSION, sha256,
                                 write_neo4j, write_table)

DEFAULT_LAWS = ["STVO2013", "STVG", "FEV2010", "FZV2023", "STVZO2012", "BKATV2013", "OWIG1968",
                "GG", "UWG2004", "BPOLG", "BGSG1994", "BEGSCHLG", "AARKZUSTANO"]
LOADER = Path(__file__).resolve().parents[2] / "gesetzgraph" / "__init__.py"

README = """# GesetzGraph {version}: sample

A small cut of the GesetzGraph release, for a first look. Same files and columns as the full release
({full_nodes:,} nodes, {full_cites:,} citation edges, {full_laws:,} laws); `DATASET_CARD.md` describes every field.

**Full laws** (every node, every citation from or to them): {full_list}.
**Context**: nodes of {n_context} other laws that these laws cite or are cited by, with their ancestors, so that
every edge resolves. Context laws are not complete (`laws.parquet`, column `sample` = "context").

| | Sample | Full release |
|---|---|---|
| Nodes | {nodes:,} ({nodes_full:,} in full laws) | {full_nodes:,} |
| Citation edges | {cites:,} ({cross:,} between laws) | {full_cites:,} |
| Laws | {n_full} full + {n_context} context | {full_laws:,} |

Counts in `laws.parquet` (nodes, cites_out, cites_in, …) are those of the full release.

## Files
- `nodes.parquet`, `cites.parquet`, `laws.parquet` (also `nodes.jsonl.gz`, `cites.jsonl.gz`)
- `footnotes.parquet`: the editorial footnotes of the sample's units below the law
- `citation_spans.jsonl`: every citation found in the full laws, with character offsets and its outcome
  (linked, or the reason it was not linked)
- `neo4j/`: CSV files for `neo4j-admin database import full --nodes=neo4j/nodes.csv
  --relationships=neo4j/contains.csv --relationships=neo4j/cites.csv`
- `gesetzgraph/`: the loader (needs pandas and pyarrow), `example.py`: a short tour
- `MANIFEST.json`: counts and SHA-256 of every file

## Quick start
```bash
pip install pandas pyarrow
python example.py
```
```python
import gesetzgraph as gg
kg = gg.load(".")
kg.lookup("§ 2 Abs. 3a Satz 2 Nr. 5 StVO")       # citation string -> node
kg.cites("STVO2013::§ 2::Abs 3a::Satz 2::Nr 5")   # what it cites (here § 36 Abs. 4 StVZO)
kg.cited_by("STVG::§ 24", within=True)    # what cites § 24 StVG or any part of it
```

Licence: ODbL v1.0 (data, derived from the `bundesrecht` corpus, ODbL), Apache-2.0 (loader). Not legal advice; the
law as of the corpus snapshot ({snapshot}), not current law. Not yet public: please do not redistribute.
"""

EXAMPLE = '''"""A short tour of the GesetzGraph sample: run `python example.py` in this folder."""
import gesetzgraph as gg

kg = gg.load(".")
print(len(kg.nodes), "nodes,", len(kg.cites_df), "citation edges")

hit = kg.lookup("§ 2 Abs. 3a Satz 2 Nr. 5 StVO")
print("\\nlookup:", hit)
print(kg.node(hit["node"])["text"])

print("\\nwhat it cites, and the cited text:")
for _, e in kg.cites(hit["node"]).iterrows():
    print(f"  {e['cited_ref']:<28} -> {e['target']}  ({e['rule']})")
    print("     ", kg.node(e["target"])["text"][:160])

print("\\nwhat cites § 24 StVG (or any part of it), first 10:")
print(kg.cited_by("STVG::§ 24", within=True)[["source", "cited_ref"]].head(10).to_string(index=False))

print("\\nprovisions reached from § 49 Abs. 1 StVO in at most 2 citation steps:", len(kg.closure("STVO2013::§ 49::Abs 1", hops=2)))
print("BPolG (published after the corpus snapshot):", kg.law("BPolG"))
'''


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--release", type=Path, default=DATA / "release" / VERSION)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--laws", nargs="+", default=DEFAULT_LAWS, help="graph IDs of the full laws")
    ap.add_argument("--no-zip", action="store_true")
    args = ap.parse_args()
    rel, out = args.release, args.out or args.release.parent / f"{args.release.name}-sample"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    laws = pq.read_table(rel / "laws.parquet")
    unknown = set(args.laws) - set(laws["id"].to_pylist())
    if unknown:
        raise SystemExit(f"not in the release: {sorted(unknown)}")
    full = set(args.laws)

    cites = pq.read_table(rel / "cites.parquet")
    keep = pc.or_(pc.is_in(cites["source_code"], pa.array(sorted(full))),
                  pc.is_in(cites["target_code"], pa.array(sorted(full))))
    cites = cites.filter(keep)

    nodes = pq.read_table(rel / "nodes.parquet")
    parent = dict(zip(nodes["id"].to_pylist(), nodes["parent_id"].to_pylist()))
    wanted = set(pc.filter(nodes["id"], pc.is_in(nodes["code"], pa.array(sorted(full)))).to_pylist())
    for end in ("source", "target"):                       # the other end of each edge, with its ancestors
        for nid in cites[end].to_pylist():
            while nid is not None and nid not in wanted:
                wanted.add(nid)
                nid = parent.get(nid)
    nodes = nodes.filter(pc.is_in(nodes["id"], pa.array(sorted(wanted)))).sort_by("seq")
    codes = set(c for c in nodes["code"].to_pylist() if c)
    missing = [n for n, p in zip(nodes["id"].to_pylist(), nodes["parent_id"].to_pylist()) if p and p not in wanted]
    dangling = [e for e in cites["source"].to_pylist() + cites["target"].to_pylist() if e not in wanted]
    assert not missing and not dangling, (missing[:5], dangling[:5])

    laws = laws.filter(pc.is_in(laws["id"], pa.array(sorted(codes))))
    laws = laws.append_column("sample", pa.array(["full" if i in full else "context" for i in laws["id"].to_pylist()]))

    counts = {
        "nodes": write_table(nodes.to_pylist(), NODE_COLUMNS, out / "nodes.parquet", out / "nodes.jsonl.gz"),
        "cites": write_table(cites.to_pylist(), CITE_COLUMNS, out / "cites.parquet", out / "cites.jsonl.gz"),
        "laws": write_table(laws.to_pylist(), [*LAW_COLUMNS, ("sample", pa.string())], out / "laws.parquet"),
    }
    footnotes = pq.read_table(rel / "footnotes.parquet")
    footnotes = footnotes.filter(pc.is_in(footnotes["node_id"], pa.array(sorted(wanted))))
    counts["footnotes"] = write_table(footnotes.to_pylist(), FOOTNOTE_COLUMNS, out / "footnotes.parquet")
    with (rel / "citation_spans.jsonl").open(encoding="utf-8") as fi, \
         (out / "citation_spans.jsonl").open("w", encoding="utf-8") as fo:
        for line in fi:
            if json.loads(line)["node"].split("::")[0] in full:
                fo.write(line)
    write_neo4j(out / "nodes.parquet", out / "cites.parquet", out / "neo4j")
    (out / "gesetzgraph").mkdir()
    shutil.copyfile(LOADER, out / "gesetzgraph" / "__init__.py")
    (out / "example.py").write_text(EXAMPLE, encoding="utf-8")
    shutil.copyfile(rel / "README.md", out / "DATASET_CARD.md")

    full_manifest = json.loads((rel / "MANIFEST.json").read_text(encoding="utf-8"))
    fc = full_manifest["counts"]
    titles = dict(zip(laws["id"].to_pylist(), laws["jurabk"].to_pylist()))
    nodes_full = sum(1 for c in nodes["code"].to_pylist() if c in full)
    (out / "README.md").write_text(README.format(
        version=full_manifest["version"], snapshot=full_manifest["corpus_snapshot"],
        full_nodes=fc["nodes"], full_cites=fc["cites"], full_laws=fc["laws"],
        full_list=", ".join(titles[c] for c in args.laws), n_full=len(full), n_context=len(codes - full),
        nodes=counts["nodes"], nodes_full=nodes_full, cites=counts["cites"],
        cross=int(pc.sum(cites["cross_code"]).as_py()),
    ), encoding="utf-8")

    files = sorted(p for p in out.rglob("*") if p.is_file())
    manifest = {
        "name": "GesetzGraph (sample)", "version": full_manifest["version"], "exported": date.today().isoformat(),
        "corpus_snapshot": full_manifest["corpus_snapshot"], "built": full_manifest["built"],
        "full_laws": args.laws, "context_laws": len(codes - full),
        "counts": {**counts, "node_types": dict(Counter(nodes["type"].to_pylist())),
                   "cite_rules": dict(Counter(cites["rule"].to_pylist()))},
        "files": {str(p.relative_to(out)): {"bytes": p.stat().st_size, "sha256": sha256(p)} for p in files},
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in manifest.items() if k != "files"}, ensure_ascii=False, indent=1))

    if not args.no_zip:
        zpath = out.parent / f"gesetzgraph-{out.name}.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(out.rglob("*")):
                if p.is_file():
                    z.write(p, Path(out.name) / p.relative_to(out))
        print(f"-> {out}\n-> {zpath} ({zpath.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
