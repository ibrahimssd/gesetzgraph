# GesetzGraph

A provision-level knowledge graph of German federal law. GesetzGraph takes the
[bundesrecht corpus](https://huggingface.co/datasets/harshildarji/bundesrecht) and builds one
`networkx` graph of all 4,740 federal laws that have § or Art. units:

- **Structure (`contains`):** a strict tree Root → Code → Paragraf (§ / Art.) → Absatz → Satz → Nummer →
  Buchstabe → Unterbuchstabe, with path-based node IDs such as `STGB::§ 5::Abs 1::Satz 1::Nr 3::Buchst a`.
- **Citations (`cites`):** references found in the text are resolved to the cited provision
  (413,314 edges, 68,418 of them across laws). Each edge records how it was resolved, and every
  reference that could not be linked is logged with the reason.

The full graph has about 1.05 million nodes. The repository holds the code. The graph data will be
published separately (see [Data](#data)).

## Layout

| Folder | Contents |
|---|---|
| `src/preprocess/` | split the corpus into one file per law, extract the law codes |
| `src/gesetz_graph/` | build the graph: tree, Satz segmentation, citation linking, export ([README](src/gesetz_graph/README.md)) |
| `explorer/` | web app to browse the graph ([README](explorer/README.md)) |
| `tests/` | 30 tests that build real laws and check the graph ([README](tests/README.md)) |

## Quick start

```bash
pip install -r requirements.txt                 # Python >= 3.10

python src/preprocess/filter_codes.py           # -> data/codes/complete/<law>.json
python src/preprocess/extract_law_codes.py      # -> data/law_codes.json
src/build_graph.sh                              # StVO and BGB -> data/kg/
src/build_graph.sh --all                        # all 4,740 laws (about 3 minutes)

python -m pytest -q tests explorer/tests        # tests
explorer/serve.sh start                         # browse the graph on port 8050
```

Outputs go to `data/` in this folder, or to `$BGKG_DATA` if set.

```python
import pickle
g = pickle.load(open("data/kg/codes_graph.pkl", "rb"))     # networkx.DiGraph
g.nodes["STGB::§ 5::Abs 1::Satz 1::Nr 3::Buchst a"]["text"]
```

## Data

The built graph (snapshot of the corpus from 1 May 2026) will be released on Hugging Face Datasets and
archived on Zenodo with a DOI. Links follow at release.

## Licence

- **Code:** Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
  Copyright 2026 Ibrahim Siddig.
- **Data:** the graph is derived from `harshildarji/bundesrecht` (ODbL v1.0), so data releases are
  published under ODbL v1.0. German statute texts are not protected by copyright (§ 5 UrhG).

## Citation

If you use GesetzGraph, please cite it using [CITATION.cff](CITATION.cff)
(GitHub: "Cite this repository").
