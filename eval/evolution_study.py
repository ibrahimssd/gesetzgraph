# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Evolution 2019 -> 2026, with the noise of the method measured first.

    python eval/evolution_study.py      -> data/eval/evolution_study.json

Inputs (all built before, see paper-v1-plan.md, P4):
- data/changes/REPORT.json            gesetz_graph.changes: graph of 2019-06-10 vs graph of 2026-05-01, both converted
                                      from the official XML archived by QuantLaw (same converter, same builder)
- $BGKG_TEMP/eval/quantlaw/control_vs_v1/REPORT.json
                                      the same comparison for one day (2026-05-01): the release, built from the
                                      bundesrecht corpus, vs the QuantLaw graph of that day. Every "change" there is a
                                      difference of the two parsers, not of the law: the noise a cross-source comparison
                                      would have. This study avoids it by comparing QuantLaw with QuantLaw.
- $BGKG_TEMP/eval/quantlaw/2019-06-10/root/eval/v10_source_fidelity.json
                                      V10 on the 2019 graph (words of the 2019 corpus kept in the graph)
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA, pct, write_result   # noqa: E402

Q = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "eval" / "quantlaw"


def aligned_unchanged(report: dict) -> dict:
    """Per level: the share of units present in both graphs whose text is unchanged."""
    out = {}
    for level, c in report["units_by_level_and_status"].items():
        both = c.get("unchanged", 0) + c.get("changed", 0)
        out[level] = {"aligned": both, "unchanged": c.get("unchanged", 0), "changed": c.get("changed", 0),
                      "pct_unchanged": pct(c.get("unchanged", 0), both)}
    return out


def main() -> None:
    evo = json.loads((DATA / "changes" / "REPORT.json").read_text(encoding="utf-8"))
    noise = json.loads((Q / "control_vs_v1" / "REPORT.json").read_text(encoding="utf-8"))
    q1 = json.loads((Q / "2019-06-10" / "root" / "eval" / "v10_source_fidelity.json").read_text(encoding="utf-8"))
    result = {
        "snapshots": {"old": "2019-06-10 (QuantLaw tag, commit 33c2736b)", "new": "2026-05-01 (QuantLaw tag, commit 43c28d18)"},
        "laws": evo["laws"],
        "units": aligned_unchanged(evo),
        "status": evo["units_by_level_and_status"],
        "edges": {**evo["edges"], "pct_growth": pct(evo["edges"]["new"] - evo["edges"]["old"], evo["edges"]["old"]),
                  "pct_cross_law_growth": pct(evo["edges"]["cross_law_new"] - evo["edges"]["cross_law_old"],
                                              evo["edges"]["cross_law_old"])},
        "amendment_impact": {"changed_paragrafen": evo["changed_paragrafen"],
                             "changed_paragrafen_cited_2026": evo["changed_paragrafen_cited"],
                             "citations_into_changed_paragrafen_2026": evo["citations_into_changed_paragrafen"]},
        "most_changed_laws": evo["most_changed_laws"],
        "noise_same_day_cross_source": {"units": aligned_unchanged(noise), "edges": noise["edges"]},
        "q1_2019": {k: q1.get(k) for k in ("token_recall_pct", "token_precision_pct", "words_lost", "units_losing_words")},
    }
    print(json.dumps({k: v for k, v in result.items() if k != "most_changed_laws"}, ensure_ascii=False, indent=1))
    write_result("evolution_study", result)


if __name__ == "__main__":
    main()
