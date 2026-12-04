# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Q15–Q16 Court layer: GesetzGraph's links from court decisions vs Open Legal Data's own case→law links.

    python eval/q15_courts.py        -> data/eval/q15_courts.json

Open Legal Data (OLD, dump-20260520) links 423,941 decisions to laws at § level (6.36M case→law edges). The court
layer (gesetz_graph/decisions.py, data/decisions/) links the same decisions to the cited node. Both sides become
distinct (decision, law, § / Art. / Anlage) triples, on the laws both resources have; no annotation is needed.

1. Agreement: triples on both sides, OLD only, GesetzGraph only; recall of OLD's triples.
2. Why OLD-only triples are missing, from GesetzGraph's own log of unlinked references (decision_unlinked.jsonl):
   the reference was found but not linked (with its reason: the cited Absatz/Nummer does not exist in the snapshot
   wording, the law is not resolved, …) or not found at all.
3. Depth: of the GesetzGraph links behind shared triples, the share that point below the § (OLD cannot).
4. By jurisdiction, level of appeal and decision year: recall, depth, and the rate of `sub_reference_not_found`
   (a cited unit that does not exist in the snapshot wording: expected to rise with the decision's age).
"""
from __future__ import annotations

import glob
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA, pct, write_result                         # noqa: E402
from q13_open_legal_data import DUMP, OLD, RELEASE, gg_unit, load_old_books, norm_num, old_unit   # noqa: E402

DECISIONS = DATA / "decisions"
REF_RE = re.compile(r"^(?:§|Art\.?)\s*(?P<num>\d+[a-z]?)\b.*?\s(?P<law>[A-ZÄÖÜ][\wÄÖÜäöüß./-]*(?:\s\d{4})?)\s*$")


def main() -> None:
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    # laws: OLD book -> GesetzGraph code (as in Q13), and abbreviations -> code (to read unlinked references)
    laws = pq.read_table(RELEASE / "laws.parquet", columns=["id", "jurabk", "amtabk", "url"]).to_pylist()
    by_jurabk = {r["jurabk"]: r["id"] for r in laws if r["jurabk"]}
    by_abbr = {**{(r["amtabk"] or "").lower(): r["id"] for r in laws if r["amtabk"]},
               **{r["jurabk"].lower(): r["id"] for r in laws if r["jurabk"]}}
    by_bjnr = {m.group(1): r["id"] for r in laws if (m := re.search(r"/(BJNR\w{9})", r["url"] or ""))}
    books, _ = load_old_books()
    book_map = {}
    for slug, b in books.items():
        code = by_jurabk.get(b["code"]) or by_bjnr.get(b["bjnr"])
        if code:
            book_map[slug] = code

    dec = pq.read_table(DECISIONS / "decisions.parquet",
                        columns=["decision_id", "slug", "jurisdiction", "level_of_appeal", "date"]).to_pandas()
    slug_of = dict(zip(dec.decision_id, dec.slug))
    info = {r.slug: (r.jurisdiction or "?", r.level_of_appeal or "?", (r.date or "????")[:4])
            for r in dec.itertuples()}

    # OLD triples
    files = sorted(glob.glob(str(OLD / "legal-citation-graph-germany" / DUMP / "*.parquet")))
    old, old_out = set(), Counter()
    for f in files:
        t = pq.read_table(f, columns=["from_type", "from_slug", "to_type", "to_law_book_slug", "to_law_book_code",
                                      "to_slug"])
        t = t.filter(pc.and_(pc.equal(t["from_type"], "Case"), pc.equal(t["to_type"], "Law")))
        for r in t.to_pylist():
            code = book_map.get(r["to_law_book_slug"]) or by_jurabk.get(r["to_law_book_code"])
            unit = old_unit(r["to_slug"])
            if r["from_slug"] not in info:
                old_out["decision not in dump"] += 1
            elif code is None:
                old_out["law not in GesetzGraph"] += 1
            elif unit is None:
                old_out["target is not a § / Art. / Anlage"] += 1
            else:
                old.add((r["from_slug"], code, unit))
    codes_in_scope = {c for _, c, _ in old}

    # GesetzGraph triples, and the depth of their links
    cites = pq.read_table(DECISIONS / "decision_cites.parquet",
                          columns=["decision_id", "target", "target_level", "found_by"]).to_pandas()
    ours, below = set(), defaultdict(lambda: [0, 0])
    for did, target, level, found_by in cites.itertuples(index=False):
        u = gg_unit(target)
        if u is None:
            continue
        key = (slug_of[did], u[0], u[1])
        ours.add(key)
        b = below[key]
        b[0] += 1
        b[1] += level not in ("Paragraf", "Anlage")
    ours_scope = {k for k in ours if k[1] in codes_in_scope}
    both, old_only, ours_only = old & ours_scope, old - ours_scope, ours_scope - old

    # why OLD-only triples are missing: our unlinked references of the same decision, law and §
    unlinked = defaultdict(set)
    with (DECISIONS / "decision_unlinked.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            m = REF_RE.match(r.get("ref") or "")
            if not m:
                continue
            code = by_abbr.get(m.group("law").lower())
            if code:
                unlinked[(slug_of.get(r["decision_id"]), code, ("para", norm_num(m.group("num"))))].add(r["outcome"])
    why = Counter()
    for key in old_only:
        reasons = unlinked.get(key)
        why[sorted(reasons)[0] if reasons else "not found by GesetzGraph's finder"] += 1

    # by jurisdiction, level, year
    groups = {"jurisdiction": 0, "level_of_appeal": 1, "year": 2}
    by = {g: defaultdict(Counter) for g in groups}
    for key in old:
        for g, i in groups.items():
            c = by[g][info[key[0]][i]]
            c["old"] += 1
            c["both"] += key in ours_scope
    sub_nf = Counter(json.loads(line).get("decision_id") for line in (DECISIONS / "decision_unlinked.jsonl").open(encoding="utf-8")
                     if '"sub_reference_not_found"' in line)
    linked_per = Counter(cites.decision_id)
    year_drift = defaultdict(lambda: [0, 0])
    for did, n in sub_nf.items():
        year_drift[info[slug_of[did]][2]][0] += n
    for did, n in linked_per.items():
        year_drift[info[slug_of[did]][2]][1] += n
    shared_links = [below[k] for k in both]
    result = {
        "old_triples": len(old), "old_out_of_scope": dict(old_out), "gg_triples_in_scope": len(ours_scope),
        "gg_triples_all": len(ours), "both": len(both), "old_only": len(old_only), "gg_only": len(ours_scope - old),
        "pct_old_recall": pct(len(both), len(old)), "pct_gg_in_old": pct(len(both), len(ours_scope)),
        "why_old_only": dict(why.most_common()),
        "pct_why_old_only": {k: pct(v, len(old_only)) for k, v in why.most_common()},
        "shared_links_below_section_pct": pct(sum(b for _, b in shared_links), sum(a for a, _ in shared_links)),
        "by": {g: {k: {**dict(v), "recall_pct": pct(v["both"], v["old"])} for k, v in sorted(d.items())}
               for g, d in by.items()},
        "sub_reference_not_found_per_100_links_by_year": {y: round(100 * a / max(1, b), 2)
                                                          for y, (a, b) in sorted(year_drift.items())},
    }
    print(json.dumps({k: v for k, v in result.items() if k != "by"}, ensure_ascii=False, indent=1))
    write_result("q15_courts", result)


if __name__ == "__main__":
    main()
