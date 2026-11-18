# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Smoke-test the harshildarji/bundesrecht dataset: the counts from its dataset card, unique IDs, the StVO § 2
Abs. 3a layout (three lists in one `nummer` list), and that every `listenende` index points into its list.

Usage (after `source env.sh`):
    python src/preprocess/validate_dataset.py         # uses the local copy in $BGKG_DATA/hf/bundesrecht
    python src/preprocess/validate_dataset.py --hub   # loads straight from the Hugging Face Hub

Output is printed and written to $BGKG_DATA/logs/validate_dataset.log; the exit code is 1 if a check fails.
"""
import argparse
import logging
import os
import sys
from collections import Counter
from pathlib import Path

from datasets import load_dataset

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
LOCAL_JSONL = DATA / "hf" / "bundesrecht" / "gesetze.jsonl"
LOG_FILE = DATA / "logs" / "validate_dataset.log"

log = logging.getLogger("validate_dataset")
failures = []                                   # messages of the checks that failed


def check(cond, msg):
    """Log one check as PASS or FAIL (failed ones are collected in `failures`)."""
    log.info("%s %s", "PASS" if cond else "FAIL", msg)
    if not cond:
        failures.append(msg)


def load(use_hub):
    """The dataset as a Hugging Face Dataset: the local copy if there is one, else from the Hub."""
    if use_hub or not LOCAL_JSONL.exists():
        log.info("Loading from Hub: harshildarji/bundesrecht")
        return load_dataset("harshildarji/bundesrecht", split="train")
    log.info("Loading local file: %s", LOCAL_JSONL)
    return load_dataset("json", data_files=str(LOCAL_JSONL), split="train")


def count_structure(sections):
    """Counts of sections, §§, blocks (Absätze), Nummern, Buchstaben and Unterbuchstaben of one law."""
    c = Counter()
    for sec in sections:
        c["sections"] += 1
        if (sec.get("paragraf") or "").startswith("§"):
            c["paragraf_§"] += 1
        for block in sec.get("content") or []:
            c["absatz"] += 1
            for nr in block.get("nummer") or []:
                c["nummer"] += 1
                for bu in nr.get("buchstaben") or []:
                    c["buchstaben"] += 1
                    c["unterbuchstaben"] += len(bu.get("unterbuchstaben") or [])
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hub", action="store_true", help="load from the Hub instead of the local copy")
    args = ap.parse_args()

    gesetze = load(args.hub)
    log.info("Columns: %s", gesetze.column_names)

    # --- checks from the dataset card ---
    log.info("Total laws: %d", len(gesetze))
    check(len(gesetze) == 6873, "6873 laws")

    bgb = gesetze[787]
    log.info("Index 787: %s (%s)", bgb["metadaten"]["langtitel"], bgb["jurabk"])
    check(bgb["metadaten"]["langtitel"] == "Bürgerliches Gesetzbuch", "gesetze[787] is the BGB")

    # --- general integrity ---
    ids = gesetze["gesetze_id"]
    check(len(set(ids)) == len(ids), "gesetze_id unique")
    check(all("::" in i for i in ids), "gesetze_id has JURABK::XMLBASENAME format")
    empty = sum(1 for s in gesetze["sections"] if not s)
    log.info("Laws without sections: %d", empty)

    # --- StVO (stored as 'StVO 2013') ---
    jurabk = gesetze["jurabk"]
    check("StVO 2013" in jurabk, "StVO present as 'StVO 2013'")
    if "StVO 2013" in jurabk:
        stvo = gesetze[jurabk.index("StVO 2013")]
        log.info("StVO: %s | %s", stvo["gesetze_id"], stvo["metadaten"]["langtitel"])
        paras = [s["paragraf"] for s in stvo["sections"]]
        log.info("StVO sections (%d): %s", len(paras), paras)
        check("§ 1" in paras and "§ 53" in paras, "StVO has § 1 .. § 53")
        log.info("StVO structure: %s", dict(count_structure(stvo["sections"])))
        sec2 = next(s for s in stvo["sections"] if s["paragraf"] == "§ 2")
        a3a = next(b for b in sec2["content"] if b["absatz"].startswith("(3a)"))
        # Abs. 3a holds three numbered lists (1-6, 1-2, 1-2) flattened into one `nummer` list;
        # the text between them sits in `listenende`, with start/end = 0-based indices into `nummer`.
        check(len(a3a["nummer"]) == 10, "StVO § 2 Abs. 3a has 10 Nummern (3 lists flattened)")
        spans = [(e["start"], e["end"]) for e in a3a["listenende"]]
        check(spans == [(5, 6), (7, 8), (9, None)], "StVO § 2 Abs. 3a listenende splits lists at 6/8/end")

    # --- listenende indices must point inside their child list ---
    bad_spans = 0
    for sections in gesetze["sections"]:
        for sec in sections:
            for block in sec.get("content") or []:
                n = len(block.get("nummer") or [])
                for e in block.get("listenende") or []:
                    if e["level"] == "absatz" and not (0 <= e["start"] < n and (e["end"] is None or e["start"] < e["end"] < n)):
                        bad_spans += 1
    check(bad_spans == 0, f"absatz-level listenende indices within nummer list ({bad_spans} bad)")

    # --- BGB structure ---
    log.info("BGB structure: %s", dict(count_structure(bgb["sections"])))

    log.info("=" * 60)
    if failures:
        log.error("%d check(s) failed: %s", len(failures), failures)
        sys.exit(1)
    log.info("All checks passed.")


if __name__ == "__main__":
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(LOG_FILE, mode="w", encoding="utf-8")],
    )
    log.info("Starting test...")
    main()
