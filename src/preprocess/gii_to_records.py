# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Convert official gesetze-im-internet.de (GII) XML into records of the bundesrecht corpus format.

Release 1.0.0 is built this way: a whole snapshot of the XML (fetched by fetch_gii_snapshot.py, in the layout of
QuantLaw's archive) becomes the corpus (`--standalone`), which the builder builds and the bundesrecht library resolves
references against:

    python src/preprocess/gii_to_records.py --xml-dir SNAP/items --toc SNAP/gii-toc.xml \
        --standalone $BGKG_DATA/hf/bundesrecht/gesetze.jsonl --abrufdatum 03.12.2026

One tag of the QuantLaw archive (github.com/QuantLaw/gesetze-im-internet) works the same way (TAG/data/items,
TAG/data/toc.xml), e.g. the graph of 2019, built with BGKG_DATA pointing to its own folder.

Without --standalone, the script adds documents to an existing corpus: the laws published on GII after the corpus's
snapshot (as earlier builds added 85 laws to the bundesrecht corpus of 1 May 2026), which the builder then resolves
against an extended copy of the corpus:

    python src/preprocess/gii_to_records.py                     # $BGKG_TEMP/eval/gii_new/*.xml
    python src/preprocess/gii_to_records.py --xml-dir DIR --toc gii-toc.xml

    $BGKG_DATA/codes/gii_new/<jurabk>.json               one record per document (same format as codes/complete/)
    $BGKG_DATA/hf/bundesrecht/gesetze_extended.jsonl     the corpus, unchanged, followed by the new records
    $BGKG_DATA/codes/gii_new/_index.json                 jurabk -> file, slug, url, sections, units, version_of

The converter is checked against the bundesrecht corpus of 1 May 2026 (bundesrecht's own parse of the same XML), on
the laws that did not change after it (eval/v04_gii_converter.py).

Mapping (XML element -> record field), per `norm`:
    metadaten/enbez                     section `paragraf` ("§ 4", "Art 3", "Anlage 2"; none -> "(XXXX)")
    metadaten/titel                     section `titel`
    metadaten/gliederungseinheit        the `gliederung` chain of the following sections (by gliederungskennzahl)
    textdaten/text/Content/P            one content block; its text before the first list is `absatz`
    P/DL/DT + DD                        `nummer` items "1. …" (all lists of the block in one flat list)
    text after a DL                     `listenende` {level "absatz", start = last item of the list, end = first
                                        item of the next list or None}
    DD/…/DL                             `buchstaben` of the item, one level deeper `unterbuchstaben`; text after
                                        such a list is the item's `listenende`
Official sentence numbers (<SUP class="Rec">) stay in the text as in the corpus ("1 Ist … 2 Die …"); footnote
marks, tables of contents and titles inside the text are left out; tables are read row by row.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
TEMP = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "eval"
CORPUS = DATA / "hf" / "bundesrecht" / "gesetze.jsonl"
EXTENDED = DATA / "hf" / "bundesrecht" / "gesetze_extended.jsonl"
OUT = DATA / "codes" / "gii_new"
GII = "https://www.gesetze-im-internet.de"
SKIP_TAGS = {"FnR", "TOC", "Footnotes", "Revision"}
TABLE_TAGS = {"table", "tgroup", "thead", "tbody", "row", "entry", "pre"}   # a list inside a table is table text
UNIT_RE = re.compile(r"^(§|Art\b|Art\.|Artikel\b)")
LEVELS = ("nummer", "buchstaben", "unterbuchstaben")          # list depth 1, 2, 3 in the record format
ITEM_CLOSING_LEVEL = {1: "nummer", 2: "buchstabe", 3: "unterbuchstabe"}


def norm_space(text: str) -> str:
    return " ".join((text or "").split())


# ----------------------------------------------------------------------------- text
def inline_text(el, stop_at_dl: bool = False) -> str:
    """The text of an element without nested lists (if stop_at_dl) and without footnote marks; table cells and
    rows are separated by spaces, so words never run together."""
    parts = [el.text or ""]
    for ch in el:
        if ch.tag in SKIP_TAGS:
            pass
        elif ch.tag == "DL" and stop_at_dl:
            break
        elif ch.tag == "BR":
            parts.append(" ")
        else:
            parts.append(" " + inline_text(ch, stop_at_dl=False) + " ")
        parts.append(ch.tail or "")
    return "".join(parts)


def footnote_lines(norm) -> list[str]:
    """The footnotes of one norm (<textdaten><fussnoten>), one per line, as the corpus stores them:
    ["(+++ Textnachweis ab: 1.1.2024 +++)", "(+++ Amtlicher Hinweis des Normgebers auf EG-Recht: …"]."""
    fn = norm.find("textdaten/fussnoten")
    if fn is None:
        return []
    out: list[str] = []

    def walk(e) -> None:
        out.append(e.text or "")
        for ch in e:
            if ch.tag == "BR":
                out.append("\n")
            else:
                walk(ch)
                if ch.tag in ("P", "pre", "DT", "DD"):
                    out.append("\n")
            out.append(ch.tail or "")

    walk(fn)
    return [norm_space(line) for line in "".join(out).split("\n") if norm_space(line)]


def _pieces(el) -> list:
    """Split an element's children into text runs and DL elements, in order: ["text", <DL>, "text", <DL>, …].

    A DL inside an inline wrapper (LA, B, I, …) is found as well, so lists are never flattened into text."""
    out: list = [""]                              # always starts with a text run; text and DL alternate

    def add_text(t: str) -> None:
        out[-1] += t

    def walk(e) -> None:
        add_text(e.text or "")
        for ch in e:
            if ch.tag in SKIP_TAGS:
                pass
            elif ch.tag == "DL":
                out.append(ch)
                out.append("")
            elif ch.tag == "BR":
                add_text(" ")
            elif ch.find(".//DL") is not None and ch.tag not in TABLE_TAGS:   # a wrapper (LA, B, …) holding a list
                add_text(" ")
                walk(ch)
                add_text(" ")
            else:
                add_text(" " + inline_text(ch) + " ")
            add_text(ch.tail or "")

    walk(el)
    return out


# ----------------------------------------------------------------------------- lists
def _items(dl, depth: int) -> list[dict]:
    """The items of one DL at list depth 1 (Nummer), 2 (Buchstabe) or 3 (Unterbuchstabe)."""
    items, marker = [], ""
    for ch in dl:
        if ch.tag == "DT":
            marker = norm_space(inline_text(ch))
        elif ch.tag == "DD":
            items.append(_item(marker, ch, depth))
            marker = ""
    if marker:                                    # a DT without DD
        items.append({"text": marker, **({"buchstaben": []} if depth == 1 else {})})
    # An item without marker and text that only wraps a list ("<DT/><DD><DL>…</DL></DD>") stands for that list,
    # as in the corpus: its items move up one level (BAPauschV § 1 Abs. 2: the formula "AB = AE x RA x 10,4.").
    lifted = []
    for it in items:
        sub = it.get("buchstaben") or it.get("unterbuchstaben") or []
        if not it["text"] and sub and not it.get("listenende"):
            for s in sub:
                s = dict(s)
                if depth == 1:
                    s["buchstaben"] = s.pop("unterbuchstaben", [])
                lifted.append(s)
        else:
            lifted.append(it)
    return lifted


def _item(marker: str, dd, depth: int) -> dict:
    pieces = _pieces(dd)
    only_list = all(isinstance(p, str) and not norm_space(p) for p in pieces[::2]) and len(pieces) == 3
    if not norm_space(marker) and not norm_space(pieces[0]) and len(pieces) > 1 and not only_list:
        # No marker and no own text before a nested list, and more than the list (WertAusglG § 30: a quoted law
        # inside nine empty wrappers, then its text): the corpus keeps such an item as one text.
        return {"text": norm_space(inline_text(dd)), **({"buchstaben": []} if depth == 1 else {})}
    head = pieces[0] if pieces and isinstance(pieces[0], str) else ""
    rest = pieces[1:] if pieces and isinstance(pieces[0], str) else pieces
    item = {"text": norm_space(f"{marker} {head}")}
    sub, closing = [], []
    for p in rest:
        if isinstance(p, str):
            if norm_space(p):
                closing.append({"level": ITEM_CLOSING_LEVEL.get(depth, "item"), "start": max(len(sub) - 1, 0),
                                "end": None, "text": norm_space(p)})
        elif depth < 3:
            if closing and closing[-1]["end"] is None:
                closing[-1]["end"] = len(sub)
            sub += _items(p, depth + 1)
        else:                                     # a fourth level: kept as text of the Unterbuchstabe
            item["text"] = norm_space(item["text"] + " " + inline_text(p))
    if depth == 1:
        item["buchstaben"] = sub
    elif depth == 2 and sub:
        item["unterbuchstaben"] = sub
    if closing:
        item["listenende"] = closing
    return item


# ----------------------------------------------------------------------------- blocks
def block_from(el) -> dict:
    """One content block (a P, or a DL standing directly in Content) in the record format."""
    pieces = _pieces(el) if el.tag != "DL" else ["", el]
    head = pieces[0] if isinstance(pieces[0], str) else ""
    rest = pieces[1:] if isinstance(pieces[0], str) else pieces
    block = {"absatz": norm_space(head), "nummer": [], "listenende": []}
    for p in rest:
        if isinstance(p, str):
            if norm_space(p):
                block["listenende"].append({"level": "absatz", "start": max(len(block["nummer"]) - 1, 0),
                                            "end": None, "text": norm_space(p)})
        else:
            if block["listenende"] and block["listenende"][-1]["end"] is None:
                block["listenende"][-1]["end"] = len(block["nummer"])
            block["nummer"] += _items(p, 1)
    return block


def content_blocks(norm) -> list[dict]:
    content = norm.find("textdaten/text/Content")
    if content is None:
        return []
    blocks = []
    for ch in content:
        if ch.tag in SKIP_TAGS:
            continue
        if ch.tag in ("P", "DL"):
            blocks.append(block_from(ch))
        else:                                     # table, pre, img …: one block of text
            text = norm_space(inline_text(ch))
            if text:
                blocks.append({"absatz": text, "nummer": [], "listenende": []})
    if not blocks and norm_space(inline_text(content)):
        blocks.append({"absatz": norm_space(inline_text(content)), "nummer": [], "listenende": []})
    # An empty <P/> gives no block, as in the corpus (554 of 572 such §§ in a sample; the rest have "-").
    return [b for b in blocks if b["absatz"] or b["nummer"] or b["listenende"]]


# ----------------------------------------------------------------------------- records
def _gliederung_chain(chain: list[dict], unit: dict) -> list[dict]:
    """The chain of headings after `unit`: its ancestors are the units whose kennzahl is a prefix of its own."""
    k = unit["gliederungskennzahl"]
    return [u for u in chain if k.startswith(u["gliederungskennzahl"]) and u["gliederungskennzahl"] != k] + [unit]


def record_from_xml(path: Path, slug: str) -> dict:
    """One corpus-format record for one GII XML file."""
    root = ET.parse(path).getroot()
    norms = root.findall("norm")
    meta = norms[0].find("metadaten") if norms else None
    get = (lambda tag: norm_space(meta.findtext(tag) or "")) if meta is not None else (lambda tag: "")
    jurabk = get("jurabk")
    doknr = root.get("doknr") or (norms[0].get("doknr") or "")[:13]
    fundstellen = [{"typ": f.get("typ", ""), "periodikum": norm_space(f.findtext("periodikum") or ""),
                    "zitstelle": norm_space(f.findtext("zitstelle") or "")}
                   for f in (meta.findall("fundstelle") if meta is not None else [])]
    stand = [{"standtyp": norm_space(s.findtext("standtyp") or ""),
              "standkommentar": norm_space(s.findtext("standkommentar") or "")}
             for s in (meta.findall("standangabe") if meta is not None else [])]
    record = {
        "gesetze_id": f"{jurabk}::{doknr}",
        "jurabk": jurabk,
        "metadaten": {"amtabk": get("amtabk"), "kurztitel": get("kurzue"), "langtitel": norm_space(
                          inline_text(meta.find("langue"))) if meta is not None and meta.find("langue") is not None
                      else "",
                      "ausfertigung_datum": get("ausfertigung-datum"),
                      "fundstelle": fundstellen[0] if fundstellen else {}, "standangaben": stand,
                      "abrufdatum": "", "builddate": root.get("builddate", "")},
        "fussnoten": footnote_lines(norms[0]) if norms else [],
        "quelle": {"html_url": f"{GII}/{slug}/{doknr}.html", "index_url": f"{GII}/{slug}/index.html",
                   "download_url": f"{GII}/{slug}/xml.zip", "source": "gii_xml"},
        "sections": [],
    }
    chain: list[dict] = []
    for norm in norms[1:]:
        m = norm.find("metadaten")
        if m is None:
            continue
        g = m.find("gliederungseinheit")
        enbez = norm_space(m.findtext("enbez") or "")
        if g is not None:                         # a heading; with an enbez the norm is also a section below it
            unit = {"gliederungskennzahl": norm_space(g.findtext("gliederungskennzahl") or ""),
                    "gliederungsbez": norm_space(g.findtext("gliederungsbez") or ""),
                    "gliederungstitel": norm_space(g.findtext("gliederungstitel") or "")}
            chain = _gliederung_chain(chain, unit)
            if not enbez:
                continue
        titel_el = m.find("titel")
        record["sections"].append({
            "paragraf": enbez or "(XXXX)",
            "titel": norm_space(inline_text(titel_el)) if titel_el is not None else "",
            "content": content_blocks(norm),
            "fussnoten": footnote_lines(norm),
            "gliederung": [dict(u) for u in chain],
        })
    return record


def safe_filename(jurabk: str) -> str:
    """As in filter_codes.py: 'StVO 2013' -> 'StVO_2013'."""
    return re.sub(r"[^\w\-.]+", "_", jurabk.replace("§", "Par").strip()).strip("._") or "unnamed"


def toc_slugs_of(toc: Path) -> set[str]:
    """The law slugs a GII table of contents lists ("http://www.gesetze-im-internet.de/stvo_2013/xml.zip" -> stvo_2013)."""
    return {i.findtext("link").rstrip("/").split("/")[-2] for i in ET.parse(toc).getroot().iter("item")}


def standalone(xml_dir: Path, toc: Path, out: Path, abrufdatum: str) -> None:
    """Convert every law of one GII snapshot into a corpus of its own (one record per line), e.g. a tag of the QuantLaw
    archive, whose XML lies in data/items/<slug>/<doknr>.xml. Nothing of the bundesrecht corpus is read or written.
    `abrufdatum` (DD.MM.YYYY, the day of the snapshot) is set on every record, as the corpus does."""
    slugs = toc_slugs_of(toc)
    records, skipped = [], []
    for path in sorted(p for p in xml_dir.rglob("*.xml") if p.resolve() != toc.resolve()):
        slug = path.parent.name if path.parent != xml_dir else path.stem
        if slug not in slugs:
            skipped.append(f"{path.name}: {slug} not in the table of contents")
            continue
        rec = record_from_xml(path, slug)
        if not rec["jurabk"]:
            skipped.append(f"{path.name}: no jurabk")
            continue
        rec["metadaten"]["abrufdatum"] = abrufdatum
        records.append(rec)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    for s in skipped:
        print("skipped", s)
    units = sum(1 for r in records for s in r["sections"] if UNIT_RE.match(s["paragraf"]))
    print(f"{len(records)} records -> {out} ({len(skipped)} skipped, {units} § / Art. units, "
          f"{len(records) - len({r['jurabk'] for r in records})} repeated jurabk)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--xml-dir", type=Path, default=TEMP / "gii_new")
    ap.add_argument("--toc", type=Path, default=None, help="gii-toc.xml (default: in --xml-dir)")
    ap.add_argument("--standalone", type=Path, default=None, metavar="OUT.jsonl",
                    help="write every law of --xml-dir (searched recursively) as a corpus of its own, e.g. one "
                         "snapshot of the QuantLaw archive; the bundesrecht corpus is neither read nor extended")
    ap.add_argument("--abrufdatum", default="", help="with --standalone: the snapshot day, DD.MM.YYYY")
    args = ap.parse_args()
    toc = args.toc or args.xml_dir / "gii-toc.xml"
    if args.standalone:
        standalone(args.xml_dir, toc, args.standalone, args.abrufdatum)
        return
    toc_slugs = toc_slugs_of(toc)

    corpus_jurabk = {}
    with CORPUS.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            corpus_jurabk[r["jurabk"]] = (r.get("metadaten") or {}).get("amtabk") or ""
    by_amtabk = {}
    for j, a in corpus_jurabk.items():
        for key in {j, a, re.sub(r"\s+\d{4}$", "", j)} - {""}:
            by_amtabk.setdefault(key.lower(), set()).add(j)

    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()
    records, index = [], {}
    for path in sorted(args.xml_dir.glob("*.xml")):
        slug = path.stem
        if path.name == toc.name or slug not in toc_slugs:
            continue
        rec = record_from_xml(path, slug)
        if not rec["jurabk"]:
            print(f"skipped {path.name}: no jurabk")
            continue
        if rec["jurabk"] in corpus_jurabk:
            print(f"skipped {path.name}: {rec['jurabk']} is already in the corpus")
            continue
        amtabk = rec["metadaten"]["amtabk"]
        older = sorted(set().union(*(by_amtabk.get(k.lower(), set()) for k in
                                     {amtabk, re.sub(r"\s+\d{4}$", "", rec["jurabk"])} - {""})))
        file = f"codes/gii_new/{safe_filename(rec['jurabk'])}.json"
        (DATA / file).write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        records.append(rec)
        index[rec["jurabk"]] = {
            "file": file, "slug": slug, "url": rec["quelle"]["html_url"], "langtitel": rec["metadaten"]["langtitel"],
            "ausfertigung_datum": rec["metadaten"]["ausfertigung_datum"], "builddate": rec["metadaten"]["builddate"],
            "sections": len(rec["sections"]),
            "units": sum(1 for s in rec["sections"] if UNIT_RE.match(s["paragraf"])),
            "version_of": older,                  # laws of the corpus with the same abbreviation (older versions)
        }
    (OUT / "_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")

    with EXTENDED.open("w", encoding="utf-8") as out, CORPUS.open(encoding="utf-8") as f:
        for line in f:                            # the corpus, byte for byte
            out.write(line if line.endswith("\n") else line + "\n")
        for rec in records:
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
    units = sum(e["units"] for e in index.values())
    print(f"{len(records)} records -> {OUT} ({sum(1 for e in index.values() if e['units'])} with § / Art. units, "
          f"{units} units; {sum(1 for e in index.values() if e['version_of'])} newer versions of corpus laws)")
    print(f"extended corpus -> {EXTENDED} ({date.today().isoformat()})")


if __name__ == "__main__":
    main()
