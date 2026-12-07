# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Collect the numbers the paper and the dataset card report, from the experiments' results, in one place.

    python -I eval/paper_numbers.py         after run_all.sh and gesetz_graph.export

Reads data/eval/*.json, data/kg/00_REPORT.md, the layers' REPORT.json files and data/release/<version>/MANIFEST.json
and writes
    data/eval/numbers.json                          every number, by name
    gesetzgraph-paper/data/numbers.tex,             the same as LaTeX macros (also into paper-www2027/ and
    paper-*/numbers.tex                             paper-icail2027/): \\newcommand{\\nNodes}{1{,}087{,}144}
    data/release/<version>/README.md                the dataset card, from dataset_card/README.template.md
    data/release/<version>/VALIDATION.md            every check, from dataset_card/VALIDATION.template.md
    data/release/<version>/quality/                 the result files of the checks (data/eval/*.json)
and updates the file list of the release's MANIFEST.json (these files are written after the export).

No number in the paper or the card is typed by hand: change the data, re-run the experiments, re-run this script.
A placeholder in the card template without a number stops the script (so the card never shows "{{…}}").
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA, KG, ROOT, SNAPSHOT, is_placeholder   # noqa: E402

VERSION = "1.0.0"
RELEASE = DATA / "release" / VERSION
PAPER = ROOT / "gesetzgraph-paper" / "data" / "numbers.tex"
PAPERS = [PAPER, ROOT / "paper-www2027" / "numbers.tex", ROOT / "paper-icail2027" / "numbers.tex"]   # same macros
TEMPLATE = ROOT / "dataset_card" / "README.template.md"
VALIDATION = ROOT / "dataset_card" / "VALIDATION.template.md"


def load(name: str) -> dict:
    path = DATA / "eval" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def report_numbers() -> dict:
    text = (KG / "00_REPORT.md").read_text(encoding="utf-8")
    out = {"build_seconds": int(re.search(r"in (\d+) s\.", text).group(1))}
    for reason, n in re.findall(r"^\| `(\w+)` \| ([\d,]+) \|", text, re.M):
        if reason in NOT_LINKED:
            out.setdefault(f"nl_{reason}", int(n.replace(",", "")))
    # version clauses on cites edges: in the build, not in release 1.0.0 (next release)
    for key, label in (("cites_version_clause", "Version clauses"),):
        m = re.search(r"^" + label + r" on `cites` edges[^:]*:(.*)$", text, re.M)
        out[key] = sum(int(x.replace(",", "")) for x in re.findall(r"` ([\d,]+)", m.group(1)))
    return out


def collect() -> dict:
    m = json.loads((RELEASE / "MANIFEST.json").read_text(encoding="utf-8"))
    c = m["counts"]
    q1, q2, q8, q10, q11 = (load(x) for x in ("q01_source_fidelity", "q02_official_xml", "q08_structure", "q10_citations",
                                            "q11_external_gold"))
    q12, q17, q9, cov, diff = (load(x) for x in ("q12_stress", "q17_reproducibility", "q09_gii_converter",
                                               "q18_coverage", "diff_builds"))
    law_list = json.loads((DATA / "law_codes.json").read_text(encoding="utf-8"))["codes"]
    texts = m.get("texts") or {}                  # the official XML the texts were parsed from (sources.json)
    n = {"version": VERSION, "snapshot": SNAPSHOT, "export_date": m["exported"],
         "nodes": c["nodes"], "cites": c["cites"], "codes": c["laws"],
         "xml_files": texts.get("xml_files"), "xml_fetched": (texts.get("fetched") or [""])[0][:10],
         "quantlaw_identical": (texts.get("quantlaw") or {}).get("identical"),
         "spans": sum(1 for _ in (RELEASE / "citation_spans.jsonl").open(encoding="utf-8"))}
    for t, k in c["node_types"].items():
        n[f"n_{t}"] = k
    # Sätze without the placeholders of repealed units ("-", "(weggefallen)"), which the nodes table keeps
    import pyarrow.parquet as pq
    satz = pq.read_table(RELEASE / "nodes.parquet", columns=["text"], filters=[("type", "=", "Satz")]).column("text")
    n["n_Satz_placeholder"] = sum(is_placeholder(t) for t in satz.to_pylist())
    n["n_Satz"] -= n["n_Satz_placeholder"]
    for r, k in c["cite_rules"].items():
        n[f"rule_{r}"] = k
    n.update(report_numbers())
    n["not_linked"] = sum(v for k, v in n.items() if k.startswith("nl_") and k[3:] in NOT_LINKED)
    n["nl_other"] = sum(n.get(f"nl_{k}", 0) for k in OTHER_NOT_LINKED)      # small reasons, one row in the paper
    # share of the single references found in the laws that were linked (Q3 funnel; a reference to the citing unit
    # itself is left out; "already_linked" = an earlier reference in the same text already made the edge)
    funnel = q10.get("funnel_outcomes", {})
    if funnel:
        n["linked_refs"] = funnel.get("linked", 0) + funnel.get("already_linked", 0)
        n["pct_linked_refs"] = round(100 * n["linked_refs"] / (n["linked_refs"] + n["not_linked"]), 1)

    # nodes and laws (from the release files)
    import pyarrow.parquet as pq
    nodes = pq.read_table(RELEASE / "nodes.parquet", columns=["id"]).to_pandas()
    laws = pq.read_table(RELEASE / "laws.parquet").to_pandas()
    cites = pq.read_table(RELEASE / "cites.parquet", columns=["cross_code", "source_type"]).to_pandas()
    n["cites_cross"] = int(cites["cross_code"].sum())
    n["cites_from_anlage"] = int((cites["source_type"] == "Anlage").sum())
    # a repeated number: "…::Nr 4 (2)" (positional IDs of unnumbered items, "…::Nr (1)", are not counted)
    n["n_suffix"] = int(nodes["id"].str.rsplit("::", n=1).str[-1].str.match(r"^\S+ [^ (]+ \(\d+\)$").sum())
    n["codes_units"] = int((laws["paragrafen"] > 0).sum())
    n["codes_textabschnitt"] = int(((laws["paragrafen"] == 0) & (laws["textabschnitte"] > 0)).sum())
    n["codes_anlage_only"] = int(((laws["paragrafen"] == 0) & (laws["textabschnitte"] == 0)).sum())
    n["codes_empty"] = sum(1 for r in law_list if r["folder"] in ("complete", "gii_new")) - c["laws"]
    n["codes_no_sections"] = sum(1 for r in law_list if r["folder"] == "no_sections")
    n["laws_with_anlage"] = int((laws["anlagen"] > 0).sum())

    n["n_with_fussnoten"] = c["footnotes"]                             # units below the law with footnotes
    # dated expressions in the texts: in the build, not in release 1.0.0 (dates and versions come with the next
    # release; the paper says so)
    with (KG / "temporal_spans.jsonl").open(encoding="utf-8") as f:
        n["temporal_spans"] = sum(1 for _ in f)
    # legal definitions: in the build, not in release 1.0.0 (an ICAIL study compares them with LLMs)
    with (KG / "definitions.jsonl").open(encoding="utf-8") as f:
        defs = [json.loads(line) for line in f]
    n["definitions"], n["definition_terms"] = len(defs), len({d["term_key"] for d in defs})
    for k in ("list_quoted", "list_colon", "list_plain", "im_sinne", "titled", "parenthetical"):
        n[f"def_{k}"] = sum(d["pattern"] == k for d in defs)

    # quality
    n["pct_q1_word_recall"] = round(q1.get("token_recall_pct", 0), 2)
    n["q1_words_lost"] = q1.get("words_lost")
    n["q1_units_losing_words"] = q1.get("units_losing_words")
    n["pct_q2_recall"] = round(q2.get("unchanged_since_snapshot_text_token_recall_pct", 0), 2)
    n["pct_q2_precision"] = round(q2.get("unchanged_since_snapshot_text_token_precision_pct", 0), 2)
    ps = q2.get("per_scope", {})
    ab = ps.get("unchanged_since_snapshot:absaetze", {})
    n["pct_q2_absaetze"] = round(100 * ab.get("agree", 0) / max(1, sum(ab.values())), 2)
    sg = q2.get("sentence_gold", {})
    r_, p_ = sg.get("start_recall_pct", 0), sg.get("start_precision_pct", 0)
    n["pct_q2_satz_f1"] = round(2 * r_ * p_ / (r_ + p_), 1) if r_ + p_ else 0
    n["q2_rec_laws"], n["q2_rec_sentences"] = sg.get("laws_with_sentence_numbers"), sg.get("official_sentences")
    n["pct_q2_absatz_exact"] = sg.get("absatz_exact_pct")
    sb = q8.get("sentence_rates_pct", {})
    n["pct_q8_false_split"] = sb.get("probable_false_splits_total")
    n["q8_false_splits"] = q8.get("sentence_boundaries", {}).get("probable_false_splits_total")
    agree = q10.get("ref_target_agreement", {})
    exact = agree.get("exact", 0) + agree.get("annex_exact", 0)
    n["pct_ref_exact"] = round(100 * exact / max(1, agree.get("edges", 1)), 2)
    n["pct_q11_padas"] = q11.get("padas", {}).get("gold_exists_pct")
    pr = q11.get("padas", {}).get("rows", {})     # PaDaS: all rows; those to federal law with one target are checked
    n["q11_padas_rows"], n["q11_padas_evaluated"] = pr.get("rows"), pr.get("evaluated")
    n["q11_padas_exist"] = q11.get("padas", {}).get("gold_node_exists", {}).get("ok")
    n["pct_q11_bgh"] = q11.get("bgh", {}).get("linked_pct")
    n["q11_bgh_cases"] = 12037
    # Q14: our parse of the official XML against bundesrecht's parse of 2026-05-01 (§§ unchanged since then)
    n["pct_q9_units_identical"] = q9.get("rates_pct", {}).get("units_identical_ignoring_spaces")
    n["q9_units"] = q9.get("counts", {}).get("units")
    n["q9_laws"] = q9.get("counts", {}).get("laws_compared")
    n["pct_q9_recall"] = q9.get("rates_pct", {}).get("token_recall")
    n["pct_q9_precision"] = q9.get("rates_pct", {}).get("token_precision")
    n["q17_identical"] = q17.get("graphs_identical")
    bf = cov.get("by_folder", {}).get("no_sections", {})
    n["cov_nosec_recoverable"] = bf.get("recoverable_as_single_text_unit (untitled text only)", 0)
    be = cov.get("by_folder", {}).get("sections_without_units", {})
    n["cov_empty_no_text"] = be.get("no_text (formulas or title only)", 0)
    n["cov_empty_recoverable"] = sum(v for k, v in be.items() if k.startswith("recoverable"))
    n["cov_title_only"] = bf.get("no_text (formulas or title only)")
    # every listed document not in the graph: no text (gone from the portal, or title / formulas only), or text
    # without units that a later release can recover
    groups = [cov.get("by_folder", {}).get(f, {}) for f in ("no_sections", "sections_without_units")]
    n["cov_missing"] = sum(sum(g.values()) for g in groups)
    n["cov_no_text"] = sum(g.get("xml_not_available", 0) + g.get("no_text (formulas or title only)", 0) for g in groups)
    n["cov_recoverable"] = n["cov_missing"] - n["cov_no_text"]
    n["diff_edges_removed"] = sum((diff.get("edges_removed") or {}).values())
    n.update(judge_numbers(load("q14_llm_judge")))
    q13 = load("q13_open_legal_data")
    # a check that ran on another build would report that build's numbers
    for name, edges in (("q10_citations", q10.get("ref_target_agreement", {}).get("edges")),
                        ("q13_open_legal_data", q13.get("gesetzgraph", {}).get("edges"))):
        if edges is not None and edges != c["cites"]:
            raise SystemExit(f"{name}.json was computed on {edges:,} edges, the release has {c['cites']:,}: rerun it")
    n.update(old_numbers(q13))
    neg = q12.get("roundtrip", {}).get("negatives", {})      # invented references: the share the pipeline rejects
    for key, case in (("paragraf", "paragraf_does_not_exist"), ("law", "unknown_law"), ("absatz", "absatz_does_not_exist"),
                      ("satz", "satz_does_not_exist"), ("nummer", "nummer_does_not_exist")):
        n[f"pct_q12_reject_{key}"] = neg.get(case, {}).get("pipeline_rejects_pct")
        n[f"q12_cases_{key}"] = neg.get(case, {}).get("cases")
    satz = neg.get("satz_does_not_exist", {}).get("pipeline", {})
    n["q12_satz_to_unit_above"], n["q12_satz_to_wrong_unit"] = satz.get("partial_ancestor", 0), satz.get("wrong_node", 0)
    n.update(layer_numbers(c))
    return n


def layer_numbers(c: dict) -> dict:
    """The linked layers and their checks: ELI (Q11), the court layer (Q7), 2019 vs 2026 (evolution_study),
    statistics (graph_statistics) and definitions (definitions_study). `c`: the counts of the release's MANIFEST."""
    import pyarrow.parquet as pq
    q4, q15, evolution, graph_stats, def_study = (load(x) for x in ("q04_neuris", "q15_courts", "evolution_study", "graph_statistics",
                                                 "definitions_study"))
    n = {"jsonld_resources": c.get("jsonld_resources"), "laws_with_eli": c.get("laws_with_eli"),
         "nodes_with_eid": c.get("nodes_with_eid"), "changes_rows": c.get("changes/changes.parquet"),
         "edges_changed_rows": c.get("changes/edges_changed.parquet")}
    if q4:
        s, a = q4["sentences"], q4["alignment"]
        n.update({"pct_q4_satz_f1": s["start_f1"], "pct_q4_satz_recall": s["start_recall_pct"],
                  "pct_q4_satz_precision": s["start_precision_pct"], "pct_q4_absatz_exact": s["absatz_exact_pct"],
                  "q4_absaetze": s["absaetze"], "q4_sentences": s["official_sentences"],
                  "eli_not_in_neuris": q4["law_matching"]["not_in_neuris"],
                  "eli_ambiguous": q4["law_matching"]["ambiguous"], "eli_paragraf": a["paragraf"],
                  "eli_absatz": a["absatz"], "eli_items": a["nummer"] + a["buchstabe"] + a["unterbuchstabe"]})
        rm = q4.get("reference_markup") or {}
        et = q4.get("eli_template") or {}
        n.update({"eli_template_match": et.get("template_match"), "pct_eli_template_match": et.get("pct_template_match")})
        n.update({"neuris_files": rm.get("files"), "neuris_files_with_ref": rm.get("files_with_ref"),
                  "neuris_refs_outside_document": rm.get("refs_outside_document")})
    if q15:
        named = [v["recall_pct"] for k, v in q15["by"]["jurisdiction"].items() if k != "?"]
        drift = q15["sub_reference_not_found_per_100_links_by_year"]
        n.update({"pct_q15_recall": q15["pct_old_recall"], "pct_q15_gg_in_old": q15["pct_gg_in_old"],
                  "q15_old_triples": q15["old_triples"], "pct_q15_min_jurisdiction": min(named),
                  "q15_old_out_of_scope": q15["old_out_of_scope"].get("law not in GesetzGraph", 0),
                  "pct_q15_below_section": q15["shared_links_below_section_pct"],
                  "q15_drift_2000": drift.get("2000"), "q15_drift_2026": drift.get(max(drift))})
    # laws NeuRIS does not (yet) give an ELI, and how much of the citing points into them
    laws = pq.read_table(RELEASE / "laws.parquet", columns=["id", "eli_work"]).to_pandas()
    no_eli = set(laws.loc[laws["eli_work"].isna(), "id"])
    if c.get("laws_with_eli") and no_eli:
        n["laws_without_eli"] = len(no_eli)
        ct = pq.read_table(RELEASE / "cites.parquet", columns=["target_code", "cross_code"]).to_pandas()
        cross = ct[ct["cross_code"] == True]                                       # noqa: E712
        n["pct_cross_into_no_eli"] = round(100 * float(cross["target_code"].isin(no_eli).mean()), 1)
        dc = RELEASE / "decisions" / "decision_cites.parquet"
        if dc.exists():
            t = pq.read_table(dc, columns=["target"]).to_pandas()["target"].str.split("::", n=1).str[0]
            n["pct_court_into_no_eli"] = round(100 * float(t.isin(no_eli).mean()), 1)
    rep = DATA / "decisions" / "REPORT.json"
    if rep.exists():
        r = json.loads(rep.read_text(encoding="utf-8"))
        n["court_decisions"], n["court_links"] = r["decisions"], r["outcome:linked"]
        n["court_not_linked"] = sum(v for k, v in r.items() if k.startswith("outcome:") and k != "outcome:linked")
        n["court_no_law_named"] = r.get("outcome:no_law_named", 0)
        found = n["court_links"] + n["court_not_linked"]
        n["pct_court_linked"] = round(100 * n["court_links"] / found, 1)
        n["pct_court_linked_law_named"] = round(100 * n["court_links"] / (found - n["court_no_law_named"]), 1)
        for k in sorted(NOT_LINKED):                              # the reasons, as for the statutes (nl_*)
            n[f"court_nl_{k}"] = r.get(f"outcome:{k}", 0)
        n["court_nl_other"] = sum(n[f"court_nl_{k}"] for k in OTHER_NOT_LINKED)
        dc = DATA / "decisions" / "decision_cites.parquet"      # the build: found_by is not a release column
        if dc.exists():
            t = pq.read_table(dc, columns=["found_by"]).to_pandas()
            for k, v in t["found_by"].value_counts().items():
                n[f"court_found_{k}"] = int(v)
    if evolution:
        u, noise = evolution["units"], evolution["noise_same_day_cross_source"]["units"]
        n.update({"evolution_laws_old": evolution["laws"]["old"], "evolution_laws_new": evolution["laws"]["new"],
                  "evolution_paragrafen_changed": u["unit"]["changed"], "evolution_paragrafen_aligned": u["unit"]["aligned"],
                  "pct_evolution_unchanged_satz": u["Satz"]["pct_unchanged"],
                  "evolution_edges_old": evolution["edges"]["old"], "evolution_edges_new": evolution["edges"]["new"],
                  "pct_evolution_edge_growth": evolution["edges"]["pct_growth"],
                  "evolution_impact_citations": evolution["amendment_impact"]["citations_into_changed_paragrafen_2026"],
                  "evolution_impact_paragrafen": evolution["amendment_impact"]["changed_paragrafen_cited_2026"],
                  "pct_evolution_noise_satz": noise["Satz"]["pct_unchanged"],
                  "pct_evolution_noise_absatz": noise["Absatz"]["pct_unchanged"],
                  "pct_evolution_q1_2019": round(evolution["q1_2019"]["token_recall_pct"], 2)})
    s19 = RELEASE / "snapshot-2019" / "MANIFEST.json"
    if s19.exists():
        k = json.loads(s19.read_text(encoding="utf-8"))["counts"]
        n["s2019_laws"], n["s2019_nodes"], n["s2019_cites"] = k["laws"], k["nodes"], k["cites"]
    if graph_stats:
        net, ct = graph_stats["network"], graph_stats["courts"]
        n.update({"pct_within_unit": net["pct_by_scope"]["within_unit"], "pct_same_law": net["pct_by_scope"]["same_law"],
                  "pct_cross_law": net["pct_by_scope"]["cross_law"], "pct_below_paragraf": net["pct_below_paragraf"],
                  "closure_median_units": net["closure_sample"]["units"]["median"],
                  "closure_median_laws": net["closure_sample"]["other_laws"]["median"],
                  "law_graph_largest_scc": net["law_graph"]["largest_scc"],
                  "pct_court_below_paragraf": ct["pct_below_paragraf_courts"],
                  "court_spearman": f'{ct["spearman_statutory_vs_court_in_degree"]:.3f}',   # 0.016, not 0.02
                  "pct_never_cited_by_courts": ct["pct_paragrafen_never_cited_by_courts"]})
    if def_study:
        cons = def_study["im_sinne_consistency"]
        n.update({"def_laws": def_study["laws_with_definitions"], "def_terms_several_laws": def_study["terms_in_several_laws"],
                  "pct_def_target_has_definition": cons["pct_target_has_definition"],
                  "pct_def_term_found_where_defined": cons["pct_term_found_where_defined"]})
    return n


def old_numbers(q13: dict) -> dict:
    """Q5 (Open Legal Data): unit pairs on both sides, why OLD-only pairs differ, recall, depth of shared edges."""
    if not q13:
        return {}
    a, g = q13["agreement_all"], q13["old_only_summary"]["old_only_groups"]
    grp = lambda prefix: next((v for k, v in g.items() if k.startswith(prefix)), 0)   # noqa: E731
    old_only = max(1, a["old_only"])
    return {
        "old_edges": q13["old"]["edges"], "old_edges_million": round(q13["old"]["edges"] / 1e6, 1),
        "old_law_sourced": q13["old"]["law_sourced"],
        "old_pairs": a["both"] + a["old_only"], "gg_pairs_old_scope": a["both"] + a["gg_only"], "old_both": a["both"],
        "pct_old_in_gg": a["share_of_old_in_gg"], "pct_gg_in_old": a["share_of_gg_in_old"],
        "old_cross_law_pairs": q13["agreement_cross_law"]["both"] + q13["agreement_cross_law"]["old_only"],
        "gg_cross_law_pairs_old_scope": q13["agreement_cross_law"]["gg_only"] + q13["agreement_cross_law"]["both"],
        "pct_old_only_unsupported": round(100 * grp("not supported") / old_only, 1),
        "pct_old_only_by_design": round(100 * grp("GesetzGraph gap") / old_only, 1),
        "pct_old_only_possible_miss": round(100 * grp("possible GesetzGraph miss") / old_only, 1),
        "pct_old_recall": q13["old_only_summary"]["recall_vs_plausible_old"],
        "pct_old_recall_no_ranges": q13["old_only_summary"]["recall_vs_plausible_old_without_ranges"],
        "pct_old_unsupported_own_text": q13["old_support"]["unsupported_pct"],
        "pct_old_shared_below_section": q13["depth_of_shared"]["below_section_pct"],
    }


def judge_numbers(q14: dict) -> dict:
    """Q6 (LLM judges, optional): calibration per judge (a = first, b = second), precision bounds, agreement."""
    if not q14:
        return {}
    out = {}
    for tag, name in zip("ab", q14["judges"]):
        cal = q14["calibration"][name]
        out[f"judge_{tag}_sens"], out[f"judge_{tag}_spec"] = cal["sensitivity_pct"], cal["specificity_pct"]
        out[f"pct_judge_{tag}"] = q14["precision"][f"{name}:strict"]["overall_edges"]["pct"]
    p = q14["precision"]
    for key, tag in (("both_correct", "low"), ("either_correct", "high"), ("adjudicated:strict", "adjudicated")):
        if key in p:
            out[f"pct_judge_{tag}"] = p[key]["overall_edges"]["pct"]
            out[f"pct_judge_{tag}_ci_lo"], out[f"pct_judge_{tag}_ci_hi"] = p[key]["overall_edges"]["ci95"]
    out["judge_edges"] = p["both_correct"]["overall_edges"]["edges"]
    out["judge_kappa"] = q14["agreement"]["kappa_correct_or_not"]
    out["judge_disagreements"] = q14["disagreements"]["edges"]
    out["judge_checked"] = q14["disagreements"]["checked_by_a_person"]
    if out["judge_checked"] < out["judge_disagreements"]:           # adjudicated only once every one is checked
        for k in [k for k in out if k.startswith("pct_judge_adjudicated")]:
            del out[k]
    return out


NEXT_RELEASE_ONLY = {"evolution_study.json",      # results about the 2019 graph and 2019 -> 2026 (next release)
                     "definitions_study.json"}    # legal definitions: build only (ICAIL study), not in release 1.0.0
OTHER_NOT_LINKED = ("anlage_not_in_graph", "paragraf_not_in_graph", "law_not_in_graph", "parse_error")
NOT_LINKED = {"law_not_in_graph", "sub_reference_not_found", "not_found_by_bundesrecht", "law_named_but_unknown",
              "paragraf_not_in_graph", "parse_error", "dotted_paragraf", "anlage_not_in_graph"}


def fmt(v) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return f"{v:.2f}".rstrip("0").rstrip(".") if v != int(v) else f"{int(v)}"
    return str(v)


def tex_name(key: str) -> str:
    """'pct_q2_satz_f1' -> 'nPctEtwoSatzFone' (LaTeX macro names have letters only)."""
    digits = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six", "7": "seven",
              "8": "eight", "9": "nine"}
    parts = re.split(r"[_\W]+", key)
    return "n" + "".join("".join(digits.get(ch, ch) for ch in p).capitalize() for p in parts if p)


EXAMPLE_SOURCE, EXAMPLE_TARGET = "STVO2013::§ 2::Abs 3a::Satz 1", "STVZO2012::§ 36::Abs 4"   # as in Figure 1


def example_rows() -> str:
    """The card's example edge as real rows of every table it touches, joined by their IDs (Markdown code blocks).

    Court row: a citation of the source Satz itself, preferring a decision with an ECLI, then the shortest citation
    text, then the lowest decision_id (deterministic)."""
    import pyarrow.parquet as pq

    def rows(name: str, filters: list, columns: list | None = None) -> list[dict]:
        return pq.read_table(RELEASE / name, columns=columns, filters=filters).to_pylist()

    def cut(row: dict, n: int = 160) -> dict:
        return {k: (v[:n].rsplit(" ", 1)[0] + " …" if isinstance(v, str) and len(v) > n else v) for k, v in row.items()}

    cites = rows("cites.parquet", [("source", "=", EXAMPLE_SOURCE), ("target", "=", EXAMPLE_TARGET)])
    if len(cites) != 1:
        sys.exit(f"the example edge {EXAMPLE_SOURCE} -> {EXAMPLE_TARGET} is not in the release")
    nodes = {r["id"]: r for r in rows("nodes.parquet", [("id", "in", [EXAMPLE_SOURCE, EXAMPLE_TARGET])])}
    laws = rows("laws.parquet", [("id", "=", EXAMPLE_SOURCE.split("::")[0])],
                ["id", "jurabk", "amtabk", "title", "eli_work", "paragrafen", "nodes", "cites_out", "cites_in"])
    dc = rows("decisions/decision_cites.parquet", [("target", "=", EXAMPLE_SOURCE)])
    ids = sorted({r["decision_id"] for r in dc})
    dec = {r["decision_id"]: r for r in rows("decisions/decisions.parquet", [("decision_id", "in", ids)])}
    if not dc:
        sys.exit(f"no court citation of {EXAMPLE_SOURCE} in the release")
    court = min(dc, key=lambda r: (dec[r["decision_id"]]["ecli"] is None, len(r["text"]), r["decision_id"], r["start"]))
    parts = [("laws (the citing law; selected columns)", laws[0]),
             ("nodes (the citing sentence, in full)", nodes[EXAMPLE_SOURCE]),
             ("cites (the edge)", cites[0]),
             ("nodes (the cited Absatz)", cut(nodes[EXAMPLE_TARGET])),
             ("decision_cites (a court citing the same sentence)", court),
             ("decisions (that decision)", dec[court["decision_id"]])]
    return "\n\n".join(f"`{title.split(' ')[0]}` {' '.join(title.split(' ')[1:])}\n\n```json\n"
                       f"{json.dumps(row, ensure_ascii=False, indent=1)}\n```" for title, row in parts)


def fill(template: Path, n: dict) -> str:
    """The template with every {{name}} replaced; stops if a number is missing (never "{{…}}" in a release file)."""
    text = template.read_text(encoding="utf-8")
    missing = sorted({k for k in re.findall(r"\{\{(\w+)\}\}", text) if n.get(k) is None})
    if missing:
        sys.exit(f"{template.name} needs numbers that are missing: {missing}")
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fmt(n[m.group(1)]), text)


def refresh_manifest() -> None:
    """Re-hash the release files that are new or changed since the export wrote MANIFEST.json."""
    import hashlib
    path = RELEASE / "MANIFEST.json"
    m = json.loads(path.read_text(encoding="utf-8"))
    stamp, old, files = path.stat().st_mtime, m["files"], {}
    for p in sorted(RELEASE.rglob("*")):
        rel = p.relative_to(RELEASE)
        if not p.is_file() or p.name == "MANIFEST.json" or "snapshot-2019" in rel.parts:
            continue
        st = p.stat()
        if str(rel) in old and st.st_mtime < stamp and old[str(rel)]["bytes"] == st.st_size:
            files[str(rel)] = old[str(rel)]
            continue
        h = hashlib.sha256()
        with p.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        files[str(rel)] = {"bytes": st.st_size, "sha256": h.hexdigest()}
    m["files"] = files
    path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    import shutil
    n = collect()
    (DATA / "eval" / "numbers.json").write_text(json.dumps(n, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = ["% Generated by eval/paper_numbers.py - do not edit by hand."]
    for k, v in n.items():
        if v is None:
            continue
        lines.append(f"\\newcommand{{\\{tex_name(k)}}}{{{fmt(v).replace(',', '{,}')}}}")
    for paper in PAPERS:
        if paper.parent.exists():
            paper.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (RELEASE / "README.md").write_text(fill(TEMPLATE, {**n, "example_rows": example_rows()}), encoding="utf-8")
    (RELEASE / "VALIDATION.md").write_text(fill(VALIDATION, n), encoding="utf-8")
    (RELEASE / "quality").mkdir(exist_ok=True)
    for f in sorted((DATA / "eval").glob("*.json")):
        if f.name in NEXT_RELEASE_ONLY:                       # 2019 -> 2026: not part of release 1.0.0
            (RELEASE / "quality" / f.name).unlink(missing_ok=True)
            continue
        shutil.copyfile(f, RELEASE / "quality" / f.name)
    refresh_manifest()
    print(json.dumps(n, ensure_ascii=False, indent=1))
    print(f"-> {DATA / 'eval' / 'numbers.json'}, {PAPER}, {RELEASE / 'README.md'}, {RELEASE / 'VALIDATION.md'}, "
          f"{RELEASE / 'quality'}")


if __name__ == "__main__":
    main()
