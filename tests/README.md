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

### v1.0 additions (2026-11)

| Test | What it checks |
|---|---|
| `test_repealed_and_text_omitted_flags` | `repealed` is set for a § without content, with the text "(weggefallen)", or with the title "(weggefallen)" and a dash as text; an amending act's "-" alone gives `text_omitted`, not `repealed`. |
| `test_absatz_text_includes_its_list_items` | `Absatz.text` is the full Absatz with its list items (StVO § 4 Abs. 2 contains "1. wenn zum Überholen …"); `Absatz.own_text` leaves them out and ends with "Das gilt nicht,". |
| `test_splitter_keeps_gazette_citations_and_short_pieces` | no Satz split inside "(GBl. I Nr. 38 S. 501)", "(Bundesgesetzbl. I S. 1)" or after "VkBl."; pieces shorter than 5 characters ("ist.", "Wer") are kept instead of dropped. |
| `test_annexes_become_anlage_nodes` | StVO's four annexes are `Anlage` nodes; `STVO2013::Anlage 2` has `zu = "zu § 41 Absatz 1"`. |
| `test_generic_units_for_documents_without_paragraphs` | AARKZustAnO (no § or Art.) has the units `Einheit I`–`Einheit III` with Absätze and Sätze, and passes the self-check. |
| `test_annex_citations_are_linked_to_the_anlage` | ARegV § 12 Abs. 1 ("Anlage 3") links to `AREGV::Anlage 3` with `anlage_from_graph=True`; "Anlage 1 zu § 7 ARegV" gives one annex citation and no link to § 7; "Anhang II der Richtlinie 2008/98/EG" is not given to the text's own law. |
| `test_gii_converter_rebuilds_a_corpus_record` | `preprocess/gii_to_records.py` converts the official XML of StVO back into the corpus record: the same § labels, abbreviations, and for § 4 the same Absatz texts and list items (skipped if the XML is not downloaded). |
| `test_strict_lookup_reports_partial_matches` | `GraphAPI.lookup_citation`: "§ 1 Abs. 1 BPolG" finds BGSG 1994 by its official abbreviation; "§ 4 Abs. 9 StVO" is `partial` with `missing = "Abs 9"` (and `resolve_citation(..., strict=True)` gives None); "§ 4 (2) Nr. 3" reads "(2)" as Absatz 2; "§ 999 StVO" is `missing`. |
| `test_law_dates_and_footnotes` | the Code node carries the law's dates (StVO: `ausfertigung_datum` 2013-03-06, `fundstelle` "BGBl I 2013, 367", `last_amended` 2024-12-11, `text_valid_from` 2013-04-01, `abrufdatum` 2026-05-01) and footnotes; KAEAAnO's `Aufh` note gives the act's date and the date it takes effect; KAEAAnO § 5 carries its section footnote and § 1 (none) no attribute. |
| `test_temporal_spans_by_kind` | `dates.temporal_spans`: "tritt am … in Kraft" → `in_force`, "bis zum 31.12.2025" → `until`, "ab dem …" → `from`, "Richtlinie vom …" → `act_date`; the version clauses `fassung_vom`, `fassung_bis`, `fassung_ab`, `zuletzt_geaendert` (date of the amending act) and `jeweils_geltend` are kept whole; an impossible date has no ISO date. |
| `test_version_clause_on_the_citation_edge` | WissFG § 3 Abs. 2 Satz 2 ("§§ 19 und 20 der Bundeshaushaltsordnung vom 19. August 1969 (BGBl. I S. 1284), die zuletzt durch Artikel 10 des Gesetzes vom 9. Dezember 2010 … geändert worden ist"): both edges to BHO § 19 and § 20 carry `version_clause = "zuletzt_geaendert"` and `version_date = "2010-12-09"`, and so does the span record. |
| `test_reference_function_from_the_words_around_a_citation` | `functions.reference_function`: in "Für die Anwendung des § 5 gilt Absatz 2 entsprechend" only Absatz 2 is `entsprechend`; "ist entsprechend zu ändern" is no function; "Die Vorschriften des § 40 gelten vorbehaltlich des Absatzes 3 entsprechend" gives § 40 `entsprechend` and Absatz 3 `vorbehaltlich`; "Abs." does not end the clause; "Unberührt bleibt § 4" is `unberuehrt`; "entsprechend § 5" is none. |
| `test_reference_function_on_the_citation_edge` | BGB edges carry the function: § 31b → § 31a Abs. 1 Satz 3 `entsprechend` ("ist entsprechend anzuwenden"), § 207 → § 208 `unberuehrt`, § 76 → § 48 Abs. 3 `abweichend`, § 106 → § 107 `nach_massgabe`. |
| `test_definition_patterns` | `definitions.py`: "Nachtzeit im Sinne dieses Gesetzes ist …" (`im_sinne`, scope `law`; "dieses Paragraphen" gives `section`), "Verbraucher ist jede …" only in a § titled "Verbraucher" (`titled`), "(Bundesnetzagentur)" (`parenthetical`) but not "(§ 5)"; "Als Arbeitsstätte im Sinne … gilt" gives "Arbeitsstätte", "Für Verfahren im Sinne … gilt" nothing; list items „Energiebedarfsausweis“, "Milch der Kategorie 2:", "Schiff jedes …", "ist Validierung das …"; no definition in "a) Ausfall der Hauptmaschinen", "3. die zu den Nummern …", or a list whose lead sentence is not a definition context. |
| `test_definitions_in_the_graph` | `graph_definitions` on BGB gives "Verbraucher" (§ 13) and "Unternehmer" (§ 14) as `titled`; on FZV 2023 § 2 Abs. 1 Nr. 1 "Kraftfahrzeug" as `list_colon`, and the offsets point at the term in the node's text. |
| `test_court_spellings_keep_the_offsets` | `decisions.normalise_court_text`: "§ 434 I 2 Nr. 2 BGB" is read as "§ 434 Abs. 1 Satz 2 Nr. 2 BGB", a non-breaking space and "2. Halbsatz" are neutralised, and the span maps back to exactly "§ 434 I 2 Nr. 2 BGB" in the court's text; the social courts' "§ 160 Abs 2 Nr 3 SGG" and "§ 202 S 1 SGG" are read as "Abs.2 Nr.3" and "Satz 1", "iVm" as "und". |
| `test_text_linker_resolves_a_court_citation` | `link_text.TextLinker` (AufenthG + BGB only): "§ 62 Abs. 3 Satz 1 Nr. 1 AufenthG" and "§ 823 Abs. 1 BGB" are linked; "§ 62 Abs. 3 Satz 1 Nr. 5 i.V.m. § 2 Abs. 14 Nr. 5 AufenthG" (the wording before 2019) is `sub_reference_not_found` twice, not linked elsewhere; "nach § 5" is `no_law_named`. |
| `test_changes_between_two_snapshots` | `changes.py` on two hand-made one-law graphs: laws aligned by BJNR number; a § with the same text is unchanged, a new wording changed (similarity 0.8 = 4 of 5 words kept), a § only in one graph added/removed, and the same text under a new number recognised as moved. |
| `test_standalone_converter_writes_one_corpus` | `gii_to_records.standalone` (the QuantLaw snapshots): two official XML files under `items/<slug>/` and a table of contents give a corpus of two records with the given `abrufdatum`; a file whose slug is not in the table of contents is skipped (skipped if the XML is not downloaded). |
| `test_amendment_events_attribute_the_new_act` | `preprocess/amendment_events.py` on the QuantLaw history of StVO 2013: § 13 changed between the versions of 2019-11-08 and 2020-04-29, attributed to the act newly named in that version's notes, "Art. 1 V v. 20.4.2020 I 814", with `single_act`; a builddate-only difference is no change; no window ends before it starts (skipped if the archive is not cloned). |
| `test_eli_alignment_by_printed_labels` | `eli.parse_law` + `align_law` on NeuRIS's XML of StVO: § 2 → `art-z2`, Abs. 3a → `art-z2_abs-z3a`, Satz 2 Nr. 1 → `…_liste-n1_listenelem-n1`, Satz 4 Nr. 2 Buchst. a (nested list) → `…_liste-n3_listenelem-n2_liste-n1_listenelem-n1`; every article and list item is matched; sentences are cut at `satzende` (skipped if the probe XML is missing). |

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
