# Quality experiments and stress tests for GesetzGraph

These scripts measure the quality of the built graph (`data/kg/`) against independent sources, and how the
graph and its tools behave under load. They change nothing in the pipeline or the graph. Results go to
`data/eval/<experiment>.json`; `paper_numbers.py` turns them into the release's `VALIDATION.md`.
Each script and result file is numbered after the (first) check it implements, as `VALIDATION.md` lists them.

```bash
source env.sh                                   # venv + BGKG_DATA / BGKG_TEMP
bundesrecht-kg/eval/run_all.sh                  # everything (reads the official XML of $BGKG_TEMP/gii-snapshots/<day>/)
python bundesrecht-kg/eval/q03_citations.py      # or one experiment
```

| Check | Script | What it checks | Against | Time |
|---|---|---|---|---|
| Q1, Q9 | `q01_official_xml.py` | §§, numbered Absätze, list items and text vs. the official XML, three-way with the corpus; full sentences vs. the official sentence numbers; the laws' own unresolvable references | official XML (independent parser) | 1 min |
| Q2, Q10–Q12 | `q02_neuris.py` | full sentences vs NeuRIS's, cut at its `satzende` markers (LegalDocML.de), per aligned Absatz, and how many laws, §§, Absätze and list items carry an official ELI / eId (`data/eli/`, from `python -m gesetz_graph.eli`) | NeuRIS (`preprocess/neuris_fetch.py`) | 1 min |
| Q3 | `q03_citations.py` | detection coverage of citation cues, resolution funnel, each edge vs. its own reference string, network (cycles, repealed targets) | the citation strings themselves | 30 s |
| Q4 | `q04_external_gold.py` | PaDaS-Lab reference annotations (gold components and Absatz text); BGH court citations | external gold | 2 min |
| Q5 | `q05_open_legal_data.py` | GesetzGraph's edges vs Open Legal Data's 430,108 law-sourced edges (May 2026 dump), both at § / Art. / Anlage level: pairs on both sides, why each OLD-only pair differs (from GesetzGraph's spans and both texts), recall against the OLD pairs the text supports, depth of the shared edges | Open Legal Data (`--download` once, into `$BGKG_TEMP/eval/openlegaldata`) | 40 s |
| Q6 | `q06_judge_sample.py` | CSV sheets for a human validation (precision, recall, sentence boundaries); its ~1,000 precision edges are also the judges' sample | — (to be filled in) | 30 s |
| Q7, Q16 | `q07_courts.py` | the court layer (`data/decisions/`) vs Open Legal Data's 6.36M case→law edges, as (decision, law, §) triples: recall of OLD's triples, why OLD-only triples are missing (from the unlinked log), depth of shared links, by jurisdiction, level and year (incl. `sub_reference_not_found` per 100 links by decision year: version drift) | OLD citation graph + decisions dump | 10 min |
| Q8 | `q08_source_fidelity.py` | every § of the corpus is in the graph with the same words | the parsed records (every §) | 20 s |
| Q13 | `q13_structure.py` | numbering sequences, sentence-boundary audit, empty texts, repealed §§ | rules (own abbreviation list) | 15 s |
| Q14 | `q14_gii_converter.py` | our parse of the official XML (`preprocess/gii_to_records.py`) against bundesrecht's own parse, on the laws unchanged since its corpus of 2026-05-01: section labels, every text field, the graph built from both | the bundesrecht corpus of 2026-05-01 | 30 s |
| Q15 | `q15_stress.py` | load time / memory, API latency, citation round trip in 5 spellings, negative tests, fuzzing, HTTP load (port 8051), citation closure | — | ~15 min |
| Q17 | `q17_reproducibility.py` | a second full build is identical; the JSON export equals the pickle | a rebuild in `$BGKG_TEMP/eval/rebuild` | 1 min (+3 min build) |
| Q18 | `q18_coverage.py` | what the official XML has for the documents not in the graph, and for the annexes | official XML | 1 min |
| – | `evolution_study.py` | 2019 vs 2026 from `data/changes/REPORT.json` (QuantLaw tags 2019-06-10 and 2026-05-01, the same converter and builder), with the noise of a cross-source comparison measured on one day (release vs QuantLaw 2026-05-01) and Q8 on the 2019 graph | `python -m gesetz_graph.changes` outputs | seconds |
| – | `graph_statistics.py` | descriptive statistics of the release (not a check): corpus sizes, edge scopes and depth, in-degree, the law-level graph (PageRank, SCCs), citation closure, definitions, 2019 vs 2026, amendment events, courts vs legislature (Spearman, never-cited §§) | the release and its layers | 5 min |
| – | `definitions_study.py` | the legal definitions of the build (`definitions.jsonl`): counts per pattern and scope, terms defined in several laws, and **consistency with the citations**: for every "X im Sinne des § Y" citation ("im Sinne" matched before the citation), does § Y hold an extracted definition, and is it of X? (no annotation; a lower bound of recall at cited places) | the build only | 2 min |
| – | `diff_builds.py OLD_KG` | what changed between two builds, by node type and reason; added and removed citation edges | an earlier build | 2 min |
| – | `paper_numbers.py` | collects every reported number from the results above into `data/eval/numbers.json`, the paper's `numbers.tex`, the dataset card (`data/release/<version>/README.md`) and `VALIDATION.md` (from `dataset_card/*.template.md`); copies the result files to the release's `quality/` and updates its MANIFEST | — | 2 min |

Shared helpers are in `common.py`. Scripts that read the downloaded XML are run with `python -I`.

## LLM judges (Q6, optional: needs the GPUs and a separate vLLM environment)

Two open-weight models from different families judge a sample of citation edges, locally (no data leaves the
machine; nothing is trained). They are supporting evidence next to the checks above; where they disagree, a person
decides.

```bash
python -I eval/q06_judge_sets.py                                    # sample (~1,300 edges) + calibration (1,000 PaDaS pairs)
V=$BGKG_TEMP/envs/vllm/bin/python                                   # vllm==0.31.0, see below
$V eval/q06_llm_judge.py --model deepseek-ai/DeepSeek-V4-Flash-0731  # all 8 GPUs, one model at a time
$V eval/q06_llm_judge.py --model Qwen/Qwen3.5-397B-A17B-FP8 --tp 2 --pp 4   # GPU pairs: ~8x faster than --tp 8
python -I eval/q06_judge_report.py                                  # -> q06_llm_judge.json, judge/disagreements.csv
```
`run_all.sh --judges` runs these four steps after the other experiments. For a quick look first:
`$V eval/q06_llm_judge.py --model … --sets calibration --limit 10 --out data/eval/judge/smoke.jsonl` (10 correct and
10 near-miss pairs). Both models reason before they answer (DeepSeek-V4 at effort "high", the vLLM default; Qwen3.5
with thinking on); an answer cut off at `--max-tokens` counts only if its verdict comes after the reasoning.

| Script | What it does |
|---|---|
| `q06_judge_sets.py` | the Q6 precision sample (about 1,000 edges, strata in proportion) + 100 edges each from annex texts, links to annexes and text sections; 500 correct and 500 near-miss pairs from the PaDaS gold to calibrate the judges |
| `q06_llm_judge.py` | one model, prompt `judge_prompt.md`, greedy decoding with a fixed seed; verdict `correct` / `partly` / `wrong` + reason per item, why the answer ended (`finish`), and the model revision |
| `q06_judge_report.py` | sensitivity and specificity of each judge on the PaDaS pairs; weighted precision with 95 % intervals per judge, lower (both correct) and upper (either correct) bound, adjudicated precision after the person's check; Cohen's kappa; `judge/disagreements.csv` for the person (re-running keeps the filled-in column) |

Environment: `uv venv --python 3.12 $BGKG_TEMP/envs/vllm && uv pip install --python $BGKG_TEMP/envs/vllm/bin/python vllm==0.31.0 nvidia-cuda-nvcc==13.0.88 nvidia-cuda-crt==13.0.88 nvidia-nvvm==13.0.88` (DeepSeek-V4's FP8 kernels are compiled at load time; the compiler must match torch's CUDA 13.0 headers, and without the pins pip picks 13.5; without an installed CUDA toolkit, `q06_llm_judge.py` builds a `CUDA_HOME` of symlinks to it in `<env>/cuda`; starting DeepSeek-V4 takes ~25 min on the 8 × H100 PCIe (weights, kernel warm-up, CUDA graphs), judging the ~2,300 items then takes minutes);
weights with `hf download <model>` into `$HF_HOME` (a read token in `HF_TOKEN` makes it faster).

## Inputs besides the graph
- **Official XML:** the snapshot the release is parsed from, fetched by `src/preprocess/fetch_gii_snapshot.py` into
  `$BGKG_TEMP/gii-snapshots/<day>/` (`items/<slug>/<doknr>.xml` as in QuantLaw's archive, `gii-toc.xml`,
  `sources.json` with every file's SHA-256); Q1, Q14 and the coverage study read it (`common.gii_xml_path`).
- **bundesrecht corpus of 2026-05-01** (Q14's reference): `data/hf/bundesrecht-corpus-2026-05-01/gesetze.jsonl`.
- **PaDaS-Lab legal-reference-annotations** (Darji et al. 2023, MIT): read from the Hugging Face cache
  (`$HF_HOME/datasets/PaDaS-Lab___legal-reference-annotations`).
- **BGH decisions with court citations:** `~/RAG-KG/data/experiment/cases.jsonl` (set `BGH_CASES` to change).
