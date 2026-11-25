# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Take the text of annexes the corpus does not reproduce from the official XML of gesetze-im-internet.de.

The corpus stores about 1,300 annexes (Anlagen) only by their source, "(Fundstelle: BGBl. I 2013, 394 - 410)": they
are mostly tables. The official XML has their text for about half of them. This script reads it, with the same
converter as gii_to_records.py, and writes

    $BGKG_DATA/codes/annex_texts.json     {graph_id: {annex label: text}}   (only annexes the corpus lacks)

The builder uses these texts for such annexes and marks the node `text_source: gii_xml` (tree._add_anlage).

    python src/preprocess/annex_texts.py              # XML from $BGKG_TEMP/eval/gii_xml (eval/fetch_gii.py)
"""
from __future__ import annotations

import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]   # src/, preprocess/

from gesetz_graph.tree import annex_label, content_list, content_text   # noqa: E402
from gii_to_records import content_blocks, norm_space               # noqa: E402

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
TEMP = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "eval"
GII_XML = TEMP / "gii_xml"
OUT = DATA / "codes" / "annex_texts.json"


def lacks_text(text: str) -> bool:
    return not text or (text.startswith("(Fundstelle") and len(text) < 400)


def main() -> None:
    laws = json.loads((DATA / "law_codes.json").read_text(encoding="utf-8"))["codes"]
    out, counts = {}, {"laws": 0, "annexes_lacking_text": 0, "taken_from_xml": 0, "xml_missing": 0}
    for rec in laws:
        if rec["folder"] != "complete":
            continue
        record = json.loads((DATA / rec["code_file"]).read_text(encoding="utf-8"))
        lacking = {annex_label(s["paragraf"]) for s in record.get("sections") or []
                   if annex_label(s.get("paragraf")) and lacks_text(content_text(content_list(s)))}
        if not lacking:
            continue
        counts["laws"] += 1
        counts["annexes_lacking_text"] += len(lacking)
        path = GII_XML / f"{rec['graph_id']}.xml"
        if not path.exists():
            counts["xml_missing"] += len(lacking)
            continue
        for norm in ET.parse(path).getroot().findall("norm"):
            meta = norm.find("metadaten")
            label = annex_label(norm_space(meta.findtext("enbez") or "")) if meta is not None else None
            if label in lacking:
                text = content_text(content_blocks(norm))
                if len(text) > 400 or (text and not text.startswith("(Fundstelle")):
                    out.setdefault(rec["graph_id"], {})[label] = text
                    counts["taken_from_xml"] += 1
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(counts, "->", OUT)


if __name__ == "__main__":
    main()
