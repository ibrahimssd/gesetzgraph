# GesetzGraph {{version}}: validation

GesetzGraph is checked without new annotation: no person annotated anything for it. The reference is what the
legislator wrote and what independent sources say: the official XML, the sentence ends that NeuRIS marks, the reference
strings themselves, the PaDaS-Lab reference annotations, Open Legal Data's citation graphs, bundesrecht's parse and a second build. Two LLM judges add supporting evidence. No
check is tuned on the data it reports.

The checks are numbered Q1–Q14: Q1–Q9 are the checks reported in the GesetzGraph paper, Q10–Q14 further checks. Each names its script (in `eval/` of the code repository) and its result file (in `quality/` of this
release). `python eval/paper_numbers.py` collects every number on this page from those files; none is typed by hand.

## Checks in the paper (Q1–Q9)

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| Q1 official XML | the official XML, independent parser | every law: §§, numbered Absätze, list items, words | recall {{pct_q2_recall}} %, precision {{pct_q2_precision}} %; Absätze identical in {{pct_q2_absaetze}} % of the §§ | `q01_official_xml.py`, `q01_official_xml.json` |
| Q2 sentence ends | NeuRIS's `satzende` markers (LegalDocML.de; {{q4_absaetze}} Absätze, {{q4_sentences}} sentences) | full sentences per aligned Absatz, word for word | recall {{pct_q4_satz_recall}} %, precision {{pct_q4_satz_precision}} %, F1 {{pct_q4_satz_f1}} %; {{pct_q4_absatz_exact}} % of the Absätze identical | `q02_neuris.py`, `q02_neuris.json` |
| Q3 edges | each edge's own reference string | the target's law, § and every cited level vs the canonical reference | {{pct_ref_exact}} % match | `q03_citations.py`, `q03_citations.json` |
| Q4 annotated references (PaDaS) | PaDaS-Lab legal-reference annotations (Darji et al. 2023): {{q11_padas_evaluated}} of the {{q11_padas_rows}} references cite federal law with one target | does the unit the annotated reference names exist in the graph | {{pct_q11_padas}} % ({{q11_padas_exist}}) | `q04_external_gold.py`, `q04_external_gold.json` |
| Q5 references within a law | Open Legal Data's citation graph (its edges between provisions of the same law, § level) | pairs on both sides; every pair only OLD has is explained from the texts | recall {{pct_old_recall}} % of the OLD pairs the citing text supports ({{pct_old_recall_no_ranges}} % without ranges); in {{pct_old_unsupported_own_text}} % of OLD's pairs the cited number does not occur in OLD's own text of the citing provision | `q05_open_legal_data.py`, `q05_open_legal_data.json` |
| Q6 LLM judges (supporting) | two open-weight LLMs of different families, calibrated on PaDaS pairs (sensitivity {{judge_a_sens}} / {{judge_b_sens}} %, specificity {{judge_a_spec}} / {{judge_b_spec}} %) | {{judge_edges}} edges sampled in strata, weighted | precision {{pct_judge_low}} % (both judges; 95 % CI {{pct_judge_low_ci_lo}}–{{pct_judge_low_ci_hi}}) to {{pct_judge_high}} % (either); kappa {{judge_kappa}} | `q06_*.py`, `q06_llm_judge.json` |
| Q7 court → law | Open Legal Data's case → law edges ({{q15_old_triples}} decision–law–§ triples citing laws in the graph; {{q15_old_out_of_scope}} cite laws not in it) | the court layer as (decision, law, §) triples | recall {{pct_q15_recall}} % (at least {{pct_q15_min_jurisdiction}} % in every jurisdiction); {{pct_q15_gg_in_old}} % of ours are in OLD; {{pct_q15_below_section}} % of the shared links go below the § | `q07_courts.py`, `q07_courts.json` |
| Q8 ELI template | NeuRIS's work ELIs ({{laws_with_eli}} laws; {{laws_without_eli}} more have none) | can a law's ELI be derived from its promulgation reference? The template eli/bund/bgbl-1/<year>/s<page>, then also rules for issue numbers (since 2023) and for a law's own page within a larger act | not reliably, so GesetzGraph mints none: the template reproduces {{eli_template_match}} ELIs ({{pct_eli_template_match}} %), all rules together {{pct_eli_rules_match}} %; of the {{laws_without_eli}} laws without an ELI, {{eli_missing_none}} get none this way (among them BGB, GG and StGB), {{eli_missing_shared}} one that another law shares, and {{eli_missing_unique}} a unique one, which only the publisher can confirm | `q02_neuris.py`, `q02_neuris.json` |
| Q9 second parser | bundesrecht's own parse (its corpus of 2026-05-01) | our parse of the official XML vs bundesrecht's records, on the {{q9_laws}} laws in both whose text is unchanged since 2026-05-01 | {{pct_q9_units_identical}} % of {{q9_units}} §§ identical (ignoring spacing); words: recall {{pct_q9_recall}} %, precision {{pct_q9_precision}} % | `q09_gii_converter.py`, `q09_gii_converter.json` |

## Further checks (Q10–Q14)

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| Q10 text kept | the parsed records (every §) | the words of each record's § vs the words of its graph unit | {{pct_q1_word_recall}} % of the words kept ({{q1_words_lost}} lost, in {{q1_units_losing_words}} units), nothing added | `q10_source_fidelity.py`, `q10_source_fidelity.json` |
| Q11 element IDs | NeuRIS's articles, paragraphs and list items | units matched by printed label | {{eli_paragraf}} §§, {{eli_absatz}} Absätze and {{eli_items}} list items carry the official eId | `q02_neuris.py`, `q02_neuris.json` |
| Q12 reference markup | NeuRIS's LegalDocML.de files ({{neuris_files}}) | files with any reference element (`akn:ref`), and references that leave their document | {{neuris_files_with_ref}} files have one; {{neuris_refs_outside_document}} references point outside their own law: the official source does not link provisions | `q02_neuris.py`, `q02_neuris.json` |
| Q13 reproducibility | a second full build from scratch | SHA-256 of nodes and edges | byte-identical: {{q17_identical}} | `q13_reproducibility.py`, `q13_reproducibility.json` |
| Q14 coverage | the official XML | what it has for documents not in the graph | {{codes_no_sections}} documents without sections: {{cov_title_only}} title or formulas only, {{cov_nosec_recoverable}} untitled text (recoverable) | `q14_coverage.py`, `q14_coverage.json` |

## Descriptive statistics

`graph_statistics.py` (`graph_statistics.json`) describes the graph and its layers; it is not a check. Headlines:
{{pct_within_unit}} % of the edges stay within their §, {{pct_same_law}} % elsewhere in their law and {{pct_cross_law}} %
cross laws; {{pct_below_paragraf}} % point below the §. Courts: {{pct_court_below_paragraf}} % of their links point
below the §, {{pct_never_cited_by_courts}} % of the §§ are never cited, and the Spearman correlation between how often
a § is cited by laws and by courts is {{court_spearman}}.

## What is not checked

- No person has annotated a sample: precision rests on Q3, Q4, Q5, Q7 and, as supporting evidence, the judges.
- Each reference source was made for its own purpose, so agreement with them is evidence, not proof: Open Legal Data
  extracts links for case law, and in {{pct_old_unsupported_own_text}} % of its pairs in Q5 the cited number does
  not occur in the citing provision's own text; NeuRIS, in its test phase, serves other versions than the snapshot and
  does not yet hold the large codes; and PaDaS, the annotated references, holds {{q11_padas_evaluated}} to federal law.
