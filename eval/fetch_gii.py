# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Download the official XML (gesetze-im-internet.de) of every law in the graph, for experiment E2.

    python eval/fetch_gii.py            # all laws of the graph; resumable (existing files are skipped)
    python eval/fetch_gii.py 50         # only the first 50 (a test)
    python eval/fetch_gii.py --missing  # the documents of the corpus that are NOT in the graph (coverage study)

Only the XML member of each xml.zip is kept (images are dropped): $BGKG_TEMP/eval/gii_xml/<graph_id>.xml.
Polite: one request at a time, at most 2 per second. A log of every law is written to gii_xml/_fetch_log.json.
"""
from __future__ import annotations

import io
import json
import sys
import time
import urllib.request
import zipfile

from common import GII_XML, law_records, load_graph

PAUSE = 0.5            # seconds between requests


def main() -> None:
    missing = "--missing" in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    limit = int(args[0]) if args else None
    g = load_graph()
    built = {n for n in g.successors("Root")}
    records = [r for r in law_records() if (r["graph_id"] in built) != missing][:limit]
    GII_XML.mkdir(parents=True, exist_ok=True)
    log_path = GII_XML / "_fetch_log.json"
    log = json.loads(log_path.read_text()) if log_path.exists() else {}
    start = time.time()
    for i, r in enumerate(records, 1):
        target = GII_XML / f"{r['graph_id']}.xml"
        if target.exists():
            continue
        try:
            req = urllib.request.Request(r["download_url"], headers={"User-Agent": "gesetzgraph-quality-check"})
            data = urllib.request.urlopen(req, timeout=60).read()
            z = zipfile.ZipFile(io.BytesIO(data))
            xml = [n for n in z.namelist() if n.lower().endswith(".xml")]
            target.write_bytes(z.read(xml[0]))
            log[r["graph_id"]] = {"ok": True, "zip_bytes": len(data), "xml_members": len(xml)}
        except Exception as e:                       # noqa: BLE001 - keep going, log the law
            log[r["graph_id"]] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
        if i % 100 == 0:
            log_path.write_text(json.dumps(log, ensure_ascii=False, indent=0))
            print(f"[{i}/{len(records)}] {time.time() - start:.0f} s", flush=True)
        time.sleep(PAUSE)
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=0))
    ok = sum(1 for v in log.values() if v["ok"])
    print(f"done: {ok} of {len(log)} laws downloaded to {GII_XML}")


if __name__ == "__main__":
    main()
