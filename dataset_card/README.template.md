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

**Contents:** [Quick start](#quick-start) · [What is in the dataset](#what-is-in-the-dataset) · [The graph](#the-graph) · [Citation edges](#citation-edges) · [Court decisions](#court-decisions) · [Official identifiers](#official-identifiers-eli-and-eid) · [Coverage](#coverage) · [Quality](#quality) · [What the graph shows](#what-the-graph-shows) · [Intended uses](#intended-uses) · [Related datasets](#related-datasets) · [Sources and licence](#sources-and-licence) · [Versions](#versions) · [Citation](#citation)

German statutes cite each other down to the subsection, sentence or numbered item: "§ 36 Absatz 4 der StVZO",
"Satz 1 gilt entsprechend". GesetzGraph resolves these references to the unit they name. It is a structure-driven knowledge graph
that extends the design of [Siddig et al. 2026](https://ceur-ws.org/Vol-4312/paper26/) from 58 codes to {{n_Code}}
documents and to links between laws. It has two edge types: `contains` for the hierarchy and `cites` for
cross-references. Every law is a tree, from the law down to the sentence and the sub-letter, the Unterbuchstabe, and
every reference we find whose target can be confirmed is an edge to that unit.

**What you get**

- **Parsed from the official XML** of [gesetze-im-internet.de](https://www.gesetze-im-internet.de), fetched on
  {{snapshot}} as {{xml_files}} files whose SHA-256 hashes are listed in `sources.json`. The texts are parsed down to
  the Unterbuchstabe, in the record format of the [bundesrecht](https://huggingface.co/datasets/harshildarji/bundesrecht)
  corpus, whose library resolves the references. GesetzGraph adds the sentence level, the references found in the text
  and resolved to units, the references it could not link with their reasons, and two linked layers: court citations and official identifiers.
- **The graph:** {{codes}} documents of federal law, {{nodes}} units and {{cites}} citation edges, {{cites_cross}} of
  them between laws. Units are laws, §§, Absätze, sentences and list items; each edge keeps the reference it came from
  and how it was resolved.
- **References found but not linked are listed too**, {{not_linked}} in the laws, each with the reason it failed, so no
  link is inferred.
- **Two linked layers**, separate tables keyed by node ID: the court layer, {{court_links}} citations from
  {{court_decisions}} court decisions resolved to the same units; and the identifier layer, the official ELIs of
  {{laws_with_eli}} laws and the eIds of {{nodes_with_eid}} units, from NeuRIS.
- **Checked without new annotation**: each part of the graph is compared with a source built independently and for
  its own purpose. See [Quality](#quality) and `VALIDATION.md`.

**One edge, as an example.** The winter-tyre rule of the road traffic regulations, § 2 Abs. 3a Satz 1 StVO, says
that tyres must meet "den Anforderungen des § 36 Absatz 4 der Straßenverkehrs-Zulassungs-Ordnung". In GesetzGraph:

    STVO2013::§ 2::Abs 3a::Satz 1  --cites-->  STVZO2012::§ 36::Abs 4
        ref "§ 36 Abs. 4 StVZO 2012", rule resolver, target_level Absatz
    STVO2013 has the ELI eli/bund/bgbl-1/2013/s367; § 2 Abs. 3a has the eId art-z2_abs-z3a
    the court decisions that cite § 2 Abs. 3a or its sentences are in the table decision_cites

<details>
<summary>The same edge as rows of the tables</summary>

The rows join by their IDs: `cites.source` and `cites.target` are `nodes.id`; `nodes.code` is `laws.id`;
`decision_cites.target` is `nodes.id`; `decision_cites.decision_id` is `decisions.decision_id`. The cited Absatz's
texts are shortened here with "…"; the files hold them in full.

{{example_rows}}

</details>

| At a glance | |
|---|---|
| Documents | {{codes}}, as served by gesetze-im-internet.de on {{snapshot}} |
| Units, the nodes of the graph | {{nodes}}, of them {{n_Satz}} sentences |
| Citation edges | {{cites}}, {{cites_cross}} between laws; {{pct_below_paragraf}} % name a unit smaller than a whole § |
| Citation edges whose target matches their reference in law, § and every cited level | {{pct_ref_exact}} % |
| Text kept from the source | {{pct_q1_word_recall}} % of the words, none added |
| References found in the laws that are linked | {{pct_linked_refs}} %; the {{not_linked}} others are listed with their reason |
| Court decisions | {{court_decisions}} decisions, {{court_links}} citations linked to units: {{pct_court_linked}} % of the references found, {{pct_court_linked_law_named}} % of those that name a law |
| Official identifiers | {{laws_with_eli}} laws with an ELI, {{nodes_with_eid}} units with a LegalDocML.de eId |
| Build | one command, {{build_seconds}} s on one CPU core, byte-identical when repeated |

> **Research use only; not legal advice.** The texts are those of {{snapshot}}. Laws change; check the current
> official text on [gesetze-im-internet.de](https://www.gesetze-im-internet.de). The graph covers federal law only, not
> state or EU law, and holds only the references the legislator wrote out, so relations that lawyers and courts draw
> from the meaning of provisions are missing. No legal expert checked a sample: the quality is estimated against the
> sources in `VALIDATION.md`, not certified by lawyers.

## Quick start

```python
from datasets import load_dataset
cites = load_dataset("ibrahimssd11/gesetzgraph", "cites", split="train")   # one row per citation edge
nodes = load_dataset("ibrahimssd11/gesetzgraph", "nodes", split="train")   # one row per unit, with its text
```

Or with pandas, after downloading the files with `hf download ibrahimssd11/gesetzgraph --repo-type dataset --local-dir gg`:

```python
import pandas as pd
nodes = pd.read_parquet("gg/nodes.parquet")
cites = pd.read_parquet("gg/cites.parquet")
```

Or with the small loader from the [code repository](https://github.com/ibrahimssd/gesetzgraph), installed with `pip install .`:

```python
import gesetzgraph as gg
kg = gg.load("gg")
kg.lookup("§ 5 Abs. 1 Nr. 3 StGB")              # {'status': 'exact', 'node': 'STGB::§ 5::Abs 1::Satz 1::Nr 3', …}
kg.lookup("§ 433 Abs. 9 BGB")                   # {'status': 'partial', 'node': 'BGB::§ 433', 'missing': 'Abs 9'}
kg.node("BGB::§ 437::Abs 1::Satz 1")["text"]    # the sentence, with its list items
kg.cited_by("STGB::§ 86", within=True)          # every edge into § 86 StGB or a part of it
kg.court_citations("STVO2013::§ 2::Abs 3a")     # court decisions citing it
kg.closure("BGB::§ 437::Abs 1::Satz 1", hops=2) # units it cites directly or through one more citation
```

More examples are in the [quickstart notebook](https://github.com/ibrahimssd/gesetzgraph/blob/main/examples/quickstart.ipynb).

### Linked data: JSON-LD with the ELI ontology

`gesetzgraph.jsonld.gz` holds the graph as linked data, for SPARQL and for joining German law with other ELI data. A
law is an `eli:LegalResource` with `owl:sameAs` its official ELI; every unit is an `eli:LegalResourceSubdivision`
with `eli:is_part_of` its parent and `eli:cites` its citation targets:

```json
{"@id": "urn:gesetzgraph:1.0.0:STVO2013::%C2%A7%202::Abs%203a::Satz%201",
 "@type": "eli:LegalResourceSubdivision",
 "eli:id_local": "STVO2013::§ 2::Abs 3a::Satz 1",
 "eli:is_part_of": "urn:gesetzgraph:1.0.0:STVO2013::%C2%A7%202::Abs%203a",
 "eli:cites": ["urn:gesetzgraph:1.0.0:STVZO2012::%C2%A7%2036::Abs%204"]}
```

With Python's `rdflib`, which holds the whole graph in memory; loading takes about 2 minutes and 6 GB of RAM:

```python
import gzip, rdflib
g = rdflib.Graph()
with gzip.open("gg/gesetzgraph.jsonld.gz", "rt", encoding="utf-8") as f:
    g.parse(data=f.read(), format="json-ld")
q = """
PREFIX eli: <http://data.europa.eu/eli/ontology#>
SELECT ?source WHERE {
  ?s eli:cites ?t .
  ?t eli:id_local "STVZO2012::§ 36::Abs 4" .
  ?s eli:id_local ?source .
}"""
for row in g.query(q):
    print(row.source)          # every unit that cites StVZO § 36 Abs. 4, e.g. STVO2013::§ 2::Abs 3a::Satz 1
```

For regular use, load the file into a triple store such as Apache Jena Fuseki or GraphDB and run the same query there.

### Graph database: Neo4j

`neo4j/` holds the graph as import files for Neo4j. `nodes.csv` has every unit with its `id` and text, labelled by
its type, such as `Code`, `Paragraf`, `Absatz` or `Satz`. `contains.csv` has the tree edges, of type `CONTAINS`.
`cites.csv` has the citation edges, of type `CITES`, with `target_level`, `cross_code`, `cited_ref` and `rule`. Import
them into an empty database, which takes about 15 seconds:

```bash
neo4j-admin database import full neo4j --nodes=gg/neo4j/nodes.csv \
  --relationships=gg/neo4j/contains.csv --relationships=gg/neo4j/cites.csv
```

Then query with Cypher:

```cypher
// every unit that cites StVZO § 36 Abs. 4
MATCH (s)-[:CITES]->(t {id: "STVZO2012::§ 36::Abs 4"}) RETURN s.id;

// what the units of StVO § 2 cite, at any depth below the §
MATCH (:Paragraf {id: "STVO2013::§ 2"})-[:CONTAINS*]->(u)-[:CITES]->(t) RETURN u.id, t.id;
```

## What is in the dataset

| Config | File | Rows | One row is |
|---|---|---|---|
| `nodes` | `nodes.parquet` | {{nodes}} | a unit of a law: its ID, type, parent and texts |
| `cites` | `cites.parquet` | {{cites}} | a citation edge: from the unit that contains a reference to the unit it names |
| `laws` | `laws.parquet` | {{codes}} | a document: abbreviations, title, footnotes, ELI, sizes, citation counts |
| `footnotes` | `footnotes.parquet` | {{n_with_fussnoten}} | the editorial footnotes of a unit: where it applies or not, deviations by the Länder, first application |
| `decisions` | `decisions/decisions.parquet` | {{court_decisions}} | a court decision: court, date, file number, ECLI |
| `decision_cites` | `decisions/decision_cites.parquet` | {{court_links}} | a citation in a decision, linked to a unit |
| | `citation_spans.jsonl` | {{spans}} | a citation found in a text, with every reference it gave and what became of it: linked, or the reason it was not |
| | `decisions/decision_unlinked.jsonl.gz` | {{court_not_linked}} | a citation in a decision that was not linked, with the reason |
| | `gesetzgraph.jsonld.gz` | {{jsonld_resources}} | the core graph in JSON-LD with the ELI ontology; the court layer is not included |
| | `neo4j/` | | the core graph as `nodes.csv`, `contains.csv`, `cites.csv` for `neo4j-admin database import`; neither layer is included |
| | `nodes.jsonl.gz`, `cites.jsonl.gz` | | the same rows as the Parquet files, as JSON lines |
| | `VALIDATION.md`, `quality/` | | every quality check with its method and result; the result files |
| | `MANIFEST.json` | | version, counts and SHA-256 of every file |

All files together take {{release_gb}} GB.

## The graph

Each law is a tree of units, connected by `contains` edges:

    Code → Titel → Paragraf → Absatz → Satz → Nummer → Buchstabe → Unterbuchstabe
                   ├ Textabschnitt → Absatz → …   in documents without § or Art.
                   └ Anlage                       an annex, one unit with its whole text

| Unit `type` | In English | Count | Example ID |
|---|---|---|---|
| Code | a law or other document | {{n_Code}} | `STGB` |
| Titel | a heading of the law's outline, such as a Buch or Abschnitt | {{n_Titel}} | `BGB::Titel 010010` |
| Paragraf | a section, "§ 5", or an article, "Art. 3" | {{n_Paragraf}} | `STGB::§ 5`, `GG::Art 3` |
| Absatz | a numbered subsection, "(1)" | {{n_Absatz}} | `STGB::§ 5::Abs 1` |
| Satz | a sentence of an Absatz, with the lists it introduces | {{n_Satz}}, plus {{n_Satz_placeholder}} that only mark a repealed unit, such as "(weggefallen)" | `STGB::§ 5::Abs 1::Satz 1` |
| Nummer | a number: a numbered item, "1." | {{n_Nummer}} | `…::Satz 1::Nr 3` |
| Buchstabe | a letter: a lettered item, "a)" | {{n_Buchstabe}} | `…::Nr 3::Buchst a` |
| Unterbuchstabe | a sub-letter, "aa)" | {{n_Unterbuchstabe}} | `…::Buchst a::Doppelbuchst aa` |
| Textabschnitt | a section of a document without § or Art., such as a Bekanntmachung, Anordnung or Erlass: "I.", "1." or untitled text | {{n_Textabschnitt}} | `AARKZUSTANO::Textabschnitt I` |
| Anlage | an annex: "Anlage 2", "Anhang I", "Muster 3" | {{n_Anlage}} | `STVO2013::Anlage 2` |

**IDs** are readable paths: a unit's ID is its parent's ID plus one part, joined with `::`.
`STGB::§ 5::Abs 1::Satz 1::Nr 3` is Nummer 3 of Satz 1 of Absatz 1 of § 5 of the Criminal Code, the StGB. The first
part is the law's abbreviation in capitals without spaces or punctuation: `StVO 2013` becomes `STVO2013`, `SGB 5`
becomes `SGB5`, and a "§" in the abbreviation becomes "PAR". Titel units are not part of the IDs below them. An item
without a number gets its position, as in `Nr (1)`, and a number the law repeats gets a suffix, as in `Nr 4 (2)`;
{{n_suffix}} units have one. IDs follow the law's own numbering; they are not ELIs, which are described under
[Official identifiers](#official-identifiers-eli-and-eid).

**Texts.** `text` is the complete unit, list items included; for an Anlage, its whole body. `own_text` is the unit's
own words, without its children. For an Absatz or Satz it is the text without its list items; references are searched
there, so a reference inside an item is found once, in the item. For a Paragraf, Anlage, Textabschnitt or Titel it is
the heading line with printed label and title, such as "§ 5 Auslandstaten gegen inländische Rechtsgüter",
"Anlage 1 (zu § 2 Abs. 2)" or "Erster Abschnitt …". A Nummer or Buchstabe also has `schluss`, the words after its own
sub-list. The texts are those served on gesetze-im-internet.de on {{snapshot}}. A repealed unit keeps its place, with
only a repeal marker as its text, such as "(weggefallen)", "(aufgehoben)" or "-", so the numbering stays and citations
of it can be linked; the {{n_Satz_placeholder}} Sätze of repealed units are not counted as sentences.

<details>
<summary>All columns of <code>nodes</code>, <code>footnotes</code> and <code>laws</code></summary>

| `nodes` column | Meaning |
|---|---|
| `id`, `type`, `code`, `parent_id` | the unit's ID, its type, its law's ID, its parent's ID. A list item without a printed number gets its position in parentheses, as in `Nr (2)`; its text keeps a leading dash if it has one |
| `seq`, `depth` | reading order in the whole graph; depth in the tree |
| `text`, `own_text`, `schluss` | see "Texts" above |
| `eid` | the LegalDocML.de element ID from NeuRIS; see [Official identifiers](#official-identifiers-eli-and-eid) |

| `footnotes` column | Meaning |
|---|---|
| `node_id`, `code` | the unit below the law, and its law's ID |
| `fussnoten` | its editorial footnotes, one per line; the law's own footnotes are in `laws` |

| `laws` column | Meaning |
|---|---|
| `id`, `title` | the law's ID, which is the ID of its Code unit, and its full title |
| `jurabk`, `amtabk`, `kurztitel`, `url` | abbreviation, official abbreviation, short title and link to gesetze-im-internet.de, all from the official XML |
| `fussnoten` | the law's editorial footnotes, one per line |
| `eli_work`, `eli_expression`, `neuris_name` | the ELI and the law's name in NeuRIS; see [Official identifiers](#official-identifiers-eli-and-eid) |
| `paragrafen`, `textabschnitte`, `anlagen`, `nodes` | sizes |
| `cites_out`, `cites_in`, `cites_in_from_other_laws` | citation counts |

</details>

## Citation edges

A citation edge, or cross-reference, in `cites` goes from the unit that contains a reference to the unit it names; the
citing unit is a Satz, Nummer, Buchstabe, Unterbuchstabe or Anlage. A reference is linked only if the
[bundesrecht](https://github.com/harshildarji/bundesrecht) resolver, reading the same parsed texts, confirms its law and
its §, and only as deep as the reference is confirmed and names: "§ 13 MünzG" links to the §, even where the § has a
single Absatz. Where the resolver's view of a law differs from the tree, which is built from the same texts, the level
is taken from the tree and the edge says so in `rule`:

| `rule` | Edges | Meaning |
|---|---|---|
| `resolver` | {{rule_resolver}} | every level confirmed by the resolver |
| `satz_from_graph` | {{rule_satz_from_graph}} | the resolver numbers the sentences differently; the cited Satz is the tree's |
| `nummer_from_graph` | {{rule_nummer_from_graph}} | "Nr. 2a", which the resolver reads as "Nr. 2 Buchst. a" |
| `absatz_from_graph` | {{rule_absatz_from_graph}} | an Absatz the resolver keeps inside the one before it |
| `anlage_from_graph` | {{rule_anlage_from_graph}} | an annex such as "Anlage 2 StVO": the resolver confirms the law, the tree gives the annex |

<details>
<summary>All columns of <code>cites</code>, and the references that are not linked</summary>

| `cites` column | Meaning |
|---|---|
| `source`, `target` | the node IDs of the citing unit and the cited unit |
| `source_type`, `target_level` | the type of the citing unit and of the cited unit |
| `source_code`, `target_code`, `cross_code` | the two laws, and whether they differ |
| `cited_ref` | the reference to the cited unit, as read from the citing text and written in standard form: one provision, with the law as its abbreviation. A written-out law name is replaced by its abbreviation, and a reference without a law gets the citing law. "§ 12 Abs. 1 des Kreislaufwirtschaftsgesetzes" gives `§ 12 Abs. 1 KrWG`; `target` is the node it resolved to |
| `rule` | how it was resolved; see the table above |

`citation_spans.jsonl` has one row per citation found in a text. `node` is the citing unit and `field` the text the
citation was found in: `own_text`, `text` or `schluss`. `start` and `end` give its position, `text` the citation as
written, and `refs` holds one entry per single reference the citation gave; "§ 47 Abs. 1, § 52 Abs. 2 GKG" gives two.
Each entry has `cited_ref`, written as in `cites` and null when the named law is not known; `outcome`, either `linked`
or the reason it was not linked, such as `law_named_but_unknown`; and, if linked, `target`.

References that are not linked are in `citation_spans.jsonl` with their reason: {{not_linked}} single references. For
example, in {{nl_law_named_but_unknown}} the law is written out but not in the name index, in
{{nl_sub_reference_not_found}} the cited part does not exist, and in {{nl_not_found_by_bundesrecht}} the resolver cannot
resolve the law or the §.

</details>

## Court decisions

The citations in the {{court_decisions}} decisions of the [Open Legal Data](https://openlegaldata.io) dump of
2026-05-20 are found and resolved like the laws' own, after court spellings such as "Abs 2", "§ 91 I 1", "S. 2",
"BGB a.F." and "Bürgerliches Gesetzbuch (BGB)" are normalised. {{court_links}} citations are linked;
{{pct_court_below_paragraf}} % of them name a unit smaller than a whole §, such as an Absatz, Satz or Nummer, while
Open Legal Data links to the § only. Our finder and Open Legal Data's own citation markers agree on {{court_found_both}} links;
{{court_found_ours}} more are found only in the decisions' text, and {{court_found_open_legal_data}} only from Open Legal
Data's markers, which our resolver then resolves. Decisions are a separate layer, not units of the graph. **The
decision texts are not included**; `start` and `end` are positions in the text of the Open Legal Data dump, which
is on Hugging Face as [openlegaldata/court-decisions-germany](https://huggingface.co/datasets/openlegaldata/court-decisions-germany)
and can be downloaded after accepting its terms.

<details>
<summary>All columns of <code>decisions</code> and <code>decision_cites</code></summary>

| `decisions` column | Meaning |
|---|---|
| `decision_id`, `slug` | Open Legal Data's ID and slug of the decision |
| `ecli`, `court`, `court_slug` | the ECLI; the court's name and slug |
| `jurisdiction`, `level_of_appeal`, `state` | the court's branch, its level, and its federal state as Open Legal Data's numeric ID |
| `date`, `file_number`, `type` | the decision's date, its file number or Aktenzeichen, and its kind, such as "Urteil" or "Beschluss" |
| `n_citations`, `n_refs`, `n_linked` | `n_citations` counts the places where the decision cites a law; `n_refs` the single references they give, linked or not, so "§ 47 Abs. 1, § 52 Abs. 2 GKG" is one citation with two references; `n_linked` the references linked, which are the rows of `decision_cites`, while the others are in `decision_unlinked` |

| `decision_cites` column | Meaning |
|---|---|
| `decision_id`, `start`, `end`, `text` | the decision, the position of the citation in its text, the citation as written |
| `cited_ref`, `target`, `target_level`, `rule` | as for `cites`; `rule` says whether the resolver confirmed the level or it was taken from the tree |

Citations that are not linked are in `decision_unlinked.jsonl.gz` with their reason. The most common reason, for
{{court_no_law_named}} of them, is that no law is named: "§ 5 Abs. 2" alone, which a reader resolves from the context.
One row is one single reference: `decision_id`, `start`, `end` and `text` as in `decision_cites`, `outcome` with the
reason, and `cited_ref`. In `cited_ref` the law is `UNBEKANNT`, German for unknown, when the text names none, as in
`§ 5 Abs. 2 UNBEKANNT`; `cited_ref` is null when the named law is not known.

</details>

## Official identifiers: ELI and eId

GesetzGraph reuses the identifiers published by NeuRIS, the federal legal information portal at
[rechtsinformationen.bund.de](https://docs.rechtsinformationen.bund.de); it never makes up an ELI.

| Column | Where | Example | Count |
|---|---|---|---|
| `eli_work` | `laws` | `eli/bund/bgbl-1/2013/s367`, the StVO 2013 | {{laws_with_eli}} laws |
| `eli_expression` | `laws` | `eli/bund/bgbl-1/2013/s367/2024-12-11/1/deu`, the version NeuRIS serves | {{laws_with_eli}} laws |
| `eid` | `nodes` | `art-z2_abs-z3a`, § 2 Abs. 3a in that version | {{nodes_with_eid}} units |

- Laws are matched to NeuRIS by their abbreviation or title together with their date of enactment. Units are matched by
  their printed labels, such as "§ 2", "(3a)", "1." and "a)", never by computing an eId. A Satz has no eId in
  LegalDocML.de. NeuRIS's version can be newer or older than the snapshot.
- {{laws_without_eli}} laws have no ELI because NeuRIS has no match for them; among them are BGB, GG, StPO, ZPO, HGB,
  EStG, AO and SGB V. They receive {{pct_cross_into_no_eli}} % of the citations between laws and
  {{pct_court_into_no_eli}} % of the court links; until NeuRIS publishes their ELIs, GesetzGraph's IDs fill the gap.
- GesetzGraph holds official ELIs only. It does not make up the missing ones: only the publisher mints ELIs, and
  deriving them from the gazette reference, as in "BGBl I 2013, 367" → `eli/bund/bgbl-1/2013/s367`, works only in
  part, as V9 shows. Of the {{laws_without_eli}} laws, {{eli_missing_unconfirmed}} get one clear candidate, which only the
  publisher can confirm. {{eli_missing_shared}} would get the same ELI as another law, because several laws are
  published on one page: MünzG and DMBeendG are both at "BGBl I 1999, 2402". {{eli_missing_none}} get no clear candidate;
  BGB, StGB and HGB, for example, were published in the Reichsgesetzblatt. GesetzGraph follows NeuRIS: as NeuRIS adds
  laws, each new version takes up their ELIs and eIds, and GesetzGraph's IDs do not change.
- An ELI names a law or one of its elements; the links between them are GesetzGraph's.

`gesetzgraph.jsonld.gz` publishes the graph with version 1.4 of the
[ELI ontology](https://op.europa.eu/en/web/eu-vocabularies/eli). A law is an `eli:LegalResource` with `eli:id_local`,
`eli:title`, `eli:date_document`, `eli:published_in`, and `owl:sameAs` its ELI. Every other unit is an
`eli:LegalResourceSubdivision` with `eli:is_part_of` its parent, `eli:cites` its citation targets and `gg:eid` its eId,
where `gg:` stands for the namespace `urn:gesetzgraph:vocab:`. IRIs are `urn:gesetzgraph:{{version}}:` plus the node ID.

## Versions over time

This release is one snapshot: the texts of {{snapshot}}. A future release will add the history of the law, built with
the same code from QuantLaw's daily archive of gesetze-im-internet.de: a graph of 2019-06-10 and the graphs of the
versions since, showing when each unit changed and through which amending act. It will also add the dates and versions: each law's dates
and status notes for signing, promulgation, latest amendment and new promulgation; the version a reference or a court
citation names, such as "in der Fassung vom …" or "a.F."; whether a law was amended after a decision that cites it;
and the dates written in the texts, such as deadlines and entry into force.

## Coverage

| | Documents | In the graph |
|---|---|---|
| Laws with § or Art. units | {{codes_units}} | yes |
| Documents without § or Art., such as announcements and orders | {{codes_textabschnitt}} | yes, as Textabschnitt nodes |
| Annexes of these documents | {{n_Anlage}} annexes | yes, as Anlage units |
| Documents with sections but no units | {{codes_empty}} | no: {{cov_empty_no_text}} only formulas or a table of contents; {{cov_empty_recoverable}} have § or Art. text whose numbers the official XML codes as headings, which our converter skips; a future release will add them |
| Documents without any section, mostly treaties | {{codes_no_sections}} | no: {{cov_title_only}} have only a title or formulas; {{cov_nosec_recoverable}} have § or Art. text whose numbers the official XML codes as headings, which our converter skips; a future release will add them |

## Quality

There is no new annotation: the labels are the legislator's own references, and the checks measure whether they
were resolved faithfully, each part against a source built independently and for its own purpose; agreement with such
a source is evidence, not proof. V1–V9 are the checks reported in the
GesetzGraph paper; `VALIDATION.md` lists them with 5 further checks, V10–V14, each with its method, script and
result; the result files are in `quality/`. The table gives the results; the questions and methods are in
`VALIDATION.md`.

| Check | Result |
|---|---|
| **Text and units** | |
| V1 official XML | The graph and the official XML agree, with a recall of {{pct_q2_recall}} % and a precision of {{pct_q2_precision}} % over the words. |
| V2 sentence ends | Our sentence boundaries agree with those NeuRIS marks at an F1 of {{pct_q4_satz_f1}} %; in {{pct_q4_absatz_exact}} % of the Absätze, every sentence matches. |
| V3 PaDaS | {{pct_q11_padas}} % of the units named by the {{q11_padas_evaluated}} PaDaS references to federal law exist in the graph. |
| V4 second parser | Our parser and bundesrecht's read {{pct_q9_units_identical}} % of the {{q9_units}} §§ identically. |
| **Citation edges** | |
| V5 edges | {{pct_ref_exact}} % of the edges reach exactly the unit their reference names; this check is internal. |
| V6 references within a law | GesetzGraph finds {{pct_old_recall}} % of Open Legal Data's links within a law that the citing text supports. |
| V7 LLM judges | Both LLM judges find {{pct_judge_low}} % of the sampled edges correct, at least one {{pct_judge_high}} %; supporting evidence only. |
| **Layers** | |
| V8 court → law | GesetzGraph finds {{pct_q15_recall}} % of Open Legal Data's links from decisions to a §, at least {{pct_q15_min_jurisdiction}} % in every jurisdiction. |
| V9 ELIs | Of the {{laws_without_eli}} missing ELIs, only {{eli_missing_unconfirmed}} can be derived with one clear candidate; {{eli_missing_shared}} would duplicate another law's ELI, and {{eli_missing_none}} have no candidate. |

**Known limits**

- **No new annotation.** Each reference source was made for its own purpose, so agreement with them is evidence, not
  proof: Open Legal Data extracts links for case law, and in V6, for {{pct_old_unsupported_own_text}} % of its
  pairs the cited number does not occur in the citing provision's own text; NeuRIS, in its test phase,
  serves other versions than the snapshot and does not yet hold the large codes; and PaDaS, the annotated references,
  holds {{q11_padas_evaluated}} to federal law. The LLM judges are supporting evidence only.
- **Federal law only.** State and EU law are out of scope, and so are the documents of the official XML without a §
  or article our converter reads (see [Coverage](#coverage)).
- **No link is inferred.** References whose law, § or lower unit cannot be found stay unlinked: written-out law names not in the name
  index, EU law, treaties and state law, and forms the finder does not read, such as a bare "Buchstabe a". The exception
  is {{shallow_links}} edges, which point to a larger unit than the reference names. A Satz that our sentence split
  does not have, mostly because the two splits count differently, links to its Absatz. A Nummer cited without its
  Absatz links to the §. In about half of these, the § has no Nummer with that number, and the reference belongs to
  another law named later in the sentence or to an older version, so the edge is wrong. Each edge keeps the full
  reference in `cited_ref`; compare it with `target_level` to find them. V5 counts these edges as linked less deep
  than cited.
- **Annexes** are one unit each, tables read row by row. Own-law § references in annex texts are less reliable than in
  §§; filter `source_type = "Anlage"` in `cites` where precision matters.
- **Sentences** are split automatically; V2 checks them.
- **One snapshot of the text.** A reference to an earlier version, such as "in der am … geltenden Fassung" or "a.F."
  in a decision, is linked to the snapshot's text; the version it names comes with a future release. A part that was
  repealed or renumbered since the citing text was written is not linked and gets the reason `sub_reference_not_found`.
  This is why newer texts link somewhat fewer court citations and PaDaS references in V3, for example after the asylum
  reform of July 2026 in the AsylG.

## What the graph shows

Most references stay within their own law: {{pct_within_unit}} % point within the citing § and {{pct_same_law}} % to
another § of the same law; only {{pct_cross_law}} % cite another law. Yet these few links join most of federal law into
one network: from {{pct_closure_core}} % of 2,000 sampled §§ that cite another §, following the references step by step
reaches more than 500 other laws. The §§ that laws cite most are not those that courts cite most: the citation counts
of a § from laws and from courts are weakly correlated (Spearman's ρ = {{court_spearman}}), and
{{pct_never_cited_by_courts}} % of the §§ are never cited in a court decision. Laws tend to cite definitions, such as
§ 1 KWG, while courts most often cite rules of procedure and costs, such as § 154 VwGO. `VALIDATION.md` gives the
method; `graph_statistics.json` in `quality/` the full results.

## Intended uses

- Retrieving the exact unit a reference names.
- Checking that a cited provision exists, for example the citations in a generated answer; accept only `exact` lookups.
- Impact analysis: following the edges backwards, from a unit to the units and court decisions that cite it, for
  example those an amendment may affect.
- Network studies of German law and of how courts use it.
- Training and evaluating models that need the structure of statutes: each edge pairs a reference string with the unit
  it names, a label given by the legislator, not by annotators.

Intended for research only; not a source of current law, not legal advice, and not a replacement for a court's or a
lawyer's reading of how provisions relate.

## Related datasets

Legal NLP datasets are tasks, each an input with its label, or text corpora; none represents statutes as linked units.
GesetzGraph has no task labels: it supplies the statute units, down to the sentence and the item, and the resolved
citations that the gold of such datasets refers to. Checked against each dataset's paper or card on 2026-11-25.

<details>
<summary>23 related datasets and how GesetzGraph differs from each</summary>

| Dataset | Published at | Language | What it contains | How GesetzGraph differs |
|---|---|---|---|---|
| **Task suites and corpora** | | | | |
| [LexGLUE](https://huggingface.co/datasets/coastalcph/lex_glue) | ACL 2022 | English | 7 classification and QA tasks on ECtHR and US Supreme Court cases, EU laws, contracts and terms of service | labelled English tasks on whole documents; GesetzGraph is German statute structure with resolved citations |
| [LegalBench](https://huggingface.co/datasets/nguha/legalbench) | NeurIPS 2023 | English | 162 legal-reasoning tasks for LLMs, built with legal professionals | prompts with answers; GesetzGraph gives the statute units an answer can be grounded in and checked against |
| [LEXTREME](https://huggingface.co/datasets/joelniklaus/lextreme) | Findings of EMNLP 2023 | 24 languages | 11 legal NLP datasets as one benchmark | labelled tasks; GesetzGraph is German statute structure, without labels |
| [LegalGLUE](https://huggingface.co/datasets/jfrenz/legalglue) | dataset card | 23 languages | 4 existing datasets: German LER, LeNER-Br, Swiss Judgment Prediction, MultiEURLEX | entity and classification labels; GesetzGraph is the statute law itself as a graph |
| [FairLex](https://github.com/coastalcph/fairlex) | ACL 2022 | EN, DE, FR, IT, ZH | 4 datasets for the fairness of fine-tuned models across 5 attributes | fairness evaluation; GesetzGraph is statute structure, not a labelled benchmark |
| [MultiLegalPile](https://huggingface.co/datasets/joelniklaus/Multi_Legal_Pile) | ACL 2024 | 24 languages | 689 GB of legal text from 17 jurisdictions for pre-training | flat text; GesetzGraph keeps the structure and the citations of one jurisdiction's statutes |
| [LEXam](https://lexam-benchmark.github.io) | ICLR 2026 | English, German | 7,537 questions from 340 law exams of the University of Zurich on Swiss, EU and international law, with reference answers | reasoning benchmark on Swiss law; GesetzGraph is German federal statute structure |
| [MultiEURLEX](https://huggingface.co/datasets/coastalcph/multi_eurlex) | EMNLP 2021 | 23 EU languages | 65k EU laws labelled with EUROVOC topics | topic labels for whole EU laws; GesetzGraph is German federal law with its provisions and citations |
| **Task-specific datasets** | | | | |
| [CUAD](https://github.com/TheAtticusProject/cuad) | NeurIPS 2021 | English | over 13,000 expert annotations of contract clauses to review | contracts; GesetzGraph is public statutes with resolved citations |
| [LEDGAR](https://aclanthology.org/2020.lrec-1.155/) | LREC 2020 | English | almost 100,000 provisions of contracts from SEC filings, with over 12,000 labels | classification of contract provisions; GesetzGraph is statute law as a graph |
| [LexSumm / LexT5](https://arxiv.org/abs/2410.09527) | NLLP 2024 | English | 8 legal summarisation datasets from the US, UK, EU and India, and a sequence-to-sequence model | summaries; GesetzGraph is the source structure of statutes |
| [BriefMe](https://arxiv.org/abs/2506.06619) | Findings of ACL 2025 | English | legal briefs: argument summarisation, argument completion and case retrieval | brief writing over case law; GesetzGraph is a statute graph |
| **German datasets** | | | | |
| [GerDaLIR](https://github.com/lavis-nlp/GerDaLIR) | NLLP 2021 | German | 123k queries, each with at least one relevant decision among 131k from Open Legal Data | precedent retrieval; GesetzGraph links decisions to the statute units they cite |
| [German Legal Sentences](https://huggingface.co/datasets/lavis-nlp/german_legal_sentences) | dataset card | German | sentences of Open Legal Data decisions, weakly labelled for sentence matching; their citations normalised to strings such as "§ 211 Abs. 1 StGB" | GesetzGraph resolves such citations to the statute unit and its text, not to a normalised string |
| [German Legal Reference Annotations](https://huggingface.co/datasets/PaDaS-Lab/legal-reference-annotations) | ICAIL 2023 | German | 2,944 references annotated by law experts, 21 properties each | a test set of references, used here as one in V3: {{pct_q11_padas}} % of the units they name exist in GesetzGraph |
| [German LER](https://huggingface.co/datasets/elenanereiss/german-ler) | LREC 2020 | German | about 67,000 sentences of federal court decisions with 54,000 entities in 19 classes, among them law and ordinance | entity spans in decisions; GesetzGraph resolves the references of decisions to statute units |
| [C-DBR](https://doi.org/10.5281/zenodo.3832111) | Zenodo, since 2020 | German | the federal laws of gesetze-im-internet.de about every 3 months since 2020, under CC0: one CSV row per single provision, the official XML, and per law a containment tree of its table of contents, with headings only and without the provisions | a table-of-contents tree per law, without links; GesetzGraph's tree goes down to the sentence and item, and its citation edges link provisions within and across laws and to court decisions |
| [bundesrecht](https://huggingface.co/datasets/harshildarji/bundesrecht) | 2026 | German | 6,873 federal laws parsed down to the Unterbuchstabe, collected on 01.05.2026; with a library that resolves a given citation string | GesetzGraph parses the official XML itself into the same records, and V4 compares the two parses; it uses the library to resolve references, and adds the sentence level, the citations found in the text and resolved to nodes, the references it cannot resolve with their reasons, and the linked layers of court decisions and of ELI and eId identifiers |
| [harshildarji/openlegaldata](https://huggingface.co/datasets/harshildarji/openlegaldata) | JURIX 2025 | German | 423,941 decisions of the Open Legal Data dump of 2026-05-20, split into Tenor, Tatbestand and Entscheidungsgründe, with law and case references separated | GesetzGraph's court layer resolves the law citations of decisions from the same dump to statute units |
| [GerLayQA](https://aclanthology.org/2024.eacl-long.122/) | EACL 2024 | German | 21k laymen's questions with lawyers' answers grounded in law-book paragraphs | gold at the level of the §; GesetzGraph resolves citations below it, to Absatz, Satz and Nummer |
| [GerLeRB](https://dl.gi.de/handle/20.500.12116/47929) | RVI 2025 | German | 367 questions, each with at least one relevant paragraph among 90,798 statutory paragraphs | retrieval with § gold; GesetzGraph adds the units below the § and the citations between them |
| [BenGER](https://aclanthology.org/2026.findings-emnlp.1266/) | Findings of EMNLP 2026 | German | 596 exam-style case tasks and 531 short doctrinal tasks on subsumption | a reasoning benchmark; GesetzGraph is the statute structure such answers rest on |
| [Temporal statutory QA](https://github.com/TUMLegalTech/temporal_bias) | ICAIL 2026, Prior et al., [arXiv 2605.23497](https://arxiv.org/abs/2605.23497) | German | 312 expert-validated, time-sensitive questions on BGB, StPO, AO, EStG, BauGB and HGB | GesetzGraph 1.0 is one snapshot; the next release adds the history of every unit since 2019 |

</details>

## Sources and licence

| Source | Used for | Licence |
|---|---|---|
| official XML of [gesetze-im-internet.de](https://www.gesetze-im-internet.de), fetched {{snapshot}} | the texts of the graph | official works under § 5 UrhG |
| [bundesrecht](https://github.com/harshildarji/bundesrecht) library, version 0.1.4 | resolving the references, over the parsed texts | MIT |
| [bundesrecht corpus](https://huggingface.co/datasets/harshildarji/bundesrecht) of 2026-05-01 | only as the reference of V4; not in the release | ODbL 1.0 |
| [NeuRIS](https://docs.rechtsinformationen.bund.de) | the identifier layer: ELIs and eIds only, no texts | |
| [Open Legal Data](https://openlegaldata.io) court decisions, dump of 2026-05-20 | the court layer: metadata and each citation's string and position, without decision texts | court decisions are official works under § 5 UrhG; the dump is gated on Hugging Face |
| Open Legal Data citation graph and laws, dump of 2026-05-20 | only as references of V6 and V8; not in the release | ODbL 1.0 |

GesetzGraph is a derived database, released under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The code that builds it is licensed under
Apache-2.0 and is on [GitHub](https://github.com/ibrahimssd/gesetzgraph).

## Versions

| Version | Date | Changes |
|---|---|---|
| {{version}} | {{export_date}} | first release |

Each new version is built with one command from a fresh download of the official XML and checked by automated tests;
each is a tagged revision of this dataset with its own DOI. The core graph and the two layers are built by separate
commands: the core needs only the official XML, and a new release of NeuRIS or Open Legal Data updates only its layer.
When NeuRIS adds the ELIs of the large codes, such as BGB, StGB and ZPO, only the identifier layer changes, and the node
IDs stay the same. A future release will add the history of the law (see [Versions over time](#versions-over-time)).
Under the ODbL, anyone may mirror a release; issues are tracked on
[GitHub](https://github.com/ibrahimssd/gesetzgraph/issues).

## Citation

```bibtex
@misc{gesetzgraph,
  title  = {A Sentence-Level Citation Graph of the {German} Federal Law},
  author = {Siddig, Ibrahim and Tugeev, Sviatoslav and Georges, Munir},
  year   = {2026},
  doi    = {10.57967/hf/12457},
  url    = {https://doi.org/10.57967/hf/12457},
  note   = {Version {{version}}}
}
```
