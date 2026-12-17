# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""V5 Citation layer: detection coverage, resolution funnel, ref/target agreement, network sanity (all edges).

    python eval/v05_citations.py        -> data/eval/v05_citations.json

1. Detection coverage (a recall proxy): every citation cue in a text node - "§", "Art."/"Artikel" + number,
   "Absatz"/"Abs." + number, "Satz" + number, "Nummer"/"Nr." + number (not "BGBl. I Nr. 5"), "Buchstabe" +
   letter - is it inside a citation span found by the build (citation_spans.jsonl)?
2. Resolution funnel: what became of every single reference (outcomes in citation_spans.jsonl).
3. Ref/target agreement: each edge's canonical reference (`ref`, e.g. "§ 5 Abs. 1 Nr. 3 StGB") is parsed here,
   independently, and compared with the target's ID level by level: law, §, Abs., Satz, Nr., Buchst.
   exact | linked less deep than cited | a number differs.
4. Network: edges to an ancestor of the citing node; edges into repealed §§ (flag or "(weggefallen)" text);
   cycles between §§ (strongly connected components); in-degree distribution; most cited provisions.
"""
from __future__ import annotations

import json
import random
import re
from collections import Counter, defaultdict

import networkx as nx

from common import KG, children, law_records, load_graph, pct, wilson, write_result

TEXT_TYPES = ("Satz", "Nummer", "Buchstabe", "Unterbuchstabe")
CUES = {
    "§": re.compile(r"§"),
    "Art.": re.compile(r"\b(?:Art\.|Artikels?)\s*\d"),
    "Absatz": re.compile(r"\b(?:Abs\.|Absatz|Absatzes|Absätze)\s*\d"),
    "Satz": re.compile(r"\b(?:Satz|Satzes|Sätze)\s*\d"),
    "Nummer": re.compile(r"(?<!BGBl\. I )(?<!BGBl\. II )(?<!BAnz\. )(?<!ABl\. )(?<!VkBl\. )"
                         r"\b(?:Nr\.|Nummer|Nummern)\s*\d"),
    "Buchstabe": re.compile(r"\b(?:Buchst\.|Buchstabe|Buchstaben)\s*[a-z]\b"),
}
CONTEXT_CLASSES = [   # why a cue may be outside every span: what the text around it says (checked in this order)
    ("eu_or_international", re.compile(r"^.{0,90}?(\((EU|EG|EWG|Euratom)\)|Richtlinie|Verordnung \(|Durchführungsverordnung|"
                                       r"Delegierte|Beschluss|Vertrag|Übereinkommen|Abkommen|Protokoll|AEUV|Charta|"
                                       r"Konvention|Kodex|Regelung Nr|UN-|ADR|RID|ADN|SOLAS|MARPOL|ICAO)", re.S)),
    ("annex_or_table", re.compile(r"(Anlage|Anlagen|Anhang|Anhangs|Kapitel|Teil|Abschnitt|Unterabschnitt|Tabelle|Spalte|"
                                  r"Zeile|Regel|Muster|Vordruck|Gliederung|Anmerkung)\S*\s+[\w.]+\s*,?\s*$")),
    ("amending_act", re.compile(r"^.{0,60}?\b(des|der)\s+(\w+\s+){0,4}(Gesetzes|Verordnung|Gesetz)\s+vom\s+\d", re.S)),
    ("publication_number", re.compile(r"^\S*\s*\d+/\d+")),
    ("typo_or_table", re.compile(r"§\s*§|§§\s+und\s+Nummer")),
]
PUBLICATION_RE = re.compile(r"(BGBl|BAnz|ABl|VkBl|GMBl|BStBl|Bundesanzeiger|Amtsblatt)[^§]{0,25}$")
NUM = r"(?:\d+[a-z]*|[a-z]{1,2})"
UNIT_NUM = r"\d+(?:\.\d+)*[a-z]*"
UNIT_RE = re.compile(rf"^(?P<unit>§|Art\.)\s*(?P<num>{UNIT_NUM}(?:\s*(?:bis|,|und|oder|sowie)\s*{UNIT_NUM})*)(?:\s*ff?\.)?")
IGNORED_LEVEL_RE = re.compile(r"\s+(?:Halbsatz|Halbs\.|Alt\.|Alternative|Var\.|Variante|Unterabs\.)\s+\d+")
LEVEL_GROUP_RE = re.compile(rf"\s+(?P<word>Abs\.|Satz|Nr\.|Buchst\.)\s+(?P<nums>{NUM}(?:\s*(?:bis|,|und|oder|sowie)\s*{NUM})*)")
ID_PART = {"Abs.": "Abs", "Satz": "Satz", "Nr.": "Nr", "Buchst.": "Buchst"}
DEPTH = ["Paragraf", "Absatz", "Satz", "Nummer", "Buchstabe", "Unterbuchstabe"]


def top(counts, n):
    """The n largest counts, ties in name order (Counter.most_common keeps insertion order, which varies per run)."""
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


def node_text(d: dict) -> tuple[str, str, str]:
    """The searched text of a node (own words + ' ' + schluss), and its two fields."""
    own = d.get("own_text", d.get("text")) or ""
    return " ".join(t for t in (own, d.get("schluss")) if t), own, d.get("schluss") or ""


def expand(nums: str) -> tuple[set, list]:
    """'2 bis 10 , 16 oder 17' -> ({'16', '17'}, [(2, 10)]): single values and (from, to) ranges."""
    singles, ranges = set(), []
    parts = re.split(r"\s*(?:,|und|oder|sowie)\s*", nums.strip())
    for part in parts:
        if " bis " in f" {part} ":
            a, _, b = part.partition("bis")
            ranges.append((a.strip(), b.strip()))
        elif part:
            singles.add(part.strip())
    return singles, ranges


def _rank(x: str) -> tuple:
    m = re.match(r"(\d+)([a-z]*)$", x)
    return (int(m.group(1)), m.group(2)) if m else (ord(x[0]) - 96, x[1:]) if x else (0, "")


def allowed(value: str, singles: set, ranges: list) -> bool:
    v = value.lower()
    if v in singles:
        return True
    return any(_rank(a) <= _rank(v) <= _rank(b) or (_rank(a)[0] <= _rank(v)[0] <= _rank(b)[0]) for a, b in ranges)


def parse_ref(ref: str) -> dict | None:
    """'§ 5 Abs. 1 Nr. 3 bis 5 StGB' -> {'unit': '§ 5', 'levels': [('Abs', ({'1'}, [])), ('Nr', (set(), [('3', '5')]))],
    'law': 'StGB'}. A second Buchst. is the Doppelbuchstabe."""
    m = UNIT_RE.match(ref or "")
    if not m:
        return None
    prefix = "§ " if m.group("unit") == "§" else "Art "
    singles, ranges = expand(m.group("num"))
    unit = (prefix, singles, ranges)
    pos, levels, buchst = m.end(), [], 0
    while True:
        im = IGNORED_LEVEL_RE.match(ref, pos)
        if im:
            pos = im.end()
            continue
        lm = LEVEL_GROUP_RE.match(ref, pos)
        if not lm:
            break
        part = ID_PART[lm.group("word")]
        if part == "Buchst":
            buchst += 1
            part = "Doppelbuchst" if buchst == 2 else part
        levels.append((part, expand(lm.group("nums"))))
        pos = lm.end()
    law = ref[pos:].strip()
    return {"unit": unit, "levels": levels, "law": law} if law else None


def main() -> None:
    g = load_graph()
    random.seed(0)
    code_of = {r["jurabk"]: r["graph_id"] for r in law_records()}
    code_of.update({g.nodes[c]["jurabk"]: c for c in g.successors("Root")})
    without_year = defaultdict(set)                      # "VAG" for "VAG 2016", where unique
    for jurabk, c in list(code_of.items()):
        without_year[re.sub(r"\s+\d{4}$", "", jurabk)].add(c)
    for short, codes in without_year.items():
        if len(codes) == 1:
            code_of.setdefault(short, next(iter(codes)))

    # ---------------------------------------------------------------- 1. detection coverage
    spans_by_node = defaultdict(list)
    outcomes = Counter()
    refs_per_span = Counter()
    with (KG / "citation_spans.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            spans_by_node[r["node"]].append(r)
            refs_per_span[min(len(r["refs"]), 5)] += 1
            for x in r["refs"]:
                outcomes[x["outcome"]] += 1
    cue_total, cue_covered = Counter(), Counter()
    cue_uncovered_kind = defaultdict(Counter)
    uncovered = defaultdict(list)
    for n, d in g.nodes(data=True):
        if d["type"] not in TEXT_TYPES:
            continue
        text, own, schluss = node_text(d)
        intervals = []
        for s in spans_by_node.get(n, []):
            off = 0 if s["field"] != "schluss" else (len(own) + 1 if own else 0)
            intervals.append((s["start"] + off, s["end"] + off))
        for cue, rx in CUES.items():
            for m in rx.finditer(text):
                if cue == "Nummer" and PUBLICATION_RE.search(text[max(0, m.start() - 30):m.start()]):
                    continue
                cue_total[cue] += 1
                if any(a <= m.start() < b for a, b in intervals):
                    cue_covered[cue] += 1
                else:
                    before, after = text[max(0, m.start() - 45):m.start()], text[m.end():m.end() + 100]
                    kind = "other"
                    for name, rx_c in CONTEXT_CLASSES:
                        probe = before if name == "annex_or_table" else (
                            text[max(0, m.start() - 3):m.end() + 3] if name == "typo_or_table" else after)
                        if rx_c.search(probe):
                            kind = name
                            break
                    cue_uncovered_kind[cue][kind] += 1
                    if len(uncovered[f"{cue}:{kind}"]) < 2000:
                        uncovered[f"{cue}:{kind}"].append({"node": n, "context": text[max(0, m.start() - 60):m.end() + 60]})
    coverage = {}
    for c in CUES:
        other = cue_uncovered_kind[c]["other"]
        coverage[c] = {"cues": cue_total[c], "covered": cue_covered[c], "pct": pct(cue_covered[c], cue_total[c]),
                       "uncovered_by_context": dict(cue_uncovered_kind[c]),
                       "in_scope_cues": cue_covered[c] + other,
                       "in_scope_coverage_pct": pct(cue_covered[c], cue_covered[c] + other),
                       "in_scope_ci95": wilson(cue_covered[c], cue_covered[c] + other)}

    # ---------------------------------------------------------------- 3. ref/target agreement
    agree = Counter()
    by_level = Counter()
    shallow_satz = Counter()
    examples = defaultdict(list)
    for s, t, e in g.edges(data=True):
        if e["relation"] != "cites":
            continue
        agree["edges"] += 1
        if e.get("anlage_from_graph"):              # an annex citation ("Anlage 1 zu § 7 ARegV"): own check
            ref, label = e.get("ref", ""), t.split("::", 1)[1]
            bare = re.match(r"(?:Anlage|Anhang)(?: zu| \S+$)", ref) and not re.match(r"(?:Anlage|Anhang) [\dIVX]", ref)
            same_annex = ref.startswith(label + " ") or ref == label or bool(bare)
            agree["annex_exact" if same_annex else "annex_label_differs"] += 1
            if not same_annex and len(examples["annex_label_differs"]) < 15:
                examples["annex_label_differs"].append({"src": s, "ref": e["ref"], "target": t})
            continue
        p = parse_ref(e.get("ref", ""))
        if not p:
            agree["ref_unparsed"] += 1
            if len(examples["ref_unparsed"]) < 10:
                examples["ref_unparsed"].append(e.get("ref"))
            continue
        parts = t.split("::")
        code = parts[0]
        flags = [f for f in ("absatz_from_graph", "satz_from_graph", "nummer_from_graph") if e.get(f)]
        if code_of.get(p["law"]) != code:
            agree["law_differs"] += 1
            if len(examples["law_differs"]) < 15:
                examples["law_differs"].append({"src": s, "ref": e["ref"], "target": t})
            continue
        prefix, u_singles, u_ranges = p["unit"]
        label = parts[1].split(" (")[0]
        if not (label.startswith(prefix) and allowed(label[len(prefix):], u_singles, u_ranges)):
            agree["unit_differs"] += 1
            if len(examples["unit_differs"]) < 15:
                examples["unit_differs"].append({"src": s, "ref": e["ref"], "target": t})
            continue
        target_parts = {}
        for x in parts[2:]:
            kind, _, num = x.partition(" ")
            target_parts[kind] = num.split(" (")[0]
        status = "exact"
        if flags == ["nummer_from_graph"]:          # "Nr. 2a" read as "Nr. 2 Buchst. a": target Nummer 2a
            p["levels"] = [(k, v) for k, v in p["levels"] if k != "Buchst"]
        for kind, (singles, ranges) in p["levels"]:
            have = target_parts.get(kind)
            if have is None:
                status = "shallower"
                by_level[f"missing_{kind}"] += 1
                if kind == "Satz" and g.nodes[t]["type"] == "Absatz" and len(singles) == 1 and not ranges:
                    cited = next(iter(singles))
                    k = sum(1 for c in children(g, t) if g.nodes[c]["type"] == "Satz")
                    shallow_satz["graph_has_fewer_saetze" if cited.isdigit() and int(cited) > k
                                 else "graph_has_the_satz"] += 1
                    if cited.isdigit() and int(cited) > k:
                        shallow_satz[f"cited_minus_graph_{min(int(cited) - k, 4)}"] += 1
                break
            if not allowed(have, singles, ranges) and not (kind == "Nr" and any(
                    have.lower().startswith(x) for x in singles)):
                status = "number_differs"
                by_level[f"differs_{kind}"] += 1
                break
        agree[status] += 1
        agree[f"{status}_from_graph" if flags else f"{status}_bundesrecht"] += 1
        if status != "exact" and len(examples[status]) < 25:
            examples[status].append({"src": s, "ref": e["ref"], "target": t, "flags": flags})

    # ---------------------------------------------------------------- 4. network
    parent = {}
    for s, t, e in g.edges(data=True):
        if e["relation"] == "contains":
            parent[t] = s

    def ancestors(n):
        while n in parent:
            n = parent[n]
            yield n

    def paragraf_of(n):
        for a in [n, *ancestors(n)]:
            if g.nodes[a]["type"] == "Paragraf":
                return a
        return None

    repealed = set()
    for n, d in g.nodes(data=True):
        if d["type"] == "Paragraf":
            body = " ".join(g.nodes[c].get("text", "") for c in children(g, n)).strip().lower()
            if d.get("repealed") in (True, "True") or body in ("(weggefallen)", "weggefallen") or (
                    "weggefallen" in (d.get("titel") or "").lower() and len(body) < 6):
                repealed.add(n)
    net = Counter()
    anc_kind = Counter()
    par_graph = nx.DiGraph()
    in_deg = Counter()
    rep_examples = []
    for s, t, e in g.edges(data=True):
        if e["relation"] != "cites":
            continue
        in_deg[t] += 1
        anc = set(ancestors(s))
        if t in anc:
            net["to_ancestor"] += 1
            anc_kind[g.nodes[t]["type"]] += 1
        ps, pt = paragraf_of(s), paragraf_of(t)
        if pt in repealed:
            net["into_repealed_paragraf"] += 1
            net["into_repealed_cross_law" if e["cross_code"] else "into_repealed_same_law"] += 1
            if len(rep_examples) < 400:
                rep_examples.append({"src": s, "ref": e["ref"], "target": t})
        if ps and pt and ps != pt:
            par_graph.add_edge(ps, pt)
    sccs = [c for c in nx.strongly_connected_components(par_graph) if len(c) > 1]
    sccs.sort(key=len, reverse=True)
    deg = sorted(in_deg.values())
    q = lambda p: deg[int(p * (len(deg) - 1))]
    cited_nodes = len(in_deg)
    text_nodes = sum(1 for _, d in g.nodes(data=True) if d["type"] in TEXT_TYPES)
    citing_nodes = len({s for s, _, e in g.edges(data=True) if e["relation"] == "cites"})

    result = {
        "detection_coverage": coverage,
        "uncovered_samples": {c: random.sample(v, min(30, len(v))) for c, v in uncovered.items()},
        "funnel_outcomes": dict(outcomes.most_common()), "spans": sum(refs_per_span.values()),
        "refs_per_span": dict(sorted(refs_per_span.items())),
        "ref_target_agreement": dict(agree), "disagreement_by_level": dict(by_level),
        "shallower_satz_edges": dict(shallow_satz),
        "agreement_examples": examples,
        "network": {**net, "to_ancestor_by_target_type": dict(anc_kind), "repealed_paragrafen": len(repealed),
                    "paragraf_graph_nodes": par_graph.number_of_nodes(), "paragraf_graph_edges": par_graph.number_of_edges(),
                    "cycles_scc_count": len(sccs), "paragrafen_in_cycles": sum(len(c) for c in sccs),
                    "largest_scc": len(sccs[0]) if sccs else 0,
                    "largest_scc_laws": top(Counter(n.split("::")[0] for n in (sccs[0] if sccs else [])), 8),
                    "cited_nodes": cited_nodes, "citing_nodes": citing_nodes, "text_nodes": text_nodes,
                    "in_degree": {"p50": q(.5), "p90": q(.9), "p99": q(.99), "max": deg[-1]},
                    "most_cited": top(in_deg, 15)},
        "into_repealed_sample": random.sample(rep_examples, min(30, len(rep_examples))),
    }
    write_result("v05_citations", result)
    for c, v in coverage.items():
        print(f"coverage {c:10} {v['covered']:>8}/{v['cues']:<8} {v['pct']}%  in scope {v['in_scope_coverage_pct']}%"
              f"  uncovered: {v['uncovered_by_context']}")
    print("funnel", result["funnel_outcomes"])
    print("agreement", result["ref_target_agreement"], result["disagreement_by_level"], result["shallower_satz_edges"])
    print("network", {k: v for k, v in result["network"].items() if k not in ("most_cited",)})


if __name__ == "__main__":
    main()
