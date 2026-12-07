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


GII_SNAPSHOT = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "gii-snapshots" / "2026-12-03"
REFERENCE_CORPUS = DATA / "hf" / "bundesrecht-corpus-2026-05-01" / "gesetze.jsonl"


def snapshot_xml(slug: str) -> Path | None:
    """The official XML of one law in the snapshot the release was parsed from (src/preprocess/fetch_gii_snapshot.py)."""
    return next(iter(sorted((GII_SNAPSHOT / "items" / slug).glob("*.xml"))), None)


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
    """AELV 2013 has no chapter structure: its Paragrafen hang directly under the Code (HTML parser gave 0 nodes),
    and so do its annexes (Anlage nodes, since 2026-11)."""
    g, tally, *_ = build("AELV_2013", "AELV2013")
    assert [c for c in children(g, "AELV2013") if c.startswith("§")] == ["§ 1", "§ 2"]
    assert [c for c in children(g, "AELV2013") if c.startswith("Anlage")] == [f"Anlage {i}" for i in range(1, 5)]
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


def test_bare_paragraf_citation_links_to_the_paragraf(lib):
    """bundesrecht resolves a bare § whose text is one block to depth "absatz"; the link stays at the §.
    A Satz cited without "Abs." in such a § still reaches the Satz under its only Absatz."""
    g, _ = citation_graph(lib, [("1-DM-GoldmünzG", "1DMGOLDMÜNZG"), ("MünzG_2002", "MÜNZG2002"),
                                ("DMBeEndG", "DMBEENDG")])

    def cited(src):
        return {t: d["target_level"] for _, t, d in g.out_edges(src, data=True) if d["relation"] == "cites"}

    assert cited("1DMGOLDMÜNZG::§ 9::Abs 1::Satz 1") == {"MÜNZG2002::§ 13": "Paragraf"}   # "§ 13 des Münzgesetzes"
    assert cited("1DMGOLDMÜNZG::§ 4::Abs 2::Satz 1") == {"DMBEENDG::§ 1::Abs 1::Satz 2": "Satz"}   # "§ 1 Satz 2"
    assert cited("1DMGOLDMÜNZG::§ 8::Abs 2::Satz 1") == {"1DMGOLDMÜNZG::§ 8::Abs 1": "Absatz"}    # "Absatz 1"


@pytest.fixture(scope="module")
def bgb_graph(lib):
    """BGB with citations resolved by bundesrecht."""
    return citation_graph(lib, [("BGB", "BGB")])


def test_satz_taken_from_graph_when_bundesrecht_disagrees(bgb_graph):
    """BGB § 31b Abs. 1 Satz 2 cites "§ 31a Absatz 1 Satz 3". bundesrecht's splitter merges Sätze 1 and 2 of
    § 31a Abs. 1 (it never splits before "Satz 1 gilt ...") and reports Satz 3 as not found; the graph has
    Satz 3, so the edge points to it and is marked satz_from_graph."""
    g, stats = bgb_graph
    src, target = "BGB::§ 31b::Abs 1::Satz 2", "BGB::§ 31a::Abs 1::Satz 3"
    assert g.has_edge(src, target)
    edge = g.edges[src, target]
    assert edge["satz_from_graph"] and edge["target_level"] == "Satz"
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


# ----------------------------------------------------------------------------- v1.0 additions (2026-11)
def test_repealed_flag():
    """A § whose text is "(weggefallen)" is repealed, not only a § without content; an amending act's "-" (a text that
    is not reproduced) is not a repeal."""
    from gesetz_graph.tree import section_status
    block = lambda t: [{"absatz": t, "nummer": [], "listenende": []}]
    assert section_status({"titel": ""}, [])["repealed"]
    assert section_status({"titel": ""}, block("(weggefallen)"))["repealed"]
    assert section_status({"titel": "(weggefallen)"}, block("-"))["repealed"]
    assert section_status({"titel": ""}, block("-")) == {"repealed": False}
    assert section_status({"titel": "Abstand"}, block("(1) Der Abstand …")) == {"repealed": False}


def test_absatz_text_includes_its_list_items():
    """Absatz.text is the full Absatz (list items included), like Satz.text; own_text leaves the items out."""
    g, *_ = build("StVO_2013", "STVO2013")
    a = g.nodes["STVO2013::§ 4::Abs 2"]
    assert a["text"].startswith("(2) Wer ein Kraftfahrzeug führt") and "1. wenn zum Überholen ausgeschert" in a["text"]
    assert "1. wenn zum Überholen" not in a["own_text"] and a["own_text"].endswith("Das gilt nicht,")


def test_splitter_keeps_gazette_citations_and_short_pieces():
    """No split inside "(GBl. I Nr. 38 S. 501)"; a piece shorter than 5 characters is kept, not dropped."""
    s = LegalTextSegmenter()
    assert s.split("Das Gesetz vom 29. Juni 1990 (GBl. I Nr. 38 S. 501) gilt weiter. Satz 1 gilt nicht.") == [
        "Das Gesetz vom 29. Juni 1990 (GBl. I Nr. 38 S. 501) gilt weiter.", "Satz 1 gilt nicht."]
    assert s.split("(Bundesgesetzbl. I S. 1) und VkBl. S. 3 gelten.") == ["(Bundesgesetzbl. I S. 1) und VkBl. S. 3 gelten."]
    assert s.split("ist.") == ["ist."] and s.split("Wer") == ["Wer"]


def test_annexes_become_anlage_nodes():
    """StVO's annexes are Anlage nodes below the Code; the provision they belong to is in the heading (titel)."""
    g, tally, *_ = build("StVO_2013", "STVO2013")
    a = g.nodes["STVO2013::Anlage 2"]
    assert a["type"] == "Anlage" and "zu § 41 Absatz 1" in f"{a['label']} {a['titel']}" and tally.created["Anlage"] == 4


def test_generic_units_for_documents_without_paragraphs():
    """AARKZustAnO has no § or Art.: its sections I., II., III. become Textabschnitt nodes with Absätze and Sätze;
    the Eingangsformel is skipped as in every law. The self-check counts the units' items too."""
    g, tally, _, rec = build("AARKZustAnO", "AARKZUSTANO")
    assert children(g, "AARKZUSTANO") == ["Textabschnitt I", "Textabschnitt II", "Textabschnitt III"]
    unit = g.nodes["AARKZUSTANO::Textabschnitt I"]
    assert unit["type"] == "Textabschnitt" and unit["label"] == "I."
    assert g.nodes["AARKZUSTANO::Textabschnitt I::Abs 1::Satz 1"]["text"].startswith("Dem Bundesverwaltungsamt")
    assert self_check(g, rec, "AARKZUSTANO", tally) == []


def test_roman_article_numbers_are_paragraf_nodes():
    """BEGÄndG 3 numbers its articles in Roman ("Art I" … "Art V", "Art IIIa"): Paragraf nodes, not text sections."""
    g, tally, _, rec = build("BEGÄndG_3", "BEGÄNDG3")
    assert children(g, "BEGÄNDG3") == ["Art I", "Art II", "Art III", "Art IIIa", "Art IV", "Art V"]
    assert g.nodes["BEGÄNDG3::Art IV"]["type"] == "Paragraf" and tally.created["Textabschnitt"] == 0
    assert self_check(g, rec, "BEGÄNDG3", tally) == []

def test_annex_citations_are_linked_to_the_anlage(lib):
    """"Anlage 3" in ARegV § 12 is linked to ARegV's Anlage 3 (anlage_from_graph); "Anlage 1 zu § 7 ARegV" cites
    the annex and not § 7; an annex of an EU act is not given to the text's own law."""
    g, stats = citation_graph(lib, [("ARegV", "AREGV")])
    edge = g.edges["AREGV::§ 12::Abs 1::Satz 1", "AREGV::Anlage 3"]
    assert edge["anlage_from_graph"] and edge["target_level"] == "Anlage" and not edge["satz_from_graph"]
    assert stats.from_graph["Anlage"] > 5
    found = find_citations("nach Anlage 1 zu § 7 ARegV", "ARegV", "§ 1", "1", False, {})
    assert len(found) == 1 and found[0].endswith("\x1fAnlage 1\x1fARegV\x1fzu § 7")
    assert find_citations("Anhang II der Richtlinie 2008/98/EG", "ARegV", "§ 1", "1", False, {}) == [None]


def test_gii_converter_rebuilds_a_corpus_record():
    """The converter (preprocess/gii_to_records.py) gives bundesrecht's own record of StVO (its corpus of 2026-05-01)
    back from the official XML: the same § labels, and § 4 with the same Absätze and list items."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "preprocess"))
    from gii_to_records import record_from_xml
    xml = snapshot_xml("stvo_2013")
    if xml is None or not REFERENCE_CORPUS.exists():
        pytest.skip("official XML snapshot or bundesrecht reference corpus missing")
    corpus = next(r for r in map(json.loads, REFERENCE_CORPUS.open(encoding="utf-8")) if r["jurabk"] == "StVO 2013")
    conv = record_from_xml(xml, "stvo_2013")
    units = lambda r: [s["paragraf"] for s in r["sections"] if unit_label(s["paragraf"])]
    assert units(conv) == units(corpus) and conv["jurabk"] == "StVO 2013" and conv["metadaten"]["amtabk"] == "StVO"
    sec = lambda r: next(s for s in r["sections"] if s["paragraf"] == "§ 4")["content"]
    assert [b["absatz"] for b in sec(conv)] == [" ".join(b["absatz"].split()) for b in sec(corpus)]
    assert [n["text"] for n in sec(conv)[1]["nummer"]] == [n["text"] for n in sec(corpus)[1]["nummer"]]


def test_strict_lookup_reports_partial_matches():
    """GraphAPI.lookup_citation: exact, partial (the missing level is named) or missing; the official abbreviation
    finds a law whose jurabk differs (AufenthG -> AufenthG 2004)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "explorer"))
    from graph_api import GraphAPI
    g = nx.DiGraph()
    g.add_node("Root", type="Root")
    for law, stem in (("AUFENTHG2004", "AufenthG_2004"), ("STVO2013", "StVO_2013")):
        add_code(g, record(stem), law, SEGMENTER)
    api = GraphAPI.from_graph(g)
    assert api.lookup_citation("§ 1 Abs. 1 AufenthG")["node"] == "AUFENTHG2004::§ 1::Abs 1"
    r = api.lookup_citation("§ 4 Abs. 9 StVO")
    assert r["status"] == "partial" and r["node"] == "STVO2013::§ 4" and r["missing"] == "Abs 9"
    assert api.resolve_citation("§ 4 Abs. 9 StVO", strict=True) is None
    assert api.lookup_citation("§ 4 (2) Nr. 3 StVO")["node"] == "STVO2013::§ 4::Abs 2::Satz 2::Nr 3"
    assert api.lookup_citation("§ 999 StVO")["status"] == "missing"


# ----------------------------------------------------------------------------- dates
def test_law_dates_and_footnotes():
    """The Code node carries the law's dates from the corpus metadata (StVO: signed 6.3.2013, BGBl I 2013, 367,
    last amended by the act of 30.1.2026, text valid from 1.4.2013, fetched 3.12.2026); a § carries its section footnotes
    (KAEAAnO § 5), and a status note gives the act's date and the date it takes effect."""
    g, *_ = build("StVO_2013", "STVO2013")
    code = g.nodes["STVO2013"]
    assert (code["ausfertigung_datum"], code["fundstelle"], code["last_amended"], code["text_valid_from"],
            code["abrufdatum"]) == ("2013-03-06", "BGBl I 2013, 367", "2026-01-30", "2013-04-01", "2026-12-03")
    assert "Textnachweis ab: 1.4.2013" in code["fussnoten"]
    g, *_ = build("KAEAAnO", "KAEAANO")
    assert g.nodes["KAEAANO"]["stand"] == [{"typ": "Aufh", "text": "AnO für Strom u. Gas aufgeh. durch § 9 Satz 2 V v. "
                                            "9.1.1992 I 12 mWv 1.1.1992", "date": "1992-01-09", "effective": "1992-01-01"}]
    assert g.nodes["KAEAANO::§ 5"]["fussnoten"].startswith("§ 5 Abs. 1 Buchst. c Kursivdruck: Sachlich überholt")
    assert "fussnoten" not in g.nodes["KAEAANO::§ 1"]                       # no footnote, no attribute


def test_temporal_spans_by_kind():
    """Dates in the text get a kind from the words around them; the three version clauses are kept whole."""
    from gesetz_graph.dates import temporal_spans
    kinds = lambda t: [(s["kind"], s["date"]) for s in temporal_spans(t)]
    assert kinds("Diese Verordnung tritt am 1. Januar 2025 in Kraft.") == [("in_force", "2025-01-01")]
    assert kinds("Anträge sind bis zum 31.12.2025 zu stellen; ab dem 1. Juli 2024 gilt Satz 2.") == [
        ("until", "2025-12-31"), ("from", "2024-07-01")]
    assert kinds("die Richtlinie vom 12. März 2001") == [("act_date", "2001-03-12")]
    assert kinds("das Wohngeldgesetz in der Fassung der Bekanntmachung vom 1. April 1965") == [
        ("fassung_vom", "1965-04-01")]
    assert kinds("die Bundeshaushaltsordnung, die zuletzt durch Artikel 10 des Gesetzes vom 9. Dezember 2010 "
                 "(BGBl. I S. 1885) geändert worden ist") == [("zuletzt_geaendert", "2010-12-09")]
    assert kinds("die Verordnung (EU) 2017/1938 in der jeweils geltenden Fassung") == [("jeweils_geltend", "")]
    assert kinds("§ 219a in der bis zum 31. Dezember 2007 geltenden Fassung") == [("fassung_bis", "2007-12-31")]
    assert kinds("§ 6b in der am 6. November 2015 geltenden Fassung") == [("fassung_vom", "2015-11-06")]
    assert kinds("§ 3 in der ab dem 1. Januar 2024 geltenden Fassung") == [("fassung_ab", "2024-01-01")]
    assert kinds("am 31.2.2020") == [("date", "")]                           # impossible date: kept, no ISO date


def test_version_clause_on_the_citation_edge(lib):
    """WissFG § 3 Abs. 2 Satz 2 cites "§§ 19 und 20 der Bundeshaushaltsordnung vom 19. August 1969 (BGBl. I S. 1284),
    die zuletzt durch Artikel 10 des Gesetzes vom 9. Dezember 2010 … geändert worden ist": both edges carry the
    version clause and the date of the amending act; the span record has it too."""
    g, stats = citation_graph(lib, [("WissFG", "WISSFG"), ("BHO", "BHO")])
    src = "WISSFG::§ 3::Abs 2::Satz 2"
    for par in ("§ 19", "§ 20"):
        edge = g.edges[src, f"BHO::{par}"]
        assert (edge["version_clause"], edge["version_date"]) == ("zuletzt_geaendert", "2010-12-09")
    span = next(s for s in stats.spans if s["node"] == src and "Bundeshaushaltsordnung" in s["text"])
    assert span["version_clause"] == "zuletzt_geaendert"
    assert stats.version_clauses["zuletzt_geaendert"] >= 2


# ----------------------------------------------------------------------------- definitions
def test_definition_patterns():
    """definitions.py reads only marked definitions: "Term im Sinne dieses Gesetzes ist", a definition list item
    ("Term:", „Term“, "Term jedes …"), a § whose title is the term, a short name in brackets; an item starting with
    an article, a genitive ("Ausfall der Hauptmaschinen") or a list outside a definition context is no definition."""
    from gesetz_graph.definitions import item_definition, sentence_definitions
    terms = lambda t, title="", first=False: [(d["term"], d["pattern"], d["scope"])
                                              for d in sentence_definitions(t, title, first)]
    assert terms("Nachtzeit im Sinne dieses Gesetzes ist die Zeit von 23 bis 6 Uhr.") == [("Nachtzeit", "im_sinne", "law")]
    assert terms("Nettogewinn im Sinne dieses Paragraphen ist der positive Saldo.") == [("Nettogewinn", "im_sinne", "section")]
    assert terms("Als Arbeitsstätte im Sinne dieser Verordnung gilt jeder Ort …") == [("Arbeitsstätte", "im_sinne", "law")]
    assert terms("Für Verfahren im Sinne dieses Gesetzes gilt § 5.") == []            # a rule, not a definition
    assert terms("Verbraucher ist jede natürliche Person, die …", "Verbraucher", True) == [("Verbraucher", "titled", "law")]
    assert terms("Verbraucher ist jede natürliche Person, die …", "Anwendungsbereich", True) == []
    assert terms("… zuständige Stelle für Elektrizität, Gas und Post (Bundesnetzagentur) entscheidet.") == [
        ("Bundesnetzagentur", "parenthetical", "law")]
    assert terms("Die Frist beginnt mit der Zustellung (§ 5).") == []
    assert terms("Die Legierung besteht aus Kupfer und Nickel (CuNi25) und wiegt 10 Gramm (Gewicht).") == []   # no names
    intro = "Im Sinne dieser Verordnung ist"
    item = lambda t, intro=intro, section=False: (lambda d: d and (d["term"], d["pattern"]))(item_definition(t, intro, section))
    assert item("8. „Energiebedarfsausweis“ ein Energieausweis, der …") == ("Energiebedarfsausweis", "list_quoted")
    assert item("1. Milch der Kategorie 2: Milch, die …") == ("Milch der Kategorie 2", "list_colon")
    assert item("3. Schiff jedes seegehende Fahrzeug;", "", True) == ("Schiff", "list_plain")
    assert item("16. ist Validierung das Erbringen eines Nachweises", "", True) == ("Validierung", "list_plain")
    assert item("a) Ausfall der Hauptmaschinen;", "", True) is None
    assert item("3. die zu den Nummern 1 und 2 gehörigen Maßnahmen,", "", True) is None
    assert item("25. Landwein: Wein mit geschützter Angabe", "Zuständig sind", False) is None   # no definition list


def test_definitions_in_the_graph():
    """BGB §§ 13 and 14 define "Verbraucher" and "Unternehmer" (titled); FZV § 2 Abs. 1 defines "Kraftfahrzeug",
    "Anhänger", … as list items ("1. Kraftfahrzeug: …"), with the term's offsets in the node's text."""
    from gesetz_graph.definitions import graph_definitions
    g, *_ = build("BGB", "BGB")
    defs = {d["node"]: d for d in graph_definitions(g, [n for n in g.nodes if g.nodes[n].get("code") == "BGB"])}
    assert (defs["BGB::§ 13::Abs 1::Satz 1"]["term"], defs["BGB::§ 13::Abs 1::Satz 1"]["pattern"]) == ("Verbraucher", "titled")
    assert defs["BGB::§ 14::Abs 1::Satz 1"]["term"] == "Unternehmer"
    g, *_ = build("FZV_2023", "FZV2023")
    defs = graph_definitions(g, [n for n in g.nodes if g.nodes[n].get("code") == "FZV2023"])
    nr1 = next(d for d in defs if d["node"] == "FZV2023::§ 2::Abs 1::Satz 1::Nr 1")
    assert (nr1["term"], nr1["pattern"]) == ("Kraftfahrzeug", "list_colon")
    assert g.nodes[nr1["node"]][nr1["field"]][nr1["start"]:nr1["end"]] == "Kraftfahrzeug"


# ----------------------------------------------------------------------------- court decisions
def test_court_spellings_keep_the_offsets():
    """decisions.normalise_court_text: Roman Absatz numbers ("§ 434 I 2" -> "§ 434 Abs. 1 Satz 2"), non-breaking
    spaces and Halbsatz are read in the form the finder knows, and every position maps back into the court's text."""
    from gesetz_graph.decisions import _orig_span, normalise_court_text
    text = "Ein Mangel liegt nach § 434 I 2 Nr. 2 BGB vor; § 73 Abs.\xa01 Satz 1 2. Halbsatz AsylG gilt."
    norm, start, end = normalise_court_text(text)
    assert "§ 434 Abs. 1 Satz 2 Nr. 2 BGB" in norm and "Abs. 1 Satz 1" in norm and "Halbsatz" not in norm
    s = norm.index("§ 434")
    e = norm.index("BGB") + 3
    assert text[slice(*_orig_span(s, e, start, end))] == "§ 434 I 2 Nr. 2 BGB"
    assert len(start) == len(end) == len(norm)
    # the social courts' style without full stops, and "iVm" between two citations
    assert normalise_court_text("gemäß § 160a Abs 5 iVm § 160 Abs 2 Nr 3 SGG; § 202 S 1 SGG")[0] == \
        "gemäß § 160a Abs.5 und § 160 Abs.2 Nr.3 SGG; § 202 Satz 1 SGG"


def test_text_linker_resolves_a_court_citation():
    """link_text.TextLinker on court sentences, against the snapshot of the release (3 Dec 2026):
    - "§ 62 Abs. 3 Satz 1 Nr. 1 AufenthG" and "§ 823 Abs. 1 BGB" are linked to their nodes;
    - "§ 62 Abs. 3 Satz 1 Nr. 5 AufenthG" cites the AufenthG before 2019 (Fluchtgefahr is now in § 62 Abs. 3a/3b;
      § 62 Abs. 3 Satz 1 has fewer items): it is not linked (`sub_reference_not_found`) rather than linked to some
      other node - the version problem the court layer flags with dates;
    - a § without a law ("nach § 5") is `no_law_named`."""
    from gesetz_graph.build_graph import find_code, load_law_list
    from gesetz_graph.link_text import TextLinker
    records = load_law_list()
    linker = TextLinker([find_code(records, "AufenthG"), find_code(records, "BGB")])
    gid = find_code(records, "AufenthG")["graph_id"]
    refs = lambda text: [r for sp in linker.link(text) for r in sp["refs"]]
    assert [r.get("target") for r in refs("Sicherungshaft nach § 62 Abs. 3 Satz 1 Nr. 1 AufenthG")] == [
        f"{gid}::§ 62::Abs 3::Satz 1::Nr 1"]
    assert [r.get("target") for r in refs("ein Anspruch aus § 823 Abs. 1 BGB")] == ["BGB::§ 823::Abs 1"]
    old = refs("Fluchtgefahr gemäß § 62 Abs. 3 Satz 1 Nr. 5 AufenthG")
    assert [r["outcome"] for r in old] == ["sub_reference_not_found"]
    assert [r["outcome"] for r in refs("auch nicht nach § 5.")] == ["no_law_named"]


# ----------------------------------------------------------------------------- snapshots (P4)
def _tiny_graph(law_url: str, paragraphs: dict[str, str]):
    """A one-law graph: Root -> Code -> one Paragraf per key with one Absatz holding the text."""
    g = nx.DiGraph()
    g.add_node("Root", type="Root")
    g.add_node("L", type="Code", code="L", jurabk="L", url=law_url)
    g.add_edge("Root", "L", relation="contains")
    for label, text in paragraphs.items():
        p, a = f"L::{label}", f"L::{label}::Abs 1"
        g.add_node(p, type="Paragraf", code="L", label=label)
        g.add_node(a, type="Absatz", code="L", number="1", text=text)
        g.add_edge("L", p, relation="contains")
        g.add_edge(p, a, relation="contains")
    return g


def test_changes_between_two_snapshots():
    """changes.units + the status rules: the same text is `unchanged`, a new wording `changed` (with the share of words
    kept), a § only in one snapshot `added`/`removed`, and the exact same text under a new number `moved`. Laws are
    aligned by their BJNR number, not by their abbreviation."""
    from gesetz_graph.changes import law_keys, similarity, units
    url = "https://www.gesetze-im-internet.de/l/BJNR012345678.html"
    old = _tiny_graph(url, {"§ 1": "(1) Gilt für alle.", "§ 2": "(1) Alte Fassung des Satzes.", "§ 3": "(1) Bleibt gleich hier.",
                            "§ 5": "(1) Wird verschoben."})
    new = _tiny_graph(url, {"§ 1": "(1) Gilt für alle.", "§ 2": "(1) Neue Fassung des Satzes.", "§ 4": "(1) Ganz neu.",
                            "§ 6": "(1) Wird verschoben."})
    assert set(law_keys(old).values()) == {"BJNR012345678"}
    u_old, u_new = units(old), units(new)
    key = lambda label: ("BJNR012345678", label)
    assert u_old[key("§ 1")]["text"] == u_new[key("§ 1")]["text"]                         # unchanged (via its Absatz)
    assert u_old[key("§ 2")]["text"] != u_new[key("§ 2")]["text"]                         # changed
    assert similarity(u_old[key("§ 2")]["text"], u_new[key("§ 2")]["text"]) == 0.8        # 4 of 5 words kept
    assert key("§ 3") in u_old and key("§ 3") not in u_new and key("§ 4") in u_new        # removed / added
    assert u_old[key("§ 5")]["text"] == u_new[key("§ 6")]["text"]                         # moved: § 5 -> § 6


def test_standalone_converter_writes_one_corpus():
    """gii_to_records.standalone (the QuantLaw snapshots): two official XML files and a table of contents give a corpus
    of two records, each with its abrufdatum; a file whose law is not in the table of contents is skipped."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "preprocess"))
    import shutil
    import tempfile
    from gii_to_records import standalone
    stvo, kaeaano = snapshot_xml("stvo_2013"), snapshot_xml("kaeaano")
    if stvo is None or kaeaano is None:
        pytest.skip("official XML snapshot missing (src/preprocess/fetch_gii_snapshot.py)")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for slug, src in (("stvo_2013", stvo), ("kaeaano", kaeaano), ("unlisted", stvo)):
            (tmp / "items" / slug).mkdir(parents=True)
            shutil.copyfile(src, tmp / "items" / slug / src.name)
        toc = tmp / "toc.xml"
        toc.write_text("<items>" + "".join(f"<item><link>http://www.gesetze-im-internet.de/{s}/xml.zip</link></item>"
                                           for s in ("stvo_2013", "kaeaano")) + "</items>", encoding="utf-8")
        standalone(tmp / "items", toc, tmp / "corpus.jsonl", "01.05.2026")
        recs = [json.loads(line) for line in (tmp / "corpus.jsonl").open(encoding="utf-8")]
    assert sorted(r["jurabk"] for r in recs) == ["KAEAAnO", "StVO 2013"]
    assert all(r["metadaten"]["abrufdatum"] == "01.05.2026" for r in recs)


def test_amendment_events_attribute_the_new_act():
    """amendment_events.law_events on StVO 2013 (QuantLaw history): § 13 changed between the versions of 2019-11-08 and
    2020-04-29, and the act newly named in that version's notes is Art. 1 V v. 20.4.2020 (the StVO amendment of 2020),
    the only new act (single_act). A version that differs only in its builddate is not a change."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "preprocess"))
    from amendment_events import BUILDDATE_RE, law_events
    repo = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "eval" / "quantlaw" / "repo"
    if not (repo / ".git").exists():
        pytest.skip("QuantLaw archive not cloned (paper-v1-plan.md, P4b)")
    assert BUILDDATE_RE.sub(b"", b'<norm builddate="20240101" doknr="X">') == \
        BUILDDATE_RE.sub(b"", b'<norm builddate="20250101" doknr="X">')
    events, _ = law_events((str(repo), "stvo_2013"))
    e = next(x for x in events if x["path"] == "§ 13" and x["window_to"] == "2020-04-29")
    assert (e["change"], e["window_from"], e["act"], e["single_act"]) == (
        "changed", "2019-11-08", "Art. 1 V v. 20.4.2020 I 814", True)
    assert all(x["window_from"] is None or x["window_from"] <= x["window_to"] for x in events)


# ----------------------------------------------------------------------------- ELI (P2)
def test_eli_alignment_by_printed_labels():
    """eli.parse_law + align_law on NeuRIS's LegalDocML.de XML of StVO: § 2 -> art-z2, Abs. 3a -> art-z2_abs-z3a, the
    first item of the list in Satz 2 -> …_liste-n1_listenelem-n1, and the Buchstabe a of Nr. 2 in Satz 4 (a nested list)
    -> …_liste-n3_listenelem-n2_liste-n1_listenelem-n1; the sentences are cut at NeuRIS's `satzende` markers."""
    from gesetz_graph.eli import align_law, parse_law
    xml = Path(os.environ.get("BGKG_TEMP", DATA / "eval" / "tmp")) / "eval" / "neuris" / "probe" / "xml" / "StVO.xml"
    if not xml.exists():
        pytest.skip("NeuRIS probe XML not downloaded (paper-v1-plan.md, P0)")
    g, *_ = build("StVO_2013", "STVO2013")
    parsed = parse_law(xml.read_bytes())
    eids, c = align_law(g, "STVO2013", parsed)
    a = "STVO2013::§ 2::Abs 3a"
    assert (eids["STVO2013::§ 2"], eids[a]) == ("art-z2", "art-z2_abs-z3a")
    assert eids[f"{a}::Satz 2::Nr 1"] == "art-z2_abs-z3a_inhalt-n1_liste-n1_listenelem-n1"
    assert eids[f"{a}::Satz 4::Nr 2::Buchst a"] == "art-z2_abs-z3a_inhalt-n1_liste-n3_listenelem-n2_liste-n1_listenelem-n1"
    assert c["paragraf"] == c["neuris_articles"] and c["nummer"] + c["buchstabe"] + c["unterbuchstabe"] == c["neuris_items"]
    p = next(p for p in parsed["§ 2"]["paragraphs"] if p["num"] == "3a")
    assert p["sentences"][1].startswith("Satz 1 gilt nicht für 1. Nutzfahrzeuge")


def test_eli_laws_matched_by_name_and_date():
    """eli.match_laws: a NeuRIS item needs the law's date of enactment too. Two laws share the abbreviation ELV, one of
    them is in NeuRIS under another abbreviation (found by its title); a law enacted anew keeps its name, and NeuRIS still
    has the old one (left out)."""
    import networkx as nx
    from gesetz_graph.eli import match_laws
    g = nx.DiGraph()
    for code, jurabk, amtabk, label, day in (
            ("ELV", "ELV", None, "Verordnung über Extraktionslösungsmittel", "1991-11-08"),
            ("ELV2004", "ELV 2004", "ELV", "Verordnung über Laufbahnen", "2004-10-25"),
            ("BIMSCHV42026", "BImSchV 4 2026", "4. BImSchV", "Vierte Verordnung", "2026-11-19")):
        g.add_node(code, jurabk=jurabk, amtabk=amtabk, label=label, ausfertigung_datum=day)
        g.add_edge("Root", code)
    item = lambda eli, name, day: {"eli_work": eli, "name": name, "legislation_date": day}   # noqa: E731
    matched, c = match_laws(g, {"ELV": [item("a", "Verordnung über Laufbahnen", "2004-10-25")],
                                "ElmV": [item("b", "Verordnung über Extraktionslösungsmittel", "1991-11-08")],
                                "4. BImSchV": [item("c", "Vierte Verordnung", "2013-05-02")]})
    assert {k: v["eli_work"] for k, v in matched.items()} == {"ELV": "b", "ELV2004": "a"}
    assert (c["matched"], c["not_in_neuris"]) == (2, 1)


if __name__ == "__main__":       # `python test_kg.py` runs the tests with pytest
    sys.exit(pytest.main([__file__, "-q"]))
