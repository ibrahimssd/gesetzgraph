# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Download one snapshot of the official XML of gesetze-im-internet.de (GII): every document its table of contents lists.

    python src/preprocess/fetch_gii_snapshot.py                         # -> $BGKG_TEMP/gii-snapshots/<today>/
    python src/preprocess/fetch_gii_snapshot.py --limit 20              # a test with the first 20 documents
    python src/preprocess/fetch_gii_snapshot.py --compare-quantlaw REPO # afterwards: compare with QuantLaw's tag of that day

GII serves only today's version of each law, so a build from it can be reproduced later only from the very files it
read. This script keeps them in the layout of QuantLaw's daily archive (github.com/QuantLaw/gesetze-im-internet),
which `gii_to_records.py --standalone` reads:

    OUT/gii-toc.xml                      the table of contents, as served
    OUT/items/<slug>/<doknr>.xml         the XML member of each document's xml.zip (images are not kept)
    OUT/sources.json                     per file: slug, doknr, builddate, bytes, sha256, git blob sha1; failures;
                                         the times of the fetch; with --compare-quantlaw, the comparison

Polite: one request at a time, at most 2 per second, a generic user agent. Resumable: documents already in
OUT/items are not fetched again.

--compare-quantlaw REPO: a clone of QuantLaw's archive. The tag of the snapshot's day is fetched, and each XML file's
git blob hash is compared with the tag's (no checkout): identical, different, only here, only in the tag.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
TEMP = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp"))
GII = "https://www.gesetze-im-internet.de"
USER_AGENT = "gesetzgraph-builder"
PAUSE = 0.5                     # seconds between requests
RETRIES = 3


def get(url: str) -> bytes:
    """GET with a few retries (GII occasionally drops a connection)."""
    for attempt in range(1, RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            return urllib.request.urlopen(req, timeout=120).read()
        except Exception:                                    # noqa: BLE001 - retried, then raised
            if attempt == RETRIES:
                raise
            time.sleep(5 * attempt)
    raise RuntimeError("unreachable")


def git_blob_sha1(data: bytes) -> str:
    """The hash git gives this content as a file (to compare with QuantLaw's archive without a checkout)."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def toc_slugs(toc: bytes) -> list[str]:
    """Slugs in the order of the table of contents ("http://www.gesetze-im-internet.de/stvo_2013/xml.zip" -> stvo_2013)."""
    return [i.findtext("link").rstrip("/").split("/")[-2] for i in ET.fromstring(toc).iter("item")]


def file_entry(slug: str, path: Path) -> dict:
    data = path.read_bytes()
    head = data[:2000].decode("utf-8", "replace")
    builddate = re.search(r'builddate="(\d+)"', head)
    doknr = re.search(r'doknr="([^"]+)"', head)
    return {"slug": slug, "file": f"items/{slug}/{path.name}", "doknr": doknr.group(1) if doknr else path.stem,
            "builddate": builddate.group(1) if builddate else "", "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), "git_blob_sha1": git_blob_sha1(data)}


def fetch(out: Path, limit: int | None) -> None:
    (out / "items").mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    toc = get(f"{GII}/gii-toc.xml")
    (out / "gii-toc.xml").write_bytes(toc)
    slugs = toc_slugs(toc)[:limit]
    print(f"{len(slugs)} documents in the table of contents", flush=True)
    failed, t0 = {}, time.time()
    for i, slug in enumerate(slugs, 1):
        folder = out / "items" / slug
        if folder.is_dir() and any(folder.glob("*.xml")):
            continue
        try:
            z = zipfile.ZipFile(io.BytesIO(get(f"{GII}/{slug}/xml.zip")))
            members = [n for n in z.namelist() if n.lower().endswith(".xml")]
            if not members:
                raise ValueError("no XML in xml.zip")
            folder.mkdir(parents=True, exist_ok=True)
            for name in members:
                (folder / Path(name).name).write_bytes(z.read(name))
        except Exception as e:                               # noqa: BLE001 - keep going, log the document
            failed[slug] = f"{type(e).__name__}: {e}"[:300]
        if i % 250 == 0:
            print(f"[{i}/{len(slugs)}] {time.time() - t0:.0f} s, {len(failed)} failed", flush=True)
        time.sleep(PAUSE)
    files = [file_entry(s, p) for s in slugs for p in sorted((out / "items" / s).glob("*.xml"))]
    sources = {"source": f"{GII} (official XML, one xml.zip per document)", "toc_sha256": hashlib.sha256(toc).hexdigest(),
               "started": started, "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "documents": len(slugs), "files": len(files), "failed": failed, "items": files}
    (out / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done: {len(files)} XML files of {len(slugs)} documents, {len(failed)} failed -> {out}", flush=True)


def compare_quantlaw(out: Path, repo: Path, tag: str) -> None:
    """Compare the snapshot's XML with QuantLaw's tag of the same day, by git blob hash."""
    subprocess.run(["git", "-C", str(repo), "fetch", "-q", "origin", f"refs/tags/{tag}:refs/tags/{tag}"], check=True)
    listing = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", tag, "data/items"], check=True,
                             capture_output=True, text=True).stdout
    theirs = {}
    for line in listing.splitlines():
        meta, path = line.split("\t", 1)
        if path.lower().endswith(".xml"):
            theirs[path.removeprefix("data/")] = meta.split()[2]
    sources = json.loads((out / "sources.json").read_text(encoding="utf-8"))
    ours = {f["file"]: f["git_blob_sha1"] for f in sources["items"]}
    same = sorted(p for p in ours if theirs.get(p) == ours[p])
    differ = sorted(p for p in ours if p in theirs and theirs[p] != ours[p])
    sources["quantlaw"] = {"repository": "https://github.com/QuantLaw/gesetze-im-internet", "tag": tag,
                           "commit": subprocess.run(["git", "-C", str(repo), "rev-list", "-n", "1", tag], check=True,
                                                    capture_output=True, text=True).stdout.strip(),
                           "identical": len(same), "different": len(differ),
                           "only_here": len(set(ours) - set(theirs)), "only_in_tag": len(set(theirs) - set(ours)),
                           "different_files": differ[:200], "only_here_files": sorted(set(ours) - set(theirs))[:200],
                           "only_in_tag_files": sorted(set(theirs) - set(ours))[:200]}
    (out / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=1), encoding="utf-8")
    q = sources["quantlaw"]
    print(f"QuantLaw {tag}: {q['identical']} identical, {q['different']} different, {q['only_here']} only here, "
          f"{q['only_in_tag']} only in the tag")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=None, help="default: $BGKG_TEMP/gii-snapshots/<today>")
    ap.add_argument("--limit", type=int, default=None, help="only the first N documents (a test)")
    ap.add_argument("--compare-quantlaw", type=Path, default=None, metavar="REPO",
                    help="compare an existing snapshot with QuantLaw's tag of its day (no download from GII)")
    ap.add_argument("--tag", default=None, help="with --compare-quantlaw: the tag (default: the snapshot folder's name)")
    args = ap.parse_args()
    out = args.out or TEMP / "gii-snapshots" / date.today().isoformat()
    if args.compare_quantlaw:
        compare_quantlaw(out, args.compare_quantlaw, args.tag or out.name)
    else:
        fetch(out, args.limit)


if __name__ == "__main__":
    main()
