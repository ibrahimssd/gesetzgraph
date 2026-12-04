# GesetzGraph {{version}}: validation

GesetzGraph is checked without new annotation: no person annotated anything for it. The reference is what the
legislator wrote and what independent sources say: the official XML, the sentence ends that NeuRIS marks, the reference
strings themselves, the PaDaS-Lab reference annotations, Open Legal Data's citation graphs and a second build. Two LLM judges add supporting evidence. No
check is tuned on the data it reports.

The checks are numbered Q1–Q18 in the order of this page. Each names its script (in `eval/` of the code repository) and its result file (in `quality/` of this
release). `python eval/paper_numbers.py` collects every number on this page from those files; none is typed by hand.

## Text and structure

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| Q1 text kept | the parsed records (every §) | the words of each record's § vs the words of its graph unit | {{pct_e1_word_recall}} % of the words kept ({{e1_words_lost}} lost, in {{e1_units_losing_words}} units), nothing added | `e1_source_fidelity.py`, `e1_source_fidelity.json` |
| Q2 text | the official XML, independent parser | every law: §§, numbered Absätze, list items, words | recall {{pct_e2_recall}} %, precision {{pct_e2_precision}} %; Absätze identical in {{pct_e2_absaetze}} % of the §§ | `e2_official_xml.py`, `e2_official_xml.json` |
| Q3 sentence numbers | the official sentence numbers ({{e2_rec_laws}} laws that number them, {{e2_rec_sentences}} sentences) | sentence starts | F1 {{pct_e2_satz_f1}} % | same |
| Q4 sentence ends | NeuRIS's `satzende` markers (LegalDocML.de; {{e12_absaetze}} Absätze, {{e12_sentences}} sentences) | sentence starts per aligned Absatz | recall {{pct_e12_satz_recall}} %, precision {{pct_e12_satz_precision}} %, F1 {{pct_e12_satz_f1}} %; {{pct_e12_absatz_exact}} % of the Absätze split exactly alike | `e12_neuris.py`, `e12_neuris.json` |
| Q5 element IDs | NeuRIS's articles, paragraphs and list items | units matched by printed label | {{eli_paragraf}} §§, {{eli_absatz}} Absätze and {{eli_items}} list items carry the official eId | same |
| Q6 ELI template | NeuRIS's work ELIs ({{laws_with_eli}} laws) | the template eli/bund/bgbl-1/<year>/s<page> from each law's promulgation reference | reproduces {{eli_template_match}} ({{pct_eli_template_match}} %); laws since 2023, laws inside amending acts and historical laws follow other rules: ELIs cannot be derived, so GesetzGraph mints none | same |
| Q7 reference markup | NeuRIS's LegalDocML.de files ({{neuris_files}}) | files with any reference element (`akn:ref`), and references that leave their document | {{neuris_files_with_ref}} files have one; {{neuris_refs_outside_document}} references point outside their own law: the official source does not link provisions | same |
| Q8 structure rules | rules | numbering sequences, sentence-boundary audit, empty texts | {{pct_e3_false_split}} % probable false sentence splits ({{e3_false_splits}}) | `e3_structure.py`, `e3_structure.json` |
| Q9 parser | bundesrecht's own parse (its corpus of 2026-05-01) | our parse of the official XML vs bundesrecht's records, on the {{e9_laws}} laws in both whose text is unchanged since 2026-05-01 | {{pct_e9_units_identical}} % of {{e9_units}} §§ identical (ignoring spacing); words: recall {{pct_e9_recall}} %, precision {{pct_e9_precision}} % | `e9_gii_converter.py`, `e9_gii_converter.json` |

## Citations

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| Q10 edges | each edge's own reference string | the target's law, § and every cited level vs the canonical reference | {{pct_ref_exact}} % match | `e4_citations.py`, `e4_citations.json` |
| Q11 annotated references | PaDaS-Lab legal-reference annotations (Darji et al. 2023): {{e5_padas_evaluated}} of the {{e5_padas_rows}} references cite federal law with one target | does the unit the annotated reference names exist in the graph | {{pct_e5_padas}} % ({{e5_padas_exist}}) | `e5_external_gold.py`, `e5_external_gold.json` |
| Q12 invented references | invented references | references to §§ that do not exist, to unknown laws | {{pct_e6_reject_paragraf}} % and {{pct_e6_reject_law}} % rejected (none linked to a wrong node) | `e6_stress.py`, `e6_stress.json` |
| Q13 law → law | Open Legal Data's citation graph (law-sourced edges, § level) | pairs on both sides; every pair only OLD has is explained from the texts | recall {{pct_old_recall}} % of the OLD pairs the citing text supports ({{pct_old_recall_no_ranges}} % without ranges); in {{pct_old_unsupported_own_text}} % of OLD's pairs the cited number does not occur in OLD's own text of the citing provision | `e11_open_legal_data.py`, `e11_open_legal_data.json` |
| Q14 LLM judges (supporting) | two open-weight LLMs of different families, calibrated on PaDaS pairs (sensitivity {{judge_a_sens}} / {{judge_b_sens}} %, specificity {{judge_a_spec}} / {{judge_b_spec}} %) | {{judge_edges}} edges sampled in strata, weighted | precision {{pct_judge_low}} % (both judges; 95 % CI {{pct_judge_low_ci_lo}}–{{pct_judge_low_ci_hi}}) to {{pct_judge_high}} % (either); kappa {{judge_kappa}} | `e10_*.py`, `e10_llm_judge.json` |

## Linked layers

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| Q15 decision → law | Open Legal Data's case → law edges ({{e13_old_triples}} decision–law–§ triples citing laws in the graph; {{e13_old_out_of_scope}} cite laws not in it) | the court layer as (decision, law, §) triples | recall {{pct_e13_recall}} % (at least {{pct_e13_min_jurisdiction}} % in every jurisdiction); {{pct_e13_gg_in_old}} % of ours are in OLD; {{pct_e13_below_section}} % of the shared links go below the § | `e13_courts.py`, `e13_courts.json` |
| Q16 version drift | decision dates | citations of parts that no longer exist, per 100 links, by decision year | {{e13_drift_2000}} (decisions of 2000) → {{e13_drift_2026}} (2026) | same |

## Build

| | Method | Result | Script, result file |
|---|---|---|---|
| Q17 reproducibility | a second full build from scratch; SHA-256 of nodes and edges | byte-identical: {{e7_identical}} | `e7_reproducibility.py`, `e7_reproducibility.json` |
| Q18 coverage | what the official XML has for documents not in the graph | {{codes_no_sections}} documents without sections: {{cov_title_only}} title or formulas only, {{cov_nosec_recoverable}} untitled text (recoverable) | `coverage_study.py`, `coverage_study.json` |

## Descriptive statistics

`e15_statistics.py` (`e15_statistics.json`) describes the graph and its layers; it is not a check. Headlines:
{{pct_within_unit}} % of the edges stay within their §, {{pct_same_law}} % elsewhere in their law and {{pct_cross_law}} %
cross laws; {{pct_below_paragraf}} % point below the §. Courts: {{pct_court_below_paragraf}} % of their links point
below the §, {{pct_never_cited_by_courts}} % of the §§ are never cited, and the Spearman correlation between how often
a § is cited by laws and by courts is {{court_spearman}}.

## What is not checked

- No person has annotated a sample: precision rests on Q10, Q11, Q13, Q15 and, as supporting evidence, the judges.
- Each reference source was made for its own purpose, so agreement with them is evidence, not proof: Open Legal Data
  extracts links for case law, and in {{pct_old_unsupported_own_text}} % of its law-to-law pairs the cited number does
  not occur in the citing provision's own text; NeuRIS, in its test phase, serves other versions than the snapshot and
  does not yet hold the large codes; and PaDaS, the annotated references, holds {{e5_padas_evaluated}} to federal law.
