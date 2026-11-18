# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Split the bundesrecht dataset into one JSON file per code (law), content unchanged.

    $BGKG_DATA/codes/complete/<jurabk>.json      laws with sections
    $BGKG_DATA/codes/no_sections/<jurabk>.json   laws without sections (no full-text page online)
    $BGKG_DATA/codes/_index.json                 jurabk -> folder, file, url, title, sections, units
    $BGKG_DATA/codes/00_REPORT.md                short report
    $BGKG_DATA/logs/filter_codes.log             one "LAW | jurabk | folder | title | url" line per law

Usage (after `source env.sh`):  python src/preprocess/filter_codes.py
Then run src/preprocess/extract_law_codes.py to refresh the shared law_codes.json.
"""
import json
import logging
import os
import re
from collections import Counter
from datetime import date
from pathlib import Path

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
INPUT = DATA / "hf" / "bundesrecht" / "gesetze.jsonl"
OUTPUT = DATA / "codes"
LOG_FILE = DATA / "logs" / "filter_codes.log"
FOLDERS = ("complete", "no_sections")
UNIT_RE = re.compile(r"^(§|Art\b|Art\.|Artikel\b)")

log = logging.getLogger("filter_codes")


def safe_filename(jurabk: str) -> str:
    """'StVO 2013' -> 'StVO_2013'; '/' and '§' replaced so every jurabk is a valid filename."""
    return re.sub(r"[^\w\-.]+", "_", jurabk.replace("§", "Par").strip()).strip("._") or "unnamed"


def law_title(law: dict) -> str:
    """The long title of a law ("Straßenverkehrs-Ordnung"), else its short title."""
    meta = law.get("metadaten") or {}
    return " ".join((meta.get("langtitel") or meta.get("kurztitel") or "").split())


def law_url(law: dict) -> str:
    """The law's full-text page on gesetze-im-internet.de ("" if the dataset has none)."""
    return (law.get("quelle") or {}).get("html_url") or ""


def main():
    """Empty both folders, write one file per law, then the index and the report."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        handlers=[logging.FileHandler(LOG_FILE, mode="w", encoding="utf-8")])
    for folder in FOLDERS:
        (OUTPUT / folder).mkdir(parents=True, exist_ok=True)
        for old in (OUTPUT / folder).glob("*.json"):
            old.unlink()

    index = {}
    with INPUT.open(encoding="utf-8") as f:
        for line in f:
            law = json.loads(line)
            sections = law.get("sections") or []
            folder = "complete" if sections else "no_sections"
            file = f"{folder}/{safe_filename(law['jurabk'])}.json"
            (OUTPUT / file).write_text(json.dumps(law, ensure_ascii=False, indent=2), encoding="utf-8")
            index[law["jurabk"]] = {
                "folder": folder,
                "file": file,
                "url": law_url(law),
                "langtitel": law_title(law),
                "sections": len(sections),
                "units": sum(1 for s in sections if UNIT_RE.match((s.get("paragraf") or "").strip())),
            }
            log.info("LAW | %s | %s | %s | %s", law["jurabk"], folder, law_title(law), law_url(law) or "-")

    written = sum(len(list((OUTPUT / d).glob("*.json"))) for d in FOLDERS)
    assert written == len(index), "two codes were written to the same filename"
    (OUTPUT / "_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")

    counts = Counter(e["folder"] for e in index.values())
    write_report(index, counts)
    log.info("wrote %d codes %s", len(index), dict(counts))
    print(f"wrote {len(index)} codes to {OUTPUT}: {counts['complete']} complete, {counts['no_sections']} no_sections")


def write_report(index: dict, counts: Counter):
    """codes/00_REPORT.md: the two folders and a few key codes."""
    key = [j for j in ("StVO 2013", "BGB", "StGB", "ZPO", "StPO", "GG") if j in index]
    lines = [
        "# Codes report", "",
        f"Generated {date.today().isoformat()} by `src/preprocess/filter_codes.py`. Code files are the original dataset records.",
        "",
        "| Folder | Rule | Codes |", "|---|---|---|",
        f"| `complete/` | law has sections | {counts['complete']} |",
        f"| `no_sections/` | law has no sections (mostly treaties; no full-text page online) | {counts['no_sections']} |",
        "", "## Key codes", "",
        "| Code | Title | Sections | Units (§ + Art.) | File |", "|---|---|---|---|---|",
        *[f"| [{j}]({index[j]['url']}) | {index[j]['langtitel']} | {index[j]['sections']} | {index[j]['units']} "
          f"| `{index[j]['file']}` |" for j in key],
    ]
    (OUTPUT / "00_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
