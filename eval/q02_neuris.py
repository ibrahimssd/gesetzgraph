# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Q2, Q8, Q11, Q12 NeuRIS: GesetzGraph's Sätze vs the official sentence ends, and how far the ELIs and eIds reach.

    python eval/q02_neuris.py      -> data/eval/q02_neuris.json

Reads data/eli/ (gesetz_graph.eli: laws_eli.parquet, node_eids.parquet, sentences.jsonl, REPORT.json).

1. Sentences. NeuRIS (the federal legal information portal) marks the end of every sentence in its LegalDocML.de XML
   (`<akn:marker refersTo="satzende"/>`). GesetzGraph's Satz level is derived by its own splitter. For every Absatz
   aligned with a NeuRIS paragraph, both sides are compared sentence by sentence, in full (every word, with the list a sentence
   introduces; punctuation, spacing, the Absatz marker and a printed sentence number are ignored): recall (official
   sentences GesetzGraph has), precision, Absätze with the same sentences. A wrong boundary fails every sentence it
   touches, and so does a different wording (NeuRIS serves other versions than the snapshot).
2. Reach. Laws with a NeuRIS ELI; units with an eId, per type; laws NeuRIS does not hold (BGB, GG, … in 2026).
3. Reference markup. How many of NeuRIS's LegalDocML.de files contain a reference element (`<akn:ref>`), and whether
   any points outside its own document: does the official source already link provisions? (It does not.)
4. ELI template. Could the work ELI be derived from the promulgation reference ("BGBl I 2013, 367" ->
   eli/bund/bgbl-1/2013/s367)? Share of NeuRIS's own work ELIs the template reproduces (and, for
   comparison, with more rules), and what it gives the laws NeuRIS lacks: the evidence for minting no ELI for them (only the
   official publisher mints ELIs, and they cannot be derived reliably).
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA, TOKEN_RE, load_graph, pct, wilson, write_result   # noqa: E402
from q01_official_xml import ABS_RE   # noqa: E402

ELI = DATA / "eli"
NEURIS_XML = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "eval" / "neuris" / "xml"
LEFTOVER_NUMBER_RE = re.compile(r"^\s*\d{1,2}\s+(?=[A-ZÄÖÜ§])")


def sentence_words(text: str) -> tuple:
    """All words of a sentence (Absatz marker and a leftover sentence number "6 Für …" removed)."""
    return tuple(TOKEN_RE.findall(LEFTOVER_NUMBER_RE.sub("", ABS_RE.sub("", text or ""))))


def simple_eli(fundstelle: str) -> str | None:
    """The template: "BGBl I 2013, 367" -> eli/bund/bgbl-1/2013/s367 (year and first page); None if it does not apply."""
    m = re.match(r"BGBl (I|II) (\d{4}), (\d+)", fundstelle)
    return f"eli/bund/bgbl-{len(m.group(1))}/{m.group(2)}/s{m.group(3)}" if m else None


def extended_eli(fundstelle: str) -> str | None:
    """The template with two more rules: the law's own page within a larger act ("1991, 1606, 1677" -> …/1991/s1677),
    and since 2023 the issue ("2026, Nr. 208" -> …/2026/208; "Nr. 139, 33" -> …/139-33)."""
    m = re.match(r"BGBl\.? (I|II) (\d{4}),? (Nr\.? ?)?(\d+)(?:, (\d+))?", fundstelle)
    if not m:
        return None
    part, year, issue, first, own = m.groups()
    number = f"{first}-{own}" if issue and own else first if issue else f"s{own or first}"
    return f"eli/bund/bgbl-{len(part)}/{year}/{number}"


def eli_template(eli_path: Path) -> dict:
    """How many work ELIs equal the template (`simple_eli`, and with more rules `extended_eli`) of the law's
    `fundstelle`, and what the template gives the laws without an ELI: none, one that another law has or gets too, or a
    unique one (which only the publisher could confirm).
    The ELIs come from the ELI layer (data/eli/laws_eli.parquet); `fundstelle` from the build's law nodes (it is not
    in release 1.0.0: the laws' dates and references come with the next release). Laws in the build's order."""
    import pyarrow.parquet as pq
    eli_work = dict(zip(*pq.read_table(eli_path, columns=["law", "eli_work"]).to_pydict().values()))
    g = load_graph()
    laws = [{"fundstelle": g.nodes[c].get("fundstelle") or "", "eli_work": eli_work.get(c)} for c in g.successors("Root")]
    derived = Counter(simple_eli(r["fundstelle"]) for r in laws)
    official = {r["eli_work"] for r in laws if r["eli_work"]}
    c, examples = Counter(), {}
    for r in laws:
        guess = simple_eli(r["fundstelle"])
        if not r["eli_work"]:
            c["no_eli: " + ("nothing derived" if guess is None else
                            "derived, shared with another law" if derived[guess] > 1 or guess in official else
                            "derived, unique")] += 1
            continue
        c["laws_with_eli"] += 1
        c["extended_match"] += extended_eli(r["fundstelle"]) == r["eli_work"]
        if guess == r["eli_work"]:
            c["template_match"] += 1
        else:
            kind = ("no page reference (since 2023: issue number)" if not guess and "Nr" in r["fundstelle"]
                    else "historical (date + FNA number)" if "/hist/" in r["eli_work"]
                    else "other gazette (BAnz, …)" if not guess
                    else "another page of the act (Artikelgesetz)")
            c[f"mismatch: {kind}"] += 1
            examples.setdefault(kind, [r["fundstelle"], r["eli_work"]])
    return {**dict(c), "pct_template_match": pct(c["template_match"], c["laws_with_eli"]),
            "pct_extended_match": pct(c["extended_match"], c["laws_with_eli"]), "examples": examples}


def reference_markup(folder: Path) -> dict:
    """Files with any <akn:ref> element, and refs whose href leaves the document (not '#…')."""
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
            o, g = Counter(sentence_words(s) for s in official), Counter(sentence_words(s) for s in ours)
            matched = sum((o & g).values())
            c["absaetze"] += 1
            c["official_sentences"] += len(official)
            c["graph_saetze"] += len(ours)
            c["sentences_matched"] += matched
            exact = len(official) == len(ours) and matched == len(official)
            c["absatz_exact"] += exact
            if not exact:
                c["graph_fewer" if len(ours) < len(official) else "graph_more" if len(ours) > len(official)
                  else "same_count_other_words"] += 1
                if len(examples) < 40:
                    examples.append({"absatz": r["absatz"], "neuris": [s[:80] for s in official[:4]],
                                     "graph": [s[:80] for s in ours[:4]]})
    r_, p_ = pct(c["sentences_matched"], c["official_sentences"]), pct(c["sentences_matched"], c["graph_saetze"])
    laws = pq.read_table(ELI / "laws_eli.parquet").to_pandas()
    eids = pq.read_table(ELI / "node_eids.parquet").to_pandas()
    report = json.loads((ELI / "REPORT.json").read_text(encoding="utf-8"))
    result = {
        "sentences": {**dict(c), "recall_pct": r_, "precision_pct": p_,
                      "f1": round(2 * r_ * p_ / (r_ + p_), 2) if r_ + p_ else 0,
                      "absatz_exact_pct": pct(c["absatz_exact"], c["absaetze"]),
                      "absatz_exact_ci95": wilson(c["absatz_exact"], c["absaetze"])},
        "laws_with_eli": len(laws), "law_matching": report.get("laws"),
        "eids": len(eids), "alignment": {k: v for k, v in report.items() if k != "laws"},
        "reference_markup": reference_markup(NEURIS_XML) if NEURIS_XML.exists() else None,
        "eli_template": eli_template(ELI / "laws_eli.parquet") if (ELI / "laws_eli.parquet").exists() else None,
        "examples": examples,
    }
    print(json.dumps({k: v for k, v in result.items() if k != "examples"}, ensure_ascii=False, indent=1))
    write_result("q02_neuris", result)


if __name__ == "__main__":
    main()
