# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""The court layer: the citations of court decisions (Open Legal Data) linked to graph nodes, below the §.

    python -m gesetz_graph.decisions DUMP_DIR [--out DIR] [--workers 48] [--limit N]
        DUMP_DIR: the Parquet files of openlegaldata/court-decisions-germany (dump-20260520)
    -> DIR (default $BGKG_DATA/decisions/): decisions.parquet, decision_cites.parquet, decision_unlinked.jsonl,
       REPORT.md

Open Legal Data (OLD) keeps, per decision, the full text (`markdown_content`) and its own citation markers
(`reference_markers`: offsets, the text as written, and a law book + § only). Its links stop at the §, although most
citations name an Absatz, Satz or Nummer ("§ 73 Abs. 1 Satz 1 AsylG"). This module links them to the nodes the
citation names, with the build's own resolution (link_text.TextLinker), from two sources per decision:

    ours             our finder on the full text (every citation it finds, also those OLD missed)
    open_legal_data  OLD's markers, resolved by us. A marker without a law name ("§ 5 der Verordnung") is retried
                     with the law OLD assigned to it (`law_from_open_legal_data`)
    both             a citation found by both (overlapping offsets)

Court spellings are read first, keeping every offset in OLD's text: non-breaking spaces, Roman Absatz numbers
("§ 434 I 2 BGB" -> "§ 434 Abs. 1 Satz 2 BGB") and Halbsatz ("Satz 1 2. Halbsatz" is cited down to the Satz).

Flags on each linked reference:
    a_F               the court cites an earlier version ("a.F.", "alte Fassung")
    version_clause    "in der bis zum … geltenden Fassung" etc. right after the citation (dates.py)
    law_amended_since the cited law was amended after the decision (`last_amended` of the law): the cited unit may
                      have read differently when the court applied it. It says nothing about the unit itself; the
                      amendment events (amendments.parquet) tell whether that unit changed
The graph's text is one snapshot (release 1.0.0: 3 Dec 2026); the flags say where it may differ from the text the
court applied.
"""
from __future__ import annotations

import argparse
import glob
import json
import multiprocessing as mp
import os
import re
import time
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .dates import version_clause_after

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
NBSP = str.maketrans({"\xa0": " ", " ": " ", " ": " ", " ": " "})
ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
# Same length (padded with spaces): Halbsatz and alternatives are cited down to the Satz/Nummer; "i. V. m." closed up.
HALBSATZ_RE = re.compile(r"(?:,\s*)?(?:\b\d\.\s*(?:Halbs(?:atz|\.)|HS\b|Hs\.)|\bHalbs(?:atz|\.)\s*\d\b|\bHs\.\s*\d\b|"
                         r"\bHS\s*\d\b|\b(?:erster|zweiter|dritter|letzter)\s+Halbsatz)")
ALT_RE = re.compile(r"(?:,\s*)?(?:\b\d\.\s*(?:Alt\.|Alternative|Var\.|Variante)|\b(?:Alt\.|Alternative|Var\.|Variante)\s*\d\b|"
                    r"\b(?:erste|zweite|dritte|vierte|letzte)\s+(?:Alternative|Variante))")
# "i.V.m." (in Verbindung mit) between two parts of one citation is read as "und": the finder's list rule then gives
# each part its own reference ("§ 4 Abs. 1 i.V.m. Abs. 3 UmwRG" -> § 4 Abs. 1 and § 4 Abs. 3 UmwRG); "bzw." as "oder".
IVM_RE = re.compile(r"\bi\.\s*V\.\s*m\.|\biVm\b|\bi\.V\.m\b")
BZW_RE = re.compile(r"\bbzw\.")
# The social courts write abbreviations without a full stop ("§ 160 Abs 2 Nr 3 SGG"): "Abs 2" -> "Abs.2" (same length).
NO_DOT_RE = re.compile(r"\b(Abs|Nr|Buchst|Art)\s(?=\d)")
# Changed length (position map), each only right after a § / Art. / Absatz number:
#   "§ 434 I 2" -> "§ 434 Abs. 1 Satz 2"   "Abs. 4 S. 3" -> "Abs. 4 Satz 3"   "§§ 91-93" -> "§§ 91 bis 93"   "§ 153 a" -> "§ 153a"
COURT_RE = re.compile(
    r"(?P<roman_head>(?:§§?|Art\.|Artikel)\s*\d+[a-z]?)\s+(?P<roman>VIII|VII|VI|IV|IX|III|II|I|V|X)\b"
    r"(?:\s+(?P<roman_satz>\d{1,2})\b(?![.,]\d))?"
    r"|(?<=,\s)(?P<list_num>\d+[a-z]?)\s+(?P<list_roman>VIII|VII|VI|IV|IX|III|II|I|V|X)\b"
    r"|(?P<s_sp>\s)S\.?\s?(?P<s_num>\d{1,2})\b"
    r"|(?P<range_a>\d+[a-z]?)\s*[-–]\s*(?P<range_b>\d+[a-z]?)\b"
    r"|(?<=\d)\s(?P<letter>[a-z])\b(?![.)])"
    r"|(?<=\d)(?P<u_sp>\s+)u\.(?=\s+(?:\d|Abs|Satz|Nr|S\.))"
    r"|(?<=[\w)\]])(?P<ln_sp>\s+(?:(?:des|der|dem)\s+)?)(?P<lawname>(?:[A-ZÄÖÜ][\wäöüß-]*(?:gesetz|gesetzbuch|ordnung)|[A-ZÄÖÜ][a-zäöüß]+e[sn]?"
    r"\s+(?:Gesetzbuch|Gesetz)|(?:[A-ZÄÖÜ][\wäöüß-]*\s+)[A-ZÄÖÜ][\wäöüß-]*(?:gesetz|gesetzbuch|ordnung))(?:es|s)?)\b(?:\s*(?:\(\s*(?P<ln_a1>[A-ZÄÖÜ][\wÄÖÜäöü]*)\s*\)|\[\s*(?P<ln_a2>[A-ZÄÖÜ][\wÄÖÜäöü]*)\s*\]"
    r"|[–-]{1,2}\s*(?P<ln_a3>[A-ZÄÖÜ][\wÄÖÜäöü]*)(?:\s*[–-]{1,2}(?=\s))?))?")
# A law named in full, in the nominative, right after a citation ("§ 153 Abs. 4 Sozialgerichtsgesetz [SGG]", "§ 362
# Bürgerliches Gesetzbuch – BGB"): statutes write "des …gesetzes", which the finder reads; courts often do not.
_GROUP_BEFORE = re.compile(r"(?:§§?|Art\.)\s*\d+[a-z]?[^;:§\n]{0,60}$")
A_F_RE = re.compile(r"^\s*(?:\(\s*)?(?:a\.\s?F\.|aF\b|alter\s+Fassung|alte\s+Fassung)")   # "§ 5 a.F.": an older wording
_CITE_BEFORE = re.compile(r"(?:§§?|Art\.|Artikel|Abs\.|Absatz|Satz|S\.)\s*\d+[a-z]?\s*,?$")
_PARA_BEFORE = re.compile(r"(?:§§?|Abs\.|Absatz)\s*\d+$")


def _court_repl(text: str, m: re.Match, names: dict | None = None) -> str | None:
    """The reading of one COURT_RE match, or None if its context is not a citation. names: law name index
    (citations.law_name_index), for laws named in full."""
    before = text[max(0, m.start() - 30):m.start()]
    if m.group("lawname"):
        if not _GROUP_BEFORE.search(text[max(0, m.start() - 80):m.start()]):
            return None
        from .citations import _lookup_name
        abbr = (_lookup_name(m.group("lawname"), names or {}) or m.group("ln_a1") or m.group("ln_a2")
                or m.group("ln_a3"))
        return f" {abbr}" if abbr else None
    if m.group("u_sp") is not None:
        return " und"
    if m.group("roman"):
        return f"{m.group('roman_head')} Abs. {ROMAN[m.group('roman')]}" + (
            f" Satz {m.group('roman_satz')}" if m.group("roman_satz") else "")
    if m.group("list_roman"):                       # "§§ 9 III, 10 I AVAG": a Roman Absatz in a § list
        return (f"{m.group('list_num')} Abs. {ROMAN[m.group('list_roman')]}" if re.search(r"§§", before) else None)
    if m.group("s_num"):
        return f" Satz {m.group('s_num')}" if _CITE_BEFORE.search(before) else None
    if m.group("range_a"):
        return f"{m.group('range_a')} bis {m.group('range_b')}" if re.search(r"§§\s*$", before) else None
    if m.group("letter"):
        return m.group("letter") if _PARA_BEFORE.search(text[max(0, m.start() - 30):m.start()]) else None
    return None


# ------------------------------------------------------------------------------------------- court spellings
def normalise_court_text(text: str, names: dict | None = None) -> tuple[str, list[int], list[int]]:
    """(text in the form the finder reads, start map, end map): norm[i] comes from text[start[i]:end[i]].

    >>> t, s, e = normalise_court_text("nach § 434 I 2 Nr. 2 BGB")
    >>> t
    'nach § 434 Abs. 1 Satz 2 Nr. 2 BGB'
    >>> s[5], e[len(t) - 1]          # a span over the whole citation maps back to the original offsets
    (5, 24)
    >>> normalise_court_text("§ 182 Abs. 4 S. 3, S. 2 GWB; §§ 91-93 SGB VIII; § 153 a StPO; BGBl. I S. 5")[0]
    '§ 182 Abs. 4 Satz 3, Satz 2 GWB; §§ 91 bis 93 SGB VIII; § 153a StPO; BGBl. I S. 5'
    >>> normalise_court_text("§ 4 Abs. 1 i.V.m. Abs. 3 UmwRG; §§ 9 III, 10 I AVAG; § 15 Abs. 2 bzw. Abs. 3 EStG")[0]
    '§ 4 Abs. 1 und    Abs. 3 UmwRG; §§ 9 Abs. 3, 10 Abs. 1 AVAG; § 15 Abs. 2 oder Abs. 3 EStG'
    >>> normalise_court_text("gemäß § 160a Abs 5 iVm § 160 Abs 2 Nr 3 SGG; § 202 S 1 SGG")[0]
    'gemäß § 160a Abs.5 und § 160 Abs.2 Nr.3 SGG; § 202 Satz 1 SGG'
    >>> normalise_court_text("§ 153 Abs. 4 Sozialgerichtsgesetz [SGG]; § 349 Abs. 2 u. 3 StPO; die Bundesordnung")[0]
    '§ 153 Abs. 4 SGG; § 349 Abs. 2 und 3 StPO; die Bundesordnung'
    >>> normalise_court_text("(vgl. § 362 Bürgerliches Gesetzbuch – BGB).")[0]
    '(vgl. § 362 BGB).'
    >>> normalise_court_text("nach § 19a des Einkommensteuergesetzes (EStG) und § 164 Abs. 2 der Abgabenordnung (AO)")[0]
    'nach § 19a EStG und § 164 Abs. 2 AO'
    """
    text = text.translate(NBSP)                                         # same length: offsets unchanged
    for rx in (HALBSATZ_RE, ALT_RE):
        text = rx.sub(lambda m: " " * len(m.group(0)), text)
    text = IVM_RE.sub(lambda m: "und" + " " * (len(m.group(0)) - 3), text)
    text = BZW_RE.sub("oder", text)
    text = NO_DOT_RE.sub(lambda m: m.group(1) + ".", text)
    out, start, end, last = [], [], [], 0
    for m in COURT_RE.finditer(text):
        repl = _court_repl(text, m, names)
        if repl is None:
            continue
        out.append(text[last:m.start()])
        start += range(last, m.start())
        end += range(last + 1, m.start() + 1)
        out.append(repl)
        start += [m.start()] * len(repl)
        end += [m.end()] * len(repl)
        last = m.end()
    out.append(text[last:])
    start += range(last, len(text))
    end += range(last + 1, len(text) + 1)
    return "".join(out), start, end


def _orig_span(s: int, e: int, start: list[int], end: list[int]) -> tuple[int, int]:
    return (start[s], end[e - 1]) if e > s else (start[s], start[s])


# ------------------------------------------------------------------------------------------- one decision
class DecisionLinker:
    """Links one decision at a time; the trees are built once (TextLinker) and shared by forked workers."""

    def __init__(self) -> None:
        from .link_text import TextLinker
        self.text = TextLinker()
        self.last_amended = {c: d.get("last_amended", "") for c, d in self.text.tree.nodes(data=True)
                             if d.get("type") == "Code"}
        # Open Legal Data names a marker's law in lower case ("vwgo", "asylg"): its abbreviation in the law list
        from .build_graph import load_law_list
        self.abbr = {}
        for r in load_law_list():
            for key in (r.get("jurabk"), r.get("amtabk"), " ".join((r.get("jurabk") or "").split()[:-1])
                        if (r.get("jurabk") or "").split()[-1:] and (r.get("jurabk") or "").split()[-1].isdigit() else ""):
                if key:
                    self.abbr.setdefault(key.lower().replace(" ", ""), r.get("amtabk") or r["jurabk"])

    def _link(self, text: str) -> list[dict]:
        norm, start, end = normalise_court_text(text, self.text.names)
        spans = self.text.link(norm)
        for sp in spans:
            sp["start"], sp["end"] = _orig_span(sp["start"], sp["end"], start, end)
            sp["text"] = text[sp["start"]:sp["end"]]
        return spans

    def decision(self, row: dict) -> tuple[dict, list[dict]]:
        """(decision record, one record per reference) for one OLD row."""
        text = row.get("markdown_content") or ""
        ours = self._link(text)
        markers = []
        for m in json.loads(row.get("reference_markers") or "[]"):
            books = [r.get("book") for r in m.get("references") or [] if r.get("ref_type") == "RefType.LAW"]
            if not books or text[m["start"]:m["end"]] != m["text"]:
                continue
            spans = self._link(m["text"])
            refs = [r for sp in spans for r in sp["refs"]]
            from_old = False
            if refs and not any(r["outcome"] == "linked" for r in refs) and all(
                    r["outcome"] in ("no_law_named", "law_named_but_unknown") for r in refs) and books[0]:
                law = self.abbr.get(books[0].lower().replace(" ", "").replace("-", ""), books[0])
                retry = [r for sp in self._link(f"{m['text']} {law}") for r in sp["refs"]]
                if any(r["outcome"] == "linked" for r in retry):
                    refs, from_old = retry, True
            markers.append({"start": m["start"], "end": m["end"], "text": m["text"], "refs": refs, "from_old": from_old})

        merged, used = [], set()
        for sp in ours:
            hit = [i for i, mk in enumerate(markers) if mk["start"] < sp["end"] and sp["start"] < mk["end"]]
            used.update(hit)
            refs, from_old = sp["refs"], False
            if hit and not any(r["outcome"] == "linked" for r in refs):
                linked = [mk for mk in (markers[i] for i in hit) if any(r["outcome"] == "linked" for r in mk["refs"])]
                if linked:
                    refs, from_old = linked[0]["refs"], linked[0]["from_old"]
            merged.append({**sp, "refs": refs, "found_by": "both" if hit else "ours", "law_from_open_legal_data": from_old})
        merged += [{**mk, "found_by": "open_legal_data", "law_from_open_legal_data": mk["from_old"]}
                   for i, mk in enumerate(markers) if i not in used]

        date = str(row.get("date") or "")[:10]
        rows = []
        for sp in sorted(merged, key=lambda x: x["start"]):
            after = text[sp["end"]:sp["end"] + 40]
            a_f = bool(A_F_RE.match(after))
            clause = version_clause_after(text, sp["end"])
            for r in sp["refs"]:
                target = r.get("target")
                code = target.split("::")[0] if target else None
                amended = self.last_amended.get(code, "") if code else ""
                rows.append({
                    "decision_id": int(row["id"]), "start": sp["start"], "end": sp["end"], "text": sp["text"],
                    "ref": r.get("ref"), "target": target, "outcome": r["outcome"],
                    "target_level": self.text.tree.nodes[target]["type"] if target else None,
                    "rule": (r.get("from_graph") or "resolver") if target else None,
                    "found_by": sp["found_by"], "law_from_open_legal_data": bool(sp["law_from_open_legal_data"]), "a_F": a_f,
                    "version_clause": clause[0] if clause else None, "version_date": clause[1] if clause else None,
                    "law_amended_since": bool(target and date and amended and date < amended)})
        court = row.get("court") or {}
        record = {"decision_id": int(row["id"]), "slug": row.get("slug"), "ecli": row.get("ecli") or None,
                  "court": court.get("name"), "court_slug": court.get("slug"), "jurisdiction": court.get("jurisdiction"),
                  "level_of_appeal": court.get("level_of_appeal"),
                  "state": None if court.get("state") is None else str(court.get("state")), "date": date or None,
                  "file_number": row.get("file_number"), "type": row.get("type"),
                  "n_citations": len(merged), "n_refs": len(rows), "n_linked": sum(r["target"] is not None for r in rows),
                  "n_open_legal_data_markers": len(markers)}
        return record, rows


# ------------------------------------------------------------------------------------------- all decisions
DECISION_COLUMNS = [("decision_id", pa.int64()), ("slug", pa.string()), ("ecli", pa.string()), ("court", pa.string()),
                    ("court_slug", pa.string()), ("jurisdiction", pa.string()), ("level_of_appeal", pa.string()),
                    ("state", pa.string()), ("date", pa.string()), ("file_number", pa.string()), ("type", pa.string()),
                    ("n_citations", pa.int32()), ("n_refs", pa.int32()), ("n_linked", pa.int32()),
                    ("n_open_legal_data_markers", pa.int32())]
CITE_COLUMNS = [("decision_id", pa.int64()), ("start", pa.int32()), ("end", pa.int32()), ("text", pa.string()),
                ("ref", pa.string()), ("target", pa.string()), ("target_level", pa.string()), ("rule", pa.string()),
                ("found_by", pa.string()), ("law_from_open_legal_data", pa.bool_()), ("a_F", pa.bool_()),
                ("version_clause", pa.string()), ("version_date", pa.string()), ("law_amended_since", pa.bool_())]
_LINKER: DecisionLinker | None = None


def _shard(args: tuple[str, str, int | None]) -> tuple[str, Counter]:
    """One Parquet file of the dump -> one shard of decisions, cites and unlinked references (in a worker)."""
    path, out, limit = args
    name = Path(path).stem
    cols = ["id", "slug", "court", "file_number", "date", "type", "ecli", "markdown_content", "reference_markers"]
    decisions, cites, stats = [], [], Counter()
    with (Path(out) / "shards" / f"{name}.unlinked.jsonl").open("w", encoding="utf-8") as unl:
        for batch in pq.ParquetFile(path).iter_batches(batch_size=500, columns=cols):
            for row in batch.to_pylist():
                if limit is not None and stats["decisions"] >= limit:
                    break
                record, rows = _LINKER.decision(row)
                decisions.append(record)
                stats["decisions"] += 1
                for r in rows:
                    stats[f"outcome:{r['outcome']}"] += 1
                    if r["target"]:
                        cites.append({k: r[k] for k, _ in CITE_COLUMNS})
                    else:
                        unl.write(json.dumps({k: r[k] for k in ("decision_id", "start", "end", "text", "ref", "outcome",
                                                                  "found_by")}, ensure_ascii=False) + "\n")
    pq.write_table(pa.Table.from_pylist(decisions, schema=pa.schema(DECISION_COLUMNS)),
                   Path(out) / "shards" / f"{name}.decisions.parquet", compression="zstd")
    pq.write_table(pa.Table.from_pylist(cites, schema=pa.schema(CITE_COLUMNS)),
                   Path(out) / "shards" / f"{name}.cites.parquet", compression="zstd")
    return name, stats


def main() -> None:
    global _LINKER
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dump", type=Path, help="folder with the Parquet files of court-decisions-germany dump-20260520")
    ap.add_argument("--out", type=Path, default=DATA / "decisions")
    ap.add_argument("--workers", type=int, default=48)
    ap.add_argument("--limit", type=int, default=None, help="decisions per file (for a test run)")
    ap.add_argument("--files", type=int, default=None, help="only the first N files (for a test run)")
    args = ap.parse_args()
    files = sorted(glob.glob(str(args.dump / "*.parquet")))[: args.files]
    (args.out / "shards").mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    _LINKER = DecisionLinker()                                # built before the fork: shared by every worker
    print(f"trees built in {time.time() - t0:.0f} s; {len(files)} files, {args.workers} workers", flush=True)
    total = Counter()
    with mp.get_context("fork").Pool(args.workers) as pool:
        for name, stats in pool.imap_unordered(_shard, [(f, str(args.out), args.limit) for f in files]):
            total += stats
            print(f"{name}: {stats['decisions']:,} decisions ({time.time() - t0:.0f} s)", flush=True)
    shards = sorted((args.out / "shards").glob("*.decisions.parquet"))
    pq.write_table(pa.concat_tables([pq.read_table(p) for p in shards]), args.out / "decisions.parquet",
                   compression="zstd")
    pq.write_table(pa.concat_tables([pq.read_table(str(p).replace(".decisions.", ".cites.")) for p in shards]),
                   args.out / "decision_cites.parquet", compression="zstd")
    with (args.out / "decision_unlinked.jsonl").open("w", encoding="utf-8") as out:
        for p in sorted((args.out / "shards").glob("*.unlinked.jsonl")):
            out.write(p.read_text(encoding="utf-8"))
    report = {"seconds": round(time.time() - t0), **dict(total.most_common())}
    (args.out / "REPORT.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
