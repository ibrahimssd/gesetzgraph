# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""ELI: the official identifiers of NeuRIS (rechtsinformationen.bund.de) for GesetzGraph's laws and provisions.

    python -m gesetz_graph.eli [--neuris DIR] [--kg DIR] [--out DIR]
        DIR (NeuRIS): from preprocess/neuris_fetch.py (index.json, xml/); default $BGKG_TEMP/eval/neuris
    -> data/eli/laws_eli.parquet    law -> eli_work, eli_expression, neuris name, dates (one NeuRIS item per law)
       data/eli/node_eids.parquet   node -> eId (LegalDocML.de element id) for §/Art., Absatz, Nummer, Buchstabe,
                                     Unterbuchstabe
       data/eli/sentences.jsonl     per aligned Absatz: NeuRIS's sentences (cut at its `satzende` markers) and ours
       data/eli/REPORT.json

ELIs are minted by the official publisher (NeuRIS for German federal law); GesetzGraph never makes up an ELI, it only
reuses those NeuRIS publishes:
- work ELI      eli/bund/bgbl-1/2013/s367                       the law (StVO 2013), from its promulgation
- expression    eli/bund/bgbl-1/2013/s367/2024-12-11/1/deu      the consolidated version NeuRIS serves
- eId           art-z2_abs-z3a                                 § 2 Abs. 3a inside that version (LegalDocML.de)
Laws are matched by abbreviation (jurabk, else the official abbreviation), else by title, and always by the date of
enactment too, because different laws share abbreviations (ELV) and a law enacted anew often keeps its name; a law
without exactly one such NeuRIS item is left out. Within a law, units are matched by their printed labels, never by computing an eId: an article by its "§ 2",
a paragraph by its "(3a)", a list item by its "1." / "a)" / "aa)" in the order of the list. A Satz has no eId in
LegalDocML.de (NeuRIS marks sentence ends only), so Sätze get none. NeuRIS does not (yet) hold BGB, GG, StPO, SGB V,
EStG, ZPO, HGB, AO: these laws get no ELI.
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
TEMP = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "eval"
SATZENDE = "\x00"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _label(text: str) -> str:
    """"§ 2" -> "§ 2", "Art. 3" -> "Art 3", "(3a)" -> "3a", "1." -> "1", "a)" -> "a", "aa)" -> "aa"."""
    t = " ".join((text or "").split())
    t = re.sub(r"^Art\.\s*", "Art ", t)
    return t.strip("().") if not t.startswith(("§", "Art")) else t


def _text(el, out: list) -> None:
    """The text of an element in document order; a sentence end (`satzende` marker) becomes SATZENDE."""
    if _local(el.tag) == "marker" and el.get("refersTo") == "satzende":
        out.append(SATZENDE)
    elif _local(el.tag) not in ("authorialNote", "noteRef"):
        out.append(" " + (el.text or ""))                     # elements are separate words ("1." + "Nutzfahrzeuge")
        for ch in el:
            _text(ch, out)
    out.append(" " + (el.tail or ""))


def _items(block) -> list[dict]:
    """The items of a blockList: [{"label", "eid", "children": [...]}] (nested lists are children)."""
    out = []
    for item in block:
        if _local(item.tag) != "item":
            continue
        num = next((c for c in item if _local(c.tag) == "num"), None)
        children = [i for c in item.iter() if c is not item and _local(c.tag) == "blockList"
                    and _parent_item(item, c) for i in _items(c)]
        out.append({"label": _label(num.text if num is not None else ""), "eid": item.get("eId"), "children": children})
    return out


def _parent_item(item, block) -> bool:
    """Is `block` a direct sub-list of `item` (not of an item nested deeper)?"""
    return block.get("eId", "").rsplit("_liste-", 1)[0] == item.get("eId")


def parse_law(xml: bytes) -> dict[str, dict]:
    """{"§ 2": {"eid": "art-z2", "paragraphs": [{"num": "3a", "eid": …, "sentences": [...], "items": [...]}]}}."""
    root = ET.fromstring(xml)
    out = {}
    for art in root.iter():
        if _local(art.tag) != "article":
            continue
        num = next((c for c in art if _local(c.tag) == "num"), None)
        label = _label(num.text if num is not None else "")
        paras = []
        for p in art.iter():
            if _local(p.tag) != "paragraph":
                continue
            pnum = next((c for c in p if _local(c.tag) == "num"), None)
            buf: list = []
            for c in p:
                if _local(c.tag) != "num":
                    _text(c, buf)
            sentences = [" ".join(s.split()) for s in "".join(buf).split(SATZENDE)]
            blocks = [b for b in p.iter() if _local(b.tag) == "blockList" and "listenelem" not in b.get("eId", "")]
            paras.append({"num": _label(pnum.text if pnum is not None else ""), "eid": p.get("eId"),
                          "sentences": [s for s in sentences if s],
                          "items": [i for b in blocks for i in _items(b)]})
        if label:
            out.setdefault(label, {"eid": art.get("eId"), "paragraphs": paras})
    return out


def _children(g, node: str, kind: str | None = None) -> list[str]:
    return [c for c in g.successors(node) if g.edges[node, c]["relation"] == "contains"
            and (kind is None or g.nodes[c]["type"] == kind)]


def align_law(g, code: str, parsed: dict) -> tuple[dict[str, str], Counter]:
    """node -> eId for one law, and counts of what was matched (by label, in order)."""
    eids, c = {}, Counter()
    paragrafen = {g.nodes[n].get("label"): n for n in g.successors(code) if g.nodes[n]["type"] == "Paragraf"}
    for titel in [n for n in g.successors(code) if g.nodes[n]["type"] == "Titel"]:          # §§ below headings
        stack = [titel]
        while stack:
            t = stack.pop()
            for n in _children(g, t):
                if g.nodes[n]["type"] == "Paragraf":
                    paragrafen.setdefault(g.nodes[n].get("label"), n)
                elif g.nodes[n]["type"] == "Titel":
                    stack.append(n)
    for label, art in parsed.items():
        par = paragrafen.get(label)
        c["neuris_articles"] += 1
        if not par:
            continue
        eids[par] = art["eid"]
        c["paragraf"] += 1
        absaetze = _children(g, par, "Absatz")
        by_num = {g.nodes[a].get("number"): a for a in absaetze if g.nodes[a].get("is_absatz_numbered")}
        for p in art["paragraphs"]:
            c["neuris_paragraphs"] += 1
            a = by_num.get(p["num"]) if p["num"] else (absaetze[0] if len(absaetze) == 1 and len(art["paragraphs"]) == 1
                                                       else None)
            if not a:
                continue
            eids[a] = p["eid"]
            c["absatz"] += 1
            _align_items(g, [n for s in _children(g, a, "Satz") for n in _children(g, s)], p["items"], eids, c)
    return eids, c


def _align_items(g, ours: list[str], theirs: list[dict], eids: dict, c: Counter) -> None:
    """Match list items by label, in order (two lists in one Absatz may both count 1, 2, …)."""
    used = set()
    for item in theirs:
        c["neuris_items"] += 1
        for n in ours:
            if n not in used and g.nodes[n].get("number") == item["label"]:
                used.add(n)
                eids[n] = item["eid"]
                c[g.nodes[n]["type"].lower()] += 1
                _align_items(g, _children(g, n), item["children"], eids, c)
                break


def _title(text: str | None) -> str:
    return " ".join(re.findall(r"\w+", (text or "").lower()))


def match_laws(g, index: dict) -> tuple[dict[str, dict], Counter]:
    """Code node -> its NeuRIS item: the only one with its abbreviation (jurabk, else amtabk) and its date of enactment
    (ausfertigung_datum), else the only one with its title and that date. An item goes to one law at most."""
    c, out = Counter(), {}
    by_abbr, by_title = {}, {}
    for abbr, items in index.items():
        by_abbr.setdefault(abbr.lower(), []).extend(items)
        for item in items:
            by_title.setdefault(_title(item["name"]), []).append(item)
    for code in g.successors("Root"):
        d = g.nodes[code]
        abbr = by_abbr.get((d.get("jurabk") or "").lower()) or by_abbr.get((d.get("amtabk") or "").lower()) or []
        date = d.get("ausfertigung_datum")
        for cands in (abbr, by_title.get(_title(d.get("label")), [])):
            same = [item for item in cands if date and (item["legislation_date"] or "")[:10] == date]
            if len(same) == 1:
                out[code] = same[0]
                break
        else:
            c["ambiguous" if len(abbr) > 1 else "not_in_neuris"] += 1
    laws = Counter(item["eli_work"] for item in out.values())
    for code in [code for code, item in out.items() if laws[item["eli_work"]] > 1]:
        del out[code]
        c["ambiguous"] += 1
    c["matched"] = len(out)
    return out, c


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--neuris", type=Path, default=TEMP / "neuris")
    ap.add_argument("--kg", type=Path, default=DATA / "kg")
    ap.add_argument("--out", type=Path, default=DATA / "eli")
    args = ap.parse_args()
    with (args.kg / "codes_graph.pkl").open("rb") as f:
        g = pickle.load(f)
    index = json.loads((args.neuris / "index.json").read_text(encoding="utf-8"))
    matched, law_counts = match_laws(g, index)
    laws, nodes, total = [], [], Counter()
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "sentences.jsonl").open("w", encoding="utf-8") as sent:
        for code, item in sorted(matched.items()):
            laws.append({"law": code, "eli_work": item["eli_work"], "eli_expression": item["eli_expression"],
                         "neuris_name": item["name"], "legislation_date": item["legislation_date"],
                         "date_published": item["date_published"], "part_of": item["part_of"],
                         "legal_force": item["legal_force"]})
            if not item.get("file"):
                total["laws_without_xml"] += 1
                continue
            try:
                parsed = parse_law((args.neuris / "xml" / item["file"]).read_bytes())
            except ET.ParseError:
                total["xml_parse_error"] += 1
                continue
            eids, c = align_law(g, code, parsed)
            total += c
            nodes += [{"node": n, "eid": e} for n, e in eids.items()]
            node_of = {e: n for n, e in eids.items()}
            for label, art in parsed.items():                       # sentences of every aligned paragraph
                for p in art["paragraphs"]:
                    a = node_of.get(p["eid"])
                    if a:
                        ours = [g.nodes[s].get("text", "") for s in _children(g, a, "Satz")]
                        sent.write(json.dumps({"absatz": a, "neuris": p["sentences"], "graph": ours},
                                              ensure_ascii=False) + "\n")
    pq.write_table(pa.Table.from_pylist(laws), args.out / "laws_eli.parquet", compression="zstd")
    pq.write_table(pa.Table.from_pylist(nodes, schema=pa.schema([("node", pa.string()), ("eid", pa.string())])),
                   args.out / "node_eids.parquet", compression="zstd")
    report = {"laws": dict(law_counts), **dict(total.most_common())}
    (args.out / "REPORT.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
