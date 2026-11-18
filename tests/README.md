# Tests for `gesetz_graph`

All tests are in [`test_kg.py`](test_kg.py). They build real laws from the local corpus and check the graph,
so they also catch changes in the data, not only in the code.

## How to run

```bash
source ~/bundesgesetz-knowledge-graph/env.sh          # venv + BGKG_DATA

python bundesrecht-kg/tests/test_kg.py                # run directly (from any folder)
python -m pytest -q bundesrecht-kg/tests              # same tests with pytest
python -m pytest -q bundesrecht-kg/tests -k citation  # only tests whose name contains "citation"
python -m pytest -v bundesrecht-kg/tests              # one line per test
```

- **Time:** about 13 seconds for all 30 tests. Most of it is loading the bundesrecht corpus once for the
  citation tests.
- **Offline:** no network is used. Everything comes from `bundesrecht-kg/data/`.
- **Needs:** the preprocess outputs must exist. If they are missing, run:
  ```bash
  python bundesrecht-kg/src/preprocess/filter_codes.py        # -> data/codes/complete/<law>.json
  python bundesrecht-kg/src/preprocess/extract_law_codes.py   # -> data/law_codes.json
  ```
- **Imports:** `test_kg.py` adds `bundesrecht-kg/src` to the import path itself, so `gesetz_graph` is found
  without installing anything.

## What is checked

### Tree (`tree.py`): structure and the Satz level

| Test | Law used | What it checks |
|---|---|---|
| `test_stvo_absatz_with_three_lists` | StVO § 2 Abs. 3a | The Absatz has only Sätze (1–5); each list hangs under the Satz it belongs to (Satz 2: Nr 1–6, Satz 3 and 4: Nr 1–2, Satz 4 Nr 2: Buchst a/b). Satz 2's `text` is the full sentence "Satz 1 gilt nicht für 1. … 6. … verfügbar sind.", its `own_text` is "Satz 1 gilt nicht für". Text after a list in lower case continues Satz 3. |
| `test_whole_absatz_is_one_satz` | StVO § 12 Abs. 1 | "Das Halten ist unzulässig 1. … 5. …" is one Satz with Nr 1–5. |
| `test_list_without_lead_text_starts_the_satz` | BauNVO § 11 Abs. 3, BGeoRG § 2 | An Absatz that starts directly with a list starts Satz 1 with the list (no empty node). The law confirms it: BauNVO § 11 Abs. 3 Satz 2 cites "Satz 1 Nummer 2". |
| `test_explicit_satz_numbers` | EStG § 44b Abs. 5 + a small example | Laws that print Satz numbers ("1 Ist … 2 Die …") are split on those numbers; ordinary numbers ("2 Jahre") are not taken as markers. |
| `test_splitter_sentence_boundaries` | small examples | A sentence may start with "§" and end after a cited number ("… § 492 Absatz 6. Enthält …"); dates ("1. Januar"), ordinals ("die 2. Kammer") and abbreviations ("z. B.", "Abs.", two-letter ones like "e. V.", "e.V.", "v. H.") do not end a sentence. |
| `test_sentence_starting_with_paragraph_sign` | BGB § 31b Abs. 1 | Two Sätze; Satz 2 is "§ 31a Absatz 1 Satz 3 ist entsprechend anzuwenden." |
| `test_two_letter_abbreviation_keeps_the_satz_whole` | SGB 5 § 421 Abs. 5 | "… Krankenversicherung e. V. über das Verfahren." stays one Satz (the Absatz has 11 Sätze); no Satz in SGB 5 starts with "V. ". |
| `test_absatz_stored_as_closing_text` | SGB 5 § 342 | The corpus stores Abs. 2a, 2b and 2c as closing texts of Abs. 2; each becomes its own Absatz with the list after it (Abs 2 Satz 1 keeps Nr 1–4, Abs 2a Satz 1 has Nr 1–2), and the self-check still passes. |
| `test_dotted_paragraf_numbers` | BinSchStrO 2012 | §§ numbered with a dot ("§ 1.01", "§ 1.02") keep their whole number: `BINSCHSTRO2012::§ 1.02` is "Schiffsführer", no Paragraf ID has a duplicate suffix "(2)", and the self-check passes. |
| `test_code_without_titel_levels` | AELV 2013 | A law without chapter headings puts its §§ directly under the Code and is not empty (the old HTML parser returned 0 nodes). |
| `test_lettered_list_becomes_buchstaben` | BGB § 1760 Abs. 2, FlErwV § 12 | A list a)–e) that the corpus stores as Nummern becomes Buchstabe nodes under Satz 1. Its "aa) … dd)" items, which the corpus keeps in the item's `buchstaben` field, become Unterbuchstaben (`…::Buchst a::Doppelbuchst aa`), and the self-check passes (12 laws failed it before this fix). |
| `test_art_units_repealed_units_and_unterbuchstaben` | GG, EStG | Art. units work (`GG::Art 3::Abs 1::Satz 1`), repealed units have no children, and Unterbuchstaben (`Doppelbuchst aa`) exist. |
| `test_self_check_passes` (4 runs) | StVO, StGB, GG, EStG | The build's own self-check finds no problem: every corpus item (block, Nummer, Buchstabe, Unterbuchstabe) was read exactly once, the node counts match, and every node has exactly one parent (a real tree). |

### Citations (`citations.py`)

| Test | What it checks |
|---|---|
| `test_with_law_splits_repeated_signs` | Lists that repeat the § sign are split before bundesrecht sees them: `§ 56c Abs. 3 und § 56e` → two references, likewise `§ 250 … in Verbindung mit § 252` and `…, §§ 180, 182` after a comma (`normalise()` would drop it). `§§ 86, 86a` is left to bundesrecht's `normalise()`. |
| `test_with_law_splits_repeated_level_words` | A list item that repeats a level word is split off with its § (and the levels above it) in front, because `normalise()` garbles such lists: `§ 281 Absatz 1 Satz 3 und Absatz 4` → `§ 281 Absatz 4`; `§ 7 Abs. 1 Satz 2 und Satz 3` → `§ 7 Abs. 1 Satz 3`; in `§§ 1848, 1849 Absatz 1 … sowie Satz 2` the levels belong to the last § (`§ 1849 Absatz 1 Satz 2`); "sowie" becomes "und". |
| `test_find_citations` | Finding citations in text: a law written out in full wins over the text's own law (`§ 36 Absatz 4 der Straßenverkehrs-Zulassungs-Ordnung` → StVZO). `Satz 1` without a § gets the text's own § and Absatz. A named abbreviation is kept (`§ 433 Abs. 1 BGB`). An unknown law name gives `None` instead of a wrong guess. Inflected forms are read whole and rewritten to the forms bundesrecht reads: "des Absatzes 3 Satz 4" inside § 551 Abs. 1 → `§ 551 Absatz 3 Satz 4 BGB` (not the text's own Absatz), "den Sätzen 1 und 2" → `Sätze`, "Nummern" → `Nummer`, "Absätzen" → `Absätze`. A list that repeats a level word stays with its § (`§ 281 Absatz 1 Satz 3 und Absatz 4` → both of § 281), while "und" + a *new* level word is a separate item: in `§ 218 und Absatz 4 Satz 2` (BGB § 438 Abs. 5) Absatz 4 is of the text's own § 438. Doppelbuchstaben are read and written as a second letter (`Buchstabe b Doppelbuchstabe aa` → `Buchstabe b aa`), also in lists and with a §; "nach dem Doppelbuchstaben ff" gets the text's own Buchstabe in front, and outside a Buchstabe it is skipped. Dotted § numbers are read whole (`§ 20.29 …`, `§§ 1.10, 1.11`), not as "§ 20". |
| `test_lettered_nummern` | Nummern written with their letter are recognised in a citation string (`§ 308 Nummer 1a und 1b` → 1a, 1b; `Nr. 6a, 9, 12` → 6a); a lettered § or Absatz (`§ 5a Abs. 2b`) is not a lettered Nummer. |
| `test_citations_are_resolved_to_the_right_node` | End to end on StVO + StVZO + FZV, with bundesrecht resolving: "Satz 1 gilt nicht für" links to Satz 1 of the same Absatz; § 36 Abs. 4 StVZO links to the right Absatz in *another* code; "§ 2 Nr. 18 FZV" (no Satz) is found under the Satz that has Nr 18 (`FZV2023::§ 2::Abs 1::Satz 1::Nr 18`), with `cross_code=True` and `target_level="Nummer"`, and is not linked a second time from the Satz above the Nummer. More than 1,000 citations are linked. |
| `test_satz_taken_from_graph_when_bundesrecht_disagrees` | BGB § 31b Abs. 1 Satz 2 cites "§ 31a Absatz 1 Satz 3". bundesrecht's splitter merges Sätze 1 and 2 of § 31a Abs. 1 and reports Satz 3 as not found; the edge points to the graph's `BGB::§ 31a::Abs 1::Satz 3`, with `satz_from_graph=True`; `bundesrecht_note` is bundesrecht's message word for word ("Satz 3 not found …", no prefix). |
| `test_absatz_taken_from_graph_when_bundesrecht_does_not_know_it` | SGB 5 § 342 Abs. 2a–2c exist only in the graph (bundesrecht: "Abs. 2a not found"). SGB 5 § 355 Abs. 4 "§ 342 Absatz 2a Nummer 2 Buchstabe a" links to `SGB5::§ 342::Abs 2a::Satz 1::Nr 2::Buchst a` with `absatz_from_graph=True`; "§ 342 Absatz 2a, 2b und 2c" links to all three. A cited part below that does not exist is still skipped: "Nummer 10" inside Abs. 2b (it belongs to § 341) does not link Abs. 2b to itself. |
| `test_inflected_absatz_citation_goes_to_the_cited_absatz` | "des Absatzes N Satz M" names another Absatz of the same §: BGB § 551 Abs. 1 ("vorbehaltlich des Absatzes 3 Satz 4") links to `BGB::§ 551::Abs 3::Satz 4` and not to its own Abs. 1; BGB § 327u Abs. 2 Satz 2 Nr. 1 links to Abs. 1 Satz 1, not to Abs. 2 Satz 1. |
| `test_repeated_level_word_keeps_its_paragraph` | BGB § 327m Abs. 3 ("§ 281 Absatz 1 Satz 3 und Absatz 4") links to `BGB::§ 281::Abs 4`, not to its own § 327m Abs. 4; BGB § 630h Abs. 3 ("§ 630f Absatz 1 oder Absatz 2") links to § 630f Abs. 2, not § 630h Abs. 2; BGB § 438 Abs. 5 ("§ 218 und Absatz 4 Satz 2") still links its own Abs. 4 Satz 2. |
| `test_citation_spans_record_every_citation_and_its_outcome` | Every citation found in a text is recorded with its position and outcome (`citation_spans.jsonl`, used by the explorer): StVO § 2 Abs. 3a Satz 1 has the span "§ 36 Absatz 4" at the right offsets, linked to `STVZO2012::§ 36::Abs 4`; over StVO + StVZO + FZV the spans account for exactly the linked edges and every not-linked reason count. The dotted-§ test also checks that "§ 20.29 …" is recorded with the reason `dotted_paragraf`. |
| `test_dotted_paragraf_citations_are_skipped` | bundesrecht cannot address §§ numbered with a dot (it reads "§§ 1.10, 1.11" as "§ 1"). BinSchStrEV 2012 § 5 Abs. 4 Nr. 4 ("entgegen § 20.29 Nummer 1 …", a § of the BinSchStrO) is skipped as `dotted_paragraf` instead of being linked to BinSchStrEV § 20. |
| `test_doppelbuchstabe_citation_reaches_the_unterbuchstabe` | EStG § 10 Abs. 6 ("Absatz 1 Nummer 2 Buchstabe b Doppelbuchstabe aa") links to `ESTG::§ 10::Abs 1::Satz 1::Nr 2::Buchst b::Doppelbuchst aa`, not one level higher to the Buchstabe; BGB § 309 Nr. 8 Buchst. b ee) ("nach dem Doppelbuchstaben ff") links to its sibling `…::Doppelbuchst ff`. |
| `test_lettered_nummer_taken_from_graph` | bundesrecht reads "Nummer 1a" as "Nr. 1 Buchst. a". BGB § 310 Abs. 1 ("§ 308 Nummer 1a und 1b") links to `BGB::§ 308::Abs 1::Satz 1::Nr 1a` and `…::Nr 1b` with `nummer_from_graph=True`; BGB § 559 Abs. 3a ("§ 555b Nummer 1 oder Nummer 1a") links to `§ 555b … Nr 1a` (list rule and lettered Nummer together). SGB 5 § 276 ("§ 275 Abs. 1 Nr. 3b") keeps bundesrecht's reading `§ 275 … Nr 3::Buchst b`, because § 275 Abs. 1 has no Nummer 3b. |
| `test_text_after_a_sub_list_is_searched` | the text after a Nummer's own list of Buchstaben (`schluss`) is searched for citations too: AbfVerbrG 2007 § 18 Abs. 1 Nr. 18 ("… nach Absatz 6 …") links to `ABFVERBRG2007::§ 18::Abs 6`, and AgrarMSG § 20 Abs. 1 Nr. 2 ("… des § 16 …") to AgrarMSG § 16 |

The web app has its own tests: `bundesrecht-kg/explorer/tests/test_explorer.py` (see `explorer/README.md`).

## When a test fails

- **Tree test:** look at the node IDs in the assertion. `children()` in the test prints the child IDs of a node,
  which shows quickly whether a Satz or list moved.
- **Self-check:** the message names the item type and the counts (e.g. `nummer: read 243, corpus has 244`),
  which means a corpus item was skipped or read twice in `tree.py`.
- **After a new dataset version:** text-based assertions (e.g. the EStG Satz text) can change with the law.
  Check the corpus record in `data/codes/complete/` before changing the code.

## Adding a test

Use `build("<file stem>", "<GRAPH_ID>")` to build one law into a fresh graph. The file stem is the name in
`data/codes/complete/` without `.json`, and the graph ID comes from `data/law_codes.json`. It returns
`(graph, tally, absatz_index, record)`. Then assert on node IDs, e.g. `"BGB::§ 433::Abs 1::Satz 1" in graph`.
