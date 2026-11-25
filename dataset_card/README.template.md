---
license: odbl
language:
- de
pretty_name: GesetzGraph
size_categories:
- 1M<n<10M
task_categories:
- text-retrieval
- question-answering
tags:
- legal
- german-law
- knowledge-graph
- citation-graph
- statutes
configs:
- config_name: nodes
  data_files: nodes.parquet
- config_name: cites
  data_files: cites.parquet
- config_name: laws
  data_files: laws.parquet
- config_name: definitions
  data_files: definitions.parquet
- config_name: decisions
  data_files: decisions/decisions.parquet
- config_name: decision_cites
  data_files: decisions/decision_cites.parquet
- config_name: changes
  data_files: changes/changes.parquet
- config_name: amendments
  data_files: amendments/amendments.parquet
---

# GesetzGraph {{version}}

GesetzGraph is a knowledge graph of German federal law at the level at which laws cite each other. Every law is a
strict tree, from the law down to the sentence (Satz), the numbered item (Nummer), the lettered item (Buchstabe) and
the double-lettered item (Doppelbuchstabe). Every citation found in the text is an edge from the sentence or item
that contains it to the unit it names, and each edge records how it was resolved.

Linked layers, kept apart from the graph's two relations (`contains`, `cites`): the citations of
{{court_decisions}} court decisions resolved to the same nodes, the official ELI identifiers of the laws and
provisions, every date the law writes down, the legal definitions it marks, the graph of 2019 and the amendment
events since 2019.

| | |
|---|---|
| Documents | {{codes}} ({{codes_corpus}} from the corpus snapshot of {{snapshot}}, {{codes_gii}} published later) |
| Nodes | {{nodes}} |
| Citation edges | {{cites}} ({{cites_cross}} between laws) |
| Citation edges whose target matches their reference (law, § and every cited level) | {{pct_ref_exact}} % |
| Text kept from the source | {{pct_e1_word_recall}} % of the words, none added |
| Court decisions linked | {{court_decisions}} decisions, {{court_links}} citations into the graph |
| Official identifiers | {{laws_with_eli}} laws with an ELI, {{nodes_with_eid}} provisions with a LegalDocML.de eId |
| Time | the graph of 2019-06-10 next to this one; {{amend_events}} amendment events from 2019-06-10 to {{amend_until}} |
| Build | one command, {{build_seconds}} s on one CPU core, byte-identical when repeated |

**Not legal advice.** The graph is a snapshot of the law ({{snapshot}}, plus documents published until
{{gii_until}}). Laws change; always check the current official text on
[gesetze-im-internet.de](https://www.gesetze-im-internet.de).

## Loading

```python
import pandas as pd
nodes = pd.read_parquet("nodes.parquet")   # one row per node
cites = pd.read_parquet("cites.parquet")   # one row per citation edge
laws  = pd.read_parquet("laws.parquet")    # one row per law
```

Or with the small loader in the code repository (the package `gesetzgraph`; `pip install .` in the repository):

```python
import gesetzgraph as gg
kg = gg.load(".")                                   # the folder with the Parquet files
kg.lookup("§ 5 Abs. 1 Nr. 3 StGB")                  # {'status': 'exact', 'node': 'STGB::§ 5::Abs 1::Satz 1::Nr 3', …}
kg.lookup("§ 433 Abs. 9 BGB")                       # {'status': 'partial', 'node': 'BGB::§ 433', 'missing': 'Abs 9'}
kg.node("BGB::§ 437::Abs 1::Satz 1")["text"]        # the sentence, with its list items
kg.cites("BGB::§ 437::Abs 1::Satz 1::Nr 1")         # what this item cites
kg.cited_by("STGB::§ 86", within=True)              # every edge into § 86 StGB or a part of it
kg.closure("BGB::§ 437::Abs 1::Satz 1", hops=2)     # provisions reached in at most two citation steps
g = kg.to_networkx()                                # the whole graph as a networkx.DiGraph
```

## Files

| File | Rows | What it is |
|---|---|---|
| `nodes.parquet` | {{nodes}} | every node: ID, type, parent, reading order, text and attributes (`nodes.jsonl.gz`: same rows) |
| `cites.parquet` | {{cites}} | every citation edge: source, target, reference, how it was resolved (`cites.jsonl.gz`: same rows) |
| `laws.parquet` | {{codes}} | one row per document: abbreviations, titles, source, dates, sizes, citation counts |
| `citation_spans.jsonl` | {{spans}} | every citation found in a text: node, character offsets, the references it gave and what became of each (linked, or why not) |
| `temporal_spans.jsonl` | {{temporal_spans}} | every dated expression in a text or footnote: node, character offsets, kind and ISO date (see "Dates") |
| `definitions.parquet` | {{definitions}} | every legal definition the text marks: term, node, offsets, pattern, scope (see "Legal definitions") |
| `gesetzgraph.jsonld.gz` | {{jsonld_resources}} | the graph in JSON-LD with the ELI ontology (see "Official identifiers") |
| `decisions/decisions.parquet` | {{court_decisions}} | one row per court decision: court, date, file number, ECLI, counts (see "Court decisions") |
| `decisions/decision_cites.parquet` | {{court_links}} | every citation of a decision linked to a node: offsets in the decision, reference, target, flags |
| `decisions/decision_unlinked.jsonl.gz` | {{court_not_linked}} | every citation of a decision not linked, with the reason |
| `changes/changes.parquet` | {{changes_rows}} | every §, Absatz and Satz of 2019 and 2026 with its status (unchanged, changed, added, removed, moved) |
| `changes/edges_changed.parquet` | {{edges_changed_rows}} | citation edges added or removed between 2019 and 2026 |
| `amendments/amendments.parquet` | {{amend_events}} | amendment events since 2019-06-10: unit, change, time window, amending act (see "Versions over time") |
| `snapshot-2019/` | | the graph of 2019-06-10 in the same format (`nodes`, `cites`, `laws`, `definitions`, spans) |
| `neo4j/` | | `nodes.csv`, `contains.csv`, `cites.csv` for `neo4j-admin database import` |
| `VALIDATION.md`, `quality/` | | every quality check with its method and result; the result files of the checks |
| `MANIFEST.json` | | version, counts and SHA-256 of every file |

## Structure

    Root → Code → Titel → Paragraf → Absatz → Satz → Nummer → Buchstabe → Unterbuchstabe
                          ├ Einheit → Absatz → …   (documents without § or Art.)
                          └ Anlage                  (annexes, one node with the whole text)

| Type | What it is | Count | Example ID |
|---|---|---|---|
| Code | one law or other document | {{n_Code}} | `STGB` |
| Titel | a heading of the law's outline (Buch, Abschnitt, …) | {{n_Titel}} | `BGB::Titel 010010` |
| Paragraf | one § or Art. | {{n_Paragraf}} | `STGB::§ 5`, `GG::Art 3` |
| Einheit | a unit of a document without § or Art. ("I.", "1.", untitled text) | {{n_Einheit}} | `AARKZUSTANO::Einheit I` |
| Anlage | an annex ("Anlage 2", "Anhang I", "Muster 3") | {{n_Anlage}} | `STVO2013::Anlage 2` |
| Absatz | one "(n)" of a § | {{n_Absatz}} | `STGB::§ 5::Abs 1` |
| Satz | one sentence of an Absatz, with the lists it introduces | {{n_Satz}} | `STGB::§ 5::Abs 1::Satz 1` |
| Nummer | one item "1." | {{n_Nummer}} | `…::Satz 1::Nr 3` |
| Buchstabe | one item "a)" | {{n_Buchstabe}} | `…::Nr 3::Buchst a` |
| Unterbuchstabe | one item "aa)" | {{n_Unterbuchstabe}} | `…::Buchst a::Doppelbuchst aa` |

**IDs.** A node's ID is its parent's ID plus one part, joined with `::`, so the ID tells where the node is:
`STGB::§ 5::Abs 1::Satz 1::Nr 3::Buchst a` is Buchstabe a of Nummer 3 of Satz 1 of Absatz 1 of § 5 StGB. Titel nodes
are the exception; they are not part of the IDs below them. The first part is the law's graph ID: its abbreviation in
capitals without spaces or punctuation (`StVO 2013` → `STVO2013`, `SGB 5` → `SGB5`, "§" → "PAR"). Items without a
number get their position (`Nr (1)`), and a number that the law repeats gets a suffix (`Nr 4 (2)`; {{n_suffix}}
nodes). IDs follow the law's own numbering and are stable as long as that numbering is; they are not ELI identifiers.

**Text fields.** `text` is always the complete unit, list items included. `own_text` (Absatz, Satz) is the unit
without its list items; citations are searched there, so a citation inside an item is found once, in the item. A
Nummer or Buchstabe also has `schluss`, the words after its own sub-list.

**Node columns** (empty where they do not apply): `id`, `type`, `code`, `parent`, `seq` (reading order), `depth`,
`label`, `titel`, `number`, `numbered`, `text`, `own_text`, `schluss`, `marker` (Nummer: `number`, `dash`, `none`),
`repealed` (Paragraf, {{n_repealed}}), `text_omitted` (Paragraf whose text is only a dash, {{n_text_omitted}}),
`zu` (Anlage: the provision it belongs to), `text_source` (Anlage: `bundesrecht` or `gii_xml`), `level` (Titel), and
for Code nodes `jurabk`, `amtabk` (official abbreviation), `kurztitel`, `url`, `source`, `successor_of`,
`superseded_by`; `fussnoten` (Paragraf, Einheit, Anlage and Code: the footnotes, one per line;
{{n_with_fussnoten}} nodes below the Code have them); `eid` (the LegalDocML.de element ID, see "Official
identifiers"); `snapshot` (the date of the text).

**Law columns** (`laws.parquet`): `id`, `jurabk`, `amtabk`, `kurztitel`, `title`, `url`, `source`, the dates (see
"Dates"), `eli_work`, `eli_expression`, `neuris_name` (see "Official identifiers"), `successor_of`, `superseded_by`,
and counts: `paragrafen`, `einheiten`, `anlagen`, `nodes`, `cites_out`, `cites_in`, `cites_in_from_other_laws`.

## Citation edges

An edge goes from the text node that contains a citation (Satz, Nummer, Buchstabe, Unterbuchstabe, Anlage) to the
node it names. A citation is linked only if the resolver confirms its law and its §, and only as deep as the
citation is confirmed. Where the resolver's view of a law differs from the corpus, a level is taken from the graph's
own tree, which is built from the same corpus; such edges say so in `rule`:

| `rule` | Edges | Meaning |
|---|---|---|
| `resolver` | {{rule_resolver}} | every level resolved by the [bundesrecht](https://github.com/harshildarji/bundesrecht) library |
| `satz_from_graph` | {{rule_satz_from_graph}} | the resolver numbers the Sätze differently; the cited Satz is the graph's |
| `nummer_from_graph` | {{rule_nummer_from_graph}} | "Nr. 2a", which the resolver reads as "Nr. 2 Buchst. a" |
| `absatz_from_graph` | {{rule_absatz_from_graph}} | an Absatz the resolver keeps inside the one before it |
| `anlage_from_graph` | {{rule_anlage_from_graph}} | an annex ("Anlage 2 StVO"): the law is confirmed by the resolver, the annex by the graph |

Other columns: `ref` (the canonical reference, e.g. `§ 86 Abs. 1 StGB`), `target_level`, `cross_code`,
`bundesrecht_note` (the resolver's own note, word for word). References that are not linked are listed in
`citation_spans.jsonl` with their reason: {{not_linked}} single references, e.g. the law is written out but not
identified ({{nl_law_named_but_unknown}}), the cited part does not exist ({{nl_sub_reference_not_found}}), or the
resolver does not know the § ({{nl_not_found_by_bundesrecht}}).

`version_clause` and `version_date` ({{cites_version_clause}} edges) say which version of the cited law the text
names, when the clause follows the cited law directly: `fassung_bis` ("in der bis zum 31. Dezember 2007 geltenden
Fassung", {{vc_fassung_bis}}), `fassung_vom` ("in der Fassung der Bekanntmachung vom …", {{vc_fassung_vom}}),
`fassung_ab` ({{vc_fassung_ab}}), `zuletzt_geaendert` ("die zuletzt durch … vom … geändert worden ist",
{{vc_zuletzt_geaendert}}) or `jeweils_geltend` ("in der jeweils geltenden Fassung", {{vc_jeweils_geltend}}). The
edge still points to the snapshot's text, which may differ from the version named.

`reference_function` ({{cites_reference_function}} edges) says what a citation does, when the text says so:
`entsprechend` (analogous application, "§ 5 gilt entsprechend"; {{rf_entsprechend}}), `im_sinne` (the meaning is taken
from there, "im Sinne des § 13"; {{rf_im_sinne}}), `abweichend` ({{rf_abweichend}}), `nach_massgabe`
({{rf_nach_massgabe}}), `unberuehrt` ({{rf_unberuehrt}}), `vorbehaltlich` ({{rf_vorbehaltlich}}) and `unbeschadet`
({{rf_unbeschadet}}). A plain "nach § 5" has none.

Laws published after the snapshot are resolved against an extended copy of the corpus that adds them. A snapshot law
that cites "BPolG" therefore still links to the Bundespolizeigesetz it meant (BGSG 1994), and a 2026 law to the new
BPolG that replaced it.

## Legal definitions

`definitions.parquet` ({{definitions}} definitions of {{definition_terms}} distinct terms) lists the terms the laws
define, only where the text marks the definition: items of definition lists (`list_quoted` {{def_list_quoted}},
`list_colon` {{def_list_colon}}, `list_plain` {{def_list_plain}}), "… im Sinne dieses Gesetzes ist …" (`im_sinne`
{{def_im_sinne}}), the first sentence of a § titled with the term, or a sentence of a definition § (`titled`
{{def_titled}}), and short names in brackets (`parenthetical` {{def_parenthetical}}, the least certain). Columns:
`term`, `term_key`, `node`, `code`, `field`, `start`, `end` (the term's offsets), `pattern`, `scope` (`law`, `part`,
`section`). A citation edge with `reference_function = im_sinne` ("Verbraucher im Sinne des § 13") points to where the
meaning of a word is taken from: a marked definition, or (more often) a unit that describes the thing.

## Dates

The graph is one snapshot, but it keeps every date the law writes down. They are read, never inferred.

**Law dates** (`laws.parquet`): `ausfertigung_datum` (signing; {{laws_with_ausfertigung_datum}} laws), `fundstelle`
(promulgation reference, e.g. `BGBl I 2013, 367`; {{laws_with_fundstelle}}), `stand` (every status note, typed, with
the date of the act it names and the date it takes effect; {{stand_notes}} notes in {{laws_with_stand}} laws),
`last_amended` (latest amending act; {{laws_with_last_amended}}), `neugefasst` (latest new promulgation;
{{laws_with_neugefasst}}), `text_valid_from` ("Textnachweis ab"; {{laws_with_text_valid_from}}) and `abrufdatum`.

**Dated expressions** (`temporal_spans.jsonl`, {{temporal_spans}}): version clauses (`fassung_vom` {{ts_fassung_vom}},
`fassung_bis` {{ts_fassung_bis}}, `fassung_ab` {{ts_fassung_ab}}, `zuletzt_geaendert` {{ts_zuletzt_geaendert}},
`jeweils_geltend` {{ts_jeweils_geltend}}), entry into force or expiry (`in_force` {{ts_in_force}}), `until`
({{ts_until}}), `from` ({{ts_from}}), dates of cited acts (`act_date` {{ts_act_date}}) and other dates (`date`
{{ts_date}}). The kind comes from the nearest words.

Each provision has the snapshot's text. How the texts changed over time is in the next section.

## Official identifiers (ELI)

GesetzGraph never makes up an ELI; it reuses the identifiers that NeuRIS, the federal legal information portal
([rechtsinformationen.bund.de](https://docs.rechtsinformationen.bund.de)), publishes. A law is matched to NeuRIS by its
abbreviation ({{laws_with_eli}} laws; {{eli_not_in_neuris}} are not in NeuRIS, among them BGB, GG, StPO, ZPO, HGB,
EStG, AO and SGB V; {{eli_ambiguous}} with several candidates are left out). The {{laws_without_eli}} laws without an ELI
receive {{pct_cross_into_no_eli}} % of the citations between laws and {{pct_court_into_no_eli}} % of the court links;
for them, the node IDs of GesetzGraph are the only identifiers. GesetzGraph does not make up ELIs for them: ELIs are
minted by the official publisher only, and they cannot be derived from the promulgation reference (the template
"BGBl I 2013, 367" → `eli/bund/bgbl-1/2013/s367` reproduces {{pct_eli_template_match}} % of NeuRIS's own ELIs; see
VALIDATION.md, E12). When NeuRIS holds a law, a rerun of the ELI step adds its ELI; node IDs do not change. An ELI names
a law or one of its elements; the links between them are GesetzGraph's:

- `eli_work` (`laws.parquet`): the law, e.g. `eli/bund/bgbl-1/2013/s367` (StVO 2013);
- `eli_expression`: the consolidated version NeuRIS serves, e.g. `eli/bund/bgbl-1/2013/s367/2024-12-11/1/deu`;
- `eid` (`nodes.parquet`, {{nodes_with_eid}} nodes): the element inside that version, e.g. `art-z2_abs-z3a` for § 2
  Abs. 3a. Units are matched by their printed labels ("§ 2", "(3a)", "1.", "a)"), never by computing an eId. A Satz
  has no eId in LegalDocML.de, so Sätze get none. NeuRIS's version can be newer or older than the snapshot.

`gesetzgraph.jsonld.gz` is the graph in JSON-LD with the [ELI ontology](https://op.europa.eu/en/web/eu-vocabularies/eli)
(1.4): a law is an `eli:LegalResource` (`eli:id_local`, `eli:title`, `eli:date_document`, `eli:published_in`,
`owl:sameAs` its ELI), every other node an `eli:LegalResourceSubdivision` with `eli:is_part_of` its parent and
`eli:cites` its citation targets, and `gg:eid` (namespace `urn:gesetzgraph:vocab:`) its NeuRIS eId where it has one.
Node IRIs are `urn:gesetzgraph:{{version}}:` plus the node ID.

## Court decisions

The citations in the {{court_decisions}} decisions of [Open Legal Data](https://openlegaldata.io) (dump of
2026-05-20) are found with the same finder and resolved with the same resolver as the law's own citations, after
court spellings are normalised ("Abs 2", "§ 91 I 1", "S. 2", "BGB a.F.", "Bürgerliches Gesetzbuch (BGB)"). They form a
separate layer: decisions are not nodes of the graph, and a decision citation is not a `cites` edge.
{{court_links}} citations are linked; {{pct_court_below_paragraf}} % of them point below the § (to an Absatz, Satz,
Nummer or Buchstabe). The decision texts are not included; `start`/`end` are offsets into the `content` field of the
Open Legal Data dump.

Columns of `decision_cites.parquet`: `decision_id` (Open Legal Data's ID), `start`, `end`, `text`, `ref`, `target`,
`target_level`, `rule` (as for `cites`), `found_by` (`ours`: only our finder; `old_marker`: only Open Legal Data's
own reference markers; `both`), `a_F` (the citation names an earlier version: "a.F.", {{court_a_F}} links),
`version_clause`, `version_date` (as for `cites`, {{court_version_clause}} links), `law_amended_since` (the cited law
was amended after the decision date, {{pct_court_law_amended_since}} % of the links: the decision may have meant an
earlier wording than the snapshot's). Citations that are not linked are in `decision_unlinked.jsonl.gz` with their
reason, e.g. no law named ({{court_no_law_named}}; "§ 5 Abs. 2" alone, which a reader resolves from the context).

## Versions over time

The release has two snapshots built with the same code: this graph (texts of {{snapshot}}) and `snapshot-2019/`
(texts of 2019-06-10; {{s2019_laws}} documents, {{s2019_nodes}} nodes, {{s2019_cites}} citation edges), built from the
daily archive of gesetze-im-internet.de by QuantLaw
([QuantLaw/gesetze-im-internet](https://github.com/QuantLaw/gesetze-im-internet)). Laws are aligned by their document
number (BJNR…), units by their path below the law.

- `changes/changes.parquet`: every Paragraf (Einheit, Anlage), Absatz and Satz of either snapshot with `status`
  `unchanged`, `changed` (`similarity`: share of words kept), `added`, `removed`, `moved` (same text, new place),
  or `added_with_law`/`removed_with_law`; `id_old`, `id_new`, and for changed §§ the citations into them in 2026
  (`cited_by_new`, `cited_by_laws_new`). Of the {{e14_paragrafen_aligned}} units (§, Einheit, Anlage) in both
  snapshots, {{e14_paragrafen_changed}} changed. `edges_changed.parquet` lists citation edges added or removed (as law-number paths).
- `amendments/amendments.parquet`: {{amend_events}} events from {{amend_versions}} archived versions of
  {{amend_laws}} laws (2019-06-10 to {{amend_until}}): every unit that changed between two consecutive versions,
  with the time window
  (`window_from`, `window_to`) and the amending act when the status notes name exactly one new act (`act`,
  `act_date`, `single_act`; {{amend_single_act}} events); `note` is the provision's own footnote naming its wording;
  `law_added` / `law_removed` mark laws that appear or leave for good.

Both files are built from the archive's XML (the 2026 side of `changes` from its copy of {{snapshot}}), not from
this release's corpus, so a node ID can differ; `in_release` says whether a row's node ID exists in this release. Comparing two sources of the same day gives the
noise floor: {{pct_e14_noise_satz}} % of the Sätze are identical.

## Coverage

| | Documents | In the graph |
|---|---|---|
| Laws with § or Art. units (corpus snapshot) | {{codes_units}} | yes |
| Documents without § or Art. (announcements, orders) | {{codes_einheit}} | yes, as Einheit units |
| Annexes of these documents | {{n_Anlage}} annexes | yes, as Anlage nodes ({{n_anlage_xml}} with text from the official XML) |
| Documents published after the snapshot | {{codes_gii}} | yes, converted from the official XML (`source = gii_xml`) |
| Documents with only formulas or a table of contents | {{codes_empty}} | no (nothing to build) |
| Documents without any section (mostly treaties) | {{codes_no_sections}} | no: {{cov_gone}} are no longer on gesetze-im-internet.de, {{cov_title_only}} have only a title |

## Quality

Measured without human annotation: the legislator's own marks and independent sources are the reference. Every check,
its method, script and result is in `VALIDATION.md`; the result files are in `quality/`.

| Check | Against | Result |
|---|---|---|
| E1 text kept | the corpus | {{pct_e1_word_recall}} % of the words, nothing added |
| E2 text | the official XML (laws unchanged since the snapshot) | recall {{pct_e2_recall}} %, precision {{pct_e2_precision}} % |
| E12 sentence boundaries | NeuRIS's sentence-end markers ({{e12_sentences}} sentences, {{e12_absaetze}} Absätze) | F1 {{pct_e12_satz_f1}} %; {{pct_e12_absatz_exact}} % of the Absätze split exactly alike |
| E4 citation edges | their own reference strings | {{pct_ref_exact}} % match in law, § and every cited level |
| E5 references | the PaDaS-Lab gold annotations | {{pct_e5_padas}} % found in the graph |
| E11 law → law | Open Legal Data's citation graph | recall {{pct_old_recall}} % of the pairs the text supports |
| E13 decision → law | Open Legal Data's case citations ({{e13_old_triples}} decision–law–§ triples) | recall {{pct_e13_recall}} %; at least {{pct_e13_min_jurisdiction}} % in every jurisdiction |
| E9 converter | the corpus records it reproduces | {{pct_e9_units_identical}} % of {{e9_units}} §§ identical |
| E14 2019 snapshot | the source; the same day from two sources | {{pct_e14_e1_2019}} % of the words kept; {{pct_e14_noise_satz}} % of the Sätze identical |
| E7 rebuild | a second build | byte-identical: {{e7_identical}} |
| E10 two LLM judges (supporting) | {{judge_edges}} sampled edges | precision {{pct_judge_low}}–{{pct_judge_high}} % (both / either judge) |

Known limits:

- **No human annotation.** Precision of the edges is measured against the reference strings, external sources and
  two calibrated LLM judges (supporting evidence only). The sources have errors of their own: in E11,
  {{pct_old_unsupported_own_text}} % of Open Legal Data's pairs are not supported by the citing text.
- **Annex texts.** An annex is one node; tables are read row by row. Own-law § references in annex texts are less
  reliable than in §§ (an annex may reproduce another document whose "§ 20" is not the law's). Filter on
  `source_type = "Anlage"` in `cites` where precision matters.
- **Unresolved references** are not guessed: written-out law names that are not in the name index, references to EU
  law, treaties and state law, and forms the finder does not read (a bare "Buchstabe a").
- **Sentence splitting** is automatic ({{pct_e3_false_split}} % probable false splits).
- **Version.** The text is that of the snapshot; a citation of an earlier version ("in der am … geltenden
  Fassung", "a.F." in a decision) is linked to the snapshot's text and flagged.
- **Definitions** are taken only where the text marks them; `parenthetical` is the least certain pattern.

## Intended uses

Retrieving the exact provision a citation names; checking that a cited provision exists (for example to verify the
citations in a generated answer, accepting only `exact` lookups); finding the provisions that depend on a given one;
network studies of German law and of how courts use it; studies of how the law changes; training and evaluating
models that need the structure of statutes (the citations give gold labels by construction).

Not intended as a source of current law or as legal advice.

## Source and licence

| Source | Used for | Licence |
|---|---|---|
| [bundesrecht corpus](https://huggingface.co/datasets/harshildarji/bundesrecht) (snapshot {{snapshot}}) | the texts of the graph | ODbL 1.0 |
| official XML of [gesetze-im-internet.de](https://www.gesetze-im-internet.de) | documents published later, {{n_anlage_xml}} annex texts | official works (§ 5 UrhG) |
| [Open Legal Data](https://openlegaldata.io) (dump of 2026-05-20) | the court layer (metadata and offsets, no texts) | ODbL 1.0 |
| [NeuRIS](https://docs.rechtsinformationen.bund.de) | ELI and eId identifiers only (no texts) | no licence stated (trial service) |
| [QuantLaw/gesetze-im-internet](https://github.com/QuantLaw/gesetze-im-internet) | the 2019 snapshot and the amendment events | BSD-3-Clause (archive); texts are official works |

GesetzGraph is a derived database and is released under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The code that builds it is Apache-2.0.

## Versions

| Version | Date | Changes |
|---|---|---|
| {{version}} | {{export_date}} | first release |

New versions are built for new corpus snapshots; each one is archived with its own DOI.

## Citation

```bibtex
@misc{gesetzgraph,
  title  = {GesetzGraph: A Sentence-Level Citation Graph of German Federal Law},
  author = {Siddig, Ibrahim and Tugeev, Sviatoslav and Georges, Munir},
  year   = {2026},
  note   = {Version {{version}}}
}
```
