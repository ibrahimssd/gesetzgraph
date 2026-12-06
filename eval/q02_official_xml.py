# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Q1, Q9 Official XML: the graph and its corpus compared with the official XML of gesetze-im-internet.de (GII).

    python -I eval/q02_official_xml.py             -> data/eval/q02_official_xml.json

The XML is that of common.GII_SNAPSHOT (src/preprocess/fetch_gii_snapshot.py).

The XML is parsed here, independently of the corpus and the builder: per norm `enbez` (the § label), the
Absätze (`Content/P`, numbered "(n)"), the list items (`DL/DT`: "1." Nummer, "a)" Buchstabe, "aa)"
Unterbuchstabe, "-" dash) and the text (official sentence numbers `<SUP class="Rec">` left out).

1. Three-way comparison per §: graph vs GII and corpus vs GII for the § set, the numbered Absätze, the list
   items and the text (token recall and precision; "same" = both >= 99%). A difference where the corpus agrees
   with GII but the graph does not is the builder's; where the corpus differs too it is the converter's or the law
   changed after the snapshot (laws amended later are flagged from GII's `standangabe`; when the corpus is parsed
   from the same day's XML, as in release 1.0.0, no law is).
2. Sentence gold: laws whose XML numbers the sentences (`<SUP class="Rec">n</SUP>`, e.g. EStG): the graph's
   Sätze of each such Absatz against the official sentences (count, and sentence starts matched by their
   first five words).
3. The laws' own references that the build could not place ("Abs. 2 not found in § 6", 20,297): does the
   official text have that Absatz / Nummer / Buchstabe?  yes = a gap in the data; no = the law cites
   something that does not exist (or the law named is wrong).
4. §§ without any text in the graph (638) and citations into repealed §§: what does GII show?
"""
from __future__ import annotations

import json
import random
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (KG, SNAPSHOT, gii_xml_path, TOKEN_RE, children, corpus_record, law_records, load_graph, overlap,  # noqa: E402
                    pct, tokens, wilson, write_result)
from q01_source_fidelity import corpus_strings, graph_strings                                                  # noqa: E402
from q10_citations import parse_ref                                                                           # noqa: E402
from gesetz_graph.tree import unit_label                                                                      # noqa: E402

ABS_RE = re.compile(r"^\s*\((\d+[a-z]*)\)")
DATE_RE = re.compile(r"v(?:om)?\.?\s*(\d{1,2})\.(\d{1,2})\.(\d{4})")
NR_RE, BU_RE, UB_RE = re.compile(r"^\d+[a-z]*\.$"), re.compile(r"^[a-z]\)$"), re.compile(r"^([a-z])\1\)$")
SKIP_TAGS = {"FnR", "TOC", "Title"}


# ------------------------------------------------------------------------------------------------ GII parsing
def text_of(el, skip_rec: bool = True) -> str:
    """The text of an element; official sentence numbers (SUP class=Rec) and footnote marks are left out."""
    parts = [el.text or ""]
    for ch in el:
        if not ((ch.tag == "SUP" and ch.get("class") == "Rec" and skip_rec) or ch.tag in SKIP_TAGS):
            parts.append(text_of(ch, skip_rec))
        parts.append(ch.tail or "")
    return " ".join(p for p in parts if p)


def rec_sentences(p) -> list[str]:
    """The official sentences of a P that numbers them: a new sentence starts at each <SUP class="Rec">; the text
    before the first mark (the "(1) " marker) goes in front of sentence 1."""
    chunks = [""]

    def walk(el):
        chunks[-1] += " " + (el.text or "")
        for ch in el:
            if ch.tag == "SUP" and ch.get("class") == "Rec":
                chunks.append("")
            elif ch.tag == "DL":                     # a list belongs to the sentence it is in (marks inside
                chunks[-1] += " " + text_of(ch)       # number the sentences of a list item, not of the Absatz)
            elif ch.tag not in SKIP_TAGS:
                walk(ch)
            chunks[-1] += " " + (ch.tail or "")
    walk(p)
    head, sentences = chunks[0], chunks[1:]
    if sentences:
        sentences[0] = head + " " + sentences[0]
    else:
        sentences = [head]
    return [" ".join(x.split()) for x in sentences if x.strip()]


def item_kind(marker: str) -> str:
    m = (marker or "").strip()
    if NR_RE.match(m):
        return "Nummer"
    if UB_RE.match(m):
        return "Unterbuchstabe"
    if BU_RE.match(m):
        return "Buchstabe"
    if m in ("-", "–", "—", "•", "·"):
        return "dash"
    return "other"


def parse_gii(path: Path) -> dict:
    root = ET.parse(path).getroot()
    dates = []
    norms = defaultdict(list)                   # unit label -> [norm data] (labels can repeat)
    for norm in root.findall("norm"):
        meta = norm.find("metadaten")
        for sk in meta.findall("standangabe/standkommentar") if meta is not None else []:
            for d, m, y in DATE_RE.findall(sk.text or ""):
                dates.append(f"{y}-{int(m):02d}-{int(d):02d}")
        enbez = meta.findtext("enbez") if meta is not None else None
        label = unit_label(enbez or "")
        if not label:
            continue
        content = norm.find("textdaten/text/Content")
        ps = content.findall("P") if content is not None else []
        items = Counter(item_kind(dt.text) for dt in (content.iter("DT") if content is not None else []))
        text = text_of(content) if content is not None else ""
        absaetze, recs, abs_items = [], {}, defaultdict(set)
        for p in ps:
            m = ABS_RE.match(p.text or "")
            if m:
                absaetze.append(m.group(1))
            for dl in p.findall("DL"):                # "(2a) …" right after a list: an Absatz of its own
                mt = ABS_RE.match(dl.tail or "")
                if mt:
                    absaetze.append(mt.group(1))
            abs_items[m.group(1) if m else None] |= {(dt.text or "").strip() for dt in p.iter("DT")}
            if any(x.get("class") == "Rec" for x in p.findall("SUP")):
                recs[m.group(1) if m else None] = rec_sentences(p)
        titel = meta.findtext("titel") if meta is not None else ""
        norms[label].append({"absaetze": absaetze, "items": items, "text": text, "recs": recs, "abs_items": abs_items,
                             "p_count": len(ps), "titel": titel or "",
                             "weggefallen": "weggefallen" in (titel or "").lower() or
                                            " ".join(text.split()).lower() in ("(weggefallen)", "weggefallen", "-")})
    return {"latest_change": max(dates) if dates else None, "norms": norms}


# ------------------------------------------------------------------------------------------------ graph / corpus side
def graph_side(g, par: str) -> dict:
    absaetze, items = [], Counter()
    stack = [par]
    while stack:
        n = stack.pop()
        d = g.nodes[n]
        if d["type"] == "Absatz" and d.get("is_absatz_numbered"):
            absaetze.append(str(d["number"]))
        elif d["type"] in ("Nummer", "Buchstabe", "Unterbuchstabe"):
            items["dash" if str(d.get("number", "")).startswith("(") else d["type"]] += 1
        stack.extend(children(g, n))
    strings, _ = graph_strings(g, par)
    return {"absaetze": sorted(absaetze), "items": items, "text": " ".join(strings)}


def corpus_side(section: dict) -> dict:
    absaetze, items = [], Counter()
    for a in section.get("content") or []:
        m = ABS_RE.match(a.get("absatz") or "")
        if m:
            absaetze.append(m.group(1))

        def walk(lst, key):
            for it in lst or []:
                marker = (it.get("text") or "").split(" ", 1)[0]
                kind = item_kind(marker)
                items[kind if kind != "other" else {"nummer": "Nummer", "buchstaben": "Buchstabe",
                                                    "unterbuchstaben": "Unterbuchstabe"}[key]] += 1
                walk(it.get("buchstaben"), "buchstaben")
                walk(it.get("unterbuchstaben"), "unterbuchstaben")
        walk(a.get("nummer"), "nummer")
    return {"absaetze": sorted(absaetze), "items": items, "text": " ".join(corpus_strings(section.get("content") or []))}


def same_text(a: str, b: str) -> tuple[bool, float, float]:
    common, na, nb = overlap(tokens(a), tokens(b))
    r, p = (common / na if na else 1.0), (common / nb if nb else 1.0)
    return r >= .99 and p >= .99, r, p


LEFTOVER_NUMBER_RE = re.compile(r"^\s*\d{1,2}\s+(?=[A-ZÄÖÜ§])")


def start_sig(text: str) -> tuple:
    """The first five words of a sentence (Absatz marker and a leftover sentence number "6 Für …" removed)."""
    toks = TOKEN_RE.findall(LEFTOVER_NUMBER_RE.sub("", ABS_RE.sub("", text or "")))
    return tuple(toks[:5])


# ------------------------------------------------------------------------------------------------ main
def main() -> None:
    g = load_graph()
    random.seed(9)
    built = set(g.successors("Root"))
    recs = [r for r in law_records() if r["graph_id"] in built]
    res = defaultdict(Counter)
    examples = defaultdict(list)
    sat = Counter()
    sat_examples = []
    gii_cache = {}
    laws_changed = 0
    text_builder = []
    for rec in recs:
        code = rec["graph_id"]
        path = gii_xml_path(rec)
        if not path.exists():
            res["laws"]["no_xml"] += 1
            continue
        try:
            gii = parse_gii(path)
        except ET.ParseError:
            res["laws"]["xml_parse_error"] += 1
            continue
        gii_cache[code] = gii
        changed = bool(gii["latest_change"] and gii["latest_change"] > SNAPSHOT)
        laws_changed += changed
        scope = "changed_after_snapshot" if changed else "unchanged_since_snapshot"
        res["laws"][scope] += 1
        record = corpus_record(rec)
        seen = Counter()
        graph_units = set()
        for section in record.get("sections") or []:
            label = unit_label(section.get("paragraf"))
            if not label:
                continue
            seen[label] += 1
            par = f"{code}::{label}" + (f" ({seen[label]})" if seen[label] > 1 else "")
            graph_units.add(label)
            official = gii["norms"].get(label, [])
            if len(official) < seen[label]:
                res[scope]["unit_not_in_gii"] += 1
                if len(examples["unit_not_in_gii"]) < 15:
                    examples["unit_not_in_gii"].append(par)
                continue
            o = official[seen[label] - 1]
            gs, cs = graph_side(g, par), corpus_side(section)
            res[scope]["units"] += 1
            for metric, gv, cv, ov in (
                    ("absaetze", gs["absaetze"], cs["absaetze"], sorted(o["absaetze"])),
                    ("items_total", sum(gs["items"].values()), sum(cs["items"].values()), sum(o["items"].values())),
                    ("items_by_type", dict(gs["items"]), dict(cs["items"]), dict(o["items"]))):
                key = _attribute(gv == ov, cv == ov)
                res[f"{scope}:{metric}"][key] += 1
                if key in ("builder_differs", "corpus_differs_graph_agrees") and len(examples[f"{metric}:{key}"]) < 12:
                    examples[f"{metric}:{key}"].append({"unit": par, "graph": gv, "corpus": cv, "gii": ov})
            g_same, gr, gp = same_text(o["text"], gs["text"])
            c_same, cr, cp = same_text(o["text"], cs["text"])
            key = _attribute(g_same, c_same)
            res[f"{scope}:text"][key] += 1
            res[f"{scope}:text_tokens"]["gii"] += sum(tokens(o["text"]).values())
            res[f"{scope}:text_tokens"]["graph_common"] += overlap(tokens(o["text"]), tokens(gs["text"]))[0]
            res[f"{scope}:text_tokens"]["graph"] += sum(tokens(gs["text"]).values())
            if key == "builder_differs" and scope == "unchanged_since_snapshot":
                text_builder.append(par)
            if key in ("builder_differs",) and len(examples[f"text:{key}"]) < 20:
                examples[f"text:{key}"].append({"unit": par, "graph_recall": round(gr, 3), "graph_precision": round(gp, 3),
                                                "corpus_recall": round(cr, 3), "corpus_precision": round(cp, 3)})
            # 2. sentence gold
            for abs_num, sentences in o["recs"].items():
                node = f"{par}::Abs {abs_num}" if abs_num else None
                if node is None:
                    absaetze = [c for c in children(g, par) if g.nodes[c]["type"] == "Absatz"]
                    node = absaetze[0] if len(absaetze) == 1 else None
                if node is None or node not in g:
                    sat["absatz_not_matched"] += 1
                    continue
                saetze = [g.nodes[c].get("text", "") for c in children(g, node) if g.nodes[c]["type"] == "Satz"]
                official_starts = [start_sig(s) for s in sentences]
                graph_starts = [start_sig(s) for s in saetze]
                matched = sum((Counter(official_starts) & Counter(graph_starts)).values())
                sat["graph_saetze_with_leftover_number"] += sum(1 for x in saetze if LEFTOVER_NUMBER_RE.match(x))
                sat["absaetze"] += 1
                sat["official_sentences"] += len(sentences)
                sat["graph_saetze"] += len(saetze)
                sat["starts_matched"] += matched
                sat["same_count"] += len(sentences) == len(saetze)
                exact = len(sentences) == len(saetze) and matched == len(sentences)
                sat["absatz_exact"] += exact
                if not exact:
                    sat["graph_fewer" if len(saetze) < len(sentences) else "graph_more" if len(saetze) > len(sentences)
                        else "same_count_other_starts"] += 1
                    if len(sat_examples) < 400:
                        sat_examples.append({"absatz": node, "official": len(sentences), "graph": len(saetze),
                                             "official_starts": [" ".join(s) for s in official_starts][:8],
                                             "graph_starts": [" ".join(s) for s in graph_starts][:8]})
        for label, lst in gii["norms"].items():
            if label not in graph_units:
                res[scope]["gii_unit_not_in_graph"] += 1
                if len(examples["gii_unit_not_in_graph"]) < 15:
                    examples["gii_unit_not_in_graph"].append(f"{code}::{label}")

    result = {"laws": dict(res["laws"]), "per_scope": {k: dict(v) for k, v in res.items() if k != "laws"},
              "examples": examples, "text_builder_differs_unchanged_laws": text_builder}
    for scope in ("unchanged_since_snapshot", "changed_after_snapshot"):
        t = res[f"{scope}:text_tokens"]
        result[f"{scope}_text_token_recall_pct"] = pct(t["graph_common"], t["gii"], 3)
        result[f"{scope}_text_token_precision_pct"] = pct(t["graph_common"], t["graph"], 3)
    result["sentence_gold"] = {**dict(sat),
                               "start_recall_pct": pct(sat["starts_matched"], sat["official_sentences"]),
                               "start_precision_pct": pct(sat["starts_matched"], sat["graph_saetze"]),
                               "absatz_exact_pct": pct(sat["absatz_exact"], sat["absaetze"]),
                               "absatz_exact_ci95": wilson(sat["absatz_exact"], sat["absaetze"]),
                               "laws_with_sentence_numbers": sum(1 for gii in gii_cache.values()
                                                                 if any(o["recs"] for lst in gii["norms"].values() for o in lst))}
    result["sentence_gold_examples"] = random.sample(sat_examples, min(30, len(sat_examples)))
    result["unplaced_references"] = unplaced_references(g, gii_cache)
    result["no_text_and_repealed"] = no_text_and_repealed(g, gii_cache)
    write_result("q02_official_xml", result)
    print("laws", result["laws"])
    for k, v in result["per_scope"].items():
        print(f"{k:45} {v}")
    print("text tokens unchanged:", result["unchanged_since_snapshot_text_token_recall_pct"],
          result["unchanged_since_snapshot_text_token_precision_pct"])
    print("sentence gold", {k: v for k, v in result["sentence_gold"].items()})
    print("unplaced references", result["unplaced_references"]["summary"])
    print("no text / repealed", {k: v for k, v in result["no_text_and_repealed"].items() if not k.endswith("examples")})


def _attribute(graph_same: bool, corpus_same: bool) -> str:
    if graph_same:
        return "agree" if corpus_same else "corpus_differs_graph_agrees"
    return "builder_differs" if corpus_same else "source_or_version_differs"


def unplaced_references(g, gii_cache: dict) -> dict:
    """Cited sub-levels the build did not find: does the official text have them?"""
    code_of = {r["jurabk"]: r["graph_id"] for r in law_records()}
    out, examples = Counter(), defaultdict(list)
    with (KG / "citation_spans.jsonl").open(encoding="utf-8") as f:
        for line in f:
            span = json.loads(line)
            for x in span["refs"]:
                if x["outcome"] != "sub_reference_not_found":
                    continue
                note = x.get("note", "")
                level = note.split(" ", 1)[0]
                p = parse_ref(x.get("ref", ""))
                if not p:
                    out["ref_unparsed"] += 1
                    continue
                code = code_of.get(p["law"]) or code_of.get(re.sub(r"\s+\d{4}$", "", p["law"]))
                prefix, singles, ranges = p["unit"]
                if not code or code not in gii_cache or len(singles) != 1 or ranges:
                    out["not_checkable"] += 1
                    continue
                label = prefix + next(iter(singles))
                norms = gii_cache[code]["norms"].get(label)
                if not norms:
                    out["paragraf_not_in_gii"] += 1
                    continue
                o = norms[0]
                cited = dict((k, v) for k, v in p["levels"])
                want = {"Abs.": "Abs", "Nr.": "Nr", "Buchst.": "Buchst", "Unterbuchst.": "Doppelbuchst",
                        "Satz": "Satz"}.get(level)
                if want not in cited or len(cited[want][0]) != 1 or cited[want][1]:
                    out["not_checkable"] += 1
                    continue
                value = next(iter(cited[want][0]))
                if want == "Abs":
                    has = value in o["absaetze"]
                elif want in ("Nr", "Buchst", "Doppelbuchst"):
                    marker = f"{value}." if want == "Nr" else f"{value})"
                    abs_cited = cited.get("Abs")
                    if abs_cited and len(abs_cited[0]) == 1 and next(iter(abs_cited[0])) in o["abs_items"]:
                        has = marker in o["abs_items"][next(iter(abs_cited[0]))]
                    else:
                        has = any(marker in v for v in o["abs_items"].values())
                else:
                    out["satz_not_checkable"] += 1
                    continue
                key = f"{want}:{'official_text_has_it' if has else 'official_text_lacks_it'}"
                out[key] += 1
                if len(examples[key]) < 10:
                    examples[key].append({"src": span["node"], "ref": x["ref"], "note": note})
    has = sum(v for k, v in out.items() if k.endswith("has_it"))
    lacks = sum(v for k, v in out.items() if k.endswith("lacks_it"))
    return {"summary": {**dict(out), "checked": has + lacks, "official_has_it_pct": pct(has, has + lacks)},
            "examples": examples}


def _subtree_has_text(g, node: str) -> bool:
    stack = list(children(g, node))
    while stack:
        n = stack.pop()
        d = g.nodes[n]
        if (d.get("text") or d.get("own_text") or d.get("schluss") or "").strip():
            return True
        stack.extend(children(g, n))
    return False


def no_text_and_repealed(g, gii_cache: dict) -> dict:
    out, examples = Counter(), defaultdict(list)
    for n, d in g.nodes(data=True):
        if d["type"] != "Paragraf":
            continue
        code, label = n.split("::")[0], n.split("::")[1].split(" (")[0]
        if d.get("repealed") in (True, "True") or _subtree_has_text(g, n):
            continue
        gii = gii_cache.get(code)
        if not gii or label not in gii["norms"]:
            out["no_text:gii_unavailable"] += 1
            continue
        o = gii["norms"][label][0]
        kind = "gii_also_empty" if not o["text"].strip() else "gii_has_text"
        out[f"no_text:{kind}"] += 1
        if len(examples[kind]) < 10:
            examples[kind].append({"unit": n, "gii_text": " ".join(o["text"].split())[:160]})
    # citations into repealed §§: GII says weggefallen too?
    for s, t, e in g.edges(data=True):
        if e["relation"] != "cites":
            continue
        par = "::".join(t.split("::")[:2])
        dp = g.nodes[par]
        body = " ".join(g.nodes[c].get("text", "") for c in children(g, par)).strip().lower()
        if not (dp.get("repealed") in (True, "True") or body in ("(weggefallen)", "weggefallen")):
            continue
        gii = gii_cache.get(par.split("::")[0])
        label = par.split("::")[1].split(" (")[0]
        if not gii or label not in gii["norms"]:
            out["into_repealed:gii_unavailable"] += 1
            continue
        out["into_repealed:gii_weggefallen_too" if gii["norms"][label][0]["weggefallen"] else "into_repealed:gii_in_force"] += 1
    return {**dict(out), "examples": examples}


if __name__ == "__main__":
    main()
