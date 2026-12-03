# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Coverage study: what could be added to the graph from the official XML?

    python -I eval/coverage_study.py            -> data/eval/coverage_study.json

The XML is that of the snapshot the release is parsed from (common.GII_SNAPSHOT, src/preprocess/fetch_gii_snapshot.py),
which holds every document of GII's table of contents.

1. The documents of the corpus that are not in the graph (without sections, or without § or Art. units):
   what does the official XML have for them? Each norm is classed by its label (`enbez`): § / Art. units,
   Roman or numbered units ("I.", "Nr. 1"), annexes, opening and closing formulas, untitled text. A document is
   recoverable as a law of the graph if the XML has § or Art. units with text; with a schema extension if it has
   other numbered units or untitled text; not at all if it has no text.
2. Annexes (Anlage, Anhang, Muster) of the laws in the graph: how many, how much text, and how often the laws'
   text refers to them ("Anlage 2", "nach der Anlage").
3. How often the build, and the BGH decisions, cite the documents that are missing.
"""
from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import KG, gii_xml_path, law_records, load_graph, write_result  # noqa: E402
from e2_official_xml import text_of                                   # noqa: E402
from e5_external_gold import BGH_CASES                                 # noqa: E402

CLASSES = [   # (class, pattern on the norm label), first match wins
    ("para_or_art", re.compile(r"^(§|Art\b|Art\.|Artikel)\s*\d", re.I)),
    ("annex", re.compile(r"^(Anlage|Anhang|Anl\.|Muster|Tabelle|Verzeichnis|Formular|Vordruck)", re.I)),
    ("formula", re.compile(r"^(Eingangsformel|Schlussformel|Schlußformel|Präambel|Inhaltsübersicht|Inhaltsverzeichnis)", re.I)),
    ("roman_unit", re.compile(r"^[IVXL]+\.?(\s|$)")),
    ("numbered_unit", re.compile(r"^(Nr\.?|Nummer|Regel|Punkt|Ziffer|Abschnitt|Teil|Kapitel)?\s*\d+[a-z]?\.?(\s|$)", re.I)),
]
ANNEX_REF_RE = re.compile(r"\b(Anlage|Anlagen|Anhang|Anhangs|Muster)\s+(\d+[a-z]?|[IVX]+)\b|\b(der|die|den|dieser)\s+Anlage\b")


def norm_class(enbez: str | None, text: str) -> str:
    label = (enbez or "").strip()
    if not label:
        return "untitled_text" if text.strip() else "empty"
    for name, rx in CLASSES:
        if rx.match(label):
            return name
    return "other_label"


def study_document(path: Path) -> dict:
    root = ET.parse(path).getroot()
    chars, norms = Counter(), Counter()
    for i, norm in enumerate(root.findall("norm")):
        enbez = norm.findtext("metadaten/enbez")
        content = norm.find("textdaten/text/Content")
        text = " ".join(text_of(content).split()) if content is not None else ""
        if i == 0 and not enbez:                 # the first norm is the law's title block
            continue
        kind = norm_class(enbez, text)
        norms[kind] += 1
        chars[kind] += len(text)
    return {"norms": norms, "chars": chars}


def verdict(d: dict) -> str:
    c = d["chars"]
    if c["para_or_art"] > 0:
        return "recoverable_as_law (XML has § / Art. units with text)"
    if c["roman_unit"] + c["numbered_unit"] + c["other_label"] > 0:
        return "recoverable_with_new_unit_type (Roman / numbered / other units)"
    if c["untitled_text"] > 0:
        return "recoverable_as_single_text_unit (untitled text only)"
    if c["annex"] > 0:
        return "annex_only"
    return "no_text (formulas or title only)"


def main() -> None:
    g = load_graph()
    built = set(g.successors("Root"))
    records = law_records()
    missing = [r for r in records if r["graph_id"] not in built]

    # ---------------------------------------------------------------- 1. missing documents
    per_folder = defaultdict(Counter)
    chars_by_verdict = Counter()
    examples = defaultdict(list)
    recoverable_ids = defaultdict(set)
    for r in missing:
        path = gii_xml_path(r)
        folder = "no_sections" if r["folder"] == "no_sections" else "sections_without_units"
        if not path.exists():
            per_folder[folder]["xml_not_available"] += 1
            continue
        try:
            d = study_document(path)
        except ET.ParseError:
            per_folder[folder]["xml_parse_error"] += 1
            continue
        v = verdict(d)
        per_folder[folder][v] += 1
        chars_by_verdict[v] += sum(d["chars"].values())
        recoverable_ids[v].add(r["jurabk"])
        if len(examples[f"{folder}:{v}"]) < 8:
            examples[f"{folder}:{v}"].append({"jurabk": r["jurabk"], "title": (r["langtitel"] or r["kurztitel"])[:90],
                                              "norms": dict(d["norms"]), "chars": sum(d["chars"].values())})

    # ---------------------------------------------------------------- 2. annexes of the laws in the graph
    annex = Counter()
    rec_of = {r["graph_id"]: r for r in records}
    for code in built:
        path = gii_xml_path(rec_of[code]) if code in rec_of else None
        if path is None:
            continue
        if not path.exists():
            continue
        d = study_document(path)
        if d["norms"]["annex"]:
            annex["laws_with_annexes"] += 1
            annex["annex_norms"] += d["norms"]["annex"]
            annex["annex_chars"] += d["chars"]["annex"]
        annex["chars_in_graph_units"] += d["chars"]["para_or_art"]
    refs = Counter()
    for n, d in g.nodes(data=True):
        if d["type"] in ("Satz", "Nummer", "Buchstabe", "Unterbuchstabe"):
            text = " ".join(t for t in (d.get("own_text", d.get("text")), d.get("schluss")) if t)
            k = len(ANNEX_REF_RE.findall(text))
            if k:
                refs["annex_mentions"] += k
                refs["text_nodes_mentioning_an_annex"] += 1

    # ---------------------------------------------------------------- 3. citations of the missing documents
    names = {}
    for r in missing:
        for key in (r["jurabk"], r.get("amtabk")):
            if key:
                names[key] = r["graph_id"]
    cited_by_build = Counter()
    with (KG / "citation_spans.jsonl").open(encoding="utf-8") as f:
        for line in f:
            for x in json.loads(line)["refs"]:
                law = (x.get("ref") or "").rsplit(" ", 1)[-1]
                if x["outcome"] != "linked" and law in names:
                    cited_by_build[names[law]] += 1
    cited_by_bgh = Counter()
    if BGH_CASES.exists():
        with BGH_CASES.open(encoding="utf-8") as f:
            for line in f:
                for ref in json.loads(line).get("refs_law") or []:
                    law = ref.rsplit(" ", 1)[-1]
                    if law in names:
                        cited_by_bgh[names[law]] += 1
    result = {
        "missing_documents": len(missing),
        "by_folder": {k: dict(v) for k, v in per_folder.items()},
        "text_chars_by_verdict": dict(chars_by_verdict),
        "examples": examples,
        "annexes_of_graph_laws": dict(annex), "annex_references_in_graph_text": dict(refs),
        "unlinked_build_references_to_missing_documents": sum(cited_by_build.values()),
        "top_missing_cited_by_build": [(c, k) for c, k in cited_by_build.most_common(15)],
        "bgh_citations_of_missing_documents": sum(cited_by_bgh.values()),
        "top_missing_cited_by_bgh": [(c, k) for c, k in cited_by_bgh.most_common(15)],
    }
    write_result("coverage_study", result)
    print(json.dumps({k: v for k, v in result.items() if k != "examples"}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
