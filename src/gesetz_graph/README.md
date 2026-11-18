# gesetz_graph – statute knowledge graph from the bundesrecht corpus

Builds a knowledge graph of German federal laws from the **bundesrecht corpus** (the HF dataset
`harshildarji/bundesrecht`, split into one file per law in `data/codes/complete/`), not from HTML. The corpus
already holds each law's structure; this package copies it into a graph, adds the **Satz** level, and links the
citations in the text, with the **bundesrecht** library (0.1.4) resolving them.

## Quick start

```bash
# from anywhere (sources ../env.sh itself)
bundesrecht-kg/src/build_graph.sh                 # default codes: StVO and BGB -> data/kg
bundesrecht-kg/src/build_graph.sh StVO BGB        # these codes (abbreviation, graph id or slug)
bundesrecht-kg/src/build_graph.sh --all           # every code with § / Art. units (4,740 laws)
bundesrecht-kg/src/build_graph.sh --all 100       # the first 100
bundesrecht-kg/src/build_graph.sh StVO BGB --out bundesrecht-kg/data/stvo-bgb-kg   # own output folder

python bundesrecht-kg/tests/test_kg.py                # 30 tests (~13 s, offline); or: python -m pytest -q bundesrecht-kg/tests

bundesrecht-kg/explorer/serve.sh start               # browse the built graph in a web browser (port 8050)
```

Needs `data/law_codes.json` (from `src/preprocess/extract_law_codes.py`) and `data/codes/complete/` (from
`src/preprocess/filter_codes.py`). The default build (StVO and BGB) takes about 7 s; 20 large codes take about 15 s.

**Full build** (`--all`, all 4,740 laws) takes about 3 minutes (2 min 38 s on 2026-11-06). To run it in the
background, so it keeps running when the terminal or VS Code is closed:

```bash
mkdir -p bundesrecht-kg/data/logs
nohup setsid bundesrecht-kg/src/build_graph.sh --all > bundesrecht-kg/data/logs/build_graph_all_console.log 2>&1 < /dev/null &
tail -f bundesrecht-kg/data/logs/build_graph_all_console.log     # progress: "[715/4740] …", then "citations: 4700/4740 …"
```

The console log also catches a crash outside the per-law error handling.

```python
import pickle
g = pickle.load(open("bundesrecht-kg/data/kg/codes_graph.pkl", "rb"))   # networkx.DiGraph
g.nodes["STGB::§ 5::Abs 1::Satz 1::Nr 3::Buchst a"]["text"]
[t for _, t, d in g.out_edges("STGB::§ 5::Abs 1::Satz 1::Nr 3::Buchst a", data=True) if d["relation"] == "cites"]
# -> ['STGB::§ 86::Abs 1', 'STGB::§ 86::Abs 2']
```

## Files

| File | What it does |
|---|---|
| `build_graph.py` | Command line and the two phases of a build: the trees of all codes, then their citations (with the checks) |
| `tree.py` | One corpus record → nodes + `contains` edges, including the Satz level |
| `legal_text_segmenter.py` | The sentence splitter `tree.py` uses (copied from aimotion-parser; the changes are listed in its header) |
| `citations.py` | Finds the citations in the texts, has bundesrecht resolve them, adds the `cites` edges |
| `citation_tagger.py` | The regex for a § citation in running text (copied from aimotion-parser; changes listed in its header) |
| `output.py` | Writes the graph (pkl + readable JSON), the structure file, the report and the citation spans |

The web app for browsing the graph is in its own folder, [`bundesrecht-kg/explorer/`](../../explorer/README.md).
It reads `codes_graph.pkl` and `citation_spans.jsonl` from `data/kg/`.

The inputs come from `src/preprocess/`: `filter_codes.py` (one file per law), `extract_law_codes.py`
(`data/law_codes.json`), `validate_dataset.py` (checks the dataset) and `demo_citation_parse_normalise.py` (what
bundesrecht does on its own).

## Schema

Only two relations: `contains` (the hierarchy, a tree) and `cites` (citations). The tree is strictly

    Root → Code → Titel → Paragraf → Absatz → Satz → Nummer → Buchstabe → Unterbuchstabe

| Node type | ID (parts joined with `::`) | Parent | Nodes in the full build |
|---|---|---|---|
| Root | `Root` | – | 1 |
| Code | `STVO2013` (the law's graph ID, see below) | Root | 4,740 |
| Titel | `BGB::Titel 010010` | Code or Titel | 14,077 |
| Paragraf | `BGB::§ 433`, `GG::Art 3`, `BINSCHSTRO2012::§ 1.02` | Titel (or Code if the law has no Titel) | 94,204 |
| Absatz | `BGB::§ 433::Abs 1` | Paragraf | 246,157 |
| Satz | `…::Abs 1::Satz 2` | Absatz | 437,901 |
| Nummer | `…::Abs 4::Satz 1::Nr 2` | Satz | 198,331 |
| Buchstabe | `…::Satz 1::Nr 2::Buchst a`, or `…::Satz 1::Buchst a` for a lettered list | Nummer, or Satz | 46,459 |
| Unterbuchstabe | `…::Buchst a::Doppelbuchst aa` | Buchstabe | 3,546 |

The ID of a node is its parent's ID plus one part, so it tells where the node sits: `BGB::§ 31a::Abs 1::Satz 3` is
Satz 3 of Absatz 1 of § 31a BGB. Titel nodes are the exception: they are not part of the IDs below them (a § keeps
`BGB::§ 433` wherever the Titel structure puts it). When the same ID would occur twice (a corpus that repeats an
"(4)"), the second one gets a suffix: `… Abs 4 (2)`.

### Attributes of each node type

Every node has **`type`** (the node type) and, except Root, **`code`** (the ID of the Code it belongs to:
`"BGB"`). Empty values are left out of `codes_graph.json`, so a node there may show fewer attributes than listed.

**Root** – `label`: "Bundesrecht statute graph".

**Code** – one law.

| Attribute | Meaning | Example |
|---|---|---|
| `jurabk` | the law's abbreviation in the corpus (and in bundesrecht) | `"StVO 2013"` |
| `label` | the long title (`langtitel`), else the abbreviation | `"Straßenverkehrs-Ordnung"` |
| `url` | the full-text page on gesetze-im-internet.de | `"https://www.gesetze-im-internet.de/stvo_2013/…"` |

The node ID is the graph ID from `law_codes.json`: the abbreviation in capitals without spaces or punctuation, "§"
written as "PAR" (`StVO 2013` → `STVO2013`, `SGB 5` → `SGB5`).

**Titel** – one heading of the law's outline (Buch, Teil, Kapitel, Abschnitt, Titel, …), from the corpus
`gliederung`. The ID ends in the corpus `gliederungskennzahl` (`Titel 010010` = the 1st Abschnitt of the 1st Buch).

| Attribute | Meaning | Example |
|---|---|---|
| `label` | the heading: its designation and title | `"Abschnitt 1 Personen"` |
| `level` | the first word of the designation: usually the kind of heading (Abschnitt 4,990, Unterabschnitt 1,501, Teil, Kapitel, Buch, Titel, …); for headings like "Erster Abschnitt" it is the ordinal word ("Erster") | `"Abschnitt"` |

**Paragraf** – one § or Art. (the units of the schema; Anlagen and other sections are skipped).

| Attribute | Meaning | Example |
|---|---|---|
| `label` | "§ N" or "Art N", as in the ID | `"§ 2"`, `"Art 3"`, `"§ 1.02"` |
| `titel` | the heading of the § ("(weggefallen)" for many repealed ones) | `"Straßenbenutzung durch Fahrzeuge"` |
| `repealed` | True if the corpus has no text for the § (1,460 in the full build); such a § has no children | `False` |

**Absatz** – one "(n)" of a §. A § without any "(n)" gets one Absatz per corpus block.

| Attribute | Meaning | Example |
|---|---|---|
| `number` | the Absatz number, as in the ID | `"3a"` |
| `numbered` | True if the text starts with "(n)"; False for the blocks of a § without numbers (34,670), which are not cited by number | `True` |
| `text` | the corpus text of the Absatz before its lists, with its "(n)"; the full text is in its Sätze | `"(3a) Der Führer eines Kraftfahrzeuges darf …"` |

**Satz** – one sentence of an Absatz (derived: the corpus has no Sätze), see "How the tree is built".

| Attribute | Meaning | Example (StVO § 2 Abs. 3a Satz 2) |
|---|---|---|
| `number` | the Satz number, counted across the whole Absatz as laws cite it, or the number the law prints (EStG "1 Ist … 2 Die …") | `"2"` |
| `text` | the complete sentence, **with** the text of its list items | `"Satz 1 gilt nicht für 1. Nutzfahrzeuge … 6. … verfügbar sind."` |
| `own_text` | only the Satz's own words, **without** its list items; citations are searched here, so a citation in a Nummer is not found twice. Equal to `text` if the Satz has no list (in 49,206 Sätze it differs) | `"Satz 1 gilt nicht für"` |

**Nummer** – one item "1." of a list, under the Satz that introduces the list.

| Attribute | Meaning | Example |
|---|---|---|
| `number` | the item's number; a range for joined items ("7 bis 8", 17 such); a position "(1)" for items without a number (904) | `"2"`, `"7 bis 8"`, `"(1)"` |
| `text` | the item's own text, with its "N." | `"1. die Durchführung und Finanzierung von Forschungsprojekten;"` |
| `marker` | how the item is marked in the corpus: `number` ("1."), `dash` ("–", 377), `none` (no marker, 527) | `"number"` |
| `schluss` | the text after the item's own list of Buchstaben, if any (1,889 Nummern); it is part of the Nummer's wording, so its citations start from the Nummer | `"innerhalb der letzten fünf Jahre vor Anzeige …"` |

**Buchstabe** – one item "a)" of a list under a Nummer, or of a lettered list directly under a Satz.

| Attribute | Meaning | Example |
|---|---|---|
| `number` | the letter; a position "(1)" if the item has none (54) | `"a"` |
| `text` | the item's own text, with its "a)" | `"a) einer Apotheke nach Nummer 1,"` |
| `schluss` | the text after the item's own list of Unterbuchstaben, if any (145); its citations start from the Buchstabe | |

**Unterbuchstabe** – one item "aa)" under a Buchstabe (in the law: a "Doppelbuchstabe").

| Attribute | Meaning | Example |
|---|---|---|
| `number` | the doubled letter; a position "(1)" if the item has none | `"aa"` |
| `text` | the item's own text, with its "aa)" | `"aa) Anlagen nach den Nummern 1 bis 7 …"` |

### Attributes of the edges

`contains` edges (parent → child, 1,045,415 in the full build) have only `relation = "contains"`; they form the
tree, in the order of the law. `cites` edges (text node → cited node, 413,314) have:

| Attribute | Meaning | Example |
|---|---|---|
| `relation` | `"cites"` | |
| `target_level` | the node type of the target | `"Absatz"` |
| `cross_code` | True if the target is in another law | `False` |
| `ref` | bundesrecht's canonical string of the reference | `"§ 86 Abs. 1 StGB"` |
| `bundesrecht_note` | bundesrecht's resolution note, word for word; usually empty | `"Satz 3 not found in § 31a Abs. 1 - resolved to Abs. 1"` |
| `absatz_from_graph`, `satz_from_graph`, `nummer_from_graph` | True if that level was taken from the graph because bundesrecht could not resolve it (step 5 below) | `False` |

Only the text nodes – Satz, Nummer, Buchstabe, Unterbuchstabe – cite. A target can be any node from Paragraf down.

## How the tree is built

- **Paragraf** = `§` and `Art.` sections. Anlagen, Eingangs-/Schlussformel and untitled texts are skipped. Dotted
  numbers stay whole ("§ 1.01" in BinSchStrO 2012), so every § has its own ID.
- **Titel** comes from the corpus `gliederung`. Laws without it have their Paragrafen directly under the Code.
- **Absatz**: "(4) …" → `Abs 4`. In a § without any "(n)", blocks become `Abs 1, 2, …` with `numbered=False`.
  A block without "(n)" inside a numbered §, or an empty block that only carries a list, continues the Absatz before it.
  A text after a list that starts with "(n)" is an Absatz of its own: the corpus sometimes stores it as a closing text
  (`listenende`, level `absatz`) of the Absatz before (SGB 5 § 342 Abs. 2a–2c after the list of Abs. 2); the list
  after it hangs under it.
- **Satz** (not in the corpus, derived) – the whole content of the Absatz (lead text + list items + closing texts)
  is aggregated and sliced into sentences:
  - text is split with the copied segmenter (`legal_text_segmenter.py`), or on explicit Satz numbers where the law
    prints them (EStG, KStG, … "1 Ist … 2 Die …");
  - a sentence may start with "§" ("… grober Fahrlässigkeit. § 31a Absatz 1 Satz 3 ist entsprechend anzuwenden.")
    and may end after a cited number ("… gemäß § 492 Absatz 6. Enthält …", "… Nummer 1 und 2. § 114a …");
    other numbers with a period ("am 1. Januar", "die 2. Kammer") do not end a sentence, nor do abbreviations
    ("z. B.", "Abs.", and two-letter ones like "e. V.", "v. H.");
  - **a list belongs to the sentence that introduces it and never ends a sentence**; a text piece without a
    sentence end ("Satz 1 gilt nicht für", "… sind:") keeps the Satz open for the list that follows;
  - text after a list that starts in lower case continues that Satz ("… die Räder 1. … 2. … mit Reifen ausgerüstet sind.");
  - an Absatz that starts directly with a list starts its Satz with the list (no empty node);
  - numbered across the whole Absatz (as laws cite it); `text` is the complete sentence with its items.
- Examples: StVO § 2 Abs. 3a → Satz 1 "Der Führer … genügen.", Satz 2 "Satz 1 gilt nicht für 1. … 6. … verfügbar
  sind." (Nr 1–6), Satz 3 "Kraftfahrzeuge … die Räder 1. … 2. … mit Reifen … genügen.", Satz 4 "Soweit … 1. … 2. …
  a) … b) …", Satz 5 "Wer ein …". StVO § 12 Abs. 1 "Das Halten ist unzulässig 1. … 5. …" is one Satz.
- **Nummer** hangs under its **Satz** (`…::Abs 3a::Satz 2::Nr 1`). A citation without a Satz ("Abs. 4 Nr. 2") is
  resolved to the first Satz of the Absatz that has that Nummer, as bundesrecht does.
- **Lettered lists** that the corpus stores as Nummern become Buchstaben under the Satz; their "aa)" items become
  Unterbuchstaben (FlErwV § 12: `…::Buchst a::Doppelbuchst aa`).

## How bundesrecht and our code work together

bundesrecht is a library for references to German federal law: it reads a citation string, splits it into single
references and looks them up in the corpus. It cannot find citations in running text, it knows nothing about our
node IDs, and its corpus has no Satz level of its own. So the work is shared.

### What bundesrecht does (version 0.1.4)

| bundesrecht | What it does | Where we use it |
|---|---|---|
| `Bundesrecht(local_path=…)` | loads the corpus `data/hf/bundesrecht/gesetze.jsonl`, offline | `build_graph.build()` |
| `normalise(text)` | one citation string → single canonical references: splits lists and ranges, reads "i. V. m.", "f.", "S." (= Satz). `"§ 86 Absatz 1 und 2 StGB"` → `["§ 86 Abs. 1 StGB", "§ 86 Abs. 2 StGB"]` | step 3, `citations._canonical_references()` |
| `query_canonical(ref)` | looks one canonical reference up: is the law there, the §, the Absatz, …? The answer has `law_data` (the law), `section` and `absatz_data` (the corpus records), `resolved_depth` (how deep it got: section, absatz, satz, nummer, buchstabe, unterbuchstabe), `resolved_para.sub_refs` (the numbers it parsed) and `resolution_note` (why it stopped higher up, e.g. "Satz 3 not found in § 31a Abs. 1 - resolved to Abs. 1") | steps 4–5, `citations._link_reference()`, `target_node()` |
| `get_law(jurabk)`, `LawData.get_absatz()`, `LawData.get_satz()` | a law, an Absatz, bundesrecht's own n-th Satz | `build_graph.satz_cross_check()`, for the report only |
| `parse_reference()`, `query()` | not used by the build | shown in `src/preprocess/demo_citation_parse_normalise.py` |

### What our code does, and why

| Our code | Why bundesrecht cannot do it | Where |
|---|---|---|
| The tree, with the **Satz** level | the corpus has no Sätze, and bundesrecht's own splitter merges sentences ("… Fahrlässigkeit. Satz 1 gilt …" is one sentence for it) | `tree.py`, `legal_text_segmenter.py` |
| **Find** the citations in running text | bundesrecht has no finder; it needs a citation string | `find_citations()`, `citation_tagger._CITE_GROUP` |
| **Attribute the law**: the law named after the §, a law written out in full, or the text's own law | a bare "§ 86" names no law, "Absatz 2" names no § | `find_citations()`, `law_after()`, `law_name_index()` |
| **Split lists** before `normalise()` | it garbles longer lists: "§ 21 Absatz 1 Satz 1 oder 4, Absatz 1a Satz 1" → "§ 21 Abs. 1 Satz 1 1a Satz 1" | `with_law()`, `split_repeated_levels()` |
| **Rewrite words** `normalise()` does not read | inflected forms ("des Absatzes 3" stays unparsed, "Nummern 1 bis 3" becomes "Nr. n bis 3"), "sowie", "Doppelbuchstabe aa" (it reads only "Buchst. b aa") | `_bundesrecht_form()`, `SOWIE_RE` |
| **Skip** §§ numbered with a dot | bundesrecht reads "§§ 1.10, 1.11" as "§ 1" | `DOTTED_PARAGRAF_RE` |
| **Map** each answer to a node of the graph | the node IDs are ours, and in three known places bundesrecht's view of a law differs from the corpus: three "from the graph" rules | `target_node()` |

### The steps for one citation

1. **Find** (our code). Every Satz (its `own_text`, so list items are not read twice), Nummer, Buchstabe and
   Unterbuchstabe text (for a Nummer or Buchstabe together with its `schluss`, the text after its own sub-list) is read in five passes: a § group followed by its law ("§ 433 Abs. 1 BGB", "§ 36 Absatz 4 der
   Straßenverkehrs-Zulassungs-Ordnung"); an Art. group followed by its law ("Art. 3 Abs. 1 GG"); a § group of the
   text's own law; "Artikel 3" of the own law (only in laws organised in Art., like GG); and Absatz / Satz / Nummer /
   Doppelbuchstabe without a § ("Satz 1 gilt nicht für"), which get the text's own § and Absatz (a Doppelbuchstabe
   alone gets the text's own Buchstabe). Inflected forms are read too ("des Absatzes 3 Satz 4", "den Sätzen 1 und 2").
   **Lists:** an item that repeats a level word of its § group stays with that §: "§ 281 Absatz 1 Satz 3 und
   Absatz 4" is § 281 Abs. 1 Satz 3 and § 281 Abs. 4. "und" joins separate items, so a *new* level word starts a
   citation of its own: in "§ 218 und Absatz 4 Satz 2" (BGB § 438 Abs. 5) Absatz 4 is of the text's own § 438, and
   "§ 5 Absatz 2 und Satz 1" is § 5 Abs. 2 plus Satz 1 of the text's own Absatz ("§ 5 Absatz 2 Satz 1" has no "und").
2. **Rewrite** (our code). The law is appended (written-out names are looked up in the law list); lists that repeat
   the § sign ("§ 56c und § 56e", "…, §§ 180, 182") or a level word are split into one string per item; "sowie"
   becomes "und"; inflected words get their base form; "Buchstabe b Doppelbuchstabe aa" becomes "Buchstabe b aa".
   A § numbered with a dot ("§ 20.29") is skipped here.
3. **`normalise()`** (bundesrecht): each string → its single canonical references.
4. **`query_canonical()`** (bundesrecht): does the reference exist, how deep (`resolved_depth`), and if it stopped
   higher up, why (`resolution_note`)?
5. **Map** (our code, `target_node()`): from the Paragraf down to the depth bundesrecht resolved; a citation
   without a Satz ("Abs. 4 Nr. 2") takes the first Satz that has that Nummer. Three levels are taken from the graph
   (same corpus) when bundesrecht cannot resolve them; every cited level below must then exist in the graph, otherwise
   the reference is skipped like any missing part:
   - **Absatz** (`absatz_from_graph`): bundesrecht does not know Absätze that the corpus stores as closing texts of
     the Absatz before (SGB 5 § 342 Abs. 2a).
   - **Satz** (`satz_from_graph`): bundesrecht's splitter numbers the Sätze differently and reports the cited Satz
     as not found or standalone. If the graph has no such Satz either, the edge stays at bundesrecht's Absatz.
   - **Nummer** (`nummer_from_graph`): `normalise()` reads "Nr. 2a" as "Nr. 2 Buchst. a". If the graph has
     Nummer 2a, the edge goes there; otherwise bundesrecht's reading stands (older laws write "Nr. 3b" for "Nr. 3
     Buchstabe b": SGB 5 § 276 cites "§ 275 Abs. 1 Nr. 3b" → `SGB5::§ 275::Abs 1::Satz 1::Nr 3::Buchst b`).

   The edge keeps bundesrecht's answer in `bundesrecht_note`. The graph's own sentence splitter decides the Sätze;
   bundesrecht's Satz numbering is never used to check them.

### Traced examples

Each example shows a real text, what every step makes of it, and the edge (traced with the code of this package).

```text
StGB § 5 Abs. 1 Nr. 3 Buchst. a:  "a) in den Fällen des § 86 Absatz 1 und 2, wenn …"
  1-2 find, rewrite   (ours)         "§ 86 Absatz 1 und 2 StGB"          no law named: the text's own law
  3   normalise       (bundesrecht)  "§ 86 Abs. 1 StGB", "§ 86 Abs. 2 StGB"
  4   query_canonical (bundesrecht)  both: depth "absatz"
  5   map             (ours)         STGB::§ 86::Abs 1, STGB::§ 86::Abs 2

StVO § 2 Abs. 3a Satz 1:  "… den Anforderungen des § 36 Absatz 4 der Straßenverkehrs-Zulassungs-Ordnung …"
  1-2 find, rewrite   (ours)         "§ 36 Absatz 4 StVZO 2012"          law written out -> law list -> StVZO 2012
  3-4 bundesrecht                    "§ 36 Abs. 4 StVZO 2012", depth "absatz"
  5   map             (ours)         STVZO2012::§ 36::Abs 4              cross_code = True

StVO § 2 Abs. 3a Satz 2:  "Satz 1 gilt nicht für 1. … 6. …"
  1-2 find, rewrite   (ours)         "§ 2 Abs. 3a Satz 1 StVO 2013"      no §: the text's own § and Absatz
  3-4 bundesrecht                    depth "satz"
  5   map             (ours)         STVO2013::§ 2::Abs 3a::Satz 1

BGB § 551 Abs. 1:  "… so darf diese vorbehaltlich des Absatzes 3 Satz 4 höchstens das Dreifache …"
  1-2 find, rewrite   (ours)         "§ 551 Absatz 3 Satz 4 BGB"         inflected "Absatzes" read and rewritten
  3-4 bundesrecht                    "§ 551 Abs. 3 Satz 4 BGB", depth "satz"
  5   map             (ours)         BGB::§ 551::Abs 3::Satz 4

BGB § 327m Abs. 3 Satz 2:  "§ 281 Absatz 1 Satz 3 und Absatz 4 sind entsprechend anzuwenden."
  1-2 find, rewrite   (ours)         "§ 281 Absatz 1 Satz 3 BGB", "§ 281 Absatz 4 BGB"   list split, Absatz 4 keeps § 281
  3-4 bundesrecht                    depth "satz" and "absatz"
  5   map             (ours)         BGB::§ 281::Abs 1::Satz 3, BGB::§ 281::Abs 4

BGB § 31b Abs. 1 Satz 2:  "§ 31a Absatz 1 Satz 3 ist entsprechend anzuwenden."
  1-2 find, rewrite   (ours)         "§ 31a Absatz 1 Satz 3 BGB"
  3-4 bundesrecht                    depth "absatz", note "Satz 3 not found in § 31a Abs. 1 - resolved to Abs. 1"
                                     (its splitter merges Sätze 1 and 2 of § 31a Abs. 1)
  5   map             (ours)         BGB::§ 31a::Abs 1::Satz 3           satz_from_graph

BGB § 310 Abs. 1 Satz 3:  "… sowie § 308 Nummer 1a und 1b auf Verträge, …"
  1-2 find, rewrite   (ours)         "§ 308 Nummer 1a und 1b BGB"        lettered Nummern noted: 1a, 1b
  3-4 bundesrecht                    "§ 308 Nr. 1 Buchst. a BGB", note "Buchst. a not found in § 308 … Nr. 1"
                                     "§ 308 Nr. 1b BGB",          note "Buchst. b not found in § 308 … Nr. 1"
  5   map             (ours)         BGB::§ 308::Abs 1::Satz 1::Nr 1a, …::Nr 1b          nummer_from_graph

EStG § 10 Abs. 6:  "Absatz 1 Nummer 2 Buchstabe b Doppelbuchstabe aa ist für Vertragsabschlüsse …"
  1-2 find, rewrite   (ours)         "§ 10 Absatz 1 Nummer 2 Buchstabe b aa EStG"   Doppelbuchstabe as a second letter
  3-4 bundesrecht                    "§ 10 Abs. 1 Nr. 2 Buchst. b Buchst. aa EStG", depth "unterbuchstabe"
  5   map             (ours)         ESTG::§ 10::Abs 1::Satz 1::Nr 2::Buchst b::Doppelbuchst aa

SGB 5 § 355 Abs. 4:  "… in Verbindung mit § 342 Absatz 2a Nummer 2 Buchstabe a als Informationsobjekt …"
  1-2 find, rewrite   (ours)         "§ 342 Absatz 2a Nummer 2 Buchstabe a SGB 5"
  3-4 bundesrecht                    depth "section", note "Abs. 2a not found in § 342 - resolved to § 342"
                                     (bundesrecht keeps Abs. 2a inside Abs. 2)
  5   map             (ours)         SGB5::§ 342::Abs 2a::Satz 1::Nr 2::Buchst a       absatz_from_graph

BinSchStrEV 2012 § 5 Abs. 4 Nr. 4:  "4. entgegen § 20.29 Nummer 1 Buchstabe a Doppelbuchstabe bb nicht …"
  1-2 find, rewrite   (ours)         "§ 20.29 Nummer 1 Buchstabe a bb BinSchStrEV 2012"
                                     dotted § -> skipped ("dotted_paragraf"): bundesrecht would read "§ 20"
```

**Never guessed**: a reference is linked only if bundesrecht resolves its law and §, and only as deep as it
resolves (except the three levels of step 5, which come from the graph's own tree of the same corpus). If a cited
Absatz/Nummer/Buchstabe does not exist, the reference is skipped (it most likely belongs to another law). Unlinked
references are counted by reason in the report.

## Output (`data/kg/`)

Example node from `codes_graph.json`:

```json
{
  "id": "STVO2013::§ 2::Abs 3a::Satz 2",
  "type": "Satz",
  "number": "2",
  "text": "Satz 1 gilt nicht für 1. Nutzfahrzeuge der Land- und Forstwirtschaft, 2. einspurige Kraftfahrzeuge, … 6. Spezialfahrzeuge, für die bauartbedingt keine Reifen der Kategorien C1, C2 oder C3 verfügbar sind.",
  "own_text": "Satz 1 gilt nicht für",
  "cites": [{"to": "STVO2013::§ 2::Abs 3a::Satz 1", "level": "Satz", "ref": "§ 2 Abs. 3a Satz 1 StVO 2013"}],
  "children": [{"id": "STVO2013::§ 2::Abs 3a::Satz 2::Nr 1", "type": "Nummer", "…": "…"}]
}
```

| File | Content |
|---|---|
| `codes_graph.pkl` | the `networkx.DiGraph` (load with `pickle`) |
| `codes_graph.json` | the same graph as a readable, indented tree: each node has its attributes, `cites` (outgoing citations) and `children` |
| `codes_graph_structure.md` | node counts per code + one example tree |
| `00_REPORT.md` | summary, per-code table, linked citations, and every conflict with explanations and examples: citations not linked (by reason), links less deep than cited, levels taken from the graph, Sätze that differ from bundesrecht, layout repairs; self-check, failed codes |
| `citation_spans.jsonl` | every citation found in a text (318,262 in the full build), one JSON line each: the node, the field (`own_text`, `text` or `schluss`), the character offsets, the matched text, and for each of its references the outcome: `linked` with the target node, `already_linked`, `self`, or the reason it was not linked. The explorer uses it to highlight citations in the text |

Example line of `citation_spans.jsonl` (the law name after the § group is read, but not part of the span):

```json
{"node": "STVO2013::§ 2::Abs 3a::Satz 1", "field": "own_text", "start": 253, "end": 266, "text": "§ 36 Absatz 4",
 "refs": [{"ref": "§ 36 Abs. 4 StVZO 2012", "target": "STVZO2012::§ 36::Abs 4", "note": "", "from_graph": "", "outcome": "linked"}]}
```

The log of every run is in `data/logs/build_graph_<time>.log`. Use `--out` to keep several builds side by side
(e.g. `data/stvo-bgb-kg`); without it, `data/kg` is overwritten.

**Full build of 2026-11-06** (all 4,740 laws in 2 min 38 s, 0 failed, self-check passed for all):

| | |
|---|---|
| Nodes | 1,045,416 (Paragraf 94,204, Absatz 246,157, Satz 437,901, Nummer 198,331, Buchstabe 46,459, Unterbuchstabe 3,546) |
| Citations | 453,804 single references → **413,314 linked** (68,418 into another law), 50,291 not linked |
| Linked by target level | Absatz 174,068, Satz 81,914, Paragraf 78,704, Nummer 72,989, Buchstabe 5,426, Unterbuchstabe 213 |
| Not linked, main reasons | sub_reference_not_found 20,297, not_found_by_bundesrecht 14,585, law_named_but_unknown 10,751, dotted_paragraf 4,575 |
| Linked less deep than cited | 2,550 |
| Taken from the graph | Absatz 175, Satz 10,951, Nummer 962 |
| Satz agreement with bundesrecht | 88.4 % |
| Files | `codes_graph.json` 620 MB, `codes_graph.pkl` 400 MB, `citation_spans.jsonl` 102 MB, `00_REPORT.md` 230 KB |

At this size `codes_graph.json` is too large to open comfortably in an editor: read `00_REPORT.md` and
`codes_graph_structure.md`, and load `codes_graph.pkl` in Python for queries.

## Robustness

- **Self-check per code**: every corpus item (block, Nummer, Buchstabe, Unterbuchstabe) is read exactly once,
  node counts match, every node has one parent. Problems are listed in the report.
- **One bad code never stops a run**: it is logged with a traceback, listed under "Failed codes", and the exit
  code is non-zero.
- **Deterministic**: codes are built in sorted order, so two runs give the same graph.
- **No step scans the whole graph per code**: each code's nodes are recorded once while its tree is built.

## Limitations

### Where bundesrecht falls short, and what is left after our workarounds

- **Its sentence splitter differs from ours** ("Satz 1 gilt …", "§ …" never start a sentence for it). The graph uses
  its own splitter; the report counts ~88 % of the Sätze as agreeing with bundesrecht's `get_satz()`. All 385,193
  Sätze of numbered Absätze in the full build (2026-11-06), compared with `get_satz()` (final punctuation ignored,
  since bundesrecht drops the closing period):

  | Kind | Sätze | Example: ours → bundesrecht | Effect on citations |
  |---|---|---|---|
  | **A** identical | 286,495 (74.4 %) | BGB § 7 Abs. 1 "Wer sich an einem Orte ständig niederlässt, begründet an diesem Orte seinen Wohnsitz." in both | none |
  | **B** lead text only, without the list | 41,215 (10.7 %) | SGB 2 § 40 Abs. 2: ours "Entsprechend anwendbar sind die Vorschriften des Dritten Buches über 1. … 5. …" → "Entsprechend anwendbar sind die Vorschriften des Dritten Buches über" | none: bundesrecht keeps the items in a flat list, so "Abs. 2 Nr. 3" still resolves |
  | **C** merges our Satz N and N+1 | 9,591 (2.5 %) | BGB § 218 Abs. 1 Satz 2: ours ends "… verjährt wäre." → "… verjährt wäre. § 216 Abs. 2 Satz …" | its later Sätze are numbered one lower (see D, F) |
  | **D** no Satz N (it counts fewer) | 35,758 (9.3 %) | BGB § 31a Abs. 2 Satz 2 "Satz 1 gilt nicht, wenn …" → none (merged into Satz 1) | "Satz N not found": linked with `satz_from_graph` |
  | **E** splits inside our Satz | 3,009 (0.8 %) | BGB § 79 Abs. 3 "Die zuständige Stelle hat (z. B. durch Stichproben) …" → "Die zuständige Stelle hat (z"; BGB § 556 Abs. 1 "… (BGBl. I S. 2346 …)" → "… (BGBl" (it knows "z.B." but not "z. B.", and not "BGBl.") | its later Sätze are numbered one higher (see F) |
  | **F** a different sentence (numbering shifted) | 9,125 (2.4 %) | BGB § 31a Abs. 1 Satz 2 "Satz 1 gilt auch für die Haftung gegenüber den Mitgliedern des Vereins" → "Ist streitig, …" (our Satz 3); BGB § 79a Abs. 1 Satz 2 → "L 119 vom 4.5.2016, S. 1; …" (split inside an EU journal reference) | bundesrecht says "found", the edge goes to the graph's Satz N, with no flag (the graph's splitter decides the Sätze) |

  The report's ~88 % counts A, B and the first Satz of C as agreeing, because its comparison also accepts a text
  that is the beginning of the other.
- **Absätze stored as closing texts** ("(2a)" after the list of Abs. 2) are unknown to it: linked with
  `absatz_from_graph` (38 such Absätze in the corpus).
- **Lettered Nummern** ("Nr. 2a") are read as "Nr. 2 Buchst. a": linked with `nummer_from_graph`.
- **§§ numbered with a dot** ("§ 1.01", 1,301 sections in 8 laws such as BinSchStrO 2012, RheinSchPV, MoselSchPV)
  cannot be addressed: their IDs are right in the graph, but citations of them are not linked (4,575 references in
  the full build, `dotted_paragraf` in the report).
- **Ranges of lettered parts are not expanded**: "§ 342 Absatz 2a bis 2c" links only Abs. 2a, "Doppelbuchstaben aa
  bis cc" only aa.
- **A Satz inside a Nummer** ("§ 22 Nummer 1 Satz 3 Buchstabe a") is split wrongly by `normalise()` ("§ 22 Nr. 1" and
  "§ 22 Satz 3 Buchst. a …"); the link usually stops at the Nummer or the Absatz.
- **Only federal laws in the corpus** can be resolved: EU acts, treaties and state law cited in the text are not
  linked.

### What our finder does not read

- **Laws written out in full that the name lookup does not know** (10,751 references in the full build, "law named
  but unknown" in the report; e.g. long titles with lowercase words, "Gesetz über die Kontrolle von Kriegswaffen").
  This is the largest group of unlinked citations.
- **Citations that start with a bare Buchstabe** ("nach Buchstabe a", "in Buchstabe c Doppelbuchstabe cc"): about
  1,900 in the corpus.
- **Letter lists without a §** ("Absatz 2a Nummer 2 Buchstabe a, b, c und e") link only the first letter.
- **A "Dreifachbuchstabe aaa"** (16 in the corpus) has no level in the schema; the link stops at its Unterbuchstabe.
- **A law named far away** from its § ("… § 370 Abs. 3 … der Abgabenordnung" in a long sentence) can be read as the
  text's own law. Where the own law lacks the cited part, bundesrecht rejects it (counted as not found); where it
  has it, the edge is wrong.
- **A law named after a list of § groups** applies only to the last group. In StPO § 443 Abs. 1 Nr. 3 "nach § 19
  Abs. 1 bis 3, § 20 Abs. 1 oder 2, … § 21, oder § 22a Abs. 1 bis 3 des Gesetzes über die Kontrolle von
  Kriegswaffen", §§ 19–21 are read as StPO §§ (wrong edges). The full build has 29 such lists with 25 edges to the
  text's own law, and about half of them are right, because there the law belongs only to the last § ("§ 361; § 69
  der Finanzgerichtsordnung" in AO § 251, "… jeweils in Verbindung mit § 24c … des Kreditwesengesetzes" in KAGB
  § 340). Applying the trailing law to the whole list would fix some and break others, so it stays a known limit
  (25 of about 413,000 edges).

### The tree and the build

- **Only § / Art. units** are built: Anlagen, Anhänge, Eingangs- and Schlussformeln and tables of content are skipped
  (counted in the report as `skipped_non_unit_section`).
- **Sätze come from a splitter**: rare cases stay wrong, e.g. a sentence that really ends with "e. V." is joined to
  the next one.
- **Citations to laws outside the build** are not linked; the report lists the most cited ones – build them too.
- **Size**: the full graph's `codes_graph.json` is about 620 MB (use the pkl for queries).
