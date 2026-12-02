# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Amendment events: when each provision changed, and through which amending act, from the QuantLaw archive.

    python src/preprocess/amendment_events.py REPO [--out DIR] [--workers 48] [--laws stvo_2013 bgb]
        REPO: a clone of the `data` branch of github.com/QuantLaw/gesetze-im-internet (daily archive of the official
              XML of gesetze-im-internet.de since 2019-06-10, weekly until May 2020)
    -> DIR (default $BGKG_DATA/amendments/): amendments.parquet, REPORT.json

The consolidated text of a law changes when an amending act takes effect; the archive keeps every version it saw. For
each law (one folder data/items/<slug>/), its versions are read in order from the git history. The date of a version is
the scrape time in the commit subject ("scrape 2026-05-28T04:00:35"), not the commit date (back-filled for 2019-2020).
A version that differs from the one before only in its `builddate` attributes is skipped.

Each version is converted to a corpus record (gii_to_records.record_from_xml) and built into a tree (tree.add_code),
then compared with the version before at three levels (changes.units: §/Textabschnitt/Anlage, Absatz, Satz). Every unit
that is `changed`, `added`, `removed` or `moved` gives one event with the window [date of the version before, date of
this version]: the change happened in between, as published by gesetze-im-internet.de.

The act: gesetze-im-internet names the amending acts in the status notes. When an act is worked into the text, it
first appears as a note "Änderung durch Art. 1 V v. 20.4.2020 I 814 (Nr. 19) textlich nachgewiesen, dokumentarisch
noch nicht abschließend bearbeitet" (`Hinweis`); weeks or months later "Zuletzt geändert durch …" (`Stand`) follows. So
the act behind a change of the text is an act that is new in the notes of that version:
- `act` / `act_date`: the acts named by the notes of this version and not by those of the version before
  ("Art. 1 V v. 20.4.2020 I 814"; several are joined by " | ");
- `single_act`: True only if exactly one act is new - otherwise the change is not attributed to one act (it is never
  guessed);
A law whose XML leaves the archive for good gives one event `law_removed`; a law that first appears after the first
snapshot (2019-06-10) gives `law_added`. A law missing from some snapshots and back later (gaps in the archive) is
compared across the gap, with no removal.
- `note`: the provision's own footnote, when it names its wording ("idF d. Art. 1 Nr. 1 G v. 31.7.2011 I 1704 mWv
  6.8.2011") - the most direct statement of which act gave the provision its text.
"""
from __future__ import annotations

import argparse
import io
import json
import multiprocessing as mp
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import networkx as nx
import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

from extract_law_codes import graph_id                                  # noqa: E402
from gesetz_graph.changes import similarity, units                      # noqa: E402
from gesetz_graph.dates import iso, law_dates                           # noqa: E402
from gesetz_graph.legal_text_segmenter import LegalTextSegmenter         # noqa: E402
from gesetz_graph.tree import add_code                                  # noqa: E402
from gii_to_records import record_from_xml                              # noqa: E402

DATA = Path(os.environ.get("BGKG_DATA", HERE.parents[1] / "data"))
SCRAPE_RE = re.compile(r"scrape\s+(\d{4}-\d{2}-\d{2})")
ARCHIVE_START = "2019-06-10"                                   # the first snapshot of the archive
BUILDDATE_RE = re.compile(rb'\sbuilddate="\d+"')
IDF_RE = re.compile(r"\bidF\b|\bi\.d\.F\.|\bIdF\b")
_SEGMENTER = None


def git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def versions(repo: Path, slug: str) -> list[tuple[str, str]]:
    """[(commit, scrape date)] of one law, oldest first."""
    out = git(repo, "log", "--format=%H%x09%s", "--", f"data/items/{slug}").decode()
    rows = []
    for line in out.splitlines():
        sha, _, subject = line.partition("\t")
        m = SCRAPE_RE.search(subject)
        rows.append((sha, m.group(1) if m else ""))
    return rows[::-1]


def xml_at(repo: Path, sha: str, slug: str) -> bytes | None:
    """The law's XML file at one commit (its name is the document number, which may change)."""
    names = [n for n in git(repo, "ls-tree", "--name-only", sha, f"data/items/{slug}/").decode().split()
             if n.endswith(".xml")]
    return git(repo, "show", f"{sha}:{names[0]}") if names else None


def tree_of(xml: bytes, slug: str):
    """(graph with the one law, its record) for one version."""
    global _SEGMENTER
    _SEGMENTER = _SEGMENTER or LegalTextSegmenter()
    record = record_from_xml(io.BytesIO(xml), slug)
    g = nx.DiGraph()
    add_code(g, record, graph_id(record["jurabk"] or slug), _SEGMENTER)
    return g, record


ACT_RE = re.compile(r"\bdurch\s+(?P<act>(?:Art\.|§|Nr\.)?[^;]*?\bv\.\s*\d{1,2}\.\d{1,2}\.\d{4}(?:\s+[IV]+\s+(?:Nr\.\s*)?\d+)?)")


def _acts(record: dict) -> dict[str, str]:
    """The amending acts the status notes name ("Stand", "Hinweis", "Neuf"): {"Art. 1 V v. 20.4.2020 I 814": date}."""
    out = {}
    for s in law_dates(record)["stand"]:
        if s["typ"] in ("Stand", "Hinweis", "Neuf") and s["date"]:
            for m in ACT_RE.finditer(s["text"]):
                out[" ".join(m.group("act").split())] = iso(m.group("act")) or s["date"]
    return out


def _notes(record: dict) -> dict[str, str]:
    """§ label -> its footnote, when the footnote names the act that gave it its wording ("idF d. Art. … mWv …")."""
    out = {}
    for sec in record.get("sections") or []:
        text = " ".join(" ".join(str(x).split()) for x in sec.get("fussnoten") or [])
        if text and IDF_RE.search(text):
            out[" ".join((sec.get("paragraf") or "").split())] = text
    return out


def law_events(args: tuple[str, str]) -> tuple[list[dict], Counter]:
    """All amendment events of one law (in a worker)."""
    repo, slug = Path(args[0]), args[1]
    stats, events = Counter(), []
    prev = None                                                # (date, units, acts, xml without builddate)
    law_event = lambda change, frm, to, record: {
        "slug": slug, "jurabk": record["jurabk"] if record else None,
        "graph_id": graph_id(record["jurabk"] or slug) if record else None, "path": "", "level": "law", "id": None,
        "change": change, "similarity": None, "window_from": frm, "window_to": to, "act": None, "act_date": None,
        "single_act": False, "note": None}
    record, history, missing_since, seen = None, versions(repo, slug), None, False
    for sha, date in history:
        try:
            xml = xml_at(repo, sha, slug)
        except subprocess.CalledProcessError:
            xml = None
        if xml is None:             # missing in this snapshot: removed, unless it comes back (gaps in the archive)
            stats["versions_without_xml"] += 1
            missing_since = missing_since or date
            continue
        if missing_since:
            stats["gaps_in_archive"] += 1
            missing_since = None
        bare = BUILDDATE_RE.sub(b"", xml)
        if prev is not None and bare == prev[3]:
            stats["builddate_only"] += 1
            continue
        try:
            g, record = tree_of(xml, slug)
        except Exception:                                      # noqa: BLE001 - one bad version must not stop a law
            stats["conversion_failed"] += 1
            continue
        u = {k[1]: v for k, v in units(g).items()}
        acts = _acts(record)
        stats["versions"] += 1
        if not seen and date > ARCHIVE_START:                  # a law new in the archive (promulgated meanwhile)
            events.append(law_event("law_added", None, date, record))
            stats["event:law_added"] += 1
        seen = True
        if prev is not None:
            p_date, p_units, p_acts, _ = prev
            new = {a: d for a, d in acts.items() if a not in p_acts}
            act_text = " | ".join(sorted(new)) or None
            act_date = max(new.values()) if new else None
            notes = _notes(record)
            added_text = {v["text"]: k for k, v in u.items() if k not in p_units and v["text"]}
            for path in sorted(set(p_units) | set(u)):
                o, n = p_units.get(path), u.get(path)
                if o and n:
                    if o["text"] == n["text"]:
                        continue
                    change, sim = "changed", similarity(o["text"], n["text"])
                elif o:
                    change, sim = ("moved" if o["text"] and o["text"] in added_text else "removed"), None
                else:
                    change, sim = "added", None
                para = path.split("::")[0]
                events.append({
                    "slug": slug, "jurabk": record["jurabk"], "graph_id": graph_id(record["jurabk"] or slug),
                    "path": path, "level": (n or o)["level"], "id": (n or o)["id"], "change": change,
                    "similarity": sim, "window_from": p_date, "window_to": date,
                    "act": act_text, "act_date": act_date, "single_act": len(new) == 1,
                    "note": notes.get(para) if change != "removed" else None})
                stats[f"event:{change}"] += 1
        prev = (date, u, acts, bare)
    if missing_since and prev is not None:                     # gone for good: repealed or replaced
        events.append(law_event("law_removed", prev[0], missing_since, record))
        stats["event:law_removed"] += 1
    return events, stats


COLUMNS = [("slug", pa.string()), ("jurabk", pa.string()), ("graph_id", pa.string()), ("path", pa.string()),
           ("level", pa.string()), ("id", pa.string()), ("change", pa.string()), ("similarity", pa.float32()),
           ("window_from", pa.string()), ("window_to", pa.string()), ("act", pa.string()), ("act_date", pa.string()),
           ("single_act", pa.bool_()), ("note", pa.string())]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("repo", type=Path)
    ap.add_argument("--out", type=Path, default=DATA / "amendments")
    ap.add_argument("--workers", type=int, default=48)
    ap.add_argument("--laws", nargs="*", help="only these law folders (slugs), for a test run")
    args = ap.parse_args()
    t0 = time.time()
    # every law folder that ever existed, also those removed before the newest snapshot (repealed laws)
    slugs = args.laws or sorted({p.split("/")[2] for p in git(args.repo, "log", "--format=", "--name-only", "--",
                                                                  "data/items").decode().split() if p.count("/") >= 3})
    print(f"{len(slugs)} laws, {args.workers} workers", flush=True)
    rows, total = [], Counter()
    with mp.get_context("fork").Pool(args.workers) as pool:
        for i, (events, stats) in enumerate(pool.imap_unordered(law_events, [(str(args.repo), s) for s in slugs],
                                                                chunksize=4), 1):
            rows += events
            total += stats
            if i % 500 == 0:
                print(f"{i}/{len(slugs)} laws, {len(rows):,} events ({time.time() - t0:.0f} s)", flush=True)
    args.out.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda r: (r["slug"], r["window_to"], r["path"]))
    pq.write_table(pa.Table.from_pylist(rows, schema=pa.schema(COLUMNS)), args.out / "amendments.parquet",
                   compression="zstd")
    by_year = Counter(r["window_to"][:4] for r in rows if r["level"] == "unit")
    report = {"seconds": round(time.time() - t0), "laws": len(slugs), **dict(total.most_common()),
              "events": len(rows), "events_with_single_act": sum(r["single_act"] for r in rows),
              "events_with_note": sum(1 for r in rows if r["note"]),
              "unit_events_by_year": dict(sorted(by_year.items()))}
    (args.out / "REPORT.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
