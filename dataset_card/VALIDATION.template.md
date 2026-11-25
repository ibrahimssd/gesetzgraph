# GesetzGraph {{version}}: validation

GesetzGraph is checked without human annotation. The reference is what the legislator wrote and what independent
sources say: the official XML, the sentence ends that NeuRIS marks, the reference strings themselves, the PaDaS-Lab
gold annotations, Open Legal Data's citation graphs and a second build. Two LLM judges add supporting evidence. No
check is tuned on the data it reports.

Each check below names its script (in `eval/` of the code repository) and its result file (in `quality/` of this
release). `python eval/paper_numbers.py` collects every number on this page from those files; none is typed by hand.

## Text and structure

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| E1 text kept | the corpus (every §) | the words of each corpus § vs the words of its graph unit | {{pct_e1_word_recall}} % of the words kept ({{e1_words_lost}} lost, in {{e1_units_losing_words}} units), nothing added | `e1_source_fidelity.py`, `e1_source_fidelity.json` |
| E2 text | the official XML, independent parser | laws unchanged since the snapshot: §§, numbered Absätze, list items, words | recall {{pct_e2_recall}} %, precision {{pct_e2_precision}} %; Absätze identical in {{pct_e2_absaetze}} % of the §§ | `e2_official_xml.py`, `e2_official_xml.json` |
| E2 sentences | the official sentence numbers ({{e2_rec_laws}} laws that number them, {{e2_rec_sentences}} sentences) | sentence starts | F1 {{pct_e2_satz_f1}} % | same |
| E12 sentences | NeuRIS's `satzende` markers (LegalDocML.de; {{e12_absaetze}} Absätze, {{e12_sentences}} sentences) | sentence starts per aligned Absatz | recall {{pct_e12_satz_recall}} %, precision {{pct_e12_satz_precision}} %, F1 {{pct_e12_satz_f1}} %; {{pct_e12_absatz_exact}} % of the Absätze split exactly alike | `e12_neuris.py`, `e12_neuris.json` |
| E12 structure | NeuRIS's articles, paragraphs and list items | units matched by printed label | {{eli_paragraf}} §§, {{eli_absatz}} Absätze and {{eli_items}} list items carry the official eId | same |
| E12 ELI template | NeuRIS's work ELIs ({{laws_with_eli}} laws) | the template eli/bund/bgbl-1/<year>/s<page> from each law's promulgation reference | reproduces {{eli_template_match}} ({{pct_eli_template_match}} %); laws since 2023, laws inside amending acts and historical laws follow other rules: ELIs cannot be derived, so GesetzGraph mints none | same |
| E12 reference markup | NeuRIS's LegalDocML.de files ({{neuris_files}}) | files with any reference element (`akn:ref`), and references that leave their document | {{neuris_files_with_ref}} files have one; {{neuris_refs_outside_document}} references point outside their own law: the official source does not link provisions | same |
| E3 structure | rules | numbering sequences, sentence-boundary audit, empty texts | {{pct_e3_false_split}} % probable false sentence splits ({{e3_false_splits}}) | `e3_structure.py`, `e3_structure.json` |
| E9 converter | the corpus records it reproduces | the official XML → corpus records (for laws published after the snapshot), on laws in both | {{pct_e9_units_identical}} % of {{e9_units}} §§ identical (ignoring spacing) | `e9_gii_converter.py`, `e9_gii_converter.json` |

## Citations

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| E4 edges | each edge's own reference string | the target's law, § and every cited level vs the canonical reference | {{pct_ref_exact}} % match | `e4_citations.py`, `e4_citations.json` |
| E5 gold | PaDaS-Lab legal-reference annotations (Darji et al. 2023) | does the gold reference's node exist in the graph | {{pct_e5_padas}} % | `e5_external_gold.py`, `e5_external_gold.json` |
| E6 negatives | invented references | references to §§ that do not exist, to unknown laws | {{pct_e6_reject_paragraf}} % and {{pct_e6_reject_law}} % rejected (none linked to a wrong node) | `e6_stress.py`, `e6_stress.json` |
| E11 law → law | Open Legal Data's citation graph (law-sourced edges, § level) | pairs on both sides; every pair only OLD has is explained from the texts | recall {{pct_old_recall}} % of the OLD pairs the citing text supports ({{pct_old_recall_no_ranges}} % without ranges); {{pct_old_unsupported_own_text}} % of OLD's pairs are not supported by the citing text | `e11_open_legal_data.py`, `e11_open_legal_data.json` |
| E10 judges (supporting) | two open-weight LLMs of different families, calibrated on PaDaS pairs (sensitivity {{judge_a_sens}} / {{judge_b_sens}} %, specificity {{judge_a_spec}} / {{judge_b_spec}} %) | {{judge_edges}} edges sampled in strata, weighted | precision {{pct_judge_low}} % (both judges; 95 % CI {{pct_judge_low_ci_lo}}–{{pct_judge_low_ci_hi}}) to {{pct_judge_high}} % (either); kappa {{judge_kappa}} | `e10_*.py`, `e10_llm_judge.json` |

## Linked layers

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| E13 courts | Open Legal Data's case → law edges ({{e13_old_triples}} decision–law–§ triples in scope) | the court layer as (decision, law, §) triples | recall {{pct_e13_recall}} % (at least {{pct_e13_min_jurisdiction}} % in every jurisdiction); {{pct_e13_gg_in_old}} % of ours are in OLD; {{pct_e13_below_section}} % of the shared links go below the § | `e13_courts.py`, `e13_courts.json` |
| E13 version drift | decision dates | citations of parts that no longer exist, per 100 links, by decision year | {{e13_drift_2000}} (decisions of 2000) → {{e13_drift_2026}} (2026) | same |
| E14 2019 snapshot | the source of 2019 | E1 on the 2019 graph | {{pct_e14_e1_2019}} % of the words kept | `e14_evolution.py`, `e14_evolution.json` |
| E14 noise floor | the same day from two sources (this release vs the archive's 2026-05-01) | the 2019 → 2026 comparison run on one day | {{pct_e14_noise_satz}} % of the Sätze, {{pct_e14_noise_absatz}} % of the Absätze identical | same |
| E17 definitions | the citations "X im Sinne des § Y" | does § Y hold an extracted definition (of X) | {{pct_def_target_has_definition}} % hold one, {{pct_def_term_found_where_defined}} % of those of X (descriptive; a lower bound) | `e17_definitions.py`, `e17_definitions.json` |

## Build

| | Method | Result | Script, result file |
|---|---|---|---|
| E7 reproducibility | a second full build from scratch; SHA-256 of nodes and edges | byte-identical: {{e7_identical}} | `e7_reproducibility.py`, `e7_reproducibility.json` |
| Coverage | what the official XML has for documents not in the graph | {{codes_no_sections}} documents without sections: {{cov_gone}} no longer online, {{cov_title_only}} title only | `coverage_study.py`, `coverage_study.json` |

## Descriptive statistics

`e15_statistics.py` (`e15_statistics.json`) describes the graph and its layers; it is not a check. Headlines:
{{pct_within_unit}} % of the edges stay within their §, {{pct_same_law}} % within their law and {{pct_cross_law}} %
cross laws; {{pct_below_paragraf}} % point below the §. Courts: {{pct_court_below_paragraf}} % of their links point
below the §, {{pct_never_cited_by_courts}} % of the §§ are never cited, and the Spearman correlation between how often
a § is cited by laws and by courts is {{court_spearman}}.

## What is not checked

- No person has annotated a sample: precision rests on E4, E5, E11, E13 and, as supporting evidence, the judges.
- The reference sources have their own errors and dates (NeuRIS serves other versions than the snapshot; Open Legal
  Data's extraction is partly unsupported by its texts). Agreement with them is evidence, not gold.
- The amendment events are as fine as the archive: a window between two archived versions, the act only when exactly
  one is new in the notes.
