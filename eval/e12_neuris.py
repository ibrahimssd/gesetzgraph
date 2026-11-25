# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""E12 NeuRIS: GesetzGraph's Sätze vs the official sentence ends, and how far the ELIs and eIds reach.

    python eval/e12_neuris.py      -> data/eval/e12_neuris.json

Reads data/eli/ (gesetz_graph.eli: laws_eli.parquet, node_eids.parquet, sentences.jsonl, REPORT.json).

1. Sentences. NeuRIS (the federal legal information portal) marks the end of every sentence in its LegalDocML.de XML
   (`<akn:marker refersTo="satzende"/>`). GesetzGraph's Satz level is derived by its own splitter. For every Absatz
   aligned with a NeuRIS paragraph, both sides are compared by the start of each sentence (its first five words, as in
   E2): start recall (official sentences whose start GesetzGraph has), start precision, Absätze that agree exactly.
   This is the check of E2 (8 laws with printed sentence numbers) on every law NeuRIS holds.
2. Reach. Laws with a NeuRIS ELI; units with an eId, per type; laws NeuRIS does not hold (BGB, GG, … in 2026).
3. Reference markup. How many of NeuRIS's LegalDocML.de files contain a reference element (`<akn:ref>`), and whether
   any points outside its own document: does the official source already link provisions? (It does not.)
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA, pct, wilson, write_result   # noqa: E402
from e2_official_xml import start_sig                 # noqa: E402

ELI = DATA / "eli"
NEURIS_XML = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "eval" / "neuris" / "xml"


def reference_markup(folder: Path) -> dict:
    """Files with any <akn:ref> element, and refs whose href leaves the document (not '#…')."""
    import re
    c = Counter()
    for f in sorted(folder.glob("*.xml")):
        hrefs = re.findall(rb"<akn:ref\b[^>]*?href=\"([^\"]*)\"", f.read_bytes())
        c["files"] += 1
        c["files_with_ref"] += bool(hrefs) or b"<akn:ref" in f.read_bytes()
        c["refs"] += len(hrefs)
        c["refs_outside_document"] += sum(1 for h in hrefs if not h.startswith(b"#"))
    return dict(c)


def main() -> None:
    import pyarrow.parquet as pq
    c, examples = Counter(), []
    with (ELI / "sentences.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            official, ours = r["neuris"], r["graph"]
            if not official or not ours:
                c["absatz_empty_side"] += 1
                continue
            o, g = Counter(start_sig(s) for s in official), Counter(start_sig(s) for s in ours)
            matched = sum((o & g).values())
            c["absaetze"] += 1
            c["official_sentences"] += len(official)
            c["graph_saetze"] += len(ours)
            c["starts_matched"] += matched
            exact = len(official) == len(ours) and matched == len(official)
            c["absatz_exact"] += exact
            if not exact:
                c["graph_fewer" if len(ours) < len(official) else "graph_more" if len(ours) > len(official)
                  else "same_count_other_starts"] += 1
                if len(examples) < 40:
                    examples.append({"absatz": r["absatz"], "neuris": [s[:80] for s in official[:4]],
                                     "graph": [s[:80] for s in ours[:4]]})
    r_, p_ = pct(c["starts_matched"], c["official_sentences"]), pct(c["starts_matched"], c["graph_saetze"])
    laws = pq.read_table(ELI / "laws_eli.parquet").to_pandas()
    eids = pq.read_table(ELI / "node_eids.parquet").to_pandas()
    report = json.loads((ELI / "REPORT.json").read_text(encoding="utf-8"))
    result = {
        "sentences": {**dict(c), "start_recall_pct": r_, "start_precision_pct": p_,
                      "start_f1": round(2 * r_ * p_ / (r_ + p_), 2) if r_ + p_ else 0,
                      "absatz_exact_pct": pct(c["absatz_exact"], c["absaetze"]),
                      "absatz_exact_ci95": wilson(c["absatz_exact"], c["absaetze"])},
        "laws_with_eli": len(laws), "law_matching": report.get("laws"),
        "eids": len(eids), "alignment": {k: v for k, v in report.items() if k != "laws"},
        "reference_markup": reference_markup(NEURIS_XML) if NEURIS_XML.exists() else None,
        "examples": examples,
    }
    print(json.dumps({k: v for k, v in result.items() if k != "examples"}, ensure_ascii=False, indent=1))
    write_result("e12_neuris", result)


if __name__ == "__main__":
    main()
