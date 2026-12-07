# GesetzGraph {{version}}: validation

GesetzGraph is checked without new annotation: no person annotated anything for it. The reference is what the
legislator wrote and what independent sources say: the official XML, the sentence ends that NeuRIS marks, the reference
strings themselves, the PaDaS-Lab reference annotations, Open Legal Data's citation graphs and a second build. Two LLM judges add supporting evidence. No
check is tuned on the data it reports.

The checks are numbered Q1–Q18: Q1–Q7 are the checks reported in the GesetzGraph paper, Q8–Q18 further checks. Each names its script (in `eval/` of the code repository) and its result file (in `quality/` of this
release). `python eval/paper_numbers.py` collects every number on this page from those files; none is typed by hand.

## Checks in the paper (Q1–Q7)

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| Q1 official XML | the official XML, independent parser | every law: §§, numbered Absätze, list items, words | recall {{pct_q2_recall}} %, precision {{pct_q2_precision}} %; Absätze identical in {{pct_q2_absaetze}} % of the §§ | `q01_official_xml.py`, `q01_official_xml.json` |
| Q2 sentence ends | NeuRIS's `satzende` markers (LegalDocML.de; {{q4_absaetze}} Absätze, {{q4_sentences}} sentences) | full sentences per aligned Absatz, word for word | recall {{pct_q4_satz_recall}} %, precision {{pct_q4_satz_precision}} %, F1 {{pct_q4_satz_f1}} %; {{pct_q4_absatz_exact}} % of the Absätze identical | `q02_neuris.py`, `q02_neuris.json` |
| Q3 edges | each edge's own reference string | the target's law, § and every cited level vs the canonical reference | {{pct_ref_exact}} % match | `q03_citations.py`, `q03_citations.json` |
| Q4 annotated references (PaDaS) | PaDaS-Lab legal-reference annotations (Darji et al. 2023): {{q11_padas_evaluated}} of the {{q11_padas_rows}} references cite federal law with one target | does the unit the annotated reference names exist in the graph | {{pct_q11_padas}} % ({{q11_padas_exist}}) | `q04_external_gold.py`, `q04_external_gold.json` |
| Q5 law → law | Open Legal Data's citation graph (law-sourced edges, § level) | pairs on both sides; every pair only OLD has is explained from the texts | recall {{pct_old_recall}} % of the OLD pairs the citing text supports ({{pct_old_recall_no_ranges}} % without ranges); in {{pct_old_unsupported_own_text}} % of OLD's pairs the cited number does not occur in OLD's own text of the citing provision | `q05_open_legal_data.py`, `q05_open_legal_data.json` |
| Q6 LLM judges (supporting) | two open-weight LLMs of different families, calibrated on PaDaS pairs (sensitivity {{judge_a_sens}} / {{judge_b_sens}} %, specificity {{judge_a_spec}} / {{judge_b_spec}} %) | {{judge_edges}} edges sampled in strata, weighted | precision {{pct_judge_low}} % (both judges; 95 % CI {{pct_judge_low_ci_lo}}–{{pct_judge_low_ci_hi}}) to {{pct_judge_high}} % (either); kappa {{judge_kappa}} | `q06_*.py`, `q06_llm_judge.json` |
| Q7 court → law | Open Legal Data's case → law edges ({{q15_old_triples}} decision–law–§ triples citing laws in the graph; {{q15_old_out_of_scope}} cite laws not in it) | the court layer as (decision, law, §) triples | recall {{pct_q15_recall}} % (at least {{pct_q15_min_jurisdiction}} % in every jurisdiction); {{pct_q15_gg_in_old}} % of ours are in OLD; {{pct_q15_below_section}} % of the shared links go below the § | `q07_courts.py`, `q07_courts.json` |

## Further checks (Q8–Q18)

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| Q8 text kept | the parsed records (every §) | the words of each record's § vs the words of its graph unit | {{pct_q1_word_recall}} % of the words kept ({{q1_words_lost}} lost, in {{q1_units_losing_words}} units), nothing added | `q08_source_fidelity.py`, `q08_source_fidelity.json` |
| Q9 sentence numbers | the official sentence numbers ({{q2_rec_laws}} laws that number them, {{q2_rec_sentences}} sentences) | full sentences, word for word | F1 {{pct_q2_satz_f1}} % | `q01_official_xml.py`, `q01_official_xml.json` |
| Q10 element IDs | NeuRIS's articles, paragraphs and list items | units matched by printed label | {{eli_paragraf}} §§, {{eli_absatz}} Absätze and {{eli_items}} list items carry the official eId | `q02_neuris.py`, `q02_neuris.json` |
| Q11 ELI template | NeuRIS's work ELIs ({{laws_with_eli}} laws) | the template eli/bund/bgbl-1/<year>/s<page> from each law's promulgation reference | reproduces {{eli_template_match}} ({{pct_eli_template_match}} %); laws since 2023, laws inside amending acts and historical laws follow other rules: ELIs cannot be derived, so GesetzGraph mints none | `q02_neuris.py`, `q02_neuris.json` |
| Q12 reference markup | NeuRIS's LegalDocML.de files ({{neuris_files}}) | files with any reference element (`akn:ref`), and references that leave their document | {{neuris_files_with_ref}} files have one; {{neuris_refs_outside_document}} references point outside their own law: the official source does not link provisions | `q02_neuris.py`, `q02_neuris.json` |
| Q13 structure rules | rules | numbering sequences, sentence-boundary audit, empty texts | {{pct_q8_false_split}} % probable false sentence splits ({{q8_false_splits}}) | `q13_structure.py`, `q13_structure.json` |
| Q14 second parser | bundesrecht's own parse (its corpus of 2026-05-01) | our parse of the official XML vs bundesrecht's records, on the {{q9_laws}} laws in both whose text is unchanged since 2026-05-01 | {{pct_q9_units_identical}} % of {{q9_units}} §§ identical (ignoring spacing); words: recall {{pct_q9_recall}} %, precision {{pct_q9_precision}} % | `q14_gii_converter.py`, `q14_gii_converter.json` |
| Q15 invented references | invented references | {{q12_cases_paragraf}} references each to a §, a law, an Absatz and a Satz that do not exist, and {{q12_cases_nummer}} to a Nummer | rejected: § {{pct_q12_reject_paragraf}} %, law {{pct_q12_reject_law}} %, Absatz {{pct_q12_reject_absatz}} %, Nummer {{pct_q12_reject_nummer}} %, but Satz only {{pct_q12_reject_satz}} %: of the {{q12_cases_satz}} invented Sätze, {{q12_satz_to_unit_above}} were linked to the existing unit above and {{q12_satz_to_wrong_unit}} to a wrong unit | `q15_stress.py`, `q15_stress.json` |
| Q16 version drift | decision dates | citations of parts that no longer exist, per 100 links, by decision year | {{q15_drift_2000}} (decisions of 2000) → {{q15_drift_2026}} (2026) | `q07_courts.py`, `q07_courts.json` |
| Q17 reproducibility | a second full build from scratch | SHA-256 of nodes and edges | byte-identical: {{q17_identical}} | `q17_reproducibility.py`, `q17_reproducibility.json` |
| Q18 coverage | the official XML | what it has for documents not in the graph | {{codes_no_sections}} documents without sections: {{cov_title_only}} title or formulas only, {{cov_nosec_recoverable}} untitled text (recoverable) | `q18_coverage.py`, `q18_coverage.json` |

## Descriptive statistics

`graph_statistics.py` (`graph_statistics.json`) describes the graph and its layers; it is not a check. Headlines:
{{pct_within_unit}} % of the edges stay within their §, {{pct_same_law}} % elsewhere in their law and {{pct_cross_law}} %
cross laws; {{pct_below_paragraf}} % point below the §. Courts: {{pct_court_below_paragraf}} % of their links point
below the §, {{pct_never_cited_by_courts}} % of the §§ are never cited, and the Spearman correlation between how often
a § is cited by laws and by courts is {{court_spearman}}.

## What is not checked

- No person has annotated a sample: precision rests on Q3, Q4, Q5, Q7 and, as supporting evidence, the judges.
- Each reference source was made for its own purpose, so agreement with them is evidence, not proof: Open Legal Data
  extracts links for case law, and in {{pct_old_unsupported_own_text}} % of its law-to-law pairs the cited number does
  not occur in the citing provision's own text; NeuRIS, in its test phase, serves other versions than the snapshot and
  does not yet hold the large codes; and PaDaS, the annotated references, holds {{q11_padas_evaluated}} to federal law.
