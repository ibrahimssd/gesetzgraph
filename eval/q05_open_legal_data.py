# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Q6 References within a law: how do GesetzGraph's citation edges compare with those of Open Legal Data (OLD)?

    python -I eval/q05_open_legal_data.py --download     # once: the two OLD datasets into $BGKG_TEMP/eval/openlegaldata
    python -I eval/q05_open_legal_data.py                -> data/eval/q05_open_legal_data.json

Open Legal Data (May 2026 dump, ODbL; `openlegaldata/legal-citation-graph-germany` and `openlegaldata/laws-germany`
on Hugging Face) is the only other open citation graph of German federal law. 430,108 of its 7.4M edges start from a
law; they are stored per section (§ / Art. / Anlage), with no finer level. Both resources are built independently
(different finders, different corpus snapshots: OLD 2026-05-20, GesetzGraph 2026-12-03), so the overlap is
an external check of recall and precision that needs no annotation. Every OLD pair in scope stays within one law.

1. Laws: OLD law books are matched to GesetzGraph codes by abbreviation (`jurabk`), else by the BJNR document number.
2. Units: OLD section slugs (`83`, `art-5`, `anlage-2`, `anhang-ev`) become the § / Art. / Anlage / Anhang units of
   GesetzGraph. GesetzGraph edges are projected onto the same unit level (the edge from § 5 Abs. 1 Satz 2 to
   § 7 Abs. 2 becomes § 5 → § 7), so both sides are sets of distinct unit pairs.
3. Scope: pairs whose two laws exist in both resources and whose units are § / Art. / Anlage / Anhang. Units of
   other kinds (Eingangsformel, Inhaltsübersicht, Schlussformel, text sections) and laws only one side has are
   counted and left out. Self-loops (a unit citing itself) are reported apart: GesetzGraph has many (relative
   references such as "Absatz 2"), which a § level cannot show.
4. Agreement: pairs on both sides, OLD only, GesetzGraph only; for all pairs and for pairs between laws.
5. Why the sides differ, per OLD-only pair, from GesetzGraph's citation spans (they log unlinked references too):
   GesetzGraph found the reference but did not link it (with its reason) · GesetzGraph links the same number to
   another law named in the text (OLD attributes it to the citing law) · the target unit does not exist in
   GesetzGraph · the cited number lies inside a range "§§ a bis b" (GesetzGraph links the ends only) · the number is
   mentioned in the text but GesetzGraph found no reference to it · the number is not in GesetzGraph's text of the
   unit at all (text changed between snapshots, or an OLD false positive). GesetzGraph-only pairs by how the
   reference was written and by rule. Examples of each kind for a manual look.
   Grouped: OLD error · GesetzGraph gap by design · possible GesetzGraph miss (upper bound) · texts of different
   dates; recall against the OLD pairs that are not OLD errors.
6. Depth: of the GesetzGraph edges behind the pairs both sides have, the share that point below the section
   (Absatz, Satz, Nummer, ...), which OLD cannot represent.
"""
from __future__ import annotations

import argparse
import glob
import json
import random
import re
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA, TEMP, pct, write_result   # noqa: E402

OLD = TEMP / "openlegaldata"
RELEASE = DATA / "release" / "1.0.0"
REPOS = {"legal-citation-graph-germany": "061d0bda82a630de65fbf944a8fb65e184495650",   # dump-20260520
         "laws-germany": "ad694182262416ad204f43d0c13ca0a7dd12057e"}
DUMP = "dump-20260520"
UNIT_KINDS = ("para", "anlage", "anhang")
N_EXAMPLES = 15


def download() -> None:
    from huggingface_hub import snapshot_download
    for repo, rev in REPOS.items():
        snapshot_download(f"openlegaldata/{repo}", repo_type="dataset", revision=rev, local_dir=OLD / repo,
                          allow_patterns=["README.md", f"{DUMP}/*"])


def norm_num(s: str) -> str:
    return re.sub(r"[\s.]", "", s or "").lower()


def old_unit(slug: str) -> tuple[str, str] | None:
    """OLD section slug -> (kind, number): `83`/`5a` and `art-5`/`artikel-5` -> para; `anlage[-N]`; `anhang[-X]`."""
    s = (slug or "").lower()
    if m := re.fullmatch(r"(\d+[a-z]*)", s):
        return "para", m.group(1)
    if m := re.fullmatch(r"(?:art|artikel)-(\d+[a-z]*)", s):
        return "para", m.group(1)
    if m := re.fullmatch(r"anlage(?:-(.+))?", s):
        return "anlage", norm_num(m.group(1))
    if m := re.fullmatch(r"anhang(?:-(.+))?", s):
        return "anhang", norm_num(m.group(1))
    return None


def old_kind(slug: str) -> str:
    """A short name for an OLD slug outside the compared unit kinds (for the out-of-scope counts)."""
    return re.sub(r"[-\d].*$", "", (slug or "").lower()) or "other"


# after a unit number: its sub-units ("Abs. 1 Satz 2 Nr. 3"), then a law: "des/der …" or an abbreviation ("GwG")
SUB_UNITS = (r"(?:\s*(?:,|und|oder|bis|sowie|-|–)\s*\d+[a-z]?"                       # more numbers: "bis 4", ", 7"
             r"|\s*(?:,|und|oder|bis|sowie|i\.\s*V\.\s*m\.)?\s*(?:Abs\.|Absatz|Absätze|Satz|Sätze|Nr\.|Nummer|Buchst\.|"
             r"Buchstabe)\s*\w+)*")
OTHER_LAW_AFTER = re.compile(rf"^{SUB_UNITS}\s*(?:\b(?:des|der|dieses|im)\s+[A-ZÄÖÜ(]|\(?[A-ZÄÖÜ][\w-]*[A-ZÄÖÜ]\w*\b)")
UNIT_LIST = r"\s*(?:\d+[a-z]?\s*(?:,|und|oder|bis|-|–)\s*)*$"      # "§§ 3, 5 und " before the number


def how_mentioned(text: str, unit: tuple[str, str]) -> str:
    """How the cited number occurs in the citing unit's text, when GesetzGraph found no reference to it:
    as a § / Anlage of this law (a possible GesetzGraph miss) · as a § followed by another law · as an article
    (often EU law) · only as some other number (Absatz, Nummer, a date …)."""
    kind, num = unit
    marker = {"para": r"(?:§§?|Paragraf\w*)", "anlage": r"Anlage\w*", "anhang": r"Anh[aä]ng\w*"}[kind]
    seen = set()
    for m in re.finditer(rf"(?<![\w.]){re.escape(num)}(?!\w)", text, re.I):
        before, after = text[max(0, m.start() - 40):m.start()], text[m.end():m.end() + 100]
        if re.search(rf"{marker}{UNIT_LIST}", before):
            seen.add("other law" if OTHER_LAW_AFTER.match(after) else "this law")
        elif re.search(rf"Art(?:ikel|\.)?\w*{UNIT_LIST}", before):
            seen.add("article")
        else:
            seen.add("plain")
    if "this law" in seen:
        return f"written as this law's {'Anlage' if kind == 'anlage' else '§'} (possible GesetzGraph miss)"
    if "other law" in seen:
        return "written as a § of another law (named after it)"
    if "article" in seen:
        return "written as an article (Art./Artikel, often EU law)"
    return "only as another number (Absatz, Nummer, date ...)"


GG_UNIT_RE = re.compile(r"(§|Art|Anlage|Anhang)(?:\s+(.+))?$")


def gg_unit(node_id: str) -> tuple[str, tuple[str, str]] | None:
    """GesetzGraph node ID -> (code, (kind, number)) of its § / Art. / Anlage / Anhang unit, or None."""
    parts = node_id.split("::")
    for p in parts[1:]:
        if p.startswith("Titel"):
            continue
        m = GG_UNIT_RE.match(p)
        if not m:
            return None
        kind = {"§": "para", "Art": "para", "Anlage": "anlage", "Anhang": "anhang"}[m.group(1)]
        return parts[0], (kind, norm_num(m.group(2)))
    return None


def unit_name(code: str, unit: tuple[str, str]) -> str:
    kind, num = unit
    return f"{code} " + {"para": f"§ {num}", "anlage": f"Anlage {num}".strip(), "anhang": f"Anhang {num}".strip()}[kind]


def load_old_edges() -> tuple[list[dict], dict]:
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    cols = ["from_type", "from_law_book_slug", "from_slug", "to_type", "to_law_book_code", "to_law_book_slug",
            "to_slug"]
    files = sorted(glob.glob(str(OLD / "legal-citation-graph-germany" / DUMP / "*.parquet")))
    t = pa.concat_tables([pq.read_table(f, columns=cols) for f in files])
    total = t.num_rows
    t = t.filter(pc.equal(t["from_type"], "Law"))
    counts = {"edges": total, "law_sourced": t.num_rows,
              "law_to_law": int(pc.sum(pc.equal(t["to_type"], "Law")).as_py())}
    t = t.filter(pc.equal(t["to_type"], "Law"))
    return t.to_pylist(), counts


def load_old_books() -> tuple[dict, dict]:
    """OLD book slug -> {code: jurabk, bjnr}; (book slug, section slug) -> OLD's own text of the section."""
    import pyarrow.parquet as pq
    t = pq.read_table(OLD / "laws-germany" / DUMP / "train-00000-of-00001.parquet",
                      columns=["book_slug", "book_code", "doknr", "slug", "markdown_content"]).to_pylist()
    books, texts = {}, {}
    for r in t:
        books.setdefault(r["book_slug"], {"code": r["book_code"], "bjnr": (r["doknr"] or "")[:13]})
        texts[(r["book_slug"], r["slug"])] = r["markdown_content"] or ""
    return books, texts


def mentions(text: str, num: str) -> bool:
    """The unit number occurs as a word in the text (lenient: any "7", not only "§ 7")."""
    return bool(num) and bool(re.search(rf"(?<![\w.]){re.escape(num)}(?!\w)", text, re.I))


def in_range(text: str, num: str) -> bool:
    """The number lies strictly inside a range "a bis b" / "a-b" of the text."""
    n = re.match(r"\d+", num)
    if not n:
        return False
    v = int(n.group(0))
    return any(int(a) < v < int(b) for a, b in re.findall(r"(\d+)[a-z]?\s*(?:bis|-|–)\s*(\d+)", text))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--download", action="store_true", help="download the two OLD datasets first")
    args = ap.parse_args()
    if args.download:
        download()

    import pyarrow.parquet as pq
    rng = random.Random(0)

    # GesetzGraph: laws, unit texts, edges
    laws = pq.read_table(RELEASE / "laws.parquet", columns=["id", "jurabk", "url"]).to_pylist()
    by_jurabk = {r["jurabk"]: r["id"] for r in laws if r["jurabk"]}
    by_bjnr = {}
    for r in laws:
        if m := re.search(r"/(BJNR\w{9})", r["url"] or ""):
            by_bjnr.setdefault(m.group(1), r["id"])
    nodes = pq.read_table(RELEASE / "nodes.parquet", columns=["id", "type", "parent_id", "text"]).to_pylist()
    unit_of_id, unit_text = {}, defaultdict(str)          # § / Art. nodes carry no text: their Absätze do
    for n in nodes:
        if n["type"] in ("Paragraf", "Anlage") and (u := gg_unit(n["id"])):
            unit_of_id[n["id"]] = u
            unit_text[u] += n["text"] or ""
    for n in nodes:
        if n["type"] == "Absatz" and n["parent_id"] in unit_of_id:
            unit_text[unit_of_id[n["parent_id"]]] += " " + (n["text"] or "")
    gg_units = set(unit_of_id.values())
    del nodes

    # OLD: books -> GesetzGraph codes
    books, old_text = load_old_books()
    book_map, how = {}, Counter()
    for slug, b in books.items():
        if b["code"] in by_jurabk:
            book_map[slug] = by_jurabk[b["code"]]
            how["jurabk"] += 1
        elif b["bjnr"] in by_bjnr:
            book_map[slug] = by_bjnr[b["bjnr"]]
            how["bjnr"] += 1
        else:
            how["unmatched"] += 1
    matched_codes = set(book_map.values())

    def old_book(slug: str, code: str | None = None) -> str | None:
        return book_map.get(slug) or (by_jurabk.get(code) if code else None)

    rows, old_counts = load_old_edges()
    old_pairs, old_out, old_src = set(), Counter(), {}
    distinct = set()
    for r in rows:
        key = (r["from_law_book_slug"], r["from_slug"], r["to_law_book_slug"], r["to_slug"])
        if key in distinct:
            continue
        distinct.add(key)
        sc, tc = old_book(r["from_law_book_slug"]), old_book(r["to_law_book_slug"], r["to_law_book_code"])
        su, tu = old_unit(r["from_slug"]), old_unit(r["to_slug"])
        if r["from_law_book_slug"] != r["to_law_book_slug"]:
            old_counts["distinct_cross_law"] = old_counts.get("distinct_cross_law", 0) + 1
        if sc is None or tc is None:
            old_out["law not in GesetzGraph"] += 1
        elif su is None:
            old_out[f"source unit kind: {old_kind(r['from_slug'])}"] += 1
        elif tu is None:
            old_out[f"target unit kind: {old_kind(r['to_slug'])}"] += 1
        else:
            old_pairs.add(((sc, su), (tc, tu)))
            old_src.setdefault(((sc, su), (tc, tu)), (r["from_law_book_slug"], r["from_slug"]))
    old_counts["distinct"] = len(distinct)
    old_counts["in_scope_pairs"] = len(old_pairs)

    cites = pq.read_table(RELEASE / "cites.parquet",
                          columns=["source", "target", "target_level", "rule", "cross_code"]).to_pylist()
    gg_pairs, gg_edges_of, gg_out = set(), defaultdict(list), Counter()
    for c in cites:
        s, t = gg_unit(c["source"]), gg_unit(c["target"])
        if s is None or t is None:
            gg_out["unit kind not compared (Textabschnitt, law level)"] += 1
        elif s[0] not in matched_codes or t[0] not in matched_codes:
            gg_out["law not in Open Legal Data"] += 1
        else:
            gg_pairs.add((s, t))
            gg_edges_of[(s, t)].append(c)
    gg_counts = {"edges": len(cites), "in_scope_edges": sum(map(len, gg_edges_of.values())),
                 "in_scope_pairs": len(gg_pairs)}

    # self-loops apart; compare the rest
    def split(pairs):
        self_ = {p for p in pairs if p[0] == p[1]}
        return self_, pairs - self_
    old_self, old_rest = split(old_pairs)
    gg_self, gg_rest = split(gg_pairs)
    both, old_only, gg_only = old_rest & gg_rest, old_rest - gg_rest, gg_rest - old_rest

    def agreement(b, o, g):
        return {"both": len(b), "old_only": len(o), "gg_only": len(g),
                "share_of_old_in_gg": pct(len(b), len(b) + len(o)),
                "share_of_gg_in_old": pct(len(b), len(b) + len(g))}
    cross = lambda ps: {p for p in ps if p[0][0] != p[1][0]}           # noqa: E731
    same = lambda ps: {p for p in ps if p[0][0] == p[1][0]}            # noqa: E731

    # why OLD-only: GesetzGraph's citation spans per source unit (linked and unlinked references)
    law_of_ref = sorted(by_jurabk, key=len, reverse=True)

    @lru_cache(maxsize=None)
    def parse_ref(ref: str | None) -> tuple[str, tuple[str, str]] | None:
        ref = ref or ""
        m = re.match(r"(§|Art\.?|Anlage|Anhang)\s*([0-9]+[a-z]?)?\b", ref)
        if not m:
            return None
        for ab in law_of_ref:                       # the law named at the end of the normalised reference
            if ref.endswith(" " + ab):
                kind = {"§": "para", "Art": "para", "Art.": "para", "Anlage": "anlage", "Anhang": "anhang"}[m.group(1)]
                return by_jurabk[ab], (kind, norm_num(m.group(2) or ""))
        return None

    sources_needed = {p[0] for p in old_only}
    spans_of = defaultdict(list)
    with (RELEASE / "citation_spans.jsonl").open(encoding="utf-8") as f:
        for line in f:
            s = json.loads(line)
            u = gg_unit(s["node"])
            if u in sources_needed:
                spans_of[u].append(s)

    why_old, ex_old = Counter(), defaultdict(list)
    for p in sorted(old_only):
        (sc, su), (tc, tu) = p
        reason = None
        if (tc, tu) not in gg_units:
            reason = "target unit not in GesetzGraph"
        elif (sc, su) not in gg_units:
            reason = "source unit not in GesetzGraph"
        else:
            for s in spans_of.get((sc, su), []):
                for r in s["refs"]:
                    if r["outcome"] != "linked" and parse_ref(r["cited_ref"]) == (tc, tu):
                        reason = f"found, not linked: {r['outcome']}"
                        break
                if reason:
                    break
        if reason is None:                          # the same number, cited from this unit into another law
            for s in spans_of.get((sc, su), []):
                for r in s["refs"]:
                    hit = gg_unit(r["target"]) if r.get("target") else parse_ref(r["cited_ref"])
                    if hit and hit[0] != tc and hit[1] == tu:
                        reason = "GesetzGraph: that number belongs to another law (OLD attributes it to the citing law)"
                        break
                if reason:
                    break
        if reason is None:
            text = unit_text.get((sc, su), "")
            own = old_text.get(old_src[p], "")
            if tu[0] == "para" and in_range(text, tu[1]):
                reason = "inside a range (§§ a bis b); GesetzGraph links the ends only"
            elif mentions(text, tu[1]):
                reason = "number in GesetzGraph's text, no reference found: " + how_mentioned(text, tu)
            elif mentions(own, tu[1]) or in_range(own, tu[1]):
                reason = "number only in OLD's text (texts differ between snapshots)"
            else:
                reason = "number in neither text (OLD edge not supported by its own text)"
        why_old[reason] += 1
        ex_old[reason].append(f"{unit_name(sc, su)} -> {unit_name(tc, tu)}")

    # how GesetzGraph-only pairs were written and resolved
    why_gg, ex_gg = Counter(), defaultdict(list)
    for p in sorted(gg_only):
        e = gg_edges_of[p][0]
        written = "cross-law" if p[0][0] != p[1][0] else "same law"
        rules = sorted({c["rule"] for c in gg_edges_of[p]})
        key = f"{written}, rule {'+'.join(rules)}"
        why_gg[key] += 1
        ex_gg[key].append(f"{e['source']} -> {e['target']}")

    # depth: GesetzGraph edges behind the shared pairs
    depth = Counter(c["target_level"] for p in both for c in gg_edges_of[p])
    below = sum(v for k, v in depth.items() if k not in ("Paragraf", "Anlage"))

    old_support = Counter()
    for p in old_rest:
        own = old_text.get(old_src[p])
        old_support["no OLD text" if own is None else "number in OLD's own text" if mentions(own, p[1][1][1])
                    else "inside a range in OLD's text" if in_range(own, p[1][1][1])
                    else "not in OLD's own text"] += 1

    sample = lambda d: {k: rng.sample(v, min(N_EXAMPLES, len(v))) for k, v in d.items()}   # noqa: E731

    def group(reason: str) -> str:
        """The OLD-only reasons in four groups: an OLD error, a GesetzGraph gap by design (ranges, references it
        declines to link, units it lacks), a possible GesetzGraph miss (upper bound), texts of different dates."""
        if "possible GesetzGraph miss" in reason:
            return "possible GesetzGraph miss"
        if reason.startswith(("number in neither", "GesetzGraph: that number belongs")) or "another law" in reason \
                or "another number" in reason or "article" in reason:
            return "not supported by the text (no such reference, another law, or not a § reference)"
        if "snapshots" in reason:
            return "texts differ between snapshots"
        return "GesetzGraph gap by design (range interior, declined, unit missing)"
    groups = Counter()
    for k, v in why_old.items():
        groups[group(k)] += v
    plausible = len(both) + sum(v for k, v in groups.items() if not k.startswith(("not supported", "texts")))
    summary = {"old_only_groups": dict(groups.most_common()),
               "old_only_groups_pct": {k: pct(v, len(old_only)) for k, v in groups.most_common()},
               "recall_vs_plausible_old": pct(len(both), plausible),
               "recall_vs_plausible_old_without_ranges": pct(len(both), plausible - why_old[
                   "inside a range (§§ a bis b); GesetzGraph links the ends only"]),
               "note": "recall_vs_plausible_old = pairs on both sides / (both + OLD-only pairs that are not OLD errors "
                       "or snapshot differences: not supported by the text); 'possible GesetzGraph miss' is an upper bound (number written as a "
                       "§ / Anlage of the citing law, context test only)."}
    result = {
        "source": {"dataset": "openlegaldata/legal-citation-graph-germany + laws-germany", "dump": DUMP,
                   "revisions": REPOS, "licence": "ODbL v1.0"},
        "books": {"old_books": len(books), **how, "gg_codes_matched": len(matched_codes)},
        "old": {**old_counts, "out_of_scope": dict(old_out.most_common()), "self_loops": len(old_self)},
        "gesetzgraph": {**gg_counts, "out_of_scope": dict(gg_out.most_common()), "self_loops": len(gg_self)},
        "agreement_all": agreement(both, old_only, gg_only),
        "agreement_cross_law": agreement(cross(both), cross(old_only), cross(gg_only)),
        "agreement_same_law": agreement(same(both), same(old_only), same(gg_only)),
        "old_support": {**dict(old_support.most_common()),
                        "unsupported_pct": pct(old_support["not in OLD's own text"], sum(old_support.values()))},
        "old_only_why": dict(why_old.most_common()),
        "old_only_summary": summary,
        "gg_only_how": dict(why_gg.most_common()),
        "depth_of_shared": {"gg_edges": sum(depth.values()), "below_section": below,
                            "below_section_pct": pct(below, sum(depth.values())),
                            "by_target_level": dict(depth.most_common())},
        "examples_old_only": sample(ex_old),
        "examples_gg_only": sample(ex_gg),
    }
    write_result("q05_open_legal_data", result)
    for k in ("books", "old", "gesetzgraph", "agreement_all", "agreement_cross_law", "agreement_same_law",
              "old_support", "old_only_summary", "gg_only_how",
              "depth_of_shared"):
        print(k, json.dumps(result[k], ensure_ascii=False))


if __name__ == "__main__":
    main()
