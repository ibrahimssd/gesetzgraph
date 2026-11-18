# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""What bundesrecht does on its own: parse_reference(), normalise() and query(), with the examples of its dataset
card, run against the local corpus (no network). The graph builder uses normalise() and query_canonical() the same
way (src/gesetz_graph/citations.py, steps 3 and 4).

Run (after `source env.sh`):  python src/preprocess/demo_citation_parse_normalise.py
"""
import os
from pathlib import Path

from bundesrecht import Bundesrecht, normalise, parse_reference
from datasets import load_dataset

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[2] / "data"))
CORPUS = DATA / "hf" / "bundesrecht" / "gesetze.jsonl"


def show(what: str, value) -> None:
    print(f"{what}\n    -> {value}")


# --- The dataset -----------------------------------------------------------------------------------------------
gesetze = load_dataset("json", data_files=str(CORPUS), split="train")
show("number of laws", len(gesetze))                                       # 6873
show("gesetze[787]", gesetze[787]["metadaten"]["langtitel"])               # Bürgerliches Gesetzbuch

# --- parse_reference(): one citation -> its parts (no corpus needed) -----------------------------------------------
show("parse_reference('§ 312 i.V.m. § 355 BGB')", parse_reference("§ 312 i.V.m. § 355 BGB"))

# --- normalise(): one citation string -> single canonical references (no corpus needed) --------------------------
for ref in [
    "§ 312 i.V.m. § 355 BGB",                   # ['§ 312 BGB', '§ 355 BGB']
    "§§ 12-15 BGB",                             # ['§ 12 BGB', '§ 13 BGB', '§ 14 BGB', '§ 15 BGB']
    "§ 2 Abs. 1 Nr. 1, Nr. 7, Abs. 2 UrhG",     # ['§ 2 Abs. 1 Nr. 1 UrhG', '§ 2 Abs. 1 Nr. 7 UrhG', '§ 2 Abs. 2 UrhG']
    "§§ 137 S. 2, 398, 903 BGB",                # ['§ 137 Satz 2 BGB', '§ 398 BGB', '§ 903 BGB']
    "§§ 46 Abs. 2 ArbGG, 91 Abs. 1 ZPO",        # ['§ 46 Abs. 2 ArbGG', '§ 91 Abs. 1 ZPO']
    "§ 1 iVm § 2 BGB",                          # ['§ 1 BGB', '§ 2 BGB'], the same for the next two spellings
    "§ 1 i.V.m. § 2 BGB",
    "§ 1 i. V. m. § 2 BGB",
    "§ 1 S. 2 BGB",                             # ['§ 1 Satz 2 BGB']: "S." is Satz
    "§ 312 f. BGB",                             # ['§ 312 BGB', '§ 313 BGB']: "f." is always two §§
    "§ 312 ff. BGB",                            # ['§ 312 ff. BGB']: "ff." stays, unless ff_expansion is given
]:
    show(f"normalise({ref!r})", normalise(ref))
show("normalise('§ 312 ff. BGB', ff_expansion=3)", normalise("§ 312 ff. BGB", ff_expansion=3))   # § 312 to § 314
show("normalise('§ 312 ff. BGB', ff_expansion=5)", normalise("§ 312 ff. BGB", ff_expansion=5))   # § 312 to § 316

# --- query(): does the reference exist in the corpus, and what does it say? (needs the corpus) --------------------
lib = Bundesrecht(local_path=CORPUS)
show("lib.query('§ 433 Abs. 1 BGB')", lib.query("§ 433 Abs. 1 BGB"))
