# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Fetch the NeuRIS legislation catalogue and the LegalDocML.de XML of every law (for the ELI alignment, P2).

    python src/preprocess/neuris_fetch.py [--out DIR]        (default $BGKG_TEMP/eval/neuris)
    -> DIR/catalog.json   every legislation item of the API (abbreviation, name, work/expression ELI, encodings)
       DIR/xml/<eli>.xml  the regelungstext of each item, named by its expression ELI (fetched files are kept)
       DIR/index.json     abbreviation -> {eli_work, eli_expression, name, legislation_date, date_published,
                          part_of, legal_force, file}

NeuRIS (rechtsinformationen.bund.de, run by DigitalService for the federal government) is in a test phase: the API is
open without a key and asks clients to stay below 600 requests per minute; this script makes at most about 8 per
second (6 threads, one shared pause).
The ELIs are minted by NeuRIS; GesetzGraph only reuses them.
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = "https://testphase.rechtsinformationen.bund.de"
TEMP = Path(os.environ.get("BGKG_TEMP", Path(__file__).resolve().parents[2] / "data" / "eval" / "tmp")) / "eval"
PAUSE = 0.12                     # at least this many seconds between two requests, over all threads (< 600 per minute)
THREADS = 6                      # requests take about 1 s each on the test server, so a few run side by side
_lock, _last = threading.Lock(), [0.0]


def _wait_turn() -> None:
    with _lock:
        wait = _last[0] + PAUSE - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "research-client (GesetzGraph)"})
    for attempt in range(5):
        try:
            _wait_turn()
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception:                                     # noqa: BLE001 - 503 when too fast, network hiccups
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"failed: {url}")


def xml_file(out: Path, item: dict) -> Path:
    """Where an item's XML is kept: named by its expression ELI, which is stable from run to run."""
    eli = item.get("legislationIdentifier") or item.get("abbreviation") or "unknown"
    return out / "xml" / (eli.replace("/", "_") + ".xml")


def catalog() -> list[dict]:
    items, page = [], 0
    while True:
        d = json.loads(get(f"{BASE}/v1/legislation?size=300&pageIndex={page}"))
        items += [m["item"] for m in d["member"]]
        if not d["view"].get("next"):
            return items
        page += 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=TEMP / "neuris")
    args = ap.parse_args()
    (args.out / "xml").mkdir(parents=True, exist_ok=True)
    items = catalog()
    (args.out / "catalog.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    print(f"{len(items)} items in the catalogue", flush=True)
    failed = []

    def fetch(i_it):
        i, it = i_it
        xml = [e["contentUrl"] for e in it.get("encoding") or [] if e.get("encodingFormat") == "application/xml"]
        f = xml_file(args.out, it)
        if xml and not f.exists():
            try:
                f.write_bytes(get(BASE + xml[0]))
            except RuntimeError:
                failed.append(it.get("abbreviation"))

    with ThreadPoolExecutor(THREADS) as pool:
        for n, _ in enumerate(pool.map(fetch, enumerate(items)), 1):
            if n % 500 == 0:
                print(f"{n}/{len(items)}", flush=True)
    index = {}
    for i, it in enumerate(items):
        f = xml_file(args.out, it)
        work = it.get("exampleOfWork") or {}
        index.setdefault(it.get("abbreviation") or f"#{i}", []).append({
            "eli_work": work.get("legislationIdentifier"), "eli_expression": it.get("legislationIdentifier"),
            "name": it.get("name"), "alternate_name": it.get("alternateName"),
            "legislation_date": work.get("legislationDate"), "date_published": work.get("datePublished"),
            "part_of": (work.get("isPartOf") or {}).get("name"), "legal_force": it.get("legislationLegalForce"),
            "file": f.name if f.exists() else None})
    (args.out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"index: {len(index)} abbreviations; failed downloads: {len(failed)} {failed[:10]}")


if __name__ == "__main__":
    main()
