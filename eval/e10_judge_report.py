# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""E10c What the two LLM judges say about the citation edges, and how far they can be trusted.

    python -I eval/e10_judge_report.py [JUDGE …]     -> data/eval/e10_llm_judge.json, data/eval/judge/disagreements.csv

JUDGE: the names of the judges' result files in data/eval/judge/ (default: DeepSeek-V4-Flash-0731,
Qwen3.5-397B-A17B-FP8).

1. Calibration (human gold from PaDaS-Lab): per judge, how often it accepts a correct link (sensitivity) and how
   often it rejects a near miss (specificity), with 95 % Wilson intervals.
2. Precision on the E8 sample, which stands for all edges: per stratum and overall, weighted by the size of each
   stratum. strict = "correct", lenient = "correct" or "partly". For the two judges together: a lower bound (both
   say correct), an upper bound (at least one does), and, once the disagreements are checked by a person, the
   adjudicated precision (the verdict both agree on, else the person's).
3. The same for the strata of what v1.0 added (annex texts, links to annexes, laws published after the snapshot,
   text sections), reported apart.
4. Agreement of the judges: Cohen's kappa over three verdicts and over correct / not correct.

disagreements.csv lists every sample edge on which the judges differ, for a person to decide (columns `human` and
`notes`). Running the report again keeps what was filled in.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import OUT, pct, wilson, write_result   # noqa: E402

DIR = OUT / "judge"
DEFAULT_JUDGES = ["DeepSeek-V4-Flash-0731", "Qwen3.5-397B-A17B-FP8"]
SHEET = DIR / "disagreements.csv"
SHEET_COLUMNS = ["id", "stratum", "citing_location", "citing_text", "target_location", "target_text",
                 "judge_a", "reason_a", "judge_b", "reason_b", "human", "notes"]


def load(name: str) -> dict:
    return {r["id"]: r for r in map(json.loads, (DIR / f"{name}.jsonl").open(encoding="utf-8"))}


def kappa(a: list, b: list) -> float | None:
    if not a:
        return None
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(a) | set(b)) / (n * n)
    return round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0


def weighted(rates: dict, population: dict) -> dict:
    """Overall rate from per-stratum (k, n), weighted by stratum population; normal-approximation 95 % interval."""
    total = sum(population[s] for s in rates)
    p = sum(population[s] / total * k / n for s, (k, n) in rates.items() if n)
    var = sum((population[s] / total) ** 2 * (k / n) * (1 - k / n) / n for s, (k, n) in rates.items() if n)
    half = 1.96 * math.sqrt(var)
    return {"pct": round(100 * p, 2), "ci95": [round(100 * max(0, p - half), 2), round(100 * min(1, p + half), 2)],
            "edges": sum(n for _, n in rates.values())}


def read_sheet() -> dict:
    if not SHEET.exists():
        return {}
    with SHEET.open(encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def main() -> None:
    names = sys.argv[1:] or DEFAULT_JUDGES
    judges = {n: load(n) for n in names}
    items = {r["id"]: r for f in ("sample", "calibration") for r in map(json.loads, (DIR / f"{f}.jsonl").open(encoding="utf-8"))}
    population = json.loads((DIR / "strata.json").read_text(encoding="utf-8"))["population"]
    a_name, b_name = names[0], names[1] if len(names) > 1 else names[0]
    A, B = judges[a_name], judges[b_name]
    result = {"judges": {n: {"model": next(iter(j.values()))["model"], "revision": next(iter(j.values()))["revision"]}
                         for n, j in judges.items()}}

    # 1. calibration
    cal = {}
    for n, j in judges.items():
        c = Counter()
        for i, it in items.items():
            if it["set"] != "calibration" or i not in j:
                continue
            v = j[i]["verdict"]
            c[f"{it['stratum']}:{v}"] += 1
            c[it["stratum"]] += 1
        sens, spec = c["positive:correct"], c["negative:wrong"]
        cal[n] = {"counts": dict(c),
                  "sensitivity_pct": pct(sens, c["positive"]), "sensitivity_ci95": wilson(sens, c["positive"]),
                  "specificity_pct": pct(spec, c["negative"]), "specificity_ci95": wilson(spec, c["negative"]),
                  "usable": pct(spec, c["negative"]) >= 90.0}
    result["calibration"] = cal

    # 2./3. precision
    sheet = read_sheet()
    human = {i: r["human"].strip().lower() for i, r in sheet.items() if r.get("human", "").strip()}
    sample = [i for i, it in items.items() if it["set"] in ("e8", "v1") and i in A and i in B]
    by_stratum = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    disagreements = []
    for i in sample:
        it, va, vb = items[i], A[i]["verdict"], B[i]["verdict"]
        s = it["stratum"]
        checks = {f"{a_name}:strict": va == "correct", f"{b_name}:strict": vb == "correct",
                  f"{a_name}:lenient": va in ("correct", "partly"), f"{b_name}:lenient": vb in ("correct", "partly"),
                  "both_correct": va == "correct" and vb == "correct",
                  "either_correct": "correct" in (va, vb)}
        if va == vb:
            final = va
        else:
            final = human.get(i)
            disagreements.append(i)
        if final is not None:
            checks["adjudicated:strict"] = final == "correct"
            checks["adjudicated:lenient"] = final in ("correct", "partly")
        for k, ok in checks.items():
            by_stratum[k][s][0] += ok
            by_stratum[k][s][1] += 1
    e8 = {s for i in sample if items[i]["set"] == "e8" for s in [items[i]["stratum"]]}
    precision = {}
    for k, strata in by_stratum.items():
        precision[k] = {"overall_e8": weighted({s: tuple(v) for s, v in strata.items() if s in e8}, population),
                        "v1_strata": {s: {"pct": pct(*v), "ci95": wilson(*v), "edges": v[1]}
                                      for s, v in sorted(strata.items()) if s not in e8}}
    n_checked = sum(1 for i in disagreements if i in human)
    result["precision"] = precision
    result["disagreements"] = {"edges": len(disagreements), "checked_by_a_person": n_checked}
    va = [A[i]["verdict"] for i in sample]
    vb = [B[i]["verdict"] for i in sample]
    result["agreement"] = {"kappa_3_verdicts": kappa(va, vb),
                           "kappa_correct_or_not": kappa([v == "correct" for v in va], [v == "correct" for v in vb]),
                           "raw_agreement_pct": pct(sum(x == y for x, y in zip(va, vb)), len(va))}

    # disagreements.csv (keep what a person filled in)
    rows = []
    for i in disagreements:
        it = items[i]
        old = sheet.get(i, {})
        rows.append({"id": i, "stratum": it["stratum"], "citing_location": it["citing_location"],
                     "citing_text": it["citing_text"], "target_location": it["target_location"],
                     "target_text": it["target_text"], "judge_a": A[i]["verdict"], "reason_a": A[i]["reason"],
                     "judge_b": B[i]["verdict"], "reason_b": B[i]["reason"],
                     "human": old.get("human", ""), "notes": old.get("notes", "")})
    with SHEET.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SHEET_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    write_result("e10_llm_judge", result)
    print(json.dumps({k: v for k, v in result.items() if k != "precision"}, ensure_ascii=False, indent=1))
    for k in ("both_correct", "either_correct", "adjudicated:strict", f"{a_name}:strict", f"{b_name}:strict"):
        if k in precision:
            print(k, precision[k]["overall_e8"])
    print(f"-> {SHEET} ({len(rows)} rows, {n_checked} checked)")


if __name__ == "__main__":
    main()
