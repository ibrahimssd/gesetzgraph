# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Tests for the explorer's graph functions (graph_api.py) and its HTTP server.

    python bundesrecht-kg/explorer/tests/test_explorer.py      (or: python -m pytest -q bundesrecht-kg/explorer/tests)

StVO, StVZO and FZV are built with the pipeline's own test helpers (bundesrecht-kg/tests/test_kg.py), so the
tests need no full build, only the preprocessed corpus in bundesrecht-kg/data/.
"""
import json
import sys
import threading
import urllib.request
from collections import defaultdict
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))                         # graph_api, server
sys.path.insert(0, str(HERE.parents[1] / "tests"))           # the pipeline's test helpers

import test_kg                                                # noqa: E402
from graph_api import GraphAPI, law_kind, short_label         # noqa: E402

SATZ = "STVO2013::§ 2::Abs 3a::Satz 1"                        # "… den Anforderungen des § 36 Absatz 4 der StVZO …"


@pytest.fixture(scope="module")
def api():
    from bundesrecht import Bundesrecht
    lib = Bundesrecht(local_path=test_kg.DATA / "hf" / "bundesrecht" / "gesetze.jsonl")
    graph, stats = test_kg.citation_graph(lib, [("StVO_2013", "STVO2013"), ("StVZO_2012", "STVZO2012"),
                                                ("FZV_2023", "FZV2023"), ("StVG", "STVG")])
    graph.add_node("Root", type="Root")
    for code in ("STVO2013", "STVZO2012", "FZV2023", "STVG"):
        graph.add_edge("Root", code, relation="contains")
    spans = defaultdict(list)
    for s in stats.spans:
        spans[s["node"]].append(s)
    return GraphAPI.from_graph(graph, spans)


def test_laws_and_overview(api):
    laws = {l["id"]: l for l in api.laws()}
    assert set(laws) == {"STVO2013", "STVZO2012", "FZV2023", "STVG"}
    assert laws["STVG"]["kind"] == "Gesetz" and laws["FZV2023"]["kind"] == "Verordnung" and laws["STVO2013"]["kind"] == "Ordnung"
    assert laws["STVO2013"]["paragrafen"] > 50 and laws["STVO2013"]["cites_out"] > 100
    ov = api.overview(["STVO2013", "STVZO2012"])
    edge = next(e for e in ov["edges"] if (e["source"], e["target"]) == ("STVO2013", "STVZO2012"))
    assert edge["count"] == api.law_pairs["STVO2013", "STVZO2012"] > 0


def test_children_in_the_order_of_the_law(api):
    assert [c["label"] for c in api.children("STVO2013::§ 2")] == ["Abs 1", "Abs 2", "Abs 3", "Abs 3a", "Abs 4", "Abs 5"]
    assert short_label("BGB::§ 10::Abs 1::Satz 1::Nr 2::Buchst b::Doppelbuchst aa", {"type": "Unterbuchstabe"}) == "aa"


def test_node_has_path_text_spans_and_citations(api):
    n = api.node(SATZ)
    assert [p["label"] for p in n["path"]][0] == "StVO 2013" and n["path"][-1]["id"] == SATZ
    assert "Glatteis" in n["texts"]["own_text"]
    span = next(s for s in n["spans"] if s["text"] == "§ 36 Absatz 4")
    assert n["texts"][span["field"]][span["start"]:span["end"]] == "§ 36 Absatz 4"
    assert span["refs"][0]["outcome"] == "linked"
    cited = {c["id"]: c for c in n["cites_out"]}
    assert cited["STVZO2012::§ 36::Abs 4"]["cross_code"] is True
    assert any(c["id"].startswith("STVO2013::§ 2") for c in api.node("STVZO2012::§ 36::Abs 4")["cites_in"])


def test_citations_are_lifted_to_the_drawn_nodes(api):
    edges = api.visible_edges(["STVO2013::§ 2", "STVZO2012::§ 36"])
    assert [(e["source"], e["target"]) for e in edges] == [("STVO2013::§ 2", "STVZO2012::§ 36")]
    assert edges[0]["count"] >= 1 and edges[0]["cross_code"]
    assert any(x["source"] == SATZ for x in edges[0]["examples"])


def test_search(api):
    assert [h["id"] for h in api.search("§ 2 Abs. 3a Satz 1 StVO")] == [SATZ]
    assert [h["id"] for h in api.search("§ 2 Nr. 18 FZV")] == ["FZV2023::§ 2::Abs 1::Satz 1::Nr 18"]  # Satz skipped
    assert SATZ in [h["id"] for h in api.search("Glatteis", ["STVO2013"])]


def test_kind_of_law_from_the_title():
    assert law_kind("Bürgerliches Gesetzbuch") == "Gesetz"
    assert law_kind("Fahrzeug-Zulassungsverordnung") == "Verordnung"
    assert law_kind("Verordnung zur Durchführung des Straßenverkehrsgesetzes") == "Verordnung"   # first keyword wins
    assert law_kind("Abkommen zwischen der Bundesrepublik Deutschland und …") == "Abkommen"
    assert law_kind("Erlass über die Stiftung des Silbernen Lorbeerblattes") == "Bekanntmachung"
    # "…ordnung" alone is ambiguous: the opening formula decides, otherwise the law is not guessed
    assert law_kind("Zivilprozessordnung") == "Ordnung"
    assert law_kind("Gebührenordnung für Zahnärzte", "Auf Grund des § 15 … verordnet die Bundesregierung") == "Verordnung"
    assert law_kind("Musterordnung", "Der Bundestag hat das folgende Gesetz beschlossen:") == "Gesetz"


def test_root_opens_into_kinds_and_laws(api):
    kinds = {c["id"]: c for c in api.children("Root")}
    assert set(kinds) == {"Root/Gesetz", "Root/Verordnung", "Root/Ordnung"}     # StVO/StVZO: "…Ordnung", no formula given
    assert kinds["Root/Verordnung"]["label"] == "Verordnungen · 1" and kinds["Root/Verordnung"]["type"] == "Group"
    assert [c["id"] for c in api.children("Root/Ordnung")] == ["STVO2013", "STVZO2012"]   # A–Z
    n = api.node("STVG::§ 6")
    assert [g["id"] for g in n["groups"]] == ["Root", "Root/Gesetz"] and n["path"][0]["id"] == "STVG"


def test_citations_between_drawn_groups(api):
    """With only the Root and its two kinds drawn, every citation between a Gesetz and a Verordnung is one of
    the two group edges; together they hold exactly the law-to-law counts."""
    edges = {(e["source"], e["target"]): e["count"] for e in api.visible_edges(["Root", "Root/Gesetz", "Root/Verordnung", "Root/Ordnung"])}
    kind = {"STVG": "Root/Gesetz", "STVO2013": "Root/Ordnung", "STVZO2012": "Root/Ordnung", "FZV2023": "Root/Verordnung"}
    expected = {}
    for (a, b), n in api.law_pairs.items():
        if kind[a] != kind[b]:
            expected[kind[a], kind[b]] = expected.get((kind[a], kind[b]), 0) + n
    assert edges == expected and edges[("Root/Verordnung", "Root/Gesetz")] > 0


def test_dashboard_matches_the_graph(api):
    d = api.dashboard()
    g = api.graph
    assert d["laws"] == 4 and d["nodes"] == g.number_of_nodes()
    assert {x["type"]: x["count"] for x in d["levels"]}["Satz"] == sum(1 for _, x in g.nodes(data=True) if x["type"] == "Satz")
    assert d["cites"] == sum(1 for *_, x in g.edges(data=True) if x["relation"] == "cites")
    assert d["outcomes"]["linked"] == d["cites"]
    assert d["network"]["giant"] == 4 and d["most_cited_laws"][0]["citing_laws"] >= 1
    assert all(x["id"] in g for x in d["examples"]) and any(x["id"].startswith("STVO2013") for x in d["examples"])
    assert api.node("Root")["laws"] == 4


def test_server_answers_json_and_serves_only_static_files(api):
    import server
    server.Handler.api, server.Handler.password = api, None
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        node = json.load(urllib.request.urlopen(f"{base}/api/node?id=" + urllib.parse.quote(SATZ)))
        assert node["id"] == SATZ
        req = urllib.request.Request(f"{base}/api/edges", method="POST", data=json.dumps(
            {"visible": ["STVO2013::§ 2", "STVZO2012::§ 36"]}).encode(), headers={"Content-Type": "application/json"})
        assert json.load(urllib.request.urlopen(req))[0]["target"] == "STVZO2012::§ 36"
        assert b"GesetzGraph Explorer" in urllib.request.urlopen(f"{base}/").read()
        assert json.load(urllib.request.urlopen(f"{base}/api/dashboard"))["laws"] == 4
        with pytest.raises(urllib.error.HTTPError):                           # no way out of static/
            urllib.request.urlopen(f"{base}/../graph_api.py")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{base}/api/node?id=NOPE")
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
