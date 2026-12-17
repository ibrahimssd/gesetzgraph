# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Export a built graph as the release files of the dataset (Parquet first; JSONL and Neo4j CSV for other tools).

    python -m gesetz_graph.export                       # data/kg -> data/release/<version>
    python -m gesetz_graph.export --kg DIR --out DIR --version 1.0.0

Writes:
    nodes.parquet           one row per node: id, type, code, parent_id, seq, depth, its texts and its NeuRIS eId
    footnotes.parquet       one row per unit below the law with editorial footnotes (the law's own are in laws)
    cites.parquet           one row per citation edge: source, target and how it was resolved (`rule`)
    laws.parquet            one row per law (Code): abbreviations, titles, footnotes, ELI, sizes, citation counts
    citation_spans.jsonl    every citation found in a text, its character offsets and outcome (from the build, without
                            the version clause (next release), the resolver's note and from_graph)
    gesetzgraph.jsonld.gz   the graph in the ELI ontology (JSON-LD): laws, subdivisions, is_part_of, cites; laws link
                            to their official NeuRIS ELI with owl:sameAs (GesetzGraph's own IDs are urn:gesetzgraph:…)
    decisions/              the court layer (gesetz_graph/decisions.py), if built
    (the 2019 graph, the 2019 -> 2026 changes (gesetz_graph/changes.py), the amendment events
    (preprocess/amendment_events.py) and the dates and versions (the laws' dates and status notes, the version
    clauses of citations and court citations, the dates in the texts: temporal_spans.jsonl) are not part of
    release 1.0.0; they come with the next release)
    snapshot-2019/          the graph of 2019-06-10 in the same format (export.py --kg data/kg-2019 --snapshot 2019-06-10)
    nodes.jsonl.gz, cites.jsonl.gz      the same rows as JSON lines
    neo4j/                  nodes.csv, contains.csv, cites.csv for `neo4j-admin database import`
    sources.json            the official XML the texts were parsed from: every file's SHA-256, and the comparison
                            with QuantLaw's archive of the same day (preprocess/fetch_gii_snapshot.py)
    MANIFEST.json           version, date of the texts, build date, counts per type, SHA-256 of every file

`contains` edges are not a separate table: each node's `parent_id` column is its contains parent, and `seq` orders
the nodes as they appear in the law (reading order), so the tree is rebuilt with a sort and a group-by.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import pickle
from collections import Counter
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
VERSION = "1.0.0"
SNAPSHOT = "2026-12-03"            # the day the official XML was fetched (preprocess/fetch_gii_snapshot.py)
GII_SNAPSHOTS = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "gii-snapshots"

# Node columns, in order (missing attributes are null). The build keeps more attributes per node (label, titel,
# number, repealed, …; see src/gesetz_graph/README.md, "Schema"); the release keeps the texts: a heading (label and
# titel of a Paragraf, Anlage, Textabschnitt or Titel) is the unit's own_text. The law's own fields are in laws.parquet.
NODE_COLUMNS = [
    ("id", pa.string()), ("type", pa.string()), ("code", pa.string()), ("parent_id", pa.string()),
    ("seq", pa.int64()), ("depth", pa.int16()),
    ("text", pa.large_string()), ("own_text", pa.large_string()), ("schluss", pa.string()),
    ("eid", pa.string()),
]
TEXT_ATTRS = ("text", "own_text", "schluss")
HEADED = ("Paragraf", "Anlage", "Textabschnitt", "Titel")      # own_text = the heading line: label + titel
NEXT_RELEASE_SPAN_KEYS = ("version_clause", "version_date")
# The build's `ref` (the reference to the cited unit, in standard form) is `cited_ref` in the release, so it is not
# read as the citing text (`text`) or the citing unit (`source`).
RELEASE_NAMES = {"ref": "cited_ref"}
FOOTNOTE_COLUMNS = [("node_id", pa.string()), ("code", pa.string()), ("fussnoten", pa.string())]
FLAGS = ("absatz_from_graph", "satz_from_graph", "nummer_from_graph", "anlage_from_graph")
CITE_COLUMNS = [
    ("source", pa.string()), ("target", pa.string()), ("source_type", pa.string()), ("target_level", pa.string()),
    ("source_code", pa.string()), ("target_code", pa.string()), ("cross_code", pa.bool_()),
    ("cited_ref", pa.string()), ("rule", pa.string()),
]
LAW_COLUMNS = [
    ("id", pa.string()), ("jurabk", pa.string()), ("amtabk", pa.string()), ("kurztitel", pa.string()),
    ("title", pa.string()), ("url", pa.string()), ("fussnoten", pa.string()),
    ("eli_work", pa.string()), ("eli_expression", pa.string()), ("neuris_name", pa.string()),
    ("paragrafen", pa.int32()), ("textabschnitte", pa.int32()), ("anlagen", pa.int32()), ("nodes", pa.int32()),
    ("cites_out", pa.int32()), ("cites_in", pa.int32()), ("cites_in_from_other_laws", pa.int32()),
]


def rule_of(edge: dict) -> str:
    """How a citation was resolved: 'resolver' (bundesrecht resolved every level), or the level taken from the graph."""
    return next((f for f in FLAGS if edge.get(f)), "resolver")


def node_rows(graph, eids: dict | None = None):
    """Rows of nodes.parquet, in reading order (the order the builder added the nodes). eids: node -> NeuRIS eId."""
    eids = eids or {}
    parent, depth = {}, {"Root": 0}
    for s, t, d in graph.edges(data=True):
        if d["relation"] == "contains":
            parent[t] = s
    for seq, (n, d) in enumerate(graph.nodes(data=True)):
        p = parent.get(n)
        depth[n] = depth[p] + 1 if p in depth else 0
        row = {"id": n, "type": d["type"], "code": d.get("code"), "parent_id": p, "seq": seq, "depth": depth[n]}
        for name in TEXT_ATTRS:
            v = d.get(name)
            row[name] = None if v in ("", None) else str(v)
        if d["type"] in HEADED:
            row["own_text"] = " ".join(str(x).strip() for x in (d.get("label"), d.get("titel")) if x and str(x).strip()) or None
        elif row["own_text"] is None and d["type"] in ("Satz", "Absatz"):
            row["own_text"] = row["text"]
        row["eid"] = eids.get(n)
        yield row


def footnote_rows(graph):
    """Rows of footnotes.parquet: the editorial footnotes of the units below the law (the law's are in laws)."""
    for n, d in graph.nodes(data=True):
        if d["type"] not in ("Root", "Code") and d.get("fussnoten"):
            yield {"node_id": n, "code": d.get("code"), "fussnoten": str(d["fussnoten"])}


def cite_rows(graph):
    for s, t, d in graph.edges(data=True):
        if d["relation"] != "cites":
            continue
        yield {"source": s, "target": t, "source_type": graph.nodes[s]["type"], "target_level": d["target_level"],
               "source_code": graph.nodes[s]["code"], "target_code": graph.nodes[t]["code"],
               "cross_code": bool(d.get("cross_code")), "cited_ref": d.get("ref"), "rule": rule_of(d)}


def law_rows(graph, eli: dict | None = None):
    sizes, out, inc, inc_other = Counter(), Counter(), Counter(), Counter()
    kinds = Counter()
    for n, d in graph.nodes(data=True):
        if d.get("code"):
            sizes[d["code"]] += 1
            kinds[d["code"], d["type"]] += 1
    for s, t, d in graph.edges(data=True):
        if d["relation"] == "cites":
            cs, ct = graph.nodes[s]["code"], graph.nodes[t]["code"]
            out[cs] += 1
            inc[ct] += 1
            inc_other[ct] += cs != ct
    for c in graph.successors("Root"):
        d = graph.nodes[c]
        yield {"id": c, "jurabk": d["jurabk"], "amtabk": d.get("amtabk") or None, "kurztitel": d.get("kurztitel") or None,
               "title": d.get("label"), "url": d.get("url") or None,
               "fussnoten": d.get("fussnoten") or None,
               **{k: (eli or {}).get(c, {}).get(k) for k in ("eli_work", "eli_expression", "neuris_name")},
               "paragrafen": kinds[c, "Paragraf"], "textabschnitte": kinds[c, "Textabschnitt"], "anlagen": kinds[c, "Anlage"],
               "nodes": sizes[c], "cites_out": out[c], "cites_in": inc[c], "cites_in_from_other_laws": inc_other[c]}


def gzip_text(path: Path):
    """A gzip file to write text to, with no time in its header (mtime 0), so the same rows give the same bytes and
    a rebuild can be checked against the SHA-256 in MANIFEST.json (V13)."""
    return io.TextIOWrapper(gzip.GzipFile(path, "wb", mtime=0), encoding="utf-8")


def write_table(rows, columns, path: Path, jsonl: Path | None = None, batch: int = 200_000) -> int:
    """Write rows to Parquet (zstd) in batches, and optionally to gzipped JSON lines; returns the row count."""
    schema = pa.schema(columns)
    writer, buf, n = pq.ParquetWriter(path, schema, compression="zstd"), [], 0
    js = gzip_text(jsonl) if jsonl else None
    for row in rows:
        buf.append(row)
        if js:
            js.write(json.dumps({k: v for k, v in row.items() if v is not None}, ensure_ascii=False) + "\n")
        if len(buf) >= batch:
            writer.write_table(pa.Table.from_pylist(buf, schema=schema))
            n += len(buf)
            buf = []
    if buf:
        writer.write_table(pa.Table.from_pylist(buf, schema=schema))
        n += len(buf)
    writer.close()
    if js:
        js.close()
    return n


def write_neo4j(nodes: Path, cites: Path, folder: Path) -> None:
    """CSV files for `neo4j-admin database import full --nodes=nodes.csv --relationships=contains.csv
    --relationships=cites.csv` (text columns included; node label = type)."""
    folder.mkdir(parents=True, exist_ok=True)
    keep = ["text", "own_text"]
    with (folder / "nodes.csv").open("w", encoding="utf-8", newline="") as fn, \
         (folder / "contains.csv").open("w", encoding="utf-8", newline="") as fc:
        wn, wc = csv.writer(fn), csv.writer(fc)
        wn.writerow(["id:ID", ":LABEL", "code", "seq:long", *keep])
        wc.writerow([":START_ID", ":END_ID", ":TYPE"])
        for batch in pq.ParquetFile(nodes).iter_batches(columns=["id", "type", "code", "parent_id", "seq", *keep]):
            for r in batch.to_pylist():
                wn.writerow([r["id"], r["type"], r["code"] or "", r["seq"],
                             *["" if r[k] is None else r[k] for k in keep]])
                if r["parent_id"]:
                    wc.writerow([r["parent_id"], r["id"], "CONTAINS"])
    with (folder / "cites.csv").open("w", encoding="utf-8", newline="") as fe:
        we = csv.writer(fe)
        cols = ["target_level", "cross_code", "cited_ref", "rule"]
        we.writerow([":START_ID", ":END_ID", ":TYPE", "target_level", "cross_code:boolean", "cited_ref", "rule"])
        for batch in pq.ParquetFile(cites).iter_batches(columns=["source", "target", *cols]):
            for r in batch.to_pylist():
                we.writerow([r["source"], r["target"], "CITES", *["" if r[k] is None else r[k] for k in cols]])


def build_date(kg: Path) -> str:
    """The build time from the report's first lines ("Built 2026-11-23 16:10 by …"); no local paths in the release."""
    import re
    m = re.search(r"Built (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", (kg / "00_REPORT.md").read_text(encoding="utf-8")[:400])
    return m.group(1) if m else ""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------- layers and JSON-LD
ELI_NS, GG_NS = "http://data.europa.eu/eli/ontology#", "urn:gesetzgraph:1.0.0:"
GG_VOCAB = "urn:gesetzgraph:vocab:"                   # GesetzGraph's own properties (gg:eid)
NEURIS_URI = "https://www.ris.bund.de/"           # the base of the FRBR URIs in NeuRIS's own XML (FRBRuri)


def _iri(node: str) -> str:
    from urllib.parse import quote
    return GG_NS + quote(node, safe=":")


def write_jsonld(graph, eli: dict, path: Path, eids: dict | None = None) -> int:
    """gesetzgraph.jsonld.gz: laws as eli:LegalResource, every other node as eli:LegalResourceSubdivision with
    eli:is_part_of its parent and eli:cites its citations (ELI ontology 1.4), and gg:eid, the LegalDocML.de element ID
    NeuRIS gives the unit (in NeuRIS's version of the law, matched by printed label). Streamed; returns the number of
    resources."""
    eids = eids or {}
    parent = {t: s for s, t, d in graph.edges(data=True) if d["relation"] == "contains"}
    cites = {}
    for s, t, d in graph.edges(data=True):
        if d["relation"] == "cites":
            cites.setdefault(s, []).append(t)
    n = 0
    with gzip_text(path) as f:
        f.write('{"@context": {"eli": "%s", "owl": "http://www.w3.org/2002/07/owl#", '
                '"gg": "%s", '
                '"eli:is_part_of": {"@type": "@id"}, "eli:cites": {"@type": "@id"}, "owl:sameAs": {"@type": "@id"}},\n'
                ' "@graph": [\n' % (ELI_NS, GG_VOCAB))
        first = True
        for node, d in graph.nodes(data=True):
            if node == "Root":
                continue
            r = {"@id": _iri(node)}
            if d["type"] == "Code":
                e = eli.get(node, {})
                r.update({"@type": "eli:LegalResource", "eli:id_local": d.get("jurabk"), "eli:title": d.get("label"),
                          "eli:title_short": d.get("amtabk") or None,
                          "owl:sameAs": NEURIS_URI + e["eli_work"] if e.get("eli_work") else None})
            else:
                r.update({"@type": "eli:LegalResourceSubdivision", "eli:id_local": node,
                          "eli:is_part_of": _iri(parent[node]) if parent.get(node) not in (None, "Root") else None,
                          "gg:eid": eids.get(node)})
            if node in cites:
                r["eli:cites"] = [_iri(t) for t in cites[node]]
            f.write(("" if first else ",\n") + json.dumps({k: v for k, v in r.items() if v is not None},
                                                         ensure_ascii=False))
            first, n = False, n + 1
        f.write("\n]}\n")
    return n


def copy_layers(graph, out: Path) -> dict:
    """The court layer into the release, if built. A layer file with an ID column gets `in_release` (the node exists in
    this release); the next release's 2019 -> 2026 changes use it, since their IDs can differ."""
    import pyarrow.compute as pc
    ids = pa.array(sorted(graph.nodes))
    counts = {}
    # (file, ID column for `in_release`, columns not in this release: versions and dates come with the next release;
    # the comparison with Open Legal Data's own markers is reported as numbers in the card, not as columns)
    layers = {"decisions": [("decisions.parquet", None, ("n_open_legal_data_markers",)),
                            ("decision_cites.parquet", None, ("a_F", "version_clause", "version_date",
                                                               "law_amended_since", "found_by",
                                                               "law_from_open_legal_data"))]}
    for folder, files in layers.items():
        src = DATA / folder
        if not src.exists():
            continue
        (out / folder).mkdir(parents=True, exist_ok=True)
        for name, id_col, later in files:
            t = pq.read_table(src / name)
            t = t.drop_columns([c for c in later if c in t.column_names])
            t = t.rename_columns([RELEASE_NAMES.get(c, c) for c in t.column_names])
            if id_col:
                t = t.append_column("in_release", pc.fill_null(pc.is_in(t[id_col], value_set=ids), False))
            pq.write_table(t, out / folder / name, compression="zstd")
            counts[f"{folder}/{name}"] = t.num_rows
    unlinked = DATA / "decisions" / "decision_unlinked.jsonl"
    if unlinked.exists():
        with unlinked.open(encoding="utf-8") as fi, \
                gzip_text(out / "decisions" / "decision_unlinked.jsonl.gz") as fo:
            for line in fi:
                r = json.loads(line)
                r.pop("found_by", None)                     # the comparison with Open Legal Data: card numbers
                fo.write(json.dumps({RELEASE_NAMES.get(k, k): v for k, v in r.items()}, ensure_ascii=False) + "\n")
    return counts


def load_eli() -> tuple[dict, dict]:
    """(law -> {eli_work, eli_expression, neuris_name}, node -> eId) from data/eli/, if gesetz_graph.eli ran."""
    laws, eids = {}, {}
    if (DATA / "eli" / "laws_eli.parquet").exists():
        for r in pq.read_table(DATA / "eli" / "laws_eli.parquet").to_pylist():
            laws[r["law"]] = r
        eids = dict(zip(*pq.read_table(DATA / "eli" / "node_eids.parquet").to_pydict().values()))
    return laws, eids


def copy_sources(path: Path, out: Path) -> dict:
    """Copy the fetch record of the official XML (fetch_gii_snapshot.py: every file's SHA-256, and the comparison
    with QuantLaw's archive of the same day) into the release; return its summary for the MANIFEST."""
    if not path.exists():
        return {}
    src = json.loads(path.read_text(encoding="utf-8"))
    (out / "sources.json").write_text(json.dumps(src, ensure_ascii=False, indent=1), encoding="utf-8")
    q = src.get("quantlaw") or {}
    return {"source": src["source"], "fetched": [src["started"], src["finished"]], "xml_files": src["files"],
            "failed": len(src.get("failed") or {}), "toc_sha256": src["toc_sha256"],
            **({"quantlaw": {k: q[k] for k in ("repository", "tag", "commit", "identical", "different", "only_here",
                                                 "only_in_tag")}} if q else {})}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg", type=Path, default=DATA / "kg")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--version", default=VERSION)
    ap.add_argument("--no-neo4j", action="store_true")
    ap.add_argument("--snapshot", default=SNAPSHOT, help="the date of the consolidated texts (2019-06-10 for kg-2019)")
    ap.add_argument("--sources", type=Path, default=None,
                    help="sources.json of the official XML the texts were parsed from (default: "
                         "$BGKG_TEMP/gii-snapshots/<snapshot>/sources.json, if it exists)")
    ap.add_argument("--no-layers", action="store_true", help="no ELI, JSON-LD, court layer, changes (e.g. for 2019)")
    args = ap.parse_args()
    out = args.out or DATA / "release" / args.version
    out.mkdir(parents=True, exist_ok=True)
    with (args.kg / "codes_graph.pkl").open("rb") as f:
        graph = pickle.load(f)

    eli, eids = ({}, {}) if args.no_layers else load_eli()
    counts = {
        "nodes": write_table(node_rows(graph, eids), NODE_COLUMNS, out / "nodes.parquet", out / "nodes.jsonl.gz"),
        "footnotes": write_table(footnote_rows(graph), FOOTNOTE_COLUMNS, out / "footnotes.parquet"),
        "cites": write_table(cite_rows(graph), CITE_COLUMNS, out / "cites.parquet", out / "cites.jsonl.gz"),
        "laws": write_table(law_rows(graph, eli), LAW_COLUMNS, out / "laws.parquet"),
    }
    with (args.kg / "citation_spans.jsonl").open(encoding="utf-8") as fi, \
         (out / "citation_spans.jsonl").open("w", encoding="utf-8") as fo:
        for line in fi:                     # the version clause comes with the next release
            span = json.loads(line)
            for k in NEXT_RELEASE_SPAN_KEYS:
                span.pop(k, None)
            for ref in span.get("refs", []):        # the build only: the resolver's note and `from_graph` (the
                ref.pop("note", None)                 # edge's `rule` in cites says it); `outcome` keeps the reason
                ref.pop("from_graph", None)
            span["refs"] = [{RELEASE_NAMES.get(k, k): v for k, v in r.items()} for r in span.get("refs", [])]
            fo.write(json.dumps(span, ensure_ascii=False) + "\n")
    (out / "temporal_spans.jsonl").unlink(missing_ok=True)      # next release (dates in the texts)
    counts["anlage_text_gii_xml"] = sum(1 for _, d in graph.nodes(data=True)
                                        if d["type"] == "Anlage" and d.get("text_source") == "gii_xml")
    # legal definitions stay in the build (data/kg/definitions.jsonl): an ICAIL study compares them with LLMs
    (out / "definitions.parquet").unlink(missing_ok=True)
    if not args.no_neo4j:
        write_neo4j(out / "nodes.parquet", out / "cites.parquet", out / "neo4j")
    if not args.no_layers:
        counts["jsonld_resources"] = write_jsonld(graph, eli, out / "gesetzgraph.jsonld.gz", eids)
        counts["laws_with_eli"], counts["nodes_with_eid"] = len(eli), len(eids)
        counts.update(copy_layers(graph, out))

    texts = copy_sources(args.sources or GII_SNAPSHOTS / args.snapshot / "sources.json", out)
    types = Counter(d["type"] for _, d in graph.nodes(data=True))
    rules = Counter(rule_of(d) for _, _, d in graph.edges(data=True) if d["relation"] == "cites")
    files = sorted(p for p in out.rglob("*") if p.is_file() and p.name != "MANIFEST.json"
                   and "snapshot-2019" not in p.relative_to(out).parts)
    manifest = {
        "name": "GesetzGraph", "version": args.version, "exported": date.today().isoformat(),
        "texts_of": args.snapshot, "built": build_date(args.kg), **({"texts": texts} if texts else {}),
        "counts": {**counts, "node_types": dict(types), "cite_rules": dict(rules),
                   "sources": dict(Counter(d.get("source") for _, d in graph.nodes(data=True) if d["type"] == "Code"))},
        "files": {str(p.relative_to(out)): {"bytes": p.stat().st_size, "sha256": sha256(p)} for p in files},
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in manifest.items() if k != "files"}, ensure_ascii=False, indent=1))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
