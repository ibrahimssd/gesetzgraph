# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Extract the list of all law codes (IDs + links) from the corpus (records in the bundesrecht format; release 1.0.0:
the official XML of 3 Dec 2026, converted by gii_to_records.py --standalone).

The list is used by the graph builder (src/gesetz_graph) to find a code by name and its corpus file;
the folder (complete / no_sections) and file come from src/preprocess/filter_codes.py.

Reads $BGKG_DATA/hf/bundesrecht/gesetze.jsonl (offline, no network) and, if present,
$BGKG_DATA/codes/_index.json (written by filter_codes.py) and $BGKG_DATA/codes/gii_new/_index.json (laws added to
a corpus because they were published after it, converted by gii_to_records.py without --standalone), and writes

    $BGKG_DATA/law_codes.json              {"generated", "source", "count", "folders", "codes": [...]}
    $BGKG_DATA/law_codes.csv               same records, one row per law
    $BGKG_DATA/logs/extract_law_codes.log  one "LAW | graph_id | jurabk | folder | html_url" line per law

Record fields:
    graph_id     upper-case id without spaces/punctuation ('SGB 5' -> 'SGB5', 'StVO 2013' -> 'STVO2013')
    jurabk, amtabk, slug (folder name on gesetze-im-internet.de, e.g. 'stvo_2013'), gesetze_id,
    langtitel, kurztitel, ausfertigung_datum,
    html_url (full-text page), index_url, download_url (XML zip),
    sections, units (§ + Art.), folder (complete / no_sections / gii_new / null), code_file,
    source       "bundesrecht" (a record of the bundesrecht corpus) or "gii_xml" (converted from the official XML by
                 gii_to_records.py, a whole corpus with --standalone or the laws of codes/gii_new/)
    successor_of / superseded_by   a law of gii_new that replaces a corpus law with the same official abbreviation
                 (BPolG of 22 October 2026 replaces BGSG 1994, whose amtabk is BPolG)

Usage (after `source env.sh`):
    python src/preprocess/extract_law_codes.py
    python src/preprocess/extract_law_codes.py --folder complete      # only codes in codes/complete/
"""
import argparse
import csv
import json
import logging
import os
import re
from collections import Counter
from datetime import date
from pathlib import Path

from filter_codes import law_title, law_url, safe_filename

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
DEFAULT_INPUT = DATA / "hf" / "bundesrecht" / "gesetze.jsonl"
DEFAULT_INDEX = DATA / "codes" / "_index.json"
GII_NEW_INDEX = DATA / "codes" / "gii_new" / "_index.json"
LOG_FILE = DATA / "logs" / "extract_law_codes.log"
BASE_URL = "https://www.gesetze-im-internet.de"

FIELDS = ["graph_id", "jurabk", "amtabk", "slug", "gesetze_id", "langtitel", "kurztitel", "ausfertigung_datum",
          "html_url", "index_url", "download_url", "sections", "units", "folder", "code_file", "source",
          "successor_of", "superseded_by"]

log = logging.getLogger("extract_law_codes")


def graph_id(jurabk: str) -> str:
    """'SGB 5' -> 'SGB5', 'StVO 2013' -> 'STVO2013', 'AFG§116G' -> 'AFGPAR116G'."""
    return re.sub(r"[^0-9A-ZÄÖÜ]", "", jurabk.replace("§", "PAR").upper())


def slug_of(url: str) -> str:
    """'https://www.gesetze-im-internet.de/stvo_2013/BJNR036710013.html' -> 'stvo_2013'."""
    parts = url.rstrip("/").split("/")
    return parts[-2] if len(parts) >= 2 else ""


def extract(input_path: Path, index_path: Path) -> list:
    """One record per law of the dataset (see FIELDS), sorted by jurabk; checks that every lookup key is unique."""
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else None
    if index is None:
        log.warning("no %s – run filter_codes.py first to get folders; folder stays null", index_path)

    with input_path.open(encoding="utf-8") as f:
        records = [law_record(law, (index or {}).get(law["jurabk"])) for law in map(json.loads, f)]
    records += gii_new_records(records)

    for key in ("graph_id", "slug", "jurabk"):  # every lookup key must be unique
        dups = [k for k, v in Counter(r[key] for r in records).items() if v > 1]
        if dups:
            raise ValueError(f"duplicate {key}: {dups[:10]}")
    # the code file names must match filter_codes.py
    for r in records:
        if r["code_file"] and not r["code_file"].endswith("/" + safe_filename(r["jurabk"]) + ".json"):
            raise ValueError(f"code_file mismatch for {r['jurabk']}: {r['code_file']}")
    return sorted(records, key=lambda r: r["jurabk"].lower())


def law_record(law: dict, entry: dict | None) -> dict:
    """The record of one law; `entry` is its line in codes/_index.json (None if filter_codes.py has not run)."""
    meta = law.get("metadaten") or {}
    url = law_url(law)
    slug = slug_of(url)
    return {
        "graph_id": graph_id(law["jurabk"]),
        "jurabk": law["jurabk"],
        "amtabk": meta.get("amtabk") or "",
        "slug": slug,
        "gesetze_id": law["gesetze_id"],
        "langtitel": law_title(law),
        "kurztitel": " ".join((meta.get("kurztitel") or "").split()),
        "ausfertigung_datum": meta.get("ausfertigung_datum") or "",
        "html_url": url,
        "index_url": f"{BASE_URL}/{slug}/index.html" if slug else "",
        "download_url": (law.get("quelle") or {}).get("download_url") or "",
        "sections": len(law.get("sections") or []),
        "units": entry.get("units") if entry else None,
        "folder": entry["folder"] if entry else None,
        "code_file": f"codes/{entry['file']}" if entry else None,
        "source": (law.get("quelle") or {}).get("source") or "bundesrecht",   # gii_to_records.py marks its records
        "successor_of": "",
        "superseded_by": "",
    }


def gii_new_records(corpus: list[dict]) -> list[dict]:
    """Records of the laws in codes/gii_new/ (none if gii_to_records.py has not run).

    A new law replaces a corpus law when both carry the same official abbreviation (amtabk); yearly series such as
    "RWBestV 2025" / "RWBestV 2026" have different ones and are separate laws.
    """
    if not GII_NEW_INDEX.exists():
        return []
    by_amtabk = {}
    for r in corpus:
        if r["amtabk"]:
            by_amtabk.setdefault(r["amtabk"], []).append(r)
    out = []
    for jurabk, entry in json.loads(GII_NEW_INDEX.read_text(encoding="utf-8")).items():
        law = json.loads((DATA / entry["file"]).read_text(encoding="utf-8"))
        rec = law_record(law, {"units": entry["units"], "folder": "gii_new",
                               "file": entry["file"].split("codes/", 1)[1]})
        rec["source"] = "gii_xml"
        rec["download_url"] = (law.get("quelle") or {}).get("download_url") or ""
        old = by_amtabk.get(rec["amtabk"], []) if rec["amtabk"] else []
        if len(old) == 1:
            rec["successor_of"] = old[0]["jurabk"]
            old[0]["superseded_by"] = rec["jurabk"]
        out.append(rec)
    return out


def write(records: list, output_dir: Path, input_path: Path):
    """law_codes.json and law_codes.csv in `output_dir`, and one log line per law."""
    output_dir.mkdir(parents=True, exist_ok=True)
    folders = Counter(str(r["folder"]) for r in records)
    payload = {
        "generated": date.today().isoformat(),
        "source": (f"harshildarji/bundesrecht ({input_path.name})" if any(r["source"] == "bundesrecht" for r in records)
                   else f"official XML of gesetze-im-internet.de, converted by gii_to_records.py ({input_path.name})"),
        "count": len(records),
        "folders": dict(folders),
        "codes": records,
    }
    (output_dir / "law_codes.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output_dir / "law_codes.csv").open("w", encoding="utf-8", newline="") as g:
        w = csv.DictWriter(g, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(records)
    for r in records:
        log.info("LAW | %s | %s | %s | %s", r["graph_id"], r["jurabk"], r["folder"], r["html_url"])
    log.info("wrote %d codes %s -> %s", len(records), dict(folders), output_dir)
    return folders


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    ap.add_argument("--index", type=Path, default=DEFAULT_INDEX, help="codes/_index.json from filter_codes.py")
    ap.add_argument("--output-dir", type=Path, default=DATA)
    ap.add_argument("--folder", choices=["complete", "no_sections"],
                    help="export only codes of this folder")
    args = ap.parse_args()

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(LOG_FILE, mode="w", encoding="utf-8")])
    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)
    logging.getLogger().addHandler(console)

    records = extract(args.input, args.index)
    if args.folder:
        records = [r for r in records if r["folder"] == args.folder]
    folders = write(records, args.output_dir, args.input)
    print(f"wrote {len(records)} codes to {args.output_dir / 'law_codes.json'} and law_codes.csv "
          f"({', '.join(f'{v} {k}' for k, v in folders.most_common())}; log: {LOG_FILE})")
    
    # one jurabk per line, e.g. as input for scripts that take a list of codes
    codes_txt = args.output_dir / "law_codes.txt"
    with codes_txt.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(f"{r['jurabk']}\n")
    print(f"wrote {len(records)} codes to {codes_txt}")


if __name__ == "__main__":
    main()
