# GesetzGraph {{version}}: validation

GesetzGraph is checked without new annotation: no person annotated anything for it. The reference is what the
legislator wrote and what independent sources say: the official XML, the sentence ends that NeuRIS marks, the reference
strings themselves, the PaDaS-Lab reference annotations, Open Legal Data's citation graphs, bundesrecht's parse and a second build. Two LLM judges add supporting evidence. No
check is tuned on the data it reports.

The checks are numbered Q1–Q14: Q1–Q9 are the checks reported in the GesetzGraph paper, Q10–Q14 further checks. Each names its script (in `eval/` of the code repository) and its result file (in `quality/` of this
release). `python eval/paper_numbers.py` collects every number on this page from those files; none is typed by hand.

## Checks in the paper (Q1–Q9)

| | Question | Against, and how | Result | Script, result file |
|---|---|---|---|---|
| Q1 official XML | Does the graph hold the official §§, Absätze, list items and words, as a separate parser reads them? | the official XML, every law | {{pct_q2_recall}} % of the official words kept (recall), {{pct_q2_precision}} % of ours official (precision); Absätze identical in {{pct_q2_absaetze}} % of the §§ | `q01_official_xml.py`, `q01_official_xml.json` |
| Q2 sentence ends | Do our sentences match those that NeuRIS marks, word for word? | {{q4_sentences}} sentences in {{q4_absaetze}} Absätze, cut at NeuRIS's `satzende` markers (LegalDocML.de; other versions than the snapshot) | {{pct_q4_satz_f1}} % of the sentences match (F1; recall {{pct_q4_satz_recall}} %, precision {{pct_q4_satz_precision}} %); all match in {{pct_q4_absatz_exact}} % of the Absätze | `q02_neuris.py`, `q02_neuris.json` |
| Q3 edges | Does each edge reach the unit its reference, as we read it, names? (Internal.) | each edge's own reference string, in canonical form | {{pct_ref_exact}} % of the edges match in law, § and every deeper level named | `q03_citations.py`, `q03_citations.json` |
| Q4 PaDaS | Does the graph have the units that annotated references to federal law name? | the PaDaS-Lab legal-reference annotations (Darji et al. 2023): {{q11_padas_evaluated}} of the {{q11_padas_rows}} references cite federal law with one target | {{pct_q11_padas}} % of the named units ({{q11_padas_exist}}) exist in the graph | `q04_external_gold.py`, `q04_external_gold.json` |
| Q5 references within a law | How many of Open Legal Data's links between a law's provisions do we find? | Open Legal Data's (OLD) citation graph, § level; counted: the {{pct_old_supported}} % of its pairs that the citing provision's text supports (every pair only OLD has is explained from the texts) | {{pct_old_recall}} % of the counted links found (recall; {{pct_old_recall_no_ranges}} % without ranges); in {{pct_old_unsupported_own_text}} % of OLD's pairs the cited number does not occur in OLD's own text of the citing provision | `q05_open_legal_data.py`, `q05_open_legal_data.json` |
| Q6 LLM judges (supporting only) | Do two local LLMs find sampled edges correct? | two open-weight LLMs of different families, calibrated on PaDaS pairs (sensitivity {{judge_a_sens}} / {{judge_b_sens}} %, specificity {{judge_a_spec}} / {{judge_b_spec}} %); {{judge_edges}} edges sampled in strata, weighted | {{pct_judge_low}} % correct for both LLMs (95 % CI {{pct_judge_low_ci_lo}}–{{pct_judge_low_ci_hi}}), {{pct_judge_high}} % for at least one; kappa {{judge_kappa}} | `q06_*.py`, `q06_llm_judge.json` |
| Q7 court → law | How many of Open Legal Data's links from a decision to a § do we find? | OLD's case → law edges as (decision, law, §) triples: {{q15_old_triples}} cite laws in the graph ({{q15_old_out_of_scope}} more cite laws not in it) | {{pct_q15_recall}} % of the links found (recall); at least {{pct_q15_min_jurisdiction}} % in every jurisdiction; {{pct_q15_gg_in_old}} % of ours are in OLD; {{pct_q15_below_section}} % of the shared links go below the § | `q07_courts.py`, `q07_courts.json` |
| Q8 ELIs | Can the missing ELIs be guessed from the laws' gazette references (year, page)? | the pattern of NeuRIS's own ELIs (`eli/bund/bgbl-1/<year>/s<page>`; since 2023 the issue; the Bundesanzeiger), which reproduces {{pct_eli_reproduced}} % of the {{laws_with_eli}} official ones ({{pct_eli_clear_reproduced}} % where it gives one clear guess: the gazette is covered, no other law gets the same ELI, and the law was enacted and published in the same year), applied to the {{laws_without_eli}} laws without one | only in part: {{eli_missing_unconfirmed}} laws get one clear guess, which only the publisher can confirm; {{eli_missing_shared}} would get the same ELI as another law (several laws on one gazette page), {{eli_missing_no_guess}} get none (Reichsgesetzblatt, GDR gazette and others; among them BGB, StGB and HGB), and {{eli_missing_year}} have an unclear year (enacted in one year, published in the next). GesetzGraph holds official ELIs only | `q02_neuris.py`, `q02_neuris.json` |
| Q9 second parser | Does bundesrecht's parser read the official XML as ours does? | bundesrecht's corpus of 2026-05-01, on its {{q9_laws}} laws unchanged since | {{pct_q9_units_identical}} % of {{q9_units}} §§ identical (ignoring spacing); words: recall {{pct_q9_recall}} %, precision {{pct_q9_precision}} % | `q09_gii_converter.py`, `q09_gii_converter.json` |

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
cross laws; {{pct_below_paragraf}} % point below the §. From {{pct_closure_core}} % of 2,000 sampled §§ that cite others,
following the references leads to more than 500 other laws (median {{closure_core_laws}}); from the rest, to few or none
(median {{closure_rest_laws}}). Courts: {{pct_court_below_paragraf}} % of their links point
below the §, {{pct_never_cited_by_courts}} % of the §§ are never cited, and the Spearman correlation, over all §§,
between how often a § is cited by laws and by courts is {{court_spearman}}; the 25 §§ that each cites most have
{{court_top25_shared}} in common.

## What is not checked

- No person has annotated a sample: whether the edges are right (precision) rests on Q3, which is internal, and on the
  judges (Q6), which are supporting evidence; Q5 and Q7 measure how much is found (recall), Q4 whether cited units exist.
- Each reference source was made for its own purpose, so agreement with them is evidence, not proof: Open Legal Data
  extracts links for case law, and in {{pct_old_unsupported_own_text}} % of its pairs in Q5 the cited number does
  not occur in the citing provision's own text; NeuRIS, in its test phase, serves other versions than the snapshot and
  does not yet hold the large codes; and PaDaS, the annotated references, holds {{q11_padas_evaluated}} to federal law.
