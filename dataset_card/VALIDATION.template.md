# GesetzGraph {{version}}: validation

GesetzGraph is checked without new annotation: no person annotated anything for it. The reference is what the
legislator wrote and what independent sources say: the official XML, the sentence ends that NeuRIS marks, the reference
strings themselves, the PaDaS-Lab reference annotations, Open Legal Data's citation graphs, bundesrecht's parse and a second build. Two LLM judges add supporting evidence. No
check is tuned on the data it reports.

The checks are numbered V1–V14: V1–V9 are the checks reported in the GesetzGraph paper, V10–V14 further checks. Each
names its script, found in `eval/` of the code repository, and its result file, found in `quality/` of this release.
`python eval/paper_numbers.py` collects every number on this page from those files; none is typed by hand.

## Checks in the paper: V1–V9

| | Question | Against, and how | Result | Script, result file |
|---|---|---|---|---|
| V1 official XML | Does the graph hold the official §§, Absätze, list items and words, as a separate parser reads them? | the official XML, every law | {{pct_q2_recall}} % recall: the official words kept; {{pct_q2_precision}} % precision: our words that are official; Absätze identical in {{pct_q2_absaetze}} % of the §§ | `v01_official_xml.py`, `v01_official_xml.json` |
| V2 sentence ends | Do our sentences match those that NeuRIS marks, word for word? | {{q4_sentences}} sentences in {{q4_absaetze}} Absätze, cut at the `satzende` markers of NeuRIS's LegalDocML.de files, which serve other versions than the snapshot | {{pct_q4_satz_f1}} % F1 over the sentences, with {{pct_q4_satz_recall}} % recall and {{pct_q4_satz_precision}} % precision; all sentences match in {{pct_q4_absatz_exact}} % of the Absätze | `v02_neuris.py`, `v02_neuris.json` |
| V3 PaDaS | Does the graph have the units named by annotated references to federal law? | the PaDaS-Lab legal-reference annotations of Darji et al. 2023: {{q11_padas_evaluated}} of the {{q11_padas_rows}} references cite federal law with one target | {{q11_padas_exist}} of the named units, {{pct_q11_padas}} %, exist in the graph | `v03_external_gold.py`, `v03_external_gold.json` |
| V4 second parser | Does bundesrecht's parser read the official XML as ours does? | bundesrecht's corpus of 2026-05-01, on its {{q9_laws}} laws unchanged since | {{pct_q9_units_identical}} % of {{q9_units}} §§ identical when spacing is ignored; words: recall {{pct_q9_recall}} %, precision {{pct_q9_precision}} % | `v04_gii_converter.py`, `v04_gii_converter.json` |
| V5 edges | Does each edge reach the unit that its reference, as we read it, names? This check is internal. | each edge's own reference string, in canonical form | {{pct_ref_exact}} % of the edges match in law, § and every deeper level named | `v05_citations.py`, `v05_citations.json` |
| V6 references within a law | How many of Open Legal Data's links between a law's provisions do we find? | the citation graph of Open Legal Data, OLD, at the level of the §. Only the {{pct_old_supported}} % of its pairs that the citing provision's text supports are counted; every pair that only OLD has is explained from the texts | {{pct_old_recall}} % recall: the counted links found, {{pct_old_recall_no_ranges}} % without ranges; in {{pct_old_unsupported_own_text}} % of OLD's pairs the cited number does not occur in OLD's own text of the citing provision | `v06_open_legal_data.py`, `v06_open_legal_data.json` |
| V7 LLM judges, supporting only | Do two local LLMs find sampled edges correct? | two open-weight LLMs of different families, calibrated against PaDaS pairs with a sensitivity of {{judge_a_sens}} and {{judge_b_sens}} % and a specificity of {{judge_a_spec}} and {{judge_b_spec}} %; {{judge_edges}} edges sampled in strata, weighted | {{pct_judge_low}} % correct for both LLMs, with a 95 % confidence interval of {{pct_judge_low_ci_lo}}–{{pct_judge_low_ci_hi}} %; {{pct_judge_high}} % for at least one; kappa {{judge_kappa}} | `v07_*.py`, `v07_llm_judge.json` |
| V8 court → law | How many of Open Legal Data's links from a decision to a § do we find? | OLD's case → law edges as triples of decision, law and §: {{q15_old_triples}} cite laws in the graph, and {{q15_old_out_of_scope}} more cite laws not in it | {{pct_q15_recall}} % recall: the links found; at least {{pct_q15_min_jurisdiction}} % in every jurisdiction; {{pct_q15_gg_in_old}} % of ours are in OLD; {{pct_q15_below_section}} % of the shared links name a unit smaller than a whole § in GesetzGraph | `v08_courts.py`, `v08_courts.json` |
| V9 ELIs | Can the missing ELIs be derived from the laws' gazette references, by year and page? | the pattern of NeuRIS's own ELIs, `eli/bund/bgbl-1/<year>/s<page>`, with the issue and page since 2023 and a pattern for the Bundesanzeiger. It reproduces {{pct_eli_reproduced}} % of the {{laws_with_eli}} official ELIs, and {{pct_eli_clear_reproduced}} % where it gives one clear candidate: the gazette is covered, no other law gets the same ELI, and the law was enacted and published in the same year. It is applied to the {{laws_without_eli}} laws without an ELI | only in part: {{eli_missing_unconfirmed}} laws get one clear candidate, which only the publisher can confirm; {{eli_missing_shared}} would get the same ELI as another law, because several laws share one gazette page; {{eli_missing_no_guess}} get none, because they appeared in the Reichsgesetzblatt, the GDR gazette or another gazette the pattern does not cover, among them BGB, StGB and HGB; and {{eli_missing_year}} have an unclear year, enacted in one year and published in the next. GesetzGraph holds official ELIs only | `v02_neuris.py`, `v02_neuris.json` |

## Further checks: V10–V14

| | Against | Method | Result | Script, result file |
|---|---|---|---|---|
| V10 text kept | the parsed records, every § | the words of each record's § against the words of its graph unit | {{pct_q1_word_recall}} % of the words kept, {{q1_words_lost}} lost in {{q1_units_losing_words}} units, nothing added | `v10_source_fidelity.py`, `v10_source_fidelity.json` |
| V11 element IDs | NeuRIS's articles, paragraphs and list items | units matched by printed label | {{eli_paragraf}} §§, {{eli_absatz}} Absätze and {{eli_items}} list items carry the official eId | `v02_neuris.py`, `v02_neuris.json` |
| V12 reference markup | NeuRIS's {{neuris_files}} LegalDocML.de files | files with any reference element, `akn:ref`, and references that leave their document | {{neuris_files_with_ref}} files have one; {{neuris_refs_outside_document}} references point outside their own law: the official source does not link provisions | `v02_neuris.py`, `v02_neuris.json` |
| V13 reproducibility | a second full build from scratch, and its release files exported again | SHA-256 of the nodes and edges, and of every exported file against `MANIFEST.json` | byte-identical: {{q17_identical}} | `v13_reproducibility.py`, `v13_reproducibility.json` |
| V14 coverage | the official XML | what it has for documents not in the graph | {{codes_no_sections}} documents without sections: {{cov_title_only}} have a title or formulas only, {{cov_nosec_recoverable}} have § or Art. text whose numbers the official XML codes as headings, which our converter skips; so do {{cov_empty_recoverable}} of the {{codes_empty}} documents with sections but no units; a future release will add them | `v14_coverage.py`, `v14_coverage.json` |

## Descriptive statistics

`graph_statistics.py`, with its results in `graph_statistics.json`, describes the graph and its layers; it is not a
check. Headlines: {{pct_within_unit}} % of the edges stay within their §, {{pct_same_law}} % go elsewhere in their law
and {{pct_cross_law}} % cross laws; {{pct_below_paragraf}} % name a unit smaller than a whole §. From {{pct_closure_core}} % of 2,000
sampled §§ that cite others, following the references leads to more than 500 other laws, {{closure_core_laws}} in the
median; from the rest it leads to few or none, {{closure_rest_laws}} in the median. Courts: {{pct_court_below_paragraf}} %
of their links name a unit smaller than a whole §, {{pct_never_cited_by_courts}} % of the §§ are never cited, and the Spearman
correlation, over all §§, between how often a § is cited by laws and by courts is {{court_spearman}}; the 25 §§ that
each cites most have {{court_top25_shared}} in common. Laws tend to cite definitions, such as § 1 KWG, the most cited § from other units; courts most often
cite rules of procedure and costs, such as § 154 VwGO, the § most cited by courts.

## What is not checked

- No person has annotated a sample. Whether the edges are right, their precision, rests on V5, which is internal, and
  on the judges of V7, which are supporting evidence; V6 and V8 measure how much is found, the recall, and V3 whether
  cited units exist.
- Each reference source was made for its own purpose, so agreement with them is evidence, not proof: Open Legal Data
  extracts links for case law, and in {{pct_old_unsupported_own_text}} % of its pairs in V6 the cited number does
  not occur in the citing provision's own text; NeuRIS, in its test phase, serves other versions than the snapshot and
  does not yet hold the large codes; and PaDaS, the annotated references, holds {{q11_padas_evaluated}} to federal law.
