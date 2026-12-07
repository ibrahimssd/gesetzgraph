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
- config_name: footnotes
  data_files: footnotes.parquet
- config_name: decisions
  data_files: decisions/decisions.parquet
- config_name: decision_cites
  data_files: decisions/decision_cites.parquet
---

# GesetzGraph {{version}}: a sentence-level citation graph of German federal law

German statutes cite each other below the level of the section: "§ 36 Absatz 4 der StVZO", "Satz 1 gilt
entsprechend". GesetzGraph resolves these references to the unit they name. It is a structure-driven knowledge graph (KG),
the design of [Siddig et al. 2026](https://ceur-ws.org/Vol-4312/paper26/) extended from 58 codes to {{n_Code}}
documents and to links between laws, with two edge types: `contains` for the hierarchy and `cites` for
cross-references. Every law is a tree, from the law down to the sentence and the sub-letter (Unterbuchstabe), and
every reference we find and can resolve without guessing is an edge to that unit.

**What you get**

- **Parsed from the official XML** of [gesetze-im-internet.de](https://www.gesetze-im-internet.de), fetched on
  {{snapshot}} ({{xml_files}} files, each with its SHA-256 in `sources.json`), down to the Unterbuchstabe, in the
  record format of the [bundesrecht](https://huggingface.co/datasets/harshildarji/bundesrecht) corpus, whose library
  resolves the references. GesetzGraph adds the sentence level, the references found in the text and resolved to units
  (with the unlinked ones and their reasons), and the linked layers below.
- **The graph:** {{codes}} documents of federal law, {{nodes}} units (laws, §§, Absätze, sentences, items) and
  {{cites}} citation edges ({{cites_cross}} between laws), each with the reference it came from and how it was resolved.
- **References found but not linked are listed too**, each with the reason ({{not_linked}} in the laws), so nothing is guessed.
- **Linked layers:** {{court_links}} citations from {{court_decisions}} court decisions resolved to the same units;
  the official ELI identifiers of {{laws_with_eli}} laws.
- **Checked without annotators**, mostly against sources the graph is not built from (see [Quality](#quality) and
  `VALIDATION.md`).

**One edge, as an example.** The winter-tyre rule of the road traffic regulations (StVO, § 2 Abs. 3a Satz 1) says
that tyres must meet "den Anforderungen des § 36 Absatz 4 der Straßenverkehrs-Zulassungs-Ordnung". In GesetzGraph:

    STVO2013::§ 2::Abs 3a::Satz 1  --cites-->  STVZO2012::§ 36::Abs 4
        ref "§ 36 Abs. 4 StVZO 2012", rule resolver, target_level Absatz
    STVO2013 has the ELI eli/bund/bgbl-1/2013/s367; § 2 Abs. 3a has the eId art-z2_abs-z3a
    court decisions cite § 2 Abs. 3a and its sentences (table decision_cites)

<details>
<summary>The same edge as rows of the tables</summary>

The rows join by their IDs: `cites.source` and `cites.target` are `nodes.id`; `nodes.code` is `laws.id`;
`decision_cites.target` is `nodes.id`; `decision_cites.decision_id` is `decisions.decision_id`. The cited Absatz's
texts are cut here (…); the files hold them in full.

{{example_rows}}

</details>

| At a glance | |
|---|---|
| Documents | {{codes}}, as served by gesetze-im-internet.de on {{snapshot}} |
| Units (nodes) | {{nodes}}, of them {{n_Satz}} sentences |
| Citation edges | {{cites}}, {{cites_cross}} between laws; {{pct_below_paragraf}} % point below the § |
| Citation edges whose target matches their reference | {{pct_ref_exact}} % (law, § and every cited level) |
| Text kept from the source | {{pct_q1_word_recall}} % of the words, none added |
| Court decisions | {{court_decisions}} decisions, {{court_links}} citations linked to units |
| Official identifiers | {{laws_with_eli}} laws with an ELI, {{nodes_with_eid}} units with a LegalDocML.de eId |
| Build | one command, {{build_seconds}} s on one CPU core, byte-identical when repeated |

> **Research use only; not legal advice.** The texts are those of {{snapshot}}. Laws change; check the current
> official text on [gesetze-im-internet.de](https://www.gesetze-im-internet.de). The graph holds only the references the
> legislator wrote out, so relations that legal experts draw from the meaning of provisions are missing; no legal
> expert evaluated a sample, and its correctness is measured against annotated resources (`VALIDATION.md`), not
> certified by lawyers.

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
| `nodes` (`nodes.parquet`) | {{nodes}} | a unit of a law: its ID, type, parent and texts |
| `cites` (`cites.parquet`) | {{cites}} | a citation edge: from the unit that contains a reference to the unit it names |
| `laws` (`laws.parquet`) | {{codes}} | a document: abbreviations, title, footnotes, ELI, sizes, citation counts |
| `footnotes` (`footnotes.parquet`) | {{n_with_fussnoten}} | the editorial footnotes of a unit: where it applies or not, deviations by the Länder, first application |
| `decisions` (`decisions/decisions.parquet`) | {{court_decisions}} | a court decision: court, date, file number, ECLI |
| `decision_cites` (`decisions/decision_cites.parquet`) | {{court_links}} | a citation in a decision, linked to a unit |
| `citation_spans.jsonl` | {{spans}} | a citation found in a text, with every reference it gave and what became of it (linked, or why not) |
| `decisions/decision_unlinked.jsonl.gz` | {{court_not_linked}} | a citation in a decision that was not linked, with the reason |
| `gesetzgraph.jsonld.gz` | {{jsonld_resources}} | the graph in JSON-LD with the ELI ontology |
| `neo4j/` | | `nodes.csv`, `contains.csv`, `cites.csv` for `neo4j-admin database import` |
| `nodes.jsonl.gz`, `cites.jsonl.gz` | | the same rows as the Parquet files, as JSON lines |
| `VALIDATION.md`, `quality/` | | every quality check with its method and result; the result files |
| `MANIFEST.json` | | version, counts and SHA-256 of every file |

## The graph

Each law is a tree of units, connected by `contains` edges:

    Code → Titel → Paragraf → Absatz → Satz → Nummer → Buchstabe → Unterbuchstabe
                   ├ Textabschnitt → Absatz → …   (documents without § or Art.)
                   └ Anlage                  (an annex: one unit with its whole text)

| Unit (`type`) | In English | Count | Example ID |
|---|---|---|---|
| Code | a law or other document | {{n_Code}} | `STGB` |
| Titel | a heading of the law's outline (Buch, Abschnitt, …) | {{n_Titel}} | `BGB::Titel 010010` |
| Paragraf | a section, "§ 5" (or an article, "Art. 3") | {{n_Paragraf}} | `STGB::§ 5`, `GG::Art 3` |
| Absatz | a numbered subsection, "(1)" | {{n_Absatz}} | `STGB::§ 5::Abs 1` |
| Satz | a sentence of an Absatz, with the lists it introduces | {{n_Satz}} (+ {{n_Satz_placeholder}} of repealed units, text "(weggefallen)") | `STGB::§ 5::Abs 1::Satz 1` |
| Nummer | a number: a numbered item, "1." | {{n_Nummer}} | `…::Satz 1::Nr 3` |
| Buchstabe | a letter: a lettered item, "a)" | {{n_Buchstabe}} | `…::Nr 3::Buchst a` |
| Unterbuchstabe | a sub-letter, "aa)" | {{n_Unterbuchstabe}} | `…::Buchst a::Doppelbuchst aa` |
| Textabschnitt | a section of a document without § or Art. (Bekanntmachung, Anordnung, Erlass, …): "I.", "1." or untitled text | {{n_Textabschnitt}} | `AARKZUSTANO::Textabschnitt I` |
| Anlage | an annex ("Anlage 2", "Anhang I", "Muster 3") | {{n_Anlage}} | `STVO2013::Anlage 2` |

**IDs** are readable paths: a unit's ID is its parent's ID plus one part, joined with `::`.
`STGB::§ 5::Abs 1::Satz 1::Nr 3` is Nummer 3 of Satz 1 of Absatz 1 of § 5 of the Criminal Code (StGB). The first part
is the law's abbreviation in capitals without spaces or punctuation (`StVO 2013` → `STVO2013`, `SGB 5` → `SGB5`,
"§" → "PAR"). Titel units are not part of the IDs below them. An item without a number gets its position
(`Nr (1)`), and a number the law repeats gets a suffix (`Nr 4 (2)`; {{n_suffix}} units). IDs follow the law's own
numbering; they are not ELIs (see [Official identifiers](#official-identifiers-eli)).

**Texts.** `text` is the complete unit, list items included; for an Anlage, its whole body. `own_text` is the unit's
own words, without its children: for an Absatz or Satz the text without its list items (references are searched
there, so a reference inside an item is found once, in the item); for a Paragraf, Anlage, Textabschnitt or Titel its heading
line, printed label and title ("§ 5 Auslandstaten gegen inländische Rechtsgüter", "Anlage 1 (zu § 2 Abs. 2)",
"Erster Abschnitt …"). A Nummer or Buchstabe also has `schluss`, the words after its own sub-list. The texts are
those served on gesetze-im-internet.de on {{snapshot}}. A repealed unit keeps its place, with only a repeal marker
as its text ("(weggefallen)", "(aufgehoben)", "-"), so the numbering stays and citations of it can be linked; the {{n_Satz_placeholder}} Sätze of repealed units are not counted as sentences.

<details>
<summary>All columns of <code>nodes</code>, <code>footnotes</code> and <code>laws</code></summary>

| `nodes` column | Meaning |
|---|---|
| `id`, `type`, `code`, `parent_id` | the unit's ID, its type, its law's ID, its parent's ID. A list item without a printed number gets its position in parentheses (`Nr (2)`); its text keeps a leading dash if it has one |
| `seq`, `depth` | reading order in the whole graph; depth in the tree |
| `text`, `own_text`, `schluss` | see "Texts" above |
| `eid` | the LegalDocML.de element ID from NeuRIS (see [Official identifiers](#official-identifiers-eli)) |

| `footnotes` column | Meaning |
|---|---|
| `node_id`, `code` | the unit (below the law) and its law's ID |
| `fussnoten` | its editorial footnotes, one per line (the law's own are in `laws`) |

| `laws` column | Meaning |
|---|---|
| `id`, `title` | the law's ID (the Code unit) and its full title |
| `jurabk`, `amtabk`, `kurztitel`, `url` | abbreviation, official abbreviation, short title, link to gesetze-im-internet.de (from the official XML) |
| `fussnoten` | the law's editorial footnotes, one per line |
| `eli_work`, `eli_expression`, `neuris_name` | the ELI and the name in NeuRIS (see [Official identifiers](#official-identifiers-eli)) |
| `paragrafen`, `textabschnitte`, `anlagen`, `nodes` | sizes |
| `cites_out`, `cites_in`, `cites_in_from_other_laws` | citation counts |

</details>

## Citation edges

A citation edge (`cites`, a cross-reference) goes from the unit that contains a reference (a Satz, Nummer, Buchstabe, Unterbuchstabe or Anlage) to the
unit it names. A reference is linked only if the [bundesrecht](https://github.com/harshildarji/bundesrecht) resolver,
reading the same parsed texts, confirms its law and its §, and only as deep as the reference is confirmed and names: "§ 13 MünzG" links to the §,
even where the § has a single Absatz. Where the resolver's view of a law differs
from the tree, which is built from the same texts, the level is taken from the tree and the edge says so in `rule`:

| `rule` | Edges | Meaning |
|---|---|---|
| `resolver` | {{rule_resolver}} | every level confirmed by the resolver |
| `satz_from_graph` | {{rule_satz_from_graph}} | the resolver numbers the sentences differently; the cited Satz is the tree's |
| `nummer_from_graph` | {{rule_nummer_from_graph}} | "Nr. 2a", which the resolver reads as "Nr. 2 Buchst. a" |
| `absatz_from_graph` | {{rule_absatz_from_graph}} | an Absatz the resolver keeps inside the one before it |
| `anlage_from_graph` | {{rule_anlage_from_graph}} | an annex ("Anlage 2 StVO"): the law confirmed by the resolver, the annex by the tree |

<details>
<summary>All columns of <code>cites</code>, and the references that are not linked</summary>

| `cites` column | Meaning |
|---|---|
| `source`, `target` | the citing unit and the cited unit (node IDs) |
| `source_type`, `target_level` | the type of the citing unit and of the cited unit |
| `source_code`, `target_code`, `cross_code` | the two laws, and whether they differ |
| `cited_ref` | the reference to the cited unit, as read from the citing text and written in standard form: one provision, the law as its abbreviation (a written-out name is replaced; a reference without a law gets the citing law). "§ 12 Abs. 1 des Kreislaufwirtschaftsgesetzes" gives `§ 12 Abs. 1 KrWG`; `target` is the node it resolved to |
| `rule` | how it was resolved (table above) |

`citation_spans.jsonl` has one row per citation found in a text: `node` and `field` (the citing unit and its
`own_text`, `text` or `schluss`), `start`, `end`, `text` (the citation as written), and `refs`, one entry per single
reference the citation gave ("§ 47 Abs. 1, § 52 Abs. 2 GKG" gives two), each with `cited_ref` (as in `cites`; null
when the named law is not known, `law_named_but_unknown`), `outcome` (`linked` or why not) and, if linked, `target`.

References that are not linked are in `citation_spans.jsonl` with their reason: {{not_linked}} single references,
for example the law is written out but not in the name index ({{nl_law_named_but_unknown}}), the cited part does not
exist ({{nl_sub_reference_not_found}}), or the resolver cannot resolve the law or the § ({{nl_not_found_by_bundesrecht}}).

</details>

## Court decisions

The citations in the {{court_decisions}} decisions of [Open Legal Data](https://openlegaldata.io) (dump of
2026-05-20) are found and resolved like the law's own, after court spellings are normalised ("Abs 2", "§ 91 I 1",
"S. 2", "BGB a.F.", "Bürgerliches Gesetzbuch (BGB)"). {{court_links}} citations are linked;
{{pct_court_below_paragraf}} % of them point below the § (to an Absatz, Satz, Nummer or Buchstabe), while Open Legal
Data links to the § only. Our finder and Open Legal Data's own citation markers agree on {{court_found_both}} links;
{{court_found_ours}} are found in the decisions' text in addition to Open Legal Data's markers, and {{court_found_open_legal_data}} only
from its markers (resolved by our resolver). Decisions are a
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
| `n_citations`, `n_refs`, `n_linked` | the places the decision cites a law; the single references they give ("§ 47 Abs. 1, § 52 Abs. 2 GKG" is one citation, two references), linked or not; the references linked (rows of `decision_cites`; the others are in `decision_unlinked`) |

| `decision_cites` column | Meaning |
|---|---|
| `decision_id`, `start`, `end`, `text` | the decision, the position of the citation in its text, the citation as written |
| `cited_ref`, `target`, `target_level`, `rule` | as for `cites`; `rule` says whether the resolver confirmed the level or it was taken from the tree |

Citations that are not linked are in `decision_unlinked.jsonl.gz` with their reason, most often that no law is named
({{court_no_law_named}}; "§ 5 Abs. 2" alone, which a reader resolves from the context). One row is one single
reference: `decision_id`, `start`, `end`, `text` as in `decision_cites`, `outcome` (the reason), and
`cited_ref`, whose law is `UNBEKANNT` ("unknown") when the text names none (`§ 5 Abs. 2 UNBEKANNT`) and which is null
when the named law is not known.

</details>

## Official identifiers (ELI)

GesetzGraph reuses the identifiers that NeuRIS, the federal legal information portal
([rechtsinformationen.bund.de](https://docs.rechtsinformationen.bund.de)), publishes; it never makes up an ELI.

| Column | Where | Example | Count |
|---|---|---|---|
| `eli_work` | `laws` | `eli/bund/bgbl-1/2013/s367` (StVO 2013) | {{laws_with_eli}} laws |
| `eli_expression` | `laws` | `eli/bund/bgbl-1/2013/s367/2024-12-11/1/deu` (the version NeuRIS serves) | {{laws_with_eli}} laws |
| `eid` | `nodes` | `art-z2_abs-z3a` (§ 2 Abs. 3a in that version) | {{nodes_with_eid}} units |

- Laws are matched to NeuRIS by their abbreviation or title and their date of enactment; units by their printed labels ("§ 2", "(3a)", "1.", "a)"), never by
  computing an eId. A Satz has no eId in LegalDocML.de. NeuRIS's version can be newer or older than the snapshot.
- {{laws_without_eli}} laws have no ELI: no match in NeuRIS (among them BGB, GG, StPO, ZPO, HGB,
  EStG, AO and SGB V). They receive {{pct_cross_into_no_eli}} % of the
  citations between laws and {{pct_court_into_no_eli}} % of the court links; until NeuRIS publishes theirs,
  GesetzGraph's IDs fill the gap.
- GesetzGraph holds official ELIs only. It does not make up the missing ones: only the publisher mints ELIs, and guessing
  them from the gazette reference ("BGBl I 2013, 367" → `eli/bund/bgbl-1/2013/s367`) is not reliable (Q8). Of the
  {{laws_without_eli}} laws, {{eli_missing_shared}} would get the same ELI as another law, because several laws are
  published on one page (MünzG and DMBeendG: both "BGBl I 1999, 2402"); {{eli_missing_none}} get no clear one (BGB, StGB
  and HGB are in the Reichsgesetzblatt); for the other {{eli_missing_unconfirmed}}, nobody but the publisher can confirm
  the guess. GesetzGraph follows NeuRIS: as it adds laws, each new version takes up their ELIs and eIds, and
  GesetzGraph's IDs do not change.
- An ELI names a law or one of its elements; the links between them are GesetzGraph's.

`gesetzgraph.jsonld.gz` publishes the graph with the [ELI ontology](https://op.europa.eu/en/web/eu-vocabularies/eli)
(1.4): a law is an `eli:LegalResource` (`eli:id_local`, `eli:title`, `eli:date_document`, `eli:published_in`, and
`owl:sameAs` its ELI); every other unit is an `eli:LegalResourceSubdivision` with `eli:is_part_of` its parent,
`eli:cites` its citation targets and `gg:eid` (namespace `urn:gesetzgraph:vocab:`) its eId. IRIs are
`urn:gesetzgraph:{{version}}:` plus the node ID.

## Versions over time

This release is one snapshot: the texts of {{snapshot}}. The next release, planned for 2027, adds the graph of
2019-06-10, built with the
same code from QuantLaw's daily archive of gesetze-im-internet.de, and the history of every unit since: when it changed,
and through which amending act. It also brings the dates and versions: each law's dates and status notes (signing,
promulgation, latest amendment, new promulgation), the version a reference or a court citation names ("in der Fassung
vom …", "a.F."), whether a law was amended after a decision that cites it, and the dates written in the texts
(deadlines, entry into force).

## Coverage

| | Documents | In the graph |
|---|---|---|
| Laws with § or Art. units | {{codes_units}} | yes |
| Documents without § or Art. (announcements, orders) | {{codes_textabschnitt}} | yes, as Textabschnitt nodes |
| Annexes of these documents | {{n_Anlage}} annexes | yes, as Anlage units |
| Documents with sections but no units | {{codes_empty}} | no: {{cov_empty_no_text}} only formulas or a table of contents; {{cov_empty_recoverable}} have text in a form the graph does not model yet, which a later release can add |
| Documents without any section (mostly treaties) | {{codes_no_sections}} | no: {{cov_title_only}} have only a title or formulas; {{cov_nosec_recoverable}} have untitled text, which a later release can add |

## Quality

There is no new annotation: the labels are the legislator's own references, and the checks measure whether they
were resolved faithfully, mostly against sources GesetzGraph is not built from. Q1–Q9 are the checks reported in the
GesetzGraph paper; `VALIDATION.md` lists them with 5 further checks (Q10–Q14), each with its method, script and
result; the result files are in `quality/`.

| Check | Question | Result |
|---|---|---|
| Q1 official XML | Does the graph hold the official §§, Absätze, list items and words, as a separate parser reads them? | {{pct_q2_recall}} % of the official words kept (recall), {{pct_q2_precision}} % of ours official (precision) |
| Q2 sentence ends | Do our sentences match the {{q4_sentences}} that NeuRIS marks, in {{q4_absaetze}} Absätze, word for word? (NeuRIS serves other versions than the snapshot.) | {{pct_q4_satz_f1}} % of the sentences match (F1); all match in {{pct_q4_absatz_exact}} % of the Absätze |
| Q3 edges | Does each edge reach the unit its reference, as we read it, names? (Internal.) | {{pct_ref_exact}} % of the edges match in law, § and every deeper level named |
| Q4 PaDaS | Does the graph have the units that annotated references to federal law name? ({{q11_padas_evaluated}} of the {{q11_padas_rows}} references in the PaDaS-Lab annotations cite federal law with one target.) | {{pct_q11_padas}} % of the named units exist in the graph |
| Q5 references within a law | How many of Open Legal Data's links between a law's provisions do we find? Counted: the {{pct_old_supported}} % that the citing provision's text supports. | {{pct_old_recall}} % of the counted links found (recall) |
| Q6 LLM judges (supporting only) | Do two local LLMs, calibrated on PaDaS, find {{judge_edges}} sampled edges correct? | {{pct_judge_low}} % correct for both LLMs, {{pct_judge_high}} % for at least one |
| Q7 court → law | How many of Open Legal Data's {{q15_old_triples}} links from a decision to a § of a law in the graph do we find? ({{q15_old_out_of_scope}} more cite laws not in the graph.) | {{pct_q15_recall}} % of the links found (recall); at least {{pct_q15_min_jurisdiction}} % in every jurisdiction |
| Q8 ELIs | Can the missing ELIs be guessed from the laws' gazette references (year, page)? | not reliably: of {{laws_without_eli}}, {{eli_missing_shared}} would duplicate another law's, {{eli_missing_none}} get no clear one, {{eli_missing_unconfirmed}} cannot be confirmed |
| Q9 second parser | Does bundesrecht's parser read the official XML as ours does, in the {{q9_laws}} laws unchanged since its corpus? | {{pct_q9_units_identical}} % of {{q9_units}} §§ identical |

**Known limits**

- **No new annotation.** Each reference source was made for its own purpose, so agreement with them is evidence, not
  proof: Open Legal Data extracts links for case law, and in Q5, for {{pct_old_unsupported_own_text}} % of its
  pairs the cited number does not occur in the citing provision's own text; NeuRIS, in its test phase,
  serves other versions than the snapshot and does not yet hold the large codes; and PaDaS, the annotated references,
  holds {{q11_padas_evaluated}} to federal law. The LLM judges are supporting evidence only.
- **Nothing is guessed.** References that cannot be confirmed stay unlinked: written-out law names not in the name
  index, EU law, treaties and state law, and forms the finder does not read (a bare "Buchstabe a"). A reference to a
  sentence that does not exist can be linked to the unit above it.
- **Annexes** are one unit each, tables read row by row. Own-law § references in annex texts are less reliable than in
  §§; filter `source_type = "Anlage"` in `cites` where precision matters.
- **Sentences** are split automatically (checked in Q2).
- **One snapshot of the text.** A reference to an earlier version ("in der am … geltenden Fassung", "a.F." in a
  decision) is linked to the snapshot's text; the version it names comes with the next release. A part that was
  repealed or renumbered since the citing text was written is not linked (`sub_reference_not_found`). This is why
  newer texts link somewhat fewer court citations and PaDaS references (Q4), for example after the asylum
  reform of July 2026 (AsylG).

## Intended uses

- Retrieving the exact unit a reference names.
- Checking that a cited provision exists, for example the citations in a generated answer (accept only `exact` lookups).
- Finding the provisions that depend on a given one, or that an amendment may affect.
- Network studies of German law and of how courts use it.
- Training and evaluating models that need the structure of statutes; the references give gold labels by construction.

Intended for research only; not a source of current law, not legal advice, and not a replacement for a court's or a
lawyer's reading of how provisions relate.

## Related datasets

Legal NLP datasets are tasks (an input and its label) or text corpora; none represents statutes as linked units.
GesetzGraph has no task labels: it supplies the statute units, down to the sentence and the item, and the resolved
citations that the gold of such datasets refers to. Checked against each dataset's paper or card on 2026-11-25.

<details>
<summary>23 related datasets and how GesetzGraph differs from each</summary>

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
| [German Legal Reference Annotations](https://huggingface.co/datasets/PaDaS-Lab/legal-reference-annotations) (ICAIL 2023) | German | 2,944 references annotated by law experts, 21 properties each | a test set of references, used here as one; GesetzGraph finds {{pct_q11_padas}} % of them (see Quality) |
| [German LER](https://huggingface.co/datasets/elenanereiss/german-ler) (LREC 2020) | German | about 67,000 sentences of federal court decisions with 54,000 entities in 19 classes, among them law and ordinance | entity spans in decisions; GesetzGraph resolves the references of decisions to statute units |
| [C-DBR](https://doi.org/10.5281/zenodo.3832111) (Zenodo, since 2020) | German | the federal laws of gesetze-im-internet.de about every 3 months since 2020 (CC0): one CSV row per single provision, the official XML, and per law a containment tree of its table of contents (headings only, without the provisions) | a table-of-contents tree per law, without links; GesetzGraph's tree goes down to the sentence and item, and its citation edges link provisions within and across laws and to court decisions |
| [bundesrecht](https://huggingface.co/datasets/harshildarji/bundesrecht) (2026) | German | 6,873 federal laws parsed down to the Unterbuchstabe, collected on 01.05.2026; with a library that resolves a given citation string | GesetzGraph parses the official XML itself, into the same records (Q9 compares the two parses), and uses the library to resolve references; it adds the sentence level, the citations found in the text and resolved to nodes, the references it cannot resolve with their reasons, and the linked layers (court decisions, ELI and eId identifiers) |
| [harshildarji/openlegaldata](https://huggingface.co/datasets/harshildarji/openlegaldata) (JURIX 2025) | German | 423,941 decisions of the Open Legal Data dump of 2026-05-20, split into Tenor, Tatbestand and Entscheidungsgründe, with law and case references separated | GesetzGraph's court layer resolves the law citations of decisions from the same dump to statute units |
| [GerLayQA](https://aclanthology.org/2024.eacl-long.122/) (EACL 2024) | German | 21k laymen's questions with lawyers' answers grounded in law-book paragraphs | gold at the level of the §; GesetzGraph resolves citations below it, to Absatz, Satz and Nummer |
| [GerLeRB](https://dl.gi.de/handle/20.500.12116/47929) (RVI 2025) | German | 367 questions, each with at least one relevant paragraph among 90,798 statutory paragraphs | retrieval with § gold; GesetzGraph adds the units below the § and the citations between them |
| [BenGER](https://aclanthology.org/2026.findings-emnlp.1266/) (Findings of EMNLP 2026) | German | 596 exam-style case tasks and 531 short doctrinal tasks on subsumption | a reasoning benchmark; GesetzGraph is the statute structure such answers rest on |
| [Temporal statutory QA](https://github.com/TUMLegalTech/temporal_bias) (Prior et al., [arXiv 2605.23497](https://arxiv.org/abs/2605.23497), ICAIL 2026) | German | 312 expert-validated, time-sensitive questions on BGB, StPO, AO, EStG, BauGB and HGB | GesetzGraph 1.0 is one snapshot; the next release adds the history of every unit since 2019 |

</details>

## Sources and licence

| Source | Used for | Licence |
|---|---|---|
| official XML of [gesetze-im-internet.de](https://www.gesetze-im-internet.de) (fetched {{snapshot}}) | the texts of the graph | official works (§ 5 UrhG) |
| [bundesrecht](https://github.com/harshildarji/bundesrecht) library (0.1.4) | resolving the references, over the parsed texts | MIT |
| [bundesrecht corpus](https://huggingface.co/datasets/harshildarji/bundesrecht) (2026-05-01) | the reference of Q9 only (not in the release) | ODbL 1.0 |
| [Open Legal Data](https://openlegaldata.io) (dump of 2026-05-20) | the court layer (metadata, each citation's string and position; no decision texts) | ODbL 1.0 |
| [NeuRIS](https://docs.rechtsinformationen.bund.de) | ELI and eId identifiers only (no texts) | — (identifiers only, no data) |

GesetzGraph is a derived database, released under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The code that builds it is Apache-2.0:
[github.com/ibrahimssd/gesetzgraph](https://github.com/ibrahimssd/gesetzgraph).

## Versions

| Version | Date | Changes |
|---|---|---|
| {{version}} | {{export_date}} | first release |

New versions are built from new fetches of the official XML, each a tagged revision of this dataset with its own DOI. The next release, planned for 2027, adds the
graph of 2019 and the history of every unit since: when it changed, and through which amending act.

## Citation

```bibtex
@misc{gesetzgraph,
  title  = {GesetzGraph: A Sentence-Level Citation Graph of German Federal Law},
  author = {Siddig, Ibrahim and Tugeev, Sviatoslav and Georges, Munir},
  year   = {2026},
  note   = {Version {{version}}}
}
```
