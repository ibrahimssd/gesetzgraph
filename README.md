# GesetzGraph

A sentence-level citation graph of German federal law: a structure-driven knowledge graph (KG), the design of
[Siddig et al. 2026](https://ceur-ws.org/Vol-4312/paper26/) extended from 58 codes to 5,973 documents and to links
between laws. Every law is a strict tree
from the law down to the sentence (Satz) and the sub-letter (Unterbuchstabe), and every reference in the text that can
be resolved without guessing is an edge to the unit it names:

- **Structure (`contains`):** Code → Titel → Paragraf (§ / Art.) → Absatz → Satz → Nummer → Buchstabe →
  Unterbuchstabe, plus Textabschnitt (documents without § or Art.) and Anlage (annexes), with readable node IDs such as
  `STGB::§ 5::Abs 1::Satz 1::Nr 3::Buchst a`.
- **Citations (`cites`, cross-references):** each edge records the reference string, the cited depth and how it was resolved; every
  reference found but not linked is logged with its reason. In the build, edges also say which version a reference
  names (`version_clause`) where the text says so; the release adds this with the next version.
- **Linked layers** (separate tables, keyed by node ID): citations of 424k court decisions (Open Legal Data) resolved to
  the same nodes; the official ELI identifiers and LegalDocML.de eIds (NeuRIS). The graph of
  2019-06-10, what changed since and the amendment events per provision (when it changed, through which act) are built
  by the code from QuantLaw's archive of gesetze-im-internet.de and come with the next release.

Release 1.0.0 (texts of 2026-12-03): 5,973 documents, 1.09 million nodes, 448,320 citation edges, 9.8 million court
citations. The data are published separately (see [Data](#data)); this repository holds the code that builds and
checks them.

## Data

- Hugging Face: https://huggingface.co/datasets/ibrahimssd11/gesetzgraph (from the release on) — Parquet, JSONL,
  JSON-LD (ELI ontology) and Neo4j files, with the dataset card (datasheet) and `VALIDATION.md`; each release is a
  tagged revision (`v1.0.0`) with its own DOI.

```python
import gesetzgraph as gg                      # pip install .   (pandas + pyarrow)
kg = gg.load("path/to/release")
kg.lookup("§ 62 Abs. 3 Satz 1 Nr. 1 AufenthG")    # {'status': 'exact', 'node': 'AUFENTHG2004::§ 62::Abs 3::Satz 1::Nr 1', …}
kg.cited_by("STGB::§ 86", within=True)            # what cites § 86 StGB or a part of it
kg.court_citations("STVO2013::§ 2::Abs 3a")       # court decisions citing it
kg.layer("footnotes")                             # the editorial footnotes of the units
```

More in [examples/quickstart.ipynb](examples/quickstart.ipynb).

## Layout

| Folder | Contents |
|---|---|
| `src/preprocess/` | the official XML of one day (`fetch_gii_snapshot.py`) and its converter into the corpus format (`gii_to_records.py`); the corpus split into one file per law; NeuRIS download; amendment events from the QuantLaw archive (next release) |
| `src/gesetz_graph/` | the builder: tree, Satz segmentation, citation linking, dates, definitions; the layers (court decisions, ELI, 2019 vs 2026); the release export ([README](src/gesetz_graph/README.md)) |
| `gesetzgraph/` | the loader for the release files (`pip install .`) |
| `eval/` | the quality checks Q1–Q14 (`q*.py`; `VALIDATION.md` names each one's script), the statistics, evolution and definitions studies, and `paper_numbers.py`, which writes every reported number into the dataset card and `VALIDATION.md` ([README](eval/README.md)) |
| `dataset_card/` | templates of the dataset card and `VALIDATION.md` |
| `examples/` | the quickstart notebook |
| `explorer/` | a web app to browse the graph ([README](explorer/README.md)) |
| `tests/` | tests that build real laws and check the graph ([README](tests/README.md)) |

## Build

```bash
pip install -r requirements.txt                 # Python >= 3.10

python src/preprocess/fetch_gii_snapshot.py     # today's official XML -> $BGKG_TEMP/gii-snapshots/<day>/ (about 1 hour)
S=$BGKG_TEMP/gii-snapshots/<day>                # the corpus, parsed from it:
python src/preprocess/gii_to_records.py --standalone data/hf/bundesrecht/gesetze.jsonl \
    --xml-dir $S/items --toc $S/gii-toc.xml --abrufdatum <DD.MM.YYYY>
python src/preprocess/filter_codes.py           # the corpus -> data/codes/complete/<law>.json
python src/preprocess/extract_law_codes.py      # -> data/law_codes.json
src/build_graph.sh --all                        # the graph -> data/kg/ (about 4 minutes on one core)
cd src && python -m gesetz_graph.export         # the release files -> data/release/1.0.0/

python -m pytest -q tests explorer/tests        # tests
explorer/serve.sh start                         # browse the graph on port 8050
```

The layers have their own commands (court decisions: `python -m gesetz_graph.decisions`; ELI:
`python -m gesetz_graph.eli`; 2019 vs 2026: `python -m gesetz_graph.changes`; amendment events, for the next release:
`src/preprocess/amendment_events.py`), described in [src/gesetz_graph/README.md](src/gesetz_graph/README.md). The
checks are in [eval/](eval/README.md). Outputs go to `data/` in this folder, or to `$BGKG_DATA` if set. A second
build is byte-identical to the first (Q13).

## Licence

- **Code:** Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Copyright 2026 Ibrahim Siddig.
- **Authors:** Ibrahim Siddig, Sviatoslav Tugeev, Munir Georges (AImotion Bavaria, Technische Hochschule Ingolstadt).
- **Data:** the texts are parsed from the official XML of gesetze-im-internet.de; German statute texts are official
  works and not protected by copyright (§ 5 UrhG). The court layer is derived from Open Legal Data (ODbL 1.0), so
  data releases are published under ODbL 1.0. References are resolved with the `bundesrecht` library (MIT).

## Citation

If you use GesetzGraph, please cite it using [CITATION.cff](CITATION.cff) (GitHub: "Cite this repository").
