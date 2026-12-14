# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Q2, Q9, Q11, Q12 NeuRIS: GesetzGraph's Sätze vs the official sentence ends, and how far the ELIs and eIds reach.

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
4. Missing ELIs. Could the ELIs that NeuRIS lacks be guessed from the laws' gazette references ("BGBl I 2013, 367" ->
   eli/bund/bgbl-1/2013/s367)? Only in part: some laws get one clear guess, others another law's ELI or
   none. GesetzGraph mints none (only the official publisher does).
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


def guess_eli(fundstelle: str) -> tuple[str, str] | None:
    """(the work ELI that NeuRIS's pattern gives a gazette reference, the gazette's year); None if the pattern does not
    apply (Reichsgesetzblatt, GDR gazette, …). Corrections ("; 1989 I 254", "(1994 I 2439)") are ignored.
    - until 2022, the page, within a larger act the law's own: "BGBl I 1991, 1606, 1677" -> …/bgbl-1/1991/s1677
    - since 2023, the issue and the law's page in it: "BGBl I 2026, Nr. 139, 33" -> …/bgbl-1/2026/139-33
    - Bundesanzeiger: "BAnz AT 23.12.2014 V1" -> …/banz-at/2014/1223v1; "BAnz 1990, Nr 168, 4613" -> …/banz/1990/168-4613"""
    f = re.sub(r"\s*[;(\[].*$", "", fundstelle).strip()
    if m := re.match(r"BGBl\.? ?(I{1,2})? ?(\d{4}) ?,? ?(Nr\.? ?)?(.+)$", f):
        part, year, issue, rest = m.groups()
        numbers = re.findall(r"\d+[a-z]?", rest)
        if not numbers:
            return None
        number = "-".join(dict.fromkeys((numbers[0], numbers[-1]))) if issue else f"s{numbers[-1]}"
        return f"eli/bund/bgbl{f'-{len(part)}' if part else ''}/{year}/{number}", year
    if m := re.match(r"BAnz AT (\d\d)\.(\d\d)\.(\d{4}) V(\d+)", f):
        return f"eli/bund/banz-at/{m[3]}/{m[2]}{m[1]}v{m[4]}", m[3]
    if m := re.match(r"BAnz (\d{4}),? Nr\.? ?(\d+)(?:, (\d+))?", f):
        return f"eli/bund/banz/{m[1]}/{m[2]}{f'-{m[3]}' if m[3] else ''}", m[1]
    return None


def eli_guess(eli_path: Path) -> dict:
    """Can the ELIs that NeuRIS lacks be guessed from the laws' gazette references (`guess_eli`)? For each law without an
    ELI: the guess is another law's too (several laws on one page), there is none, its year is unclear (enacted in one
    year, published in the next: NeuRIS takes now the one, now the other), or it is one clear guess, which only the
    publisher can confirm. For comparison, how many official ELIs the pattern reproduces, of all and of the clear guesses.
    The ELIs come from the ELI layer (data/eli/laws_eli.parquet); `fundstelle` from the build's law nodes (it is not
    in release 1.0.0: the laws' dates and references come with the next release). Laws in the build's order."""
    import pyarrow.parquet as pq
    eli_work = dict(zip(*pq.read_table(eli_path, columns=["law", "eli_work"]).to_pydict().values()))
    g = load_graph()
    laws = []
    for code in g.successors("Root"):
        d = g.nodes[code]
        guess, year = guess_eli(d.get("fundstelle") or "") or (None, None)
        laws.append((code, d.get("fundstelle"), guess, year == (d.get("ausfertigung_datum") or "")[:4], eli_work.get(code)))
    guesses = Counter(guess for _, _, guess, _, _ in laws if guess)
    official = set(eli_work.values())
    known, missing, examples = Counter(), Counter(), {}
    for code, fundstelle, guess, same_year, eli in laws:
        if eli:
            known["laws"] += 1
            known["reproduced"] += guess == eli
            if guess and guesses[guess] == 1 and same_year and (guess == eli or guess not in official):
                known["one_clear_guess"] += 1
                known["one_clear_guess_reproduced"] += guess == eli
            continue
        kind = ("no_guess" if not guess else "another_laws_too" if guesses[guess] > 1 or guess in official
                else "one_clear_guess" if same_year else "year_unclear")
        missing["laws"] += 1
        missing[kind] += 1
        examples.setdefault(kind, []).append([code, fundstelle, guess])
    return {"known": {**known, "reproduced_pct": pct(known["reproduced"], known["laws"]),
                      "one_clear_guess_reproduced_pct": pct(known["one_clear_guess_reproduced"], known["one_clear_guess"])}, "missing": dict(missing),
            "examples": {kind: rows[:10] for kind, rows in examples.items()}}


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
        "eli_guess": eli_guess(ELI / "laws_eli.parquet") if (ELI / "laws_eli.parquet").exists() else None,
        "examples": examples,
    }
    print(json.dumps({k: v for k, v in result.items() if k != "examples"}, ensure_ascii=False, indent=1))
    write_result("q02_neuris", result)


if __name__ == "__main__":
    main()
