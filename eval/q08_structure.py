# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Q13 Structure plausibility: numbering, sentence boundaries, empty and repealed nodes (all nodes).

    python eval/q08_structure.py        -> data/eval/q08_structure.json

1. Numbering under each parent, in reading order: Absatz (1), (2), (2a), (3) ...; Nummer 1, 2, 2a ...;
   Buchstabe a, b, c ...; Unterbuchstabe aa, bb ... Reported: sequences that do not start at the first number,
   gaps, repeats and steps backwards. A gap right after a range marker ("(2) bis (4) (weggefallen)") is
   counted as explained.
2. Sentence boundaries, with an abbreviation list of its own (not the segmenter's): a Satz that ends in an
   abbreviation or "<number>." and is followed by a Satz starting in lower case / with a month or a number
   (probable false split); a Satz that starts in lower case; very short and very long Sätze; ". X" inside a
   Satz after an ordinary word (possible missed split).
3. Empty texts per type; Paragrafen marked repealed vs. "(weggefallen)" in the text.
"""
from __future__ import annotations

import random
import re
from collections import Counter, defaultdict

from common import children, load_graph, pct, write_result

ABBREV = {"Abs", "Nr", "Nrn", "Art", "Buchst", "lit", "S", "Ziff", "Anl", "Anh", "Kap", "Bd", "Dr", "Prof", "gem",
          "ggf", "bzw", "vgl", "ff", "f", "Tz", "Rn", "Abschn", "Unterabs", "Bek", "BGBl", "Ges", "St", "Mio",
          "Mrd", "ca", "evtl", "inkl", "max", "min", "Std", "zzgl", "usw", "etc", "Pkt", "lfd", "Tab", "No", "ABl",
          "Az", "Buchstb", "Doppelbuchst", "Satz", "Halbs", "Alt", "Var", "Verf", "Nummer", "v", "i", "u", "z", "d",
          "e", "a", "o", "m", "s", "Ab", "Anm", "Gr", "Pos", "Unterpos", "Sp", "Tit", "Kl", "Fn", "geb", "verh",
          "Hs", "Ber", "Jan", "Feb", "Okt", "Nov", "Dez", "Sept", "Aug", "Apr", "BAnz", "BStBl", "GMBl", "VkBl",
          "BArbBl", "MinBl", "RGBl", "GBl", "VOBl", "Beil", "Nds", "Bln", "Vfg", "Erl", "Verw", "Abt"}
MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
          "November", "Dezember")
LAST_TOKEN_RE = re.compile(r"(\S+)\.\s*$")
# A gazette citation "(BGBl. I S. 1)", "(GBl. I Nr. 41 S. 618)", "(Reichsgesetzbl. I S. 279)" never ends a sentence.
GAZETTE_END_RE = re.compile(r"(BGBl|GBl|BAnz|RGBl|VkBl|GMBl|BStBl|ABl|MinBl|VOBl|BArbBl|[Gg]esetzbl)\.$")
GAZETTE_PART_START_RE = re.compile(r"^(I{1,3}|Teil I{1,3})\s+(Nr\.|S\.|Seite)\s*\d")
INNER_BOUNDARY_RE = re.compile(r"(?<![\wäöüß])([A-Za-zÄÖÜäöüß]{3,})\. ([A-ZÄÖÜ][a-zäöüß]+)")
NUMBER_RE = re.compile(r"^(\d+)([a-z]*)$")
LETTER_RE = re.compile(r"^([a-z])\1*$")


def ends_suspicious(text: str) -> str | None:
    """'… Abs.' -> 'abbrev'; '… am 1.' -> 'number'; else None."""
    m = LAST_TOKEN_RE.search(text or "")
    if not m:
        return None
    word = m.group(1).split(".")[-1] or m.group(1).rstrip(".")
    if word.strip("(") in ABBREV:
        return "abbrev"
    if word.isdigit():
        return "number"
    return None


def starts_suspicious(text: str) -> bool:
    t = (text or "").lstrip("„\"'( ")
    return bool(t) and (t[0].islower() or t.startswith(MONTHS) or t[0].isdigit())


def letter_index(n: str, kind: str) -> int | None:
    """Position of a letter item: 'a' 1, 'b' 2 ... ('j' is usually skipped in German laws, so 'k' follows 'i');
    Buchstaben after 'z' continue 'aa', 'bb'; Unterbuchstaben are 'aa' 1, 'bb' 2 ..."""
    m = LETTER_RE.match(n)
    if not m:
        return None
    i = ord(m.group(1)) - 96
    if kind == "letters" and i > 10:      # after 'j': count as if 'j' did not exist
        i -= 1
    if kind == "letters" and len(n) > 1:
        i += 25
    return i


def sequence_issues(numbers: list[str], kind: str, texts: list[str]) -> Counter:
    """Gaps / repeats / steps backwards in one list of numbers ('1', '2a' ... or 'a', 'b' ... or 'aa', 'bb' ...)."""
    out = Counter()
    vals = []
    for n in numbers:
        if kind in ("letters", "double_letters"):
            i = letter_index(n, kind)
            vals.append((i, "") if i is not None else None)
        else:
            m = NUMBER_RE.match(n)
            vals.append((int(m.group(1)), m.group(2)) if m else None)
    vals_ok = [(v, t) for v, t in zip(vals, texts) if v is not None]
    if not vals_ok:
        return out
    if vals_ok[0][0][0] != 1:
        out["not_starting_at_1"] += 1
    for (prev, prev_text), (cur, _) in zip(vals_ok, vals_ok[1:]):
        if cur == prev:
            out["repeat"] += 1
        elif cur[0] < prev[0] or (cur[0] == prev[0] and cur[1] < prev[1]):
            out["backwards"] += 1
        elif cur[0] > prev[0] + 1:
            explained = re.match(r"^\(?\d+[a-z]*\)?\s*(bis|und|u\.|,|-|–)", (prev_text or "").strip())
            out["gap_explained_by_range" if explained else "gap"] += 1
    return out


def _subtree_has_text(g, node: str) -> bool:
    stack = list(children(g, node))
    while stack:
        n = stack.pop()
        d = g.nodes[n]
        if (d.get("text") or d.get("own_text") or d.get("schluss") or "").strip():
            return True
        stack.extend(children(g, n))
    return False


def main() -> None:
    g = load_graph()
    random.seed(0)
    seq = defaultdict(Counter)
    seq_examples = defaultdict(list)
    parents_checked = Counter()
    sb = Counter()
    false_split_words = Counter()
    sb_examples = defaultdict(list)
    lengths = []
    empty = Counter()
    repealed = Counter()
    rep_examples = defaultdict(list)
    for node, d in g.nodes(data=True):
        t = d["type"]
        kids = children(g, node) if t not in ("Unterbuchstabe",) else []
        by_type = defaultdict(list)
        for c in kids:
            by_type[g.nodes[c]["type"]].append(c)
        for ctype, kind in (("Absatz", "numbers"), ("Nummer", "numbers"), ("Buchstabe", "letters"),
                            ("Unterbuchstabe", "double_letters")):
            items = [c for c in by_type.get(ctype, []) if ctype != "Absatz" or g.nodes[c].get("is_absatz_numbered")]
            if len(items) < 1:
                continue
            nums = [str(g.nodes[c].get("number", "")).lower() for c in items]
            if ctype == "Nummer" and any(n.startswith("(") or n in ("-", "–", "•") for n in nums):
                parents_checked["dash_lists_skipped"] += 1
                continue
            parents_checked[ctype] += 1
            issues = sequence_issues(nums, kind, [g.nodes[c].get("text", "") for c in items])
            for k, v in issues.items():
                seq[ctype][k] += v
                if len(seq_examples[f"{ctype}:{k}"]) < 8:
                    seq_examples[f"{ctype}:{k}"].append({"parent": node, "numbers": nums[:20]})
        # sentences of an Absatz
        if t == "Absatz":
            saetze = by_type.get("Satz", [])
            for a, b in zip(saetze, saetze[1:]):
                ta, tb = g.nodes[a].get("own_text", ""), g.nodes[b].get("own_text", "")
                end = ends_suspicious(ta)
                rule = bool(end and starts_suspicious(tb))
                gazette = bool(GAZETTE_END_RE.search(ta.strip()) or GAZETTE_PART_START_RE.match(tb.strip()))
                if rule:
                    sb[f"false_split_after_{end}"] += 1
                    false_split_words[LAST_TOKEN_RE.search(ta).group(1)[-12:]] += 1
                if gazette:
                    sb["false_split_in_gazette_citation"] += 1
                    if len(sb_examples["false_split_in_gazette_citation"]) < 12:
                        sb_examples["false_split_in_gazette_citation"].append({"node": a, "end": ta[-50:], "next": tb[:50]})
                if rule or gazette:
                    sb["probable_false_splits_total"] += 1
                    if len(sb_examples[f"false_split_after_{end}"]) < 12:
                        sb_examples[f"false_split_after_{end}"].append({"node": a, "end": ta[-60:], "next": tb[:60]})
        if t == "Satz":
            own = d.get("own_text") or ""
            sb["saetze"] += 1
            lengths.append(len(own))
            stripped = own.lstrip("„\"'( ")
            if stripped and stripped[0].islower() and d.get("number") != "1":
                sb["starts_lowercase"] += 1
                if len(sb_examples["starts_lowercase"]) < 12:
                    sb_examples["starts_lowercase"].append({"node": node, "text": own[:80]})
            words = len(own.split())
            if "weggefallen" in own.lower() and words < 3:
                sb["weggefallen_satz"] += 1
            elif 0 < words < 3:
                sb["under_3_words"] += 1
                if len(sb_examples["under_3_words"]) < 12:
                    sb_examples["under_3_words"].append({"node": node, "text": own})
            if len(own) > 3000:
                sb["own_text_over_3000_chars"] += 1
            if len(d.get("text") or "") > 3000:
                sb["text_with_items_over_3000_chars"] += 1
            for m in INNER_BOUNDARY_RE.finditer(own):
                if m.group(1) not in ABBREV and not m.group(1).isupper():
                    sb["possible_missed_split"] += 1
                    if len(sb_examples["possible_missed_split"]) < 400:
                        sb_examples["possible_missed_split"].append(
                            {"node": node, "context": own[max(0, m.start() - 50):m.end() + 40]})
        # empty texts
        if t in ("Absatz", "Satz", "Nummer", "Buchstabe", "Unterbuchstabe"):
            text = d.get("own_text", d.get("text"))
            if not (text or "").strip():
                empty[t] += 1
        if t == "Paragraf":
            absaetze = [c for c in kids if g.nodes[c]["type"] == "Absatz"]
            body = " ".join(g.nodes[c].get("text", "") for c in absaetze).strip()
            flag = d.get("repealed") in (True, "True")
            if flag:
                key = "flagged_repealed"
            elif body.lower() in ("(weggefallen)", "weggefallen") or (
                    "weggefallen" in (d.get("titel") or "").lower() and len(body) < 6):
                key = "weggefallen_but_not_flagged"
            elif body.strip(".-—– ") == "" and body:
                key = "placeholder_dash_text"          # e.g. "-" in amending acts: text not reproduced
            elif not body and not _subtree_has_text(g, node):
                key = "no_text"                        # nothing below the § has any text
            else:
                key = "in_force_with_text"
            repealed[key] += 1
            if len(rep_examples[key]) < 8 and key != "in_force_with_text":
                rep_examples[key].append({"node": node, "titel": d.get("titel", ""), "text": body[:100]})
    lengths.sort()
    missed = sb_examples.pop("possible_missed_split", [])
    q = lambda p: lengths[int(p * (len(lengths) - 1))]
    result = {
        "numbering": {k: dict(v) for k, v in seq.items()}, "parents_checked": dict(parents_checked),
        "numbering_examples": seq_examples,
        "sentence_boundaries": dict(sb), "false_split_last_words": false_split_words.most_common(15),
        "sentence_rates_pct": {k: pct(v, sb["saetze"], 3) for k, v in sb.items() if k != "saetze"},
        "sentence_examples": sb_examples, "possible_missed_split_sample": random.sample(missed, min(40, len(missed))),
        "satz_length_chars": {"p50": q(.5), "p90": q(.9), "p99": q(.99), "p999": q(.999), "max": lengths[-1]},
        "empty_text": dict(empty), "paragraf_repealed": dict(repealed), "repealed_examples": rep_examples,
    }
    write_result("q08_structure", result)
    print("numbering", result["numbering"])
    print("parents", result["parents_checked"])
    print("sentences", result["sentence_boundaries"])
    print("false splits after", result["false_split_last_words"])
    print("rates %", result["sentence_rates_pct"])
    print("satz length", result["satz_length_chars"])
    print("empty", result["empty_text"], "| repealed", result["paragraf_repealed"])


if __name__ == "__main__":
    main()
