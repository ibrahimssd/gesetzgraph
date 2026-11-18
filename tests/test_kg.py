# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Tests for the corpus knowledge graph (gesetz_graph/). They run offline on the local corpus in data/.

Run (after `source env.sh`), from any folder (what each test checks: tests/README.md):
    python -m pytest -q bundesrecht-kg/tests     # pytest
    python bundesrecht-kg/tests/test_kg.py       # same tests, run directly
"""
import json
from collections import Counter
import os
import re
import sys
from pathlib import Path

import networkx as nx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # bundesrecht-kg/src, so gesetz_graph imports work

from gesetz_graph.build_graph import self_check
from gesetz_graph.citations import (CitationStats, add_citation_edges, find_citations, law_name_index,
                                    lettered_nummern, with_law)
from gesetz_graph.legal_text_segmenter import LegalTextSegmenter
from gesetz_graph.tree import _explicit_saetze, add_code, unit_label

DATA = Path(os.environ.get("BGKG_DATA", Path(__file__).resolve().parents[1] / "data"))
SEGMENTER = LegalTextSegmenter()


def record(file_stem: str) -> dict:
    return json.loads((DATA / "codes" / "complete" / f"{file_stem}.json").read_text(encoding="utf-8"))


def build(file_stem: str, graph_id: str):
    """Build one code into a fresh graph; returns (graph, tally, absatz_index, record)."""
    graph, rec = nx.DiGraph(), record(file_stem)
    tally, index = add_code(graph, rec, graph_id, SEGMENTER)
    return graph, tally, index, rec


def children(graph, node):
    return sorted(c.split("::")[-1] for c in graph.successors(node) if graph.edges[node, c]["relation"] == "contains")


# ----------------------------------------------------------------------------- tree
def test_stvo_absatz_with_three_lists():
    """StVO § 2 Abs. 3a: Absatz -> 5 Sätze; each list hangs under the Satz it belongs to, and the Satz
    text is the full sentence including its list items."""
    g, *_ = build("StVO_2013", "STVO2013")
    a = "STVO2013::§ 2::Abs 3a"
    assert children(g, a) == [f"Satz {i}" for i in range(1, 6)]               # only Sätze under the Absatz
    assert children(g, f"{a}::Satz 1") == []
    assert children(g, f"{a}::Satz 2") == [f"Nr {i}" for i in range(1, 7)]
    assert children(g, f"{a}::Satz 3") == ["Nr 1", "Nr 2"]
    assert children(g, f"{a}::Satz 4") == ["Nr 1", "Nr 2"]
    assert children(g, f"{a}::Satz 4::Nr 2") == ["Buchst a", "Buchst b"]
    satz2 = g.nodes[f"{a}::Satz 2"]
    assert satz2["text"].startswith("Satz 1 gilt nicht für 1. Nutzfahrzeuge")      # full sentence ...
    assert satz2["text"].endswith("6. Spezialfahrzeuge, für die bauartbedingt keine Reifen der Kategorien C1, "
                                  "C2 oder C3 verfügbar sind.")
    assert satz2["own_text"] == "Satz 1 gilt nicht für"                           # ... own words kept apart
    # text after the second list starts in lower case: it continues Satz 3 instead of becoming a new Satz
    assert g.nodes[f"{a}::Satz 3"]["text"].endswith("Straßenverkehrs-Zulassungs-Ordnung genügen.")


def test_whole_absatz_is_one_satz():
    """StVO § 12 Abs. 1 "Das Halten ist unzulässig 1. ... 5. ...": one Satz with Nr 1-5."""
    g, *_ = build("StVO_2013", "STVO2013")
    a = "STVO2013::§ 12::Abs 1"
    assert children(g, a) == ["Satz 1"]
    assert children(g, f"{a}::Satz 1") == [f"Nr {i}" for i in range(1, 6)]
    assert g.nodes[f"{a}::Satz 1"]["text"].startswith("Das Halten ist unzulässig 1. an engen")


def test_list_without_lead_text_starts_the_satz():
    """No lead text: the list starts Satz 1 (BauNVO § 11 Abs. 3 continues after the list; BGeoRG § 2 is a
    definitions list). The law itself confirms it: BauNVO § 11 Abs. 3 Satz 2 cites "Satz 1 Nummer 2"."""
    g, *_ = build("BauNVO", "BAUNVO")
    a = "BAUNVO::§ 11::Abs 3"
    assert children(g, f"{a}::Satz 1") == ["Nr 1", "Nr 2", "Nr 3"]
    assert g.nodes[f"{a}::Satz 1"]["text"].startswith("1. Einkaufszentren")
    assert "Satzes 1 Nummer 2" in g.nodes[f"{a}::Satz 2"]["text"]
    g, *_ = build("BGeoRG", "BGEORG")
    assert children(g, "BGEORG::§ 2::Abs 1") == ["Satz 1"]
    assert children(g, "BGEORG::§ 2::Abs 1::Satz 1") == ["Nr 1", "Nr 2", "Nr 3", "Nr 4"]


def test_explicit_satz_numbers():
    """EStG prints Satz numbers ("(5) 1 Ist ... 2 Erstattungsberechtigt ..."); they are used for splitting."""
    assert _explicit_saetze("1 Ist A erfüllt. 2 Die B gilt. 3 Dann C.", 1) == [(1, "Ist A erfüllt."), (2, "Die B gilt."),
                                                                              (3, "Dann C.")]
    assert _explicit_saetze("Ein Satz ohne Nummern. 2 Jahre später.", 1) is None
    g, *_ = build("EStG", "ESTG")
    assert g.nodes["ESTG::§ 44b::Abs 5::Satz 2"]["text"] == "Erstattungsberechtigt ist der Antragsteller."


def test_splitter_sentence_boundaries():
    """A sentence may start with "§" and end after a cited number; dates, ordinals and abbreviations
    (also two-letter ones like "e. V.", "v. H.") do not end a sentence."""
    split = SEGMENTER.split
    assert split("Sie haften nur bei grober Fahrlässigkeit. § 31a Absatz 1 Satz 3 ist entsprechend anzuwenden.") == \
        ["Sie haften nur bei grober Fahrlässigkeit.", "§ 31a Absatz 1 Satz 3 ist entsprechend anzuwenden."]
    assert split("Die Frist beginnt gemäß § 492 Absatz 6. Enthält der Vertrag keine Angabe, gilt Satz 1.") == \
        ["Die Frist beginnt gemäß § 492 Absatz 6.", "Enthält der Vertrag keine Angabe, gilt Satz 1."]
    assert len(split("Dieses Gesetz tritt am 1. Januar 2020 in Kraft.")) == 1          # date
    assert len(split("Hierüber entscheidet die 2. Kammer des Gerichts.")) == 1          # ordinal
    assert len(split("Der Antrag ist z. B. nach Abs. 2 zu stellen.")) == 1              # abbreviations
    assert split("Der Verband der Privaten Krankenversicherung e. V. übermittelt die Daten. Die Frist beträgt "
                 "einen Monat.") == ["Der Verband der Privaten Krankenversicherung e. V. übermittelt die Daten.",
                                     "Die Frist beträgt einen Monat."]
    assert len(split("Der Zuschlag beträgt 3 v. H. der Bemessungsgrundlage.")) == 1
    assert len(split("Das Deutsche Rote Kreuz e.V. erhält 5 v. H. Anteil.")) == 1       # no space; noun after it


def test_sentence_starting_with_paragraph_sign():
    """BGB § 31b Abs. 1 has two Sätze; the second one starts with "§"."""
    g, *_ = build("BGB", "BGB")
    assert children(g, "BGB::§ 31b::Abs 1") == ["Satz 1", "Satz 2"]
    assert g.nodes["BGB::§ 31b::Abs 1::Satz 2"]["text"] == "§ 31a Absatz 1 Satz 3 ist entsprechend anzuwenden."


def test_two_letter_abbreviation_keeps_the_satz_whole():
    """SGB 5 § 421 Abs. 5: "… Krankenversicherung e. V. über das Verfahren." is one Satz (it was split
    into "… e." and "V. über das Verfahren.", which shifted every later Satz number)."""
    g, *_ = build("SGB_5", "SGB5")
    a = "SGB5::§ 421::Abs 5"
    assert len(children(g, a)) == 11
    assert g.nodes[f"{a}::Satz 10"]["text"].endswith("Krankenversicherung e. V. über das Verfahren.")
    assert not any(re.match(r"V\.\s", d.get("own_text") or "") for _, d in g.nodes(data=True) if d["type"] == "Satz")


def test_absatz_stored_as_closing_text():
    """SGB 5 § 342: the corpus stores Abs. 2a, 2b and 2c as closing texts (listenende, level 'absatz') of
    Abs. 2. Each becomes its own Absatz, with the list that follows it."""
    g, tally, _, rec = build("SGB_5", "SGB5")
    par = "SGB5::§ 342"
    assert {"Abs 2", "Abs 2a", "Abs 2b", "Abs 2c"} <= set(children(g, par))
    assert children(g, f"{par}::Abs 2::Satz 1") == ["Nr 1", "Nr 2", "Nr 3", "Nr 4"]           # only its own list
    assert children(g, f"{par}::Abs 2a::Satz 1") == ["Nr 1", "Nr 2"]
    assert g.nodes[f"{par}::Abs 2a::Satz 1"]["own_text"].startswith("Zusätzlich zu den Vorgaben")   # "(2a)" removed
    assert g.nodes[f"{par}::Abs 2a"]["text"].startswith("(2a) Zusätzlich")
    assert tally.notes["absatz_in_closing_text"] == 3
    assert self_check(g, rec, "SGB5", tally) == []


def test_dotted_paragraf_numbers():
    """BinSchStrO 2012 numbers its §§ with a dot ("§ 1.01", "§ 1.02"). Every § keeps its own ID (they were read as
    "§ 1", "§ 1 (2)", … before), and the self-check passes."""
    assert unit_label("§ 1.02") == "§ 1.02" and unit_label("§ 7 a") == "§ 7a" and unit_label("Art. 3") == "Art 3"
    g, tally, _, rec = build("BinSchStrO_2012", "BINSCHSTRO2012")
    assert g.nodes["BINSCHSTRO2012::§ 1.02"]["titel"] == "Schiffsführer"
    assert not any(n.endswith(")") for n, d in g.nodes(data=True) if d["type"] == "Paragraf")
    assert self_check(g, rec, "BINSCHSTRO2012", tally) == []


def test_code_without_titel_levels():
    """AELV 2013 has no chapter structure: its Paragrafen hang directly under the Code (HTML parser gave 0 nodes)."""
    g, tally, *_ = build("AELV_2013", "AELV2013")
    assert children(g, "AELV2013") == ["§ 1", "§ 2"]
    assert tally.created["Absatz"] == 6 and tally.created["Nummer"] == 10


def test_lettered_list_becomes_buchstaben():
    """BGB § 1760 Abs. 2 lists a)-e) directly; the corpus stores them as Nummern, the graph as Buchstaben
    under the Satz they belong to."""
    g, *_ = build("BGB", "BGB")
    assert children(g, "BGB::§ 1760::Abs 2::Satz 1") == [f"Buchst {x}" for x in "abcde"]
    # its "aa)" items become Unterbuchstaben (the corpus keeps them in the item's `buchstaben` field)
    g, tally, _, rec = build("FlErwV", "FLERWV")
    assert children(g, "FLERWV::§ 12::Abs 1::Satz 1::Buchst a") == [f"Doppelbuchst {x}" for x in ("aa", "bb", "cc", "dd")]
    assert self_check(g, rec, "FLERWV", tally) == []


def test_art_units_repealed_units_and_unterbuchstaben():
    g, *_ = build("GG", "GG")
    assert "GG::Art 3::Abs 1::Satz 1" in g
    repealed = [n for n, d in g.nodes(data=True) if d.get("repealed")]
    assert repealed and all(not list(g.successors(n)) for n in repealed)
    g, *_ = build("EStG", "ESTG")
    assert any(n.split("::")[-1].startswith("Doppelbuchst ") for n in g)


@pytest.mark.parametrize("stem,gid", [("StVO_2013", "STVO2013"), ("StGB", "STGB"), ("GG", "GG"), ("EStG", "ESTG")])
def test_self_check_passes(stem, gid):
    """Every corpus item is read once, node counts match and the hierarchy is a tree."""
    g, tally, _, rec = build(stem, gid)
    assert self_check(g, rec, gid, tally) == []


# ----------------------------------------------------------------------------- citations
def test_with_law_splits_repeated_signs():
    assert with_law("§ 56c Abs. 3 und § 56e", "StGB") == ["§ 56c Abs. 3 StGB", "§ 56e StGB"]
    assert with_law("§ 250 auch in Verbindung mit § 252", "StGB") == ["§ 250 StGB", "§ 252 StGB"]
    assert with_law("§§ 86, 86a", "StGB") == ["§§ 86, 86a StGB"]          # normalise() splits this one
    assert with_law("§ 177 Absatz 3 und 6, §§ 180, 182", "StGB") == ["§ 177 Absatz 3 und 6 StGB", "§§ 180, 182 StGB"]


def test_with_law_splits_repeated_level_words():
    """A list item that repeats a level word gets the § (and the levels above it) in front, because normalise()
    garbles such lists ("§ 21 Absatz 1 Satz 1 oder 4, Absatz 1a Satz 1" -> "§ 21 Abs. 1 Satz 1 1a Satz 1")."""
    assert with_law("§ 281 Absatz 1 Satz 3 und Absatz 4", "BGB") == ["§ 281 Absatz 1 Satz 3 BGB", "§ 281 Absatz 4 BGB"]
    assert with_law("§ 21 Absatz 1 Satz 1 oder 4, Absatz 1a Satz 1", "StVO 2013") == \
        ["§ 21 Absatz 1 Satz 1 oder 4 StVO 2013", "§ 21 Absatz 1a Satz 1 StVO 2013"]
    assert with_law("§ 7 Abs. 1 Satz 2 und Satz 3", "BGB") == ["§ 7 Abs. 1 Satz 2 BGB", "§ 7 Abs. 1 Satz 3 BGB"]
    assert with_law("§§ 1848, 1849 Absatz 1 Satz 1 Nummer 1 und 2 sowie Satz 2", "BGB") == \
        ["§§ 1848, 1849 Absatz 1 Satz 1 Nummer 1 und 2 BGB", "§ 1849 Absatz 1 Satz 2 BGB"]   # levels of the last §
    assert with_law("§ 140f Absatz 2 Satz 2 bis 7, Absatz 5 sowie 6", "SGB 5") == \
        ["§ 140f Absatz 2 Satz 2 bis 7 SGB 5", "§ 140f Absatz 5 und 6 SGB 5"]               # "sowie" -> "und"


def test_find_citations():
    names = {"straßenverkehrs zulassungs ordnung": "StVZO 2012"}
    found = find_citations("den Anforderungen des § 36 Absatz 4 der Straßenverkehrs-Zulassungs-Ordnung genügen",
                           "StVO 2013", "§ 2", "3a", False, names)
    assert found == ["§ 36 Absatz 4 StVZO 2012"]                         # named law wins over own law
    assert find_citations("Satz 1 gilt nicht für", "StVO 2013", "§ 2", "3a", False, names) == \
        ["§ 2 Abs. 3a Satz 1 StVO 2013"]                                  # same § and Absatz
    assert find_citations("nach § 433 Abs. 1 BGB", "StGB", "§ 1", None, False) == ["§ 433 Abs. 1 BGB"]
    assert find_citations("im Sinne des § 1 des Aktiengesetzes", "StGB", "§ 1", None, False, {}) == [None]
    # inflected forms are read whole and rewritten to the forms bundesrecht reads
    assert find_citations("vorbehaltlich des Absatzes 3 Satz 4", "BGB", "§ 551", "1", False) == \
        ["§ 551 Absatz 3 Satz 4 BGB"]                                     # Absatz 3, not the text's own Absatz 1
    assert find_citations("von den Sätzen 1 und 2 abweichen", "BGB", "§ 84a", "1", False) == \
        ["§ 84a Abs. 1 Sätze 1 und 2 BGB"]
    assert find_citations("in den Nummern 1 und 2 und nach § 5 Absätzen 1 bis 3", "BGB", "§ 641", "2", False) == \
        ["§ 5 Absätze 1 bis 3 BGB", "§ 641 Abs. 2 Nummer 1 und 2 BGB"]
    # a list that repeats a level word of the § group stays with that §; a new level word starts its own citation
    assert find_citations("§ 281 Absatz 1 Satz 3 und Absatz 4 sind entsprechend anzuwenden", "BGB", "§ 327m", "3",
                          False) == ["§ 281 Absatz 1 Satz 3 BGB", "§ 281 Absatz 4 BGB"]
    assert find_citations("finden § 218 und Absatz 4 Satz 2 entsprechende Anwendung", "BGB", "§ 438", "5", False) == \
        ["§ 218 BGB", "§ 438 Absatz 4 Satz 2 BGB"]                     # Absatz 4 of the text's own § 438
    # a Doppelbuchstabe is read and written as a second letter, the form bundesrecht reads ("Buchstabe b aa")
    assert find_citations("Absatz 1 Nummer 2 Buchstabe b Doppelbuchstabe aa ist", "EStG", "§ 10", "6", False) == \
        ["§ 10 Absatz 1 Nummer 2 Buchstabe b aa EStG"]
    assert find_citations("nach § 10 Absatz 1 Nummer 2 Buchstabe b Doppelbuchstabe aa", "EStG", "§ 3", "1", False) == \
        ["§ 10 Absatz 1 Nummer 2 Buchstabe b aa EStG"]
    assert find_citations("nach Nummer 2 Buchstabe b Doppelbuchstabe aa oder Doppelbuchstabe bb", "X", "§ 6", "1",
                          False) == ["§ 6 Abs. 1 Nummer 2 Buchstabe b aa X", "§ 6 Abs. 1 Nummer 2 Buchstabe b bb X"]
    # alone, it is a Doppelbuchstabe of the text's own Buchstabe; outside a Buchstabe it cannot be placed
    assert find_citations("die nach dem Doppelbuchstaben ff zulässige Frist", "BGB", "§ 309", None, False, {},
                          "§ 309 Satz 1 Nr. 8 Buchst. b") == ["§ 309 Satz 1 Nr. 8 Buchst. b ff BGB"]
    assert find_citations("die nach dem Doppelbuchstaben ff zulässige Frist", "BGB", "§ 309", None, False) == []
    # dotted § numbers are read whole ("§ 20.29", not "§ 20"); add_citation_edges then skips them (dotted_paragraf)
    assert find_citations("entgegen § 20.29 Nummer 1 Buchstabe a Doppelbuchstabe bb nicht", "BinSchStrEV 2012", "§ 5",
                          "4", False) == ["§ 20.29 Nummer 1 Buchstabe a bb BinSchStrEV 2012"]
    assert find_citations("nach den §§ 1.10, 1.11 und § 5 Absatz 2", "BinSchStrO 2012", "§ 1.02", None, False) == \
        ["§§ 1.10, 1.11 BinSchStrO 2012", "§ 5 Absatz 2 BinSchStrO 2012"]


def test_lettered_nummern():
    """Nummern written with their letter, which bundesrecht's normalise() reads as "Nr. 1 Buchst. a"."""
    assert lettered_nummern("§ 308 Nummer 1a und 1b BGB") == {"1a", "1b"}
    assert lettered_nummern("§ 204 Abs. 1 Nr. 6a, 9, 12 und 13 BGB") == {"6a"}
    assert lettered_nummern("§ 5a Abs. 2b Nr. 3 BGB") == set()                  # lettered § and Absatz are fine


@pytest.fixture(scope="module")
def lib():
    """bundesrecht with the local corpus, loaded once for all citation tests (~5 s)."""
    from bundesrecht import Bundesrecht
    return Bundesrecht(local_path=DATA / "hf" / "bundesrecht" / "gesetze.jsonl")


def citation_graph(lib, codes: list[tuple[str, str]]):
    """Build the given (file stem, graph id) codes and resolve their citations; returns (graph, stats)."""
    laws = json.loads((DATA / "law_codes.json").read_text(encoding="utf-8"))["codes"]
    graph, index, ids = nx.DiGraph(), {}, {}
    for stem, gid in codes:
        rec = record(stem)
        _, code_index = add_code(graph, rec, gid, SEGMENTER)
        index.update(code_index)
        ids[rec["jurabk"]] = gid
    stats = CitationStats()
    for jurabk, gid in ids.items():
        add_citation_edges(graph, lib, gid, jurabk, ids, index, law_name_index(laws), stats)
    return graph, stats


@pytest.fixture(scope="module")
def traffic_graph(lib):
    """StVO + StVZO + FZV with citations resolved by bundesrecht."""
    return citation_graph(lib, [("StVO_2013", "STVO2013"), ("StVZO_2012", "STVZO2012"), ("FZV_2023", "FZV2023")])


def test_citations_are_resolved_to_the_right_node(traffic_graph):
    g, stats = traffic_graph
    cites = {(s, t) for s, t, d in g.edges(data=True) if d["relation"] == "cites"}
    a = "STVO2013::§ 2::Abs 3a"
    assert (f"{a}::Satz 2", f"{a}::Satz 1") in cites                        # "Satz 1 gilt nicht für"
    assert (f"{a}::Satz 1", "STVZO2012::§ 36::Abs 4") in cites              # law written out in full
    fzv = "FZV2023::§ 2::Abs 1::Satz 1::Nr 18"                            # "§ 2 Nr. 18" has no Satz:
    assert (f"{a}::Satz 2::Nr 3", fzv) in cites                             # found under the Satz that has it
    assert not any(s == f"{a}::Satz 2" and t == fzv for s, t in cites)      # not again from the Satz itself
    assert stats.linked > 1000 and stats.cross_code > 0
    edge = g.edges[f"{a}::Satz 2::Nr 3", fzv]
    assert edge["cross_code"] and edge["target_level"] == "Nummer"


@pytest.fixture(scope="module")
def bgb_graph(lib):
    """BGB with citations resolved by bundesrecht."""
    return citation_graph(lib, [("BGB", "BGB")])


def test_satz_taken_from_graph_when_bundesrecht_disagrees(bgb_graph):
    """BGB § 31b Abs. 1 Satz 2 cites "§ 31a Absatz 1 Satz 3". bundesrecht's splitter merges Sätze 1 and 2 of
    § 31a Abs. 1 (it never splits before "Satz 1 gilt ...") and reports Satz 3 as not found; the graph has
    Satz 3, so the edge points to it and is marked satz_from_graph. bundesrecht_note is bundesrecht's own
    message, word for word."""
    g, stats = bgb_graph
    src, target = "BGB::§ 31b::Abs 1::Satz 2", "BGB::§ 31a::Abs 1::Satz 3"
    assert g.has_edge(src, target)
    edge = g.edges[src, target]
    assert edge["satz_from_graph"] and edge["target_level"] == "Satz"
    assert edge["bundesrecht_note"].startswith("Satz 3 not found")
    assert stats.from_graph["Satz"] > 0


@pytest.fixture(scope="module")
def sgb5_graph(lib):
    """SGB 5 with citations resolved by bundesrecht."""
    return citation_graph(lib, [("SGB_5", "SGB5")])


def test_absatz_taken_from_graph_when_bundesrecht_does_not_know_it(sgb5_graph):
    """SGB 5 § 342 Abs. 2a-2c exist only in the graph: the corpus stores them as closing texts of Abs. 2, and
    bundesrecht answers "Abs. 2a not found". Citations to them link to the graph's nodes (absatz_from_graph);
    a cited part below that does not exist is still skipped."""
    g, stats = sgb5_graph
    src, target = "SGB5::§ 355::Abs 4::Satz 1", "SGB5::§ 342::Abs 2a::Satz 1::Nr 2::Buchst a"   # "§ 342 Absatz 2a
    edge = g.edges[src, target]                                                                # Nummer 2 Buchstabe a"
    assert edge["absatz_from_graph"] and not edge["satz_from_graph"]
    assert edge["bundesrecht_note"].startswith("Abs. 2a not found")
    assert g.has_edge("SGB5::§ 347::Abs 1::Satz 1", "SGB5::§ 342::Abs 2c")          # "§ 342 Absatz 2a, 2b und 2c"
    # "§ 341 Absatz 2 Nummer 1 Buchstabe a und d, Nummer 10, 13 …" inside Abs. 2b: "Nummer 10" is read as
    # "Abs. 2b Nr. 10", which does not exist, so it is skipped instead of linking Abs. 2b to itself
    assert not g.has_edge("SGB5::§ 342::Abs 2b::Satz 1", "SGB5::§ 342::Abs 2b")
    assert stats.from_graph["Absatz"] > 0


def test_inflected_absatz_citation_goes_to_the_cited_absatz(bgb_graph):
    """"des Absatzes 3 Satz 4" names another Absatz of the same §. Before, only "Satz 4" was read and linked
    to the text's own Absatz (BGB § 551 Abs. 1 -> § 551 Abs. 1, § 327u Abs. 2 -> § 327u Abs. 2 Satz 1)."""
    g, _ = bgb_graph

    def cited(src):
        return {t for _, t, d in g.out_edges(src, data=True) if d["relation"] == "cites"}

    assert "BGB::§ 551::Abs 3::Satz 4" in cited("BGB::§ 551::Abs 1::Satz 1")      # "vorbehaltlich des Absatzes 3 Satz 4"
    assert "BGB::§ 551::Abs 1" not in cited("BGB::§ 551::Abs 1::Satz 1")
    assert "BGB::§ 327u::Abs 1::Satz 1" in cited("BGB::§ 327u::Abs 2::Satz 2::Nr 1")
    assert "BGB::§ 327u::Abs 2::Satz 1" not in cited("BGB::§ 327u::Abs 2::Satz 2::Nr 1")


def test_repeated_level_word_keeps_its_paragraph(bgb_graph):
    """"§ 281 Absatz 1 Satz 3 und Absatz 4": Absatz 4 is of § 281. Before, the repeated "Absatz 4" lost its §
    and was linked to the text's own § (BGB § 327m Abs. 4, § 630h Abs. 2: wrong edges)."""
    g, _ = bgb_graph

    def cited(src):
        return {t for _, t, d in g.out_edges(src, data=True) if d["relation"] == "cites"}

    assert {"BGB::§ 281::Abs 1::Satz 3", "BGB::§ 281::Abs 4"} <= cited("BGB::§ 327m::Abs 3::Satz 2")
    assert "BGB::§ 327m::Abs 4" not in cited("BGB::§ 327m::Abs 3::Satz 2")
    assert "BGB::§ 630f::Abs 2" in cited("BGB::§ 630h::Abs 3::Satz 1")                # "§ 630f Absatz 1 oder Absatz 2"
    assert "BGB::§ 630h::Abs 2" not in cited("BGB::§ 630h::Abs 3::Satz 1")
    assert "BGB::§ 438::Abs 4::Satz 2" in cited("BGB::§ 438::Abs 5::Satz 1")           # "§ 218 und Absatz 4 Satz 2"


def test_doppelbuchstabe_citation_reaches_the_unterbuchstabe(lib, bgb_graph):
    """"Nummer 2 Buchstabe b Doppelbuchstabe aa" links to the Unterbuchstabe, not one level higher to the Buchstabe;
    "nach dem Doppelbuchstaben ff" inside BGB § 309 Nr. 8 Buchst. b ee) links to its sibling ff)."""
    g, _ = bgb_graph
    b = "BGB::§ 309::Abs 1::Satz 1::Nr 8::Buchst b"
    edge = g.edges[f"{b}::Doppelbuchst ee", f"{b}::Doppelbuchst ff"]
    assert edge["target_level"] == "Unterbuchstabe"
    g, _ = citation_graph(lib, [("EStG", "ESTG")])                   # EStG § 10 Abs. 6
    cited = {t for _, t, d in g.out_edges("ESTG::§ 10::Abs 6::Satz 1", data=True) if d["relation"] == "cites"}
    assert "ESTG::§ 10::Abs 1::Satz 1::Nr 2::Buchst b::Doppelbuchst aa" in cited
    assert "ESTG::§ 10::Abs 1::Satz 1::Nr 2::Buchst b" not in cited


def test_text_after_a_sub_list_is_searched(lib):
    """The text after a Nummer's own list of Buchstaben (`schluss`) belongs to that Nummer and is searched too:
    AbfVerbrG 2007 § 18 Abs. 1 Nr. 18 "… soweit eine Rechtsverordnung nach Absatz 6 … verweist" and AgrarMSG § 20
    Abs. 1 Nr. 2 "… unter Beachtung des § 16 …"."""
    g, _ = citation_graph(lib, [("AbfVerbrG_2007", "ABFVERBRG2007"), ("AgrarMSG", "AGRARMSG")])

    def cited(src):
        return {t for _, t, d in g.out_edges(src, data=True) if d["relation"] == "cites"}

    assert "Absatz 6" in g.nodes["ABFVERBRG2007::§ 18::Abs 1::Satz 1::Nr 18"]["schluss"]
    assert "ABFVERBRG2007::§ 18::Abs 6" in cited("ABFVERBRG2007::§ 18::Abs 1::Satz 1::Nr 18")
    assert any(t.startswith("AGRARMSG::§ 16") for t in cited("AGRARMSG::§ 20::Abs 1::Satz 1::Nr 2"))


def test_citation_spans_record_every_citation_and_its_outcome(traffic_graph):
    """Every citation found in a text is recorded with its position and outcome (citation_spans.jsonl, used by
    the explorer): StVO § 2 Abs. 3a Satz 1 names "§ 36 Absatz 4 der Straßenverkehrs-Zulassungs-Ordnung", which
    is linked to StVZO § 36 Abs. 4. The spans account for exactly the edges and the skipped references."""
    g, stats = traffic_graph
    src = "STVO2013::§ 2::Abs 3a::Satz 1"
    span = next(s for s in stats.spans if s["node"] == src and s["text"] == "§ 36 Absatz 4")   # the law name follows
    assert g.nodes[src][span["field"]][span["start"]:span["end"]] == span["text"]
    assert [(r["outcome"], r["target"]) for r in span["refs"]] == [("linked", "STVZO2012::§ 36::Abs 4")]
    outcomes = Counter(r["outcome"] for s in stats.spans for r in s["refs"])
    assert outcomes["linked"] == stats.linked
    assert all(outcomes[reason] == n for reason, n in stats.not_linked.items())


def test_dotted_paragraf_citations_are_skipped(lib):
    """bundesrecht cannot address §§ numbered with a dot: it reads "§§ 1.10, 1.11" as "§ 1". BinSchStrEV 2012 § 5
    Abs. 4 Nr. 4 cites "§ 20.29 Nummer 1 …" of the BinSchStrO; it is skipped, not linked to BinSchStrEV § 20."""
    g, stats = citation_graph(lib, [("BinSchStrEV_2012", "BINSCHSTREV2012")])
    src = "BINSCHSTREV2012::§ 5::Abs 4::Satz 1::Nr 4"
    assert not any(t.startswith("BINSCHSTREV2012::§ 20") for _, t, d in g.out_edges(src, data=True)
                   if d["relation"] == "cites")
    assert stats.not_linked["dotted_paragraf"] > 500
    span = next(s for s in stats.spans if s["node"] == src and s["text"].startswith("§ 20.29"))
    assert span["refs"][0]["outcome"] == "dotted_paragraf"                 # shown in the explorer with its reason


def test_lettered_nummer_taken_from_graph(bgb_graph, sgb5_graph):
    """bundesrecht reads "Nummer 1a" as "Nr. 1 Buchst. a". If the graph has Nummer 1a, the edge goes there
    (nummer_from_graph); if it only has Nr. 3 Buchst. b, bundesrecht's reading stands ("Nr. 3b" in older laws)."""
    g, stats = bgb_graph
    for nr in ("1a", "1b"):                                                   # BGB § 310: "§ 308 Nummer 1a und 1b"
        edge = g.edges["BGB::§ 310::Abs 1::Satz 3", f"BGB::§ 308::Abs 1::Satz 1::Nr {nr}"]
        assert edge["nummer_from_graph"] and edge["target_level"] == "Nummer"
    # "§ 555b Nummer 1 oder Nummer 1a": the repeated level word keeps § 555b, and Nummer 1a is the graph's
    assert g.edges["BGB::§ 559::Abs 3a::Satz 3", "BGB::§ 555b::Abs 1::Satz 1::Nr 1a"]["nummer_from_graph"]
    assert stats.from_graph["Nummer"] > 0
    g, _ = sgb5_graph                                                         # SGB 5 § 276: "§ 275 Abs. 1 Nr. 3b"
    edge = g.edges["SGB5::§ 276::Abs 5::Satz 1", "SGB5::§ 275::Abs 1::Satz 1::Nr 3::Buchst b"]
    assert not edge["nummer_from_graph"]                                      # § 275 Abs. 1 has no Nummer 3b


if __name__ == "__main__":       # `python test_kg.py` runs the tests with pytest
    sys.exit(pytest.main([__file__, "-q"]))
