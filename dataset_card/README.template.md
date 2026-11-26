---
license: odbl
language:
- de
pretty_name: "GesetzGraph: A Sentence-Level Citation Graph of German Federal Law"
size_categories:
- 1M<n<10M
task_categories:
- text-retrieval
- question-answering
tags:
- legal
- german-law
- statutes
- knowledge-graph
- citation-graph
- linked-data
- eli
- court-decisions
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
---

# GesetzGraph {{version}}: a sentence-level citation graph of German federal law

German statutes cite each other below the level of the section: "§ 36 Absatz 4 der StVZO", "Satz 1 gilt
entsprechend". GesetzGraph resolves these references to the unit they name. Every law is a tree, from the law down to
the sentence and the lettered item, and every reference that can be resolved without guessing is an edge to that unit.

**What you get**

- **The graph:** {{codes}} documents of federal law, {{nodes}} units (laws, §§, Absätze, sentences, items) and
  {{cites}} citation edges ({{cites_cross}} between laws), each with the reference it came from and how it was resolved.
- **References not linked are listed too**, each with the reason ({{not_linked}} in the laws), so nothing is guessed.
- **Linked layers:** {{court_links}} citations from {{court_decisions}} court decisions resolved to the same units;
  the official ELI identifiers of {{laws_with_eli}} laws; dates, legal definitions and the function of each reference;
  the graph of 2019 and what changed since.
- **Checked without annotators**, against sources the graph is not built from (see [Quality](#quality) and
  `VALIDATION.md`).

**One edge, as an example.** The winter-tyre rule of the road traffic regulations (StVO, § 2 Abs. 3a Satz 1) says
that tyres must meet "den Anforderungen des § 36 Absatz 4 der Straßenverkehrs-Zulassungs-Ordnung". In GesetzGraph:

    STVO2013::§ 2::Abs 3a::Satz 1  --cites-->  STVZO2012::§ 36::Abs 4
        ref "§ 36 Abs. 4 StVZO 2012", rule resolver, target_level Absatz
    STVO2013 has the ELI eli/bund/bgbl-1/2013/s367; § 2 Abs. 3a has the eId art-z2_abs-z3a
    court decisions cite § 2 Abs. 3a and its sentences (table decision_cites)

| At a glance | |
|---|---|
| Documents | {{codes}} ({{codes_corpus}} from the corpus snapshot of {{snapshot}}, {{codes_gii}} published later) |
| Units (nodes) | {{nodes}}, of them {{n_Satz}} sentences |
| Citation edges | {{cites}}, {{cites_cross}} between laws; {{pct_below_paragraf}} % point below the § |
| Citation edges whose target matches their reference | {{pct_ref_exact}} % (law, § and every cited level) |
| Text kept from the source | {{pct_e1_word_recall}} % of the words, none added |
| Court decisions | {{court_decisions}} decisions, {{court_links}} citations linked to units |
| Official identifiers | {{laws_with_eli}} laws with an ELI, {{nodes_with_eid}} units with a LegalDocML.de eId |
| Time | the graph of 2019-06-10 next to this one, and the status of every §, Absatz and Satz between the two |
| Build | one command, {{build_seconds}} s on one CPU core, byte-identical when repeated |

> **Not legal advice.** The texts are those of {{snapshot}} (plus documents published until {{gii_until}}). Laws
> change; check the current official text on [gesetze-im-internet.de](https://www.gesetze-im-internet.de).

## Quick start

```python
from datasets import load_dataset
cites = load_dataset("ibrahimssd11/gesetzgraph", "cites", split="train")   # one row per citation edge
nodes = load_dataset("ibrahimssd11/gesetzgraph", "nodes", split="train")   # one row per unit, with its text
```

Or with pandas on the downloaded files (`hf download ibrahimssd11/gesetzgraph --repo-type dataset --local-dir gg`):

```python
import pandas as pd
nodes = pd.read_parquet("gg/nodes.parquet")
cites = pd.read_parquet("gg/cites.parquet")
```

Or with the small loader from the [code repository](https://github.com/ibrahimssd/gesetzgraph) (`pip install .`):

```python
import gesetzgraph as gg
kg = gg.load("gg")
kg.lookup("§ 5 Abs. 1 Nr. 3 StGB")              # {'status': 'exact', 'node': 'STGB::§ 5::Abs 1::Satz 1::Nr 3', …}
kg.lookup("§ 433 Abs. 9 BGB")                   # {'status': 'partial', 'node': 'BGB::§ 433', 'missing': 'Abs 9'}
kg.node("BGB::§ 437::Abs 1::Satz 1")["text"]    # the sentence, with its list items
kg.cited_by("STGB::§ 86", within=True)          # every edge into § 86 StGB or a part of it
kg.court_citations("STVO2013::§ 2::Abs 3a")     # court decisions citing it
kg.closure("BGB::§ 437::Abs 1::Satz 1", hops=2) # units reached in at most two citation steps
```

## What is in the dataset

| Table (config) / file | Rows | One row is |
|---|---|---|
| `nodes` (`nodes.parquet`) | {{nodes}} | a unit of a law: its ID, type, parent, text and attributes |
| `cites` (`cites.parquet`) | {{cites}} | a citation edge: from the unit that contains a reference to the unit it names |
| `laws` (`laws.parquet`) | {{codes}} | a document: abbreviations, title, dates, ELI, sizes, citation counts |
| `definitions` (`definitions.parquet`) | {{definitions}} | a legal definition the text marks: term, unit, pattern |
| `decisions` (`decisions/decisions.parquet`) | {{court_decisions}} | a court decision: court, date, file number, ECLI |
| `decision_cites` (`decisions/decision_cites.parquet`) | {{court_links}} | a citation in a decision, linked to a unit |
| `changes` (`changes/changes.parquet`) | {{changes_rows}} | a §, Absatz or Satz of 2019 or 2026 and how it changed |
| `citation_spans.jsonl` | {{spans}} | a citation found in a text, with every reference it gave and what became of it (linked, or why not) |
| `temporal_spans.jsonl` | {{temporal_spans}} | a dated expression in a text or footnote |
| `decisions/decision_unlinked.jsonl.gz` | {{court_not_linked}} | a citation in a decision that was not linked, with the reason |
| `changes/edges_changed.parquet` | {{edges_changed_rows}} | a citation edge added or removed between 2019 and 2026 |
| `gesetzgraph.jsonld.gz` | {{jsonld_resources}} | the graph in JSON-LD with the ELI ontology |
| `snapshot-2019/` | | the graph of 2019-06-10 in the same format |
| `neo4j/` | | `nodes.csv`, `contains.csv`, `cites.csv` for `neo4j-admin database import` |
| `nodes.jsonl.gz`, `cites.jsonl.gz` | | the same rows as the Parquet files, as JSON lines |
| `VALIDATION.md`, `quality/` | | every quality check with its method and result; the result files |
| `MANIFEST.json` | | version, counts and SHA-256 of every file |

## The graph

Each law is a tree of units, connected by `contains` edges:

    Code → Titel → Paragraf → Absatz → Satz → Nummer → Buchstabe → Unterbuchstabe
                   ├ Einheit → Absatz → …   (documents without § or Art.)
                   └ Anlage                  (an annex: one unit with its whole text)

| Unit (`type`) | In English | Count | Example ID |
|---|---|---|---|
| Code | a law or other document | {{n_Code}} | `STGB` |
| Titel | a heading of the law's outline (Buch, Abschnitt, …) | {{n_Titel}} | `BGB::Titel 010010` |
| Paragraf | a section, "§ 5" (or an article, "Art. 3") | {{n_Paragraf}} | `STGB::§ 5`, `GG::Art 3` |
| Absatz | a numbered subsection, "(1)" | {{n_Absatz}} | `STGB::§ 5::Abs 1` |
| Satz | a sentence of an Absatz, with the lists it introduces | {{n_Satz}} | `STGB::§ 5::Abs 1::Satz 1` |
| Nummer | a numbered item, "1." | {{n_Nummer}} | `…::Satz 1::Nr 3` |
| Buchstabe | a lettered item, "a)" | {{n_Buchstabe}} | `…::Nr 3::Buchst a` |
| Unterbuchstabe | a double-lettered item, "aa)" | {{n_Unterbuchstabe}} | `…::Buchst a::Doppelbuchst aa` |
| Einheit | a unit of a document without § or Art. ("I.", "1.") | {{n_Einheit}} | `AARKZUSTANO::Einheit I` |
| Anlage | an annex ("Anlage 2", "Anhang I", "Muster 3") | {{n_Anlage}} | `STVO2013::Anlage 2` |

**IDs** are readable paths: a unit's ID is its parent's ID plus one part, joined with `::`.
`STGB::§ 5::Abs 1::Satz 1::Nr 3` is Nummer 3 of Satz 1 of Absatz 1 of § 5 of the Criminal Code (StGB). The first part
is the law's abbreviation in capitals without spaces or punctuation (`StVO 2013` → `STVO2013`, `SGB 5` → `SGB5`,
"§" → "PAR"). Titel units are not part of the IDs below them. An item without a number gets its position
(`Nr (1)`), and a number the law repeats gets a suffix (`Nr 4 (2)`; {{n_suffix}} units). IDs follow the law's own
numbering; they are not ELIs (see [Official identifiers](#official-identifiers-eli)).

**Texts.** `text` is the complete unit, list items included. `own_text` (Absatz, Satz) is the unit without its list
items; references are searched there, so a reference inside an item is found once, in the item. A Nummer or
Buchstabe also has `schluss`, the words after its own sub-list.

<details>
<summary>All columns of <code>nodes</code> and <code>laws</code></summary>

| `nodes` column | Meaning |
|---|---|
| `id`, `type`, `code`, `parent` | the unit's ID, its type, its law's ID, its parent's ID |
| `seq`, `depth` | reading order in the whole graph; depth in the tree |
| `label`, `titel`, `number` | the printed label ("§ 5"), the unit's own heading, its number |
| `numbered` | Absatz: whether it has a printed number "(n)" |
| `text`, `own_text`, `schluss` | see "Texts" above |
| `marker` | Nummer: how the item is marked (`number`, `dash`, `none`) |
| `repealed` | Paragraf: repealed ("weggefallen"; {{n_repealed}} units) |
| `text_omitted` | Paragraf whose text is only a dash ({{n_text_omitted}} units) |
| `zu`, `text_source` | Anlage: the provision it belongs to; where its text comes from (`bundesrecht` or `gii_xml`) |
| `level` | Titel: the outline level ("Erster", "Art", …) |
| `jurabk`, `amtabk`, `kurztitel`, `url`, `source` | Code: abbreviation, official abbreviation, short title, link to gesetze-im-internet.de, source of the text (`bundesrecht` or `gii_xml`) |
| `successor_of`, `superseded_by` | Code: the law it replaced, or that replaced it |
| `fussnoten` | the footnotes, one per line ({{n_with_fussnoten}} units below the Code have them) |
| `eid` | the LegalDocML.de element ID from NeuRIS (see [Official identifiers](#official-identifiers-eli)) |
| `snapshot` | the date of the text |

| `laws` column | Meaning |
|---|---|
| `id`, `jurabk`, `amtabk`, `kurztitel`, `title`, `url`, `source` | as for the Code unit |
| `ausfertigung_datum`, `fundstelle`, `last_amended`, `neugefasst`, `text_valid_from`, `abrufdatum`, `stand`, `fussnoten` | the law's dates and status notes (see [Dates](#dates)) |
| `eli_work`, `eli_expression`, `neuris_name` | the ELI and the name in NeuRIS (see [Official identifiers](#official-identifiers-eli)) |
| `successor_of`, `superseded_by` | the law it replaced, or that replaced it |
| `paragrafen`, `einheiten`, `anlagen`, `nodes` | sizes |
| `cites_out`, `cites_in`, `cites_in_from_other_laws` | citation counts |

</details>

## Citation edges

An edge goes from the unit that contains a reference (a Satz, Nummer, Buchstabe, Unterbuchstabe or Anlage) to the
unit it names. A reference is linked only if the [bundesrecht](https://github.com/harshildarji/bundesrecht) resolver
confirms its law and its §, and only as deep as the reference is confirmed. Where the resolver's view of a law differs
from the tree, which is built from the same corpus, the level is taken from the tree and the edge says so in `rule`:

| `rule` | Edges | Meaning |
|---|---|---|
| `resolver` | {{rule_resolver}} | every level confirmed by the resolver |
| `satz_from_graph` | {{rule_satz_from_graph}} | the resolver numbers the sentences differently; the cited Satz is the tree's |
| `nummer_from_graph` | {{rule_nummer_from_graph}} | "Nr. 2a", which the resolver reads as "Nr. 2 Buchst. a" |
| `absatz_from_graph` | {{rule_absatz_from_graph}} | an Absatz the resolver keeps inside the one before it |
| `anlage_from_graph` | {{rule_anlage_from_graph}} | an annex ("Anlage 2 StVO"): the law confirmed by the resolver, the annex by the tree |

Where the text says so, an edge also carries **what the reference does** (`reference_function`, {{cites_reference_function}}
edges) and **which version of the cited law it names** (`version_clause`, {{cites_version_clause}} edges):

| `reference_function` | Edges | Example |
|---|---|---|
| `entsprechend` | {{rf_entsprechend}} | "§ 5 gilt entsprechend" (applies analogously) |
| `im_sinne` | {{rf_im_sinne}} | "Verbraucher im Sinne des § 13" (the meaning is taken from there) |
| `abweichend` | {{rf_abweichend}} | "abweichend von § 3" |
| `nach_massgabe` | {{rf_nach_massgabe}} | "nach Maßgabe des § 7" |
| `unberuehrt` | {{rf_unberuehrt}} | "§ 9 bleibt unberührt" |
| `vorbehaltlich` | {{rf_vorbehaltlich}} | "vorbehaltlich des § 4" |
| `unbeschadet` | {{rf_unbeschadet}} | "unbeschadet des § 2" |

| `version_clause` | Edges | Example |
|---|---|---|
| `fassung_vom` | {{vc_fassung_vom}} | "in der Fassung der Bekanntmachung vom …" |
| `fassung_bis` | {{vc_fassung_bis}} | "in der bis zum 31. Dezember 2007 geltenden Fassung" |
| `fassung_ab` | {{vc_fassung_ab}} | "in der ab dem … geltenden Fassung" |
| `zuletzt_geaendert` | {{vc_zuletzt_geaendert}} | "das zuletzt durch … vom … geändert worden ist" |
| `jeweils_geltend` | {{vc_jeweils_geltend}} | "in der jeweils geltenden Fassung" |

A plain "nach § 5" has no function. An edge with a version clause still points to the snapshot's text, which may
differ from the version named.

<details>
<summary>All columns of <code>cites</code>, and the references that are not linked</summary>

| `cites` column | Meaning |
|---|---|
| `source`, `target` | the citing unit and the cited unit (node IDs) |
| `source_type`, `target_level` | the type of the citing unit and of the cited unit |
| `source_code`, `target_code`, `cross_code` | the two laws, and whether they differ |
| `ref` | the reference in canonical form, e.g. `§ 36 Abs. 4 StVZO 2012` |
| `rule` | how it was resolved (table above) |
| `bundesrecht_note` | the resolver's own note, word for word |
| `version_clause`, `version_date` | the version named, and its date |
| `reference_function` | what the reference does |

References that are not linked are in `citation_spans.jsonl` with their reason: {{not_linked}} single references,
for example the law is written out but not in the name index ({{nl_law_named_but_unknown}}), the cited part does not
exist ({{nl_sub_reference_not_found}}), or the resolver cannot resolve the law or the § ({{nl_not_found_by_bundesrecht}}).
Laws published after the snapshot are resolved against a copy of the corpus that includes them: a snapshot law that
cites "BPolG" links to the act it meant then (BGSG 1994), a 2026 law to the new BPolG.

</details>

## Court decisions

The citations in the {{court_decisions}} decisions of [Open Legal Data](https://openlegaldata.io) (dump of
2026-05-20) are found and resolved like the law's own, after court spellings are normalised ("Abs 2", "§ 91 I 1",
"S. 2", "BGB a.F.", "Bürgerliches Gesetzbuch (BGB)"). {{court_links}} citations are linked;
{{pct_court_below_paragraf}} % of them point below the § (to an Absatz, Satz, Nummer or Buchstabe). Decisions are a
separate layer, not units of the graph. **The decision texts are not included**; `start`/`end` are positions in the
text of the Open Legal Data dump.

<details>
<summary>All columns of <code>decisions</code> and <code>decision_cites</code></summary>

| `decisions` column | Meaning |
|---|---|
| `decision_id`, `slug` | Open Legal Data's ID and slug of the decision |
| `ecli`, `court`, `court_slug` | the ECLI; the court's name and slug |
| `jurisdiction`, `level_of_appeal`, `state` | the court's branch, its level, and its federal state (Open Legal Data's numeric ID) |
| `date`, `file_number`, `type` | the decision's date, file number (Aktenzeichen) and kind ("Urteil", "Beschluss", …) |
| `n_citations`, `n_refs`, `n_linked` | citations found, single references they gave, references linked |
| `n_old_markers` | Open Legal Data's own citation markers in the decision |

| `decision_cites` column | Meaning |
|---|---|
| `decision_id`, `start`, `end`, `text` | the decision, the position of the citation in its text, the citation as written |
| `ref`, `target`, `target_level`, `rule` | as for `cites` |
| `found_by` | `ours` (only our finder), `old_marker` (only Open Legal Data's markers) or `both` |
| `law_from_old` | the law was taken from Open Legal Data's marker (false for every row of this release) |
| `a_F` | the citation names an earlier version, "a.F." ({{court_a_F}} links) |
| `version_clause`, `version_date` | as for `cites` ({{court_version_clause}} links) |
| `law_amended_since` | the cited law was amended after the decision date ({{pct_court_law_amended_since}} % of the links): the court may have applied an earlier wording |

Citations that are not linked are in `decision_unlinked.jsonl.gz` with their reason, most often that no law is named
({{court_no_law_named}}; "§ 5 Abs. 2" alone, which a reader resolves from the context).

</details>

## Official identifiers (ELI)

GesetzGraph reuses the identifiers that NeuRIS, the federal legal information portal
([rechtsinformationen.bund.de](https://docs.rechtsinformationen.bund.de)), publishes; it never makes up an ELI.

| Column | Where | Example | Count |
|---|---|---|---|
| `eli_work` | `laws` | `eli/bund/bgbl-1/2013/s367` (StVO 2013) | {{laws_with_eli}} laws |
| `eli_expression` | `laws` | `eli/bund/bgbl-1/2013/s367/2024-12-11/1/deu` (the version NeuRIS serves) | {{laws_with_eli}} laws |
| `eid` | `nodes` | `art-z2_abs-z3a` (§ 2 Abs. 3a in that version) | {{nodes_with_eid}} units |

- Laws are matched to NeuRIS by their abbreviation; units by their printed labels ("§ 2", "(3a)", "1.", "a)"), never by
  computing an eId. A Satz has no eId in LegalDocML.de. NeuRIS's version can be newer or older than the snapshot.
- {{laws_without_eli}} laws have no ELI: {{eli_not_in_neuris}} are not in NeuRIS (among them BGB, GG, StPO, ZPO, HGB,
  EStG, AO and SGB V) and {{eli_ambiguous}} have several candidates. They receive {{pct_cross_into_no_eli}} % of the
  citations between laws and {{pct_court_into_no_eli}} % of the court links; for them, GesetzGraph's IDs are the only
  identifiers.
- GesetzGraph does not make up ELIs for them: only the official publisher mints ELIs, and they cannot be derived from
  the promulgation reference ("BGBl I 2013, 367" → `eli/bund/bgbl-1/2013/s367` reproduces only
  {{pct_eli_template_match}} % of NeuRIS's own ELIs; `VALIDATION.md`, E12). When NeuRIS adds a law, a rerun adds its
  ELI; IDs do not change.
- An ELI names a law or one of its elements; the links between them are GesetzGraph's.

`gesetzgraph.jsonld.gz` publishes the graph with the [ELI ontology](https://op.europa.eu/en/web/eu-vocabularies/eli)
(1.4): a law is an `eli:LegalResource` (`eli:id_local`, `eli:title`, `eli:date_document`, `eli:published_in`, and
`owl:sameAs` its ELI); every other unit is an `eli:LegalResourceSubdivision` with `eli:is_part_of` its parent,
`eli:cites` its citation targets and `gg:eid` (namespace `urn:gesetzgraph:vocab:`) its eId. IRIs are
`urn:gesetzgraph:{{version}}:` plus the node ID.

## Legal definitions

`definitions` holds the {{definitions}} definitions ({{definition_terms}} distinct terms) that the text marks as such;
nothing is inferred.

| `pattern` | Definitions | Example |
|---|---|---|
| `list_quoted` | {{def_list_quoted}} | "Im Sinne dieses Gesetzes ist 1. „Verbraucher“ …" |
| `list_colon` | {{def_list_colon}} | "2. Erzeuger: jede Person, die …" |
| `list_plain` | {{def_list_plain}} | "3. Unternehmer eine natürliche … Person, die …" |
| `im_sinne` | {{def_im_sinne}} | "Kraftfahrzeuge im Sinne dieses Gesetzes sind …" |
| `titled` | {{def_titled}} | § 13 BGB, titled "Verbraucher": "Verbraucher ist jede …" |
| `parenthetical` | {{def_parenthetical}} | "… die Bundesnetzagentur (Regulierungsbehörde)" (the least certain pattern) |

Columns: `term`, `term_key` (lower case), `node`, `code`, `field` and `start`/`end` (where the term stands),
`pattern`, `scope` (`law`, `part` or `section`: where the definition applies). An edge with
`reference_function = im_sinne` points to where a word's meaning is taken from: a marked definition, or more often a
unit that describes the thing.

## Dates

The graph keeps every date the law writes down; dates are read, never inferred.

- **The law's dates** (`laws`): `ausfertigung_datum` (signing; {{laws_with_ausfertigung_datum}} laws), `fundstelle`
  (promulgation, e.g. `BGBl I 2013, 367`; {{laws_with_fundstelle}}), `last_amended` (latest amending act;
  {{laws_with_last_amended}}), `neugefasst` (latest new promulgation; {{laws_with_neugefasst}}), `text_valid_from`
  ("Textnachweis ab"; {{laws_with_text_valid_from}}), `abrufdatum` (retrieval date), and `stand`, every status note
  with the date of the act it names and the date it takes effect ({{stand_notes}} notes in {{laws_with_stand}} laws).
- **Dates in the texts** (`temporal_spans.jsonl`, {{temporal_spans}}): each with its unit, position, ISO date and a kind
  read from the nearest words: version clauses (`fassung_vom` {{ts_fassung_vom}}, `fassung_bis` {{ts_fassung_bis}},
  `fassung_ab` {{ts_fassung_ab}}, `zuletzt_geaendert` {{ts_zuletzt_geaendert}}, `jeweils_geltend`
  {{ts_jeweils_geltend}}), entry into force or expiry (`in_force` {{ts_in_force}}), `until` ({{ts_until}}), `from`
  ({{ts_from}}), dates of cited acts (`act_date` {{ts_act_date}}) and other dates (`date` {{ts_date}}).

## Versions over time

The release holds two snapshots built with the same code: this graph (texts of {{snapshot}}) and `snapshot-2019/`
(texts of 2019-06-10: {{s2019_laws}} documents, {{s2019_nodes}} units, {{s2019_cites}} citation edges), built from
QuantLaw's daily archive of gesetze-im-internet.de
([QuantLaw/gesetze-im-internet](https://github.com/QuantLaw/gesetze-im-internet)).

`changes` compares them: every Paragraf (or Einheit, Anlage), Absatz and Satz of either snapshot, aligned by the law's
document number (BJNR…) and the unit's path below the law. Of the {{e14_paragrafen_aligned}} units in both snapshots,
{{e14_paragrafen_changed}} changed. Comparing two sources of the same day gives the noise floor:
{{pct_e14_noise_satz}} % of the sentences are identical.

<details>
<summary>All columns of <code>changes</code> and <code>edges_changed</code></summary>

| `changes` column | Meaning |
|---|---|
| `law`, `path`, `level` | the law's document number, the unit's path below it, the level (`unit`, `Absatz`, `Satz`) |
| `id_old`, `id_new` | the node ID in 2019 and in 2026 |
| `status` | `unchanged`, `changed`, `added`, `removed`, `moved` (same text now elsewhere), `moved_here` (its new place), `added_with_law`, `removed_with_law` |
| `similarity` | for `changed`: the share of words kept (0–1) |
| `moved_to` | for `moved`: where the text is now |
| `cited_by_new`, `cited_by_laws_new` | for changed §§: citations into them in 2026, and from how many laws |
| `in_release` | the 2026 ID exists in this release (`changes` is built from the archive's copy of {{snapshot}}, so an ID can differ) |

`edges_changed` lists citation edges `added` or `removed` between 2019 and 2026 (`source`, `target` as law-number
paths, `change`).

</details>

The next release adds the history of every unit in between: when it changed, and through which amending act.

## Coverage

| | Documents | In the graph |
|---|---|---|
| Laws with § or Art. units (corpus snapshot) | {{codes_units}} | yes |
| Documents without § or Art. (announcements, orders) | {{codes_einheit}} | yes, as Einheit units |
| Annexes of these documents | {{n_Anlage}} annexes | yes, as Anlage units ({{n_anlage_xml}} with text from the official XML) |
| Documents published after the snapshot | {{codes_gii}} | yes, converted from the official XML (`source = gii_xml`) |
| Documents with only formulas or a table of contents | {{codes_empty}} | no (nothing to build) |
| Documents without any section (mostly treaties) | {{codes_no_sections}} | no: {{cov_gone}} are no longer on gesetze-im-internet.de, {{cov_title_only}} have only a title |

## Quality

There is no human annotation: the labels are the legislator's own references, and the checks measure whether they
were resolved faithfully, against sources GesetzGraph is not built from. The codes (E1, E2, …) are the checks in
`VALIDATION.md`, which gives each one's method, script and result; the result files are in `quality/`.

| Check | Against | Result |
|---|---|---|
| E1 text kept | the corpus | {{pct_e1_word_recall}} % of the words, nothing added |
| E2 text | the official XML (laws unchanged since the snapshot) | recall {{pct_e2_recall}} %, precision {{pct_e2_precision}} % |
| E12 sentence boundaries | NeuRIS's sentence-end markers ({{e12_sentences}} sentences, {{e12_absaetze}} Absätze) | F1 {{pct_e12_satz_f1}} %; {{pct_e12_absatz_exact}} % of the Absätze split exactly alike |
| E4 citation edges | their own reference strings | {{pct_ref_exact}} % match in law, § and every cited level |
| E5 references | the PaDaS-Lab gold annotations | {{pct_e5_padas}} % found in the graph |
| E11 law → law | Open Legal Data's citation graph | recall {{pct_old_recall}} % of the pairs the citing text supports |
| E13 decision → law | Open Legal Data's case citations ({{e13_old_triples}} decision–law–§ triples) | recall {{pct_e13_recall}} %; at least {{pct_e13_min_jurisdiction}} % in every jurisdiction |
| E9 converter | the corpus records it reproduces | {{pct_e9_units_identical}} % of {{e9_units}} §§ identical |
| E14 2019 snapshot | the source; the same day from two sources | {{pct_e14_e1_2019}} % of the words kept; {{pct_e14_noise_satz}} % of the Sätze identical |
| E7 rebuild | a second build | byte-identical: {{e7_identical}} |
| E10 two LLM judges (supporting only) | {{judge_edges}} sampled edges | precision {{pct_judge_low}}–{{pct_judge_high}} % (both / either judge) |

**Known limits**

- **No human annotation.** The reference sources have errors of their own: in E11, {{pct_old_unsupported_own_text}} %
  of Open Legal Data's law-to-law pairs are not supported by the citing text. The LLM judges are supporting evidence only.
- **Nothing is guessed.** References that cannot be confirmed stay unlinked: written-out law names not in the name
  index, EU law, treaties and state law, and forms the finder does not read (a bare "Buchstabe a").
- **Annexes** are one unit each, tables read row by row. Own-law § references in annex texts are less reliable than in
  §§; filter `source_type = "Anlage"` in `cites` where precision matters.
- **Sentences** are split automatically ({{pct_e3_false_split}} % probable false splits).
- **One snapshot of the text.** A reference to an earlier version ("in der am … geltenden Fassung", "a.F." in a
  decision) is linked to the snapshot's text and flagged.
- **Definitions** are taken only where the text marks them; `parenthetical` is the least certain pattern.

## Intended uses

- Retrieving the exact unit a reference names.
- Checking that a cited provision exists, for example the citations in a generated answer (accept only `exact` lookups).
- Finding the provisions that depend on a given one, or that an amendment may affect.
- Network studies of German law and of how courts use it.
- Training and evaluating models that need the structure of statutes; the references give gold labels by construction.

Not intended as a source of current law or as legal advice.

## Related datasets

Legal NLP datasets are tasks (an input and its label) or text corpora; none represents statutes as linked units.
GesetzGraph has no task labels: it supplies the statute units, down to the sentence and the item, and the resolved
citations that the gold of such datasets refers to. Checked against each dataset's paper or card on 2026-11-25.

<details>
<summary>22 related datasets and how GesetzGraph differs from each</summary>

| Dataset | Language | What it contains | How GesetzGraph differs |
|---|---|---|---|
| **Task suites and corpora** | | | |
| [LexGLUE](https://huggingface.co/datasets/coastalcph/lex_glue) (ACL 2022) | English | 7 classification and QA tasks on ECtHR and US Supreme Court cases, EU laws, contracts and terms of service | labelled English tasks on whole documents; GesetzGraph is German statute structure with resolved citations |
| [LegalBench](https://huggingface.co/datasets/nguha/legalbench) (NeurIPS 2023) | English | 162 legal-reasoning tasks for LLMs, built with legal professionals | prompts with answers; GesetzGraph gives the statute units an answer can be grounded in and checked against |
| [LEXTREME](https://huggingface.co/datasets/joelniklaus/lextreme) (Findings of EMNLP 2023) | 24 languages | 11 legal NLP datasets as one benchmark | labelled tasks; GesetzGraph is German statute structure, without labels |
| [LegalGLUE](https://huggingface.co/datasets/jfrenz/legalglue) (dataset card) | 23 languages | 4 existing datasets: German LER, LeNER-Br, Swiss Judgment Prediction, MultiEURLEX | entity and classification labels; GesetzGraph is the statute law itself as a graph |
| [FairLex](https://github.com/coastalcph/fairlex) (ACL 2022) | EN, DE, FR, IT, ZH | 4 datasets for the fairness of fine-tuned models across 5 attributes | fairness evaluation; GesetzGraph is statute structure, not a labelled benchmark |
| [MultiLegalPile](https://huggingface.co/datasets/joelniklaus/Multi_Legal_Pile) (ACL 2024) | 24 languages | 689 GB of legal text from 17 jurisdictions for pre-training | flat text; GesetzGraph keeps the structure and the citations of one jurisdiction's statutes |
| [LEXam](https://lexam-benchmark.github.io) (ICLR 2026) | English, German | 7,537 questions from 340 law exams of the University of Zurich (Swiss, EU and international law), with reference answers | reasoning benchmark on Swiss law; GesetzGraph is German federal statute structure |
| [MultiEURLEX](https://huggingface.co/datasets/coastalcph/multi_eurlex) (EMNLP 2021) | 23 EU languages | 65k EU laws labelled with EUROVOC topics | topic labels for whole EU laws; GesetzGraph is German federal law with its provisions and citations |
| **Task-specific datasets** | | | |
| [CUAD](https://github.com/TheAtticusProject/cuad) (NeurIPS 2021) | English | over 13,000 expert annotations of contract clauses to review | contracts; GesetzGraph is public statutes with resolved citations |
| [LEDGAR](https://aclanthology.org/2020.lrec-1.155/) (LREC 2020) | English | almost 100,000 provisions of contracts from SEC filings, with over 12,000 labels | classification of contract provisions; GesetzGraph is statute law as a graph |
| [LexSumm / LexT5](https://arxiv.org/abs/2410.09527) (NLLP 2024) | English | 8 legal summarisation datasets (US, UK, EU, India) and a sequence-to-sequence model | summaries; GesetzGraph is the source structure of statutes |
| [BriefMe](https://arxiv.org/abs/2506.06619) (Findings of ACL 2025) | English | legal briefs: argument summarisation, argument completion and case retrieval | brief writing over case law; GesetzGraph is a statute graph |
| **German datasets** | | | |
| [GerDaLIR](https://github.com/lavis-nlp/GerDaLIR) (NLLP 2021) | German | 123k queries, each with at least one relevant decision among 131k from Open Legal Data | precedent retrieval; GesetzGraph links decisions to the statute units they cite |
| [German Legal Sentences](https://huggingface.co/datasets/lavis-nlp/german_legal_sentences) (dataset card) | German | sentences of Open Legal Data decisions, weakly labelled for sentence matching; their citations normalised to strings such as "§ 211 Abs. 1 StGB" | GesetzGraph resolves such citations to the statute unit and its text, not to a normalised string |
| [German Legal Reference Annotations](https://huggingface.co/datasets/PaDaS-Lab/legal-reference-annotations) (ICAIL 2023) | German | 2,944 references annotated by law experts, 21 properties each | a test set of references, not a graph; GesetzGraph finds {{pct_e5_padas}} % of them (see Quality) |
| [German LER](https://huggingface.co/datasets/elenanereiss/german-ler) (LREC 2020) | German | about 67,000 sentences of federal court decisions with 54,000 entities in 19 classes, among them law and ordinance | entity spans in decisions; GesetzGraph resolves the references of decisions to statute units |
| [bundesrecht](https://huggingface.co/datasets/harshildarji/bundesrecht) (2026) | German | 6,873 federal laws parsed down to the Unterbuchstabe, collected on 01.05.2026; with a library that resolves a given citation string | the basis of GesetzGraph, which adds the sentence level, the citations found in the text and resolved to nodes, the references it cannot resolve with their reasons, and the linked layers |
| [harshildarji/openlegaldata](https://huggingface.co/datasets/harshildarji/openlegaldata) (JURIX 2025) | German | 423,941 decisions of the Open Legal Data dump of 2026-05-20, split into Tenor, Tatbestand and Entscheidungsgründe, with law and case references separated | GesetzGraph's court layer resolves the law citations of decisions from the same dump to statute units |
| [GerLayQA](https://aclanthology.org/2024.eacl-long.122/) (EACL 2024) | German | 21k laymen's questions with lawyers' answers grounded in law-book paragraphs | gold at the level of the §; GesetzGraph resolves citations below it, to Absatz, Satz and Nummer |
| [GerLeRB](https://dl.gi.de/handle/20.500.12116/47929) (RVI 2025) | German | 367 questions, each with at least one relevant paragraph among 90,798 statutory paragraphs | retrieval with § gold; GesetzGraph adds the units below the § and the citations between them |
| [BenGER](https://aclanthology.org/2026.findings-emnlp.1266/) (Findings of EMNLP 2026) | German | 596 exam-style case tasks and 531 short doctrinal tasks on subsumption | a reasoning benchmark; GesetzGraph is the statute structure such answers rest on |
| [Temporal statutory QA](https://github.com/TUMLegalTech/temporal_bias) (Prior et al., [arXiv 2605.23497](https://arxiv.org/abs/2605.23497), ICAIL 2026) | German | 312 expert-validated, time-sensitive questions on BGB, StPO, AO, EStG, BauGB and HGB | GesetzGraph has the graph of 2019 and what changed since, not every version in between |

</details>

## Sources and licence

| Source | Used for | Licence |
|---|---|---|
| [bundesrecht corpus](https://huggingface.co/datasets/harshildarji/bundesrecht) (snapshot {{snapshot}}) | the texts of the graph | ODbL 1.0 |
| official XML of [gesetze-im-internet.de](https://www.gesetze-im-internet.de) | documents published later, {{n_anlage_xml}} annex texts | official works (§ 5 UrhG) |
| [Open Legal Data](https://openlegaldata.io) (dump of 2026-05-20) | the court layer (metadata, each citation's string and position; no decision texts) | ODbL 1.0 |
| [NeuRIS](https://docs.rechtsinformationen.bund.de) | ELI and eId identifiers only (no texts) | no licence stated (trial service) |
| [QuantLaw/gesetze-im-internet](https://github.com/QuantLaw/gesetze-im-internet) | the 2019 snapshot and the 2019 → 2026 changes | BSD-3-Clause (archive); texts are official works |

GesetzGraph is a derived database, released under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The code that builds it is Apache-2.0:
[github.com/ibrahimssd/gesetzgraph](https://github.com/ibrahimssd/gesetzgraph).

## Versions

| Version | Date | Changes |
|---|---|---|
| {{version}} | {{export_date}} | first release |

New versions are built for new corpus snapshots, each archived with its own DOI. The next release adds the history of
every unit since 2019: when it changed, and through which amending act.

## Citation

```bibtex
@misc{gesetzgraph,
  title  = {GesetzGraph: A Sentence-Level Citation Graph of German Federal Law},
  author = {Siddig, Ibrahim and Tugeev, Sviatoslav and Georges, Munir},
  year   = {2026},
  note   = {Version {{version}}}
}
```
