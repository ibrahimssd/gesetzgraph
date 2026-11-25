# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Find the citations in the texts of the graph and link them with `cites` edges.

Who does what (traced examples: README.md, "How bundesrecht and our code work together"):

    step                                               done by        function
    1. find citation strings in running text           our code       find_citations()     bundesrecht has no finder
    2. rewrite them into the forms bundesrecht reads   our code       with_law(), _bundesrecht_form()
    3. split them into single canonical references     bundesrecht    normalise()
    4. check that the target exists, and how deep      bundesrecht    Bundesrecht.query_canonical()
    5. map the answer to a node of the graph           our code       target_node()

Example, inside StGB § 5: "… in den Fällen des § 86 Absatz 1, 2 …"
    1. found "§ 86 Absatz 1, 2"   2. + own law: "§ 86 Absatz 1, 2 StGB"
    3. normalise() -> "§ 86 Abs. 1 StGB", "§ 86 Abs. 2 StGB"
    4. query_canonical() -> both exist, resolved to depth "absatz"
    5. edges to STGB::§ 86::Abs 1 and STGB::§ 86::Abs 2

Citations are never guessed: a reference is linked only if bundesrecht resolves its law and §, and only as deep as
bundesrecht resolved it. The exception is an Absatz, Satz or lettered Nummer that bundesrecht cannot resolve but the
graph has (it is built from the same corpus); such edges carry `absatz_from_graph`, `satz_from_graph` or
`nummer_from_graph`. bundesrecht does not resolve annexes ("Anlage 2 StVO" gives no result): an annex citation is
linked when bundesrecht confirms its law and the graph has that annex; such edges carry `anlage_from_graph`.
Everything that is not linked is counted by reason for the report.

A version clause right after the cited law ("in der Fassung der Bekanntmachung vom …", "die zuletzt durch … geändert
worden ist", "in der jeweils geltenden Fassung") is kept on the edge as `version_clause` and `version_date`
(dates.py). It says which version of the cited law the text means; the edge still points to the snapshot's text.
What a citation does, when the text says so ("§ 5 gilt entsprechend", "im Sinne des § 13", "abweichend von § 3",
"nach Maßgabe des", "bleibt unberührt", "vorbehaltlich", "unbeschadet"), is kept as `reference_function` (functions.py).

Entry point: add_citation_edges(), called once per code by build_graph.py.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import networkx as nx
from bundesrecht import normalise

from .citation_tagger import _CITE_GROUP, _DOPPEL, _DOUBLE_LETTER, _EXTERNAL_CITE_RE, _law_abbr
from .dates import version_clause_after
from .functions import reference_function
from .tree import (ABSATZ, ANLAGE, BUCHSTABE, CITES, NUMMER, SATZ, UNTERBUCHSTABE, absatz_key, annex_label,
                   node_id, unit_label)

TEXT_NODE_TYPES = (SATZ, NUMMER, BUCHSTABE, UNTERBUCHSTABE, ANLAGE)   # the nodes whose text is searched
DEPTHS = ["section", "absatz", "satz", "nummer", "buchstabe", "unterbuchstabe"]   # bundesrecht's resolved_depth
FROM_GRAPH = {"absatz_from_graph": ABSATZ, "satz_from_graph": SATZ,   # edge flag -> level taken from the graph
              "nummer_from_graph": NUMMER, "anlage_from_graph": ANLAGE}


# =============================================================================================================
# Step 1 - find citation strings in a text (our code: bundesrecht cannot find citations in running text)
# =============================================================================================================

# § groups come from the tagger (citation_tagger.py): "§ 86 Abs. 1", "§§ 86, 86a", "§ 281 Absatz 1 und Absatz 4".
CITE_RE = re.compile(_CITE_GROUP)
# Art. groups: the same shape with "Art." / "Artikel" instead of "§".
ART_GROUP = _CITE_GROUP.replace(r"§§?\s*", r"(?:Art\.|Artikel|Art)\s*", 1)
ART_RE = re.compile(ART_GROUP)
ART_WITH_LAW_RE = re.compile(r"(?P<group>" + ART_GROUP + r")\s+(?:(?P<abbr>[A-ZÄÖÜ][A-Za-zÄÖÜäöüß]*[A-ZÄÖÜ][A-Za-zÄÖÜäöüß]*\b)"
                             r"|des\s+(?P<gg>Grundgesetzes))")

# Absatz / Satz / Nummer citations without a § in front ("nach Absatz 2", "Satz 1 gilt nicht"), also in their
# inflected forms ("des Absatzes 3 Satz 4", "den Sätzen 1 und 2"). Longer words come first in each list, so that
# "Absatzes 3" is read as a whole and not as "Absatz" + "es".
# A Doppelbuchstabe may end the chain ("Absatz 1 Nummer 2 Buchstabe b Doppelbuchstabe aa oder Doppelbuchstabe bb"),
# or stand alone ("in Doppelbuchstabe aa genannten Fällen": a Doppelbuchstabe of the text's own Buchstabe).
_DOPPEL_LIST = (_DOPPEL + r"\s*" + _DOUBLE_LETTER
                + r"(?:(?:,\s+|\s+(?:und|oder|bis)\s+)(?:" + _DOPPEL + r"\s*)?" + _DOUBLE_LETTER + r")*")
SUB_ONLY_RE = re.compile(
    r"\b(?:(?P<level>Absatzes|Absatz|Absätzen|Absätze|Abs\.|Satzes|Satz|Sätzen|Sätze|Nummern|Nummer|Nr\.)"
    r"\s*\d+[a-z]?(?![/\d])"
    r"(?:(?:,\s+|\s+(?:und|oder|bis)\s+)\d+[a-z]?"
    r"|\s+(?:Sätze|Satz|Nummern|Nummer|Nr\.|Buchstaben|Buchstabe|Buchst\.)\s*\d*[a-z]?\b"
    r"|\s+" + _DOPPEL_LIST + r")*"
    r"|(?P<doppel>" + _DOPPEL_LIST + r"))")
# A bare "Nr. 3" after these words is a number of something else (Anlage, BGBl., EU acts), not a Nummer.
NOT_A_NUMMER_RE = re.compile(r"(Anlage|Anhang|Anhangs|BGBl\.?|Teil|Abschnitt|Verordnung \(E[GU]\)|Richtlinie|Tabelle)\s*\S*\s*$")

# Annex citations: "Anlage 2", "Anlagen 1 und 2", "Anhang I", "Anlage 1 zu § 7 ARegV", "Anlage zu § 1 Absatz 1",
# "Anhang 1 der Bioabfallverordnung", "des Anhangs zu § 3 Abs. 3 UWG". Without a number only with "zu §": a bare
# "die Anlage" is usually an installation (BImSchG: "genehmigungsbedürftige Anlagen"), not an annex.
_ANNEX_NUM = r"(?:\d+[a-z]?(?:\.\d+)?|[IVX]+|[A-Z]\d+[a-z]?)\b"
_ANNEX_ZU = (r"\s+zu[mr]?\s+(?:§|Art\.|Artikel)\s*\d+[a-z]?(?:\s+(?:Absatz|Abs\.)\s*\d+[a-z]?)?"
             r"(?:\s+Satz\s*\d+)?(?:\s+(?:Nummer|Nr\.)\s*\d+[a-z]?)?")
ANNEX_CITE_RE = re.compile(
    r"\b(?P<word>Anlagen?|Anhangs?|Anhänge)"
    r"(?:\s+(?P<nums>" + _ANNEX_NUM + r"(?:\s*(?:,|und|oder|bis)\s*" + _ANNEX_NUM + r")*)(?P<zu1>" + _ANNEX_ZU + r")?"
    r"|(?P<zu2>" + _ANNEX_ZU + r"))"
    r"(?:\s+(?P<abbr>[A-ZÄÖÜ][A-Za-zÄÖÜäöüß]*[A-ZÄÖÜ][A-Za-zÄÖÜäöüß]*(?:\s\d{4})?)\b)?")
ANNEX_NUM_RE = re.compile(_ANNEX_NUM)
# An annex of an act that is not a federal law ("Anhang II der Richtlinie 2008/98/EG", "Anlage 1 des Übereinkommens").
OTHER_ACT_AFTER_RE = re.compile(r"\s+(?:der|des|dem|zur|zum)\s+(?:(?:Delegierten|Durchführungs)?(?:[Vv]erordnung|"
                                r"Richtlinie|Beschlusses|Beschluss|Entscheidung|Empfehlung|Übereinkommens?|Abkommens?|"
                                r"Vertrag(?:es|s)?|Protokolls?|Satzung|Konvention)\b|[A-Za-zäöü-]*(?:EU|EG|EWG)\b|"
                                r"[a-zäöü-]*\s*\((?:EU|EG|EWG|Euratom)\))")
ANNEX_MARK = "\x1fANNEX"                   # an annex citation in find_citations' result: mark, label, law, "zu …"

# Words after a § group that name a law: "§ 36 Absatz 4 der Straßenverkehrs-Zulassungs-Ordnung".
LAW_AFTER_RE = re.compile(r"\s+(?:des|der|dem|im|in der|in dem)\s+((?:[A-ZÄÖÜ][\w-]*\s?){1,4})")
LAW_WORD_RE = re.compile(r"(gesetz|gesetzbuch|ordnung|verordnung|abkommen|übereinkommen|vertrag|statut)(e?s)?\b",
                         re.IGNORECASE)


def find_citations(text: str, own_law: str, own_par: str, own_abs: str | None, art_law: bool,
                   names: dict[str, str] | None = None, own_buchst: str | None = None,
                   spans: list | None = None) -> list[str | None]:
    """Return the citation strings found in `text`, each ending with the law it refers to (None = a law is named
    in full but unknown). The strings are already in the forms bundesrecht reads (step 2).

    The text is read in passes; a later pass skips what an earlier one took:
      1. "§ … <law>"          § group followed by a law     "§ 433 Abs. 1 BGB", "§ 36 … der Straßenverkehrs-…"
      2. "Art. … <law>"       Art. group followed by a law  "Art. 3 Abs. 1 GG"
      3. "§ …"                § group of the text's own law "§ 86 Absatz 1, 2"
      4. "Artikel …"          only in laws organised in Art. (GG)
      5. "Absatz 2", "Satz 1" no § in front: the text's own § (and Absatz); "nach dem Doppelbuchstaben ff": the
                              text's own Buchstabe

    own_law    : jurabk of the law the text belongs to (e.g. "StGB")
    own_par    : label of the Paragraf the text is in (e.g. "§ 5"), used for "Absatz 2"-style citations
    own_abs    : number of the Absatz the text is in (e.g. "1"), or None if the Paragraf has no "(n)"
    art_law    : True if the law is organised in Art. (like GG); then a bare "Artikel 3" means this law
    names      : written-out law names -> abbreviation (law_name_index); a name not in it gives None
    own_buchst : the Buchstabe the text is in, as a citation ("§ 309 Satz 1 Nr. 8 Buchst. b"), for a
                 Doppelbuchstabe cited alone; None if the text is not in one
    spans      : if a list is given, one entry per match is added: (start, end, matched text, the citation
                 strings it gave). The explorer uses them to show each citation in the text with its outcome.
    """
    names = names or {}
    found, taken = [], []

    def take(m: re.Match, produced: list[str | None]) -> None:
        found.extend(produced)
        if spans is not None:
            spans.append((m.start(), m.end(), m.group(0), [_form(f) for f in produced]))

    for m in ANNEX_CITE_RE.finditer(text):                               # 0. Anlage / Anhang …
        taken.append(m.span())
        take(m, annex_citations(m, text, own_law, names))

    for m in _EXTERNAL_CITE_RE.finditer(text):                           # 1. § … <law>
        if _overlaps(m.span(), taken):                   # inside an annex citation ("Anlage 1 zu § 7 ARegV")
            continue
        law = _law_abbr(m) or (_lookup_name(m.group("foreign"), names) if m.group("foreign") else None)
        taken.append(m.span())
        take(m, with_law(m.group("group"), law) if law else [None])

    for m in ART_WITH_LAW_RE.finditer(text):                             # 2. Art. … <law>
        if not _overlaps(m.span(), taken):
            taken.append(m.span())
            take(m, with_law(m.group("group"), m.group("abbr") or "GG"))

    for m in CITE_RE.finditer(text):                                     # 3. § … of the own law
        if not _overlaps(m.span(), taken):
            taken.append(m.span())
            named, law = law_after(text, m.end(), names)
            take(m, with_law(m.group(0), law or own_law) if (law or not named) else [None])

    if art_law:                                                          # 4. Artikel … of the own law
        for m in ART_RE.finditer(text):
            if not _overlaps(m.span(), taken):
                taken.append(m.span())
                take(m, with_law(m.group(0), own_law))

    for m in SUB_ONLY_RE.finditer(text):                                 # 5. no § in front
        if own_par is None:                              # a text outside a § (annex, generic unit): no own §
            break
        if _overlaps(m.span(), taken) or NOT_A_NUMMER_RE.search(text[max(0, m.start() - 40):m.start()]):
            continue
        taken.append(m.span())
        if m.group("doppel"):                            # "in Doppelbuchstabe aa genannten Fällen"
            if not own_buchst:
                continue                                 # the text is not inside a Buchstabe: whose aa is meant?
            prefix = own_buchst
        elif m.group("level").startswith("Abs") or own_abs is None:
            prefix = own_par                             # "Absatz 2" -> "§ 5 Absatz 2"
        else:
            prefix = f"{own_par} Abs. {own_abs}"         # "Satz 1" -> "§ 5 Abs. 1 Satz 1"
        ref = _repeat_doppel_word(f"{prefix} {m.group(0)}")
        take(m, [f"{part} {own_law}" for part in split_repeated_levels(ref)])

    return [_form(f) for f in found]


def _form(ref: str | None) -> str | None:
    return _bundesrecht_form(ref) if ref and not ref.startswith(ANNEX_MARK) else ref


def annex_citations(m: re.Match, text: str, own_law: str, names: dict[str, str]) -> list[str | None]:
    """The annex citations of one ANNEX_CITE_RE match, as ANNEX_MARK strings (None: a law is named but unknown).

    The law: an abbreviation right after the citation ("Anlage 2 StVO"), else a law written out after it ("Anhang 1
    der Bioabfallverordnung"), else the text's own law. "Anlage 1 zu § 7 ARegV" cites the annex, not § 7."""
    word = "Anhang" if m.group("word").startswith("Anh") else "Anlage"
    zu = " ".join((m.group("zu1") or m.group("zu2") or "").split())
    law = m.group("abbr")
    if not law and OTHER_ACT_AFTER_RE.match(text, m.end()):
        return [None]
    if not law:
        named, law = law_after(text, m.end(), names)
        if named and not law:
            return [None]
        law = law or own_law
    nums = ANNEX_NUM_RE.findall(m.group("nums") or "") or [""]
    return [ANNEX_MARK + "\x1f".join(("", f"{word} {n}".strip(), law, zu)) for n in nums]


def law_after(text: str, end: int, names: dict[str, str]) -> tuple[bool, str | None]:
    """Is the § group ending at `end` followed by the name of a law? Returns (named, abbreviation).

    (True, "FZV")  for "... der Fahrzeug-Zulassungsverordnung" (name known from the law list)
    (True, None)   for "... des Aktiengesetzes" when the name is not known: another law, but unknown
    (False, None)  for "... des Absatzes 2", "... der Nummer 3" or nothing: the citation stays in its own law
    """
    m = LAW_AFTER_RE.match(text, end)
    if not m:
        return False, None
    words = m.group(1).split()
    for n in range(len(words), 0, -1):            # longest known name first
        law = _lookup_name(" ".join(words[:n]), names)
        if law:
            return True, law
    return (True, None) if LAW_WORD_RE.search(" ".join(words[:2])) else (False, None)


def law_name_index(records: list[dict]) -> dict[str, str]:
    """Map written-out law names to their abbreviation, e.g. "straßenverkehrsgesetz" -> "StVG".

    Built from `kurztitel` and short `langtitel` values of law_codes.json. Only names that point to
    exactly one law are kept, so an ambiguous name is never guessed.
    """
    seen: dict[str, set] = {}
    for r in records:
        for title in (r.get("kurztitel"), r.get("langtitel")):
            if title and len(title.split()) <= 3:
                seen.setdefault(_name_key(title), set()).add(r["jurabk"])
    return {name: next(iter(laws)) for name, laws in seen.items() if len(laws) == 1}


def _lookup_name(name: str, names: dict[str, str]) -> str | None:
    """Find a law name in `names`, also in its genitive/dative form ("Gesetzes", "Gesetzbuchs")."""
    key = _name_key(name)
    for candidate in (key, key[:-2] if key.endswith("es") else None, key[:-1] if key.endswith("s") else None):
        if candidate and candidate in names:
            return names[candidate]
    return None


def _name_key(name: str) -> str:
    return " ".join(name.lower().replace("-", " ").split())


def _overlaps(span: tuple[int, int], taken: list[tuple[int, int]]) -> bool:
    return any(span[0] < b and a < span[1] for a, b in taken)


# =============================================================================================================
# Step 2 - rewrite citation strings into the forms bundesrecht reads (our code)
# =============================================================================================================
# bundesrecht's normalise() splits simple lists ("§ 86 Absatz 1, 2"), but garbles longer ones and does not read some
# words. So lists are split first (one string per item) and those words are rewritten.

# "§ 56c Abs. 3 und § 56e", "Art. 91, Art. 87a", "§ 250 auch in Verbindung mit § 252", "…, §§ 180, 182": items that
# repeat the § or Art. sign. normalise() does not split these (it only knows "i.V.m.").
REPEATED_SIGN_RE = re.compile(r"(?:,\s*|\s+(?:und|oder|sowie|bzw\.|(?:auch\s+)?in\s+Verbindung\s+mit)\s+)"
                              r"(?=(?:§§?|Art\.?|Artikel)\s*\d)")
# Items that repeat a level word ("§ 281 Absatz 1 Satz 3 und Absatz 4"). normalise() garbles longer such lists:
# "§ 21 Absatz 1 Satz 1 oder 4, Absatz 1a Satz 1" -> "§ 21 Abs. 1 Satz 1 1a Satz 1".
LEVEL_WORDS = (r"(?:Absatzes|Absatz|Absätzen|Absätze|Abs\.|Satzes|Satz|Sätzen|Sätze|Nummern|Nummer|Nrn?\.|"
               r"Buchstaben|Buchstabe|Buchst\.|" + _DOPPEL + r")")
LEVEL_WORD_RE = re.compile(r"\b" + LEVEL_WORDS + r"(?=\s*\d|\s+[a-z]{1,2}\b)")
REPEATED_LEVEL_RE = re.compile(r"(?:,\s+|\s+(?:und|oder|sowie)\s+)(?=" + LEVEL_WORDS + r"\s*(?:\d|[a-z]{1,2}\b))")
# "Doppelbuchstabe aa, bb und cc": the list items get the word, so the list is split like the ones above.
DOPPEL_LIST_RE = re.compile(r"(" + _DOPPEL + r")\s*" + _DOUBLE_LETTER                   # group 1: the word
                            + r"(?:(?:,\s+|\s+(?:und|oder|bis)\s+)(?:" + _DOPPEL + r"\s*)?" + _DOUBLE_LETTER + r")*")
DOPPEL_ITEM_RE = re.compile(r"(,\s+|\s+(?:und|oder)\s+)(?=" + _DOUBLE_LETTER + r")")

# Words normalise() does not read:
SOWIE_RE = re.compile(r"\s+sowie\s+")                 # "Absatz 5 sowie 6" -> "Absatz 5 und 6"
INFLECTED = {"Absatzes": "Absatz", "Absätzen": "Absätze", "Satzes": "Satz", "Sätzen": "Sätze",   # "Absatzes 3" stays
             "Nummern": "Nummer", "Buchstaben": "Buchstabe"}                                 # unparsed, "Nummern 1
INFLECTED_RE = re.compile(r"\b(" + "|".join(INFLECTED) + r")\b")                             # bis 3" -> "Nr. n bis 3"
DOPPEL_WORD_RE = re.compile(r"\s*\b" + _DOPPEL + r"\s*(?=" + _DOUBLE_LETTER + r")")  # "Buchst. b aa", not "… Doppel…"

# Forms normalise() reads wrongly, handled after it (target_node, add_citation_edges):
# a Nummer written with its letter ("Nr. 2a", "Nummer 1a und 1b") is read as "Nr. 2 Buchst. a";
LETTERED_NR_RE = re.compile(r"\b(?:Nummer|Nrn?\.)\s*(\d+[a-z]?(?:\s*(?:,|und|oder|bis|sowie)\s*\d+[a-z]?)*)")
# a § or Art. numbered with a dot ("§ 20.29", BinSchStrO 2012) is read only up to the dot ("§§ 1.10, 1.11" -> "§ 1").
DOTTED_PARAGRAF_RE = re.compile(r"(?:§§?|Art\.?|Artikel)\s*(?:\d+[a-z]?\s*(?:,|und|oder|bis)\s*)*\d+\.\d")


def with_law(group: str, law: str) -> list[str]:
    """'§ 56c Abs. 3 und § 56e', 'StGB' -> ['§ 56c Abs. 3 StGB', '§ 56e StGB'].

    Lists that repeat the § sign or a level word are split (REPEATED_SIGN_RE, split_repeated_levels; a list of
    Doppelbuchstaben first gets the word for each item), and "sowie" becomes "und".
    """
    parts = [p for part in REPEATED_SIGN_RE.split(_repeat_doppel_word(group)) if part.strip()
             for p in split_repeated_levels(part.strip())]
    return [f"{SOWIE_RE.sub(' und ', part)} {law}" for part in parts]


def split_repeated_levels(group: str) -> list[str]:
    """'§ 281 Absatz 1 Satz 3 und Absatz 4' -> ['§ 281 Absatz 1 Satz 3', '§ 281 Absatz 4'].

    An item that starts with a level word gets the § and the levels above that word from the item before it:
    '§ 7 Abs. 1 Satz 2 und Satz 3' -> '§ 7 Abs. 1 Satz 3'. In a list of §§ the levels belong to the last §:
    '§§ 176b, 177 Absatz 2 und Absatz 3' -> '§ 177 Absatz 3'. (_CITE_GROUP only continues a group over a level
    word the group has used before; a new level word starts a citation of its own.)
    """
    pieces = REPEATED_LEVEL_RE.split(group)
    first = LEVEL_WORD_RE.search(pieces[0])
    if len(pieces) == 1 or not first:
        return [group]
    sign = pieces[0][:first.start()]                                   # "§ 281 ", "§§ 176b, 177 ", "Art. 3 "
    last_number = re.findall(r"\d+(?:\.\d+)*[a-z]*", sign)[-1]           # "§ 1.10" (BinSchStrO) stays whole
    sign = f"{'§' if sign.startswith('§') else 'Art.'} {last_number}"
    parts = [pieces[0].strip()]
    for piece in pieces[1:]:
        prev = parts[-1]
        words = list(LEVEL_WORD_RE.finditer(prev))
        level = _level_of(LEVEL_WORD_RE.match(piece).group(0))
        cut = next((w.start() for w in words if _level_of(w.group(0)) == level), len(prev))
        levels = prev[words[0].start():cut].strip() if words else ""
        parts.append(" ".join(p for p in (sign, levels, piece.strip()) if p))
    return parts


def _level_of(word: str) -> str:
    """Level of a level word, in any form: 'Absätzen' -> 'Abs', 'Nr.' -> 'Nr', 'Doppelbuchst.' -> 'Doppelbuchst'."""
    return {"Abs": "Abs", "Sat": "Satz", "Sät": "Satz", "Num": "Nr", "Nr.": "Nr", "Nrn": "Nr", "Buc": "Buchst",
            "Dop": "Doppelbuchst"}[word[:3]]


def _repeat_doppel_word(ref: str) -> str:
    """'Doppelbuchstabe aa, bb und cc' -> 'Doppelbuchstabe aa, Doppelbuchstabe bb und Doppelbuchstabe cc', so the
    list is split like any list that repeats a level word (normalise() garbles 'Buchst. b aa oder bb')."""
    return DOPPEL_LIST_RE.sub(lambda m: DOPPEL_ITEM_RE.sub(lambda s: f"{s.group(1)}{m.group(1)} ", m.group(0)), ref)


def _bundesrecht_form(ref: str) -> str:
    """Inflected words in their base form ("des Absatzes 3" -> "Absatz 3") and Doppelbuchstaben as a second letter
    ("Buchstabe b Doppelbuchstabe aa" -> "Buchstabe b aa"), the forms bundesrecht reads."""
    ref = INFLECTED_RE.sub(lambda w: INFLECTED[w.group(1)], ref)
    return DOPPEL_WORD_RE.sub(" ", ref)


def lettered_nummern(ref: str) -> set[str]:
    """Nummern written with their letter in a citation string: '§ 308 Nummer 1a und 1b BGB' -> {'1a', '1b'}."""
    return {n for m in LETTERED_NR_RE.finditer(ref) for n in re.findall(r"\b\d+[a-z]\b", m.group(1))}


# =============================================================================================================
# Steps 3-5 - resolve with bundesrecht, then map the answer to a node of the graph
# =============================================================================================================

# A cited part that does not exist usually means the citation belongs to another law: skip it. ("Satz … not
# found" is kept, see SATZ_DISAGREES_RE; "Abs. … not found" is first looked up in the graph, see ABSATZ_NOT_FOUND_RE.)
MISSING_PART_RE = re.compile(r"^(Nr\.|Buchst\.|Unterbuchst\.) \S+ not found")
# Levels taken from the graph's own tree (same corpus) when bundesrecht cannot resolve them:
# - an Absatz bundesrecht does not know: the corpus stores some Absätze as closing texts of the Absatz before
#   (SGB 5 § 342 Abs. 2a), and bundesrecht keeps them inside that Absatz ("Abs. 2a not found");
# - a Satz that bundesrecht's simple splitter numbers differently (it never splits before "Satz 1 gilt ..."
#   because it treats "Satz" as an abbreviation) and reports as not found or standalone;
# - a lettered Nummer, see LETTERED_NR_RE.
ABSATZ_NOT_FOUND_RE = re.compile(r"^Abs\. \S+ not found")
SATZ_DISAGREES_RE = re.compile(r"^Satz \S+ (not found|is standalone)")


def target_node(graph: nx.DiGraph, result, graph_ids: dict, absatz_index: dict,
                lettered: set[str] = frozenset()) -> tuple[str | None, str]:
    """Node ID for a bundesrecht QueryResult, or (None, reason).

    Goes down Paragraf -> Absatz -> Satz -> Nummer -> Buchstabe -> Unterbuchstabe, but never deeper than
    `resolved_depth`. Nummern hang under their Satz, so a citation without a Satz ("Abs. 4 Nr. 2") takes the first
    Satz of the Absatz that has that Nummer (_find_under_saetze). If a level's node is missing (rare layout
    differences), the deepest existing ancestor is used. A cited Nummer or Buchstabe that bundesrecht does not
    find is skipped ("sub_reference_not_found").

    Three exceptions take a level from the graph's own tree when bundesrecht cannot resolve it; every cited level
    below it is then taken from the graph too and must exist there, otherwise the reference is skipped:
    - "absatz_from_graph": bundesrecht does not know the cited Absatz ("Abs. 2a not found"), but the graph
      has it as a numbered Absatz (SGB 5 § 342 Abs. 2a, which the corpus stores as a closing text of Abs. 2).
    - "satz_from_graph": bundesrecht resolved the Absatz, but says the cited Satz is "not found" or
      "standalone" (its splitter numbers Sätze differently), and the graph has that Satz. If the graph has
      no such Satz either, the link stays at bundesrecht's Absatz.
    - "nummer_from_graph": the citation writes a Nummer with its letter ("Nr. 2a", listed in `lettered`),
      which bundesrecht reads as "Nr. 2 Buchst. a", and the graph has Nummer 2a. If it has no Nummer 2a,
      bundesrecht's reading stands: older laws write "Nr. 3b" for "Nr. 3 Buchstabe b" (SGB 5 § 276).
    """
    note = result.resolution_note or ""
    numbers = _sub_ref_numbers(result)                    # {"Abs": "1", "Satz": "2", "Nr": "3", "Buchst": "a"}
    nr_key, buchst_key, dbuchst_key = numbers.get("Nr"), numbers.get("Buchst"), numbers.get("Doppelbuchst")
    lettered_nr = f"{nr_key}{buchst_key}" if f"{nr_key}{buchst_key}" in lettered else None
    if MISSING_PART_RE.match(note) and not lettered_nr:
        return None, "sub_reference_not_found"

    # 1. The law and the § (bundesrecht resolved them).
    par, reason = _paragraf_node(graph, result, graph_ids)
    if par is None:
        return None, reason

    # 2. The Absatz - from the graph if bundesrecht does not know it - and the Satz.
    depth = DEPTHS.index(result.resolved_depth) if result.resolved_depth in DEPTHS else 0
    abs_node, from_graph = None, None
    if ABSATZ_NOT_FOUND_RE.match(note):
        abs_node = node_id(par, f"Abs {numbers.get('Abs')}")
        if abs_node not in graph or not graph.nodes[abs_node].get("numbered"):
            return None, "sub_reference_not_found"
        from_graph = "absatz_from_graph"
    elif "Satz" in numbers and SATZ_DISAGREES_RE.match(note):
        from_graph = "satz_from_graph"
    if from_graph:
        depth = len(DEPTHS) - 1                           # go as deep as cited; only existing nodes are used
    if abs_node is None and depth >= 1 and result.absatz_data is not None:
        abs_node = _resolved_absatz(graph, par, result, absatz_index)
    satz = node_id(abs_node, f"Satz {numbers['Satz']}") if abs_node and "Satz" in numbers else None

    # 3. A lettered Nummer: the graph's Nummer 2a if it has one, else bundesrecht's "Nr. 2 Buchst. a".
    nummer = None
    if lettered_nr:
        nr = f"Nr {lettered_nr}"
        nummer = (node_id(satz, nr) if satz else _find_under_saetze(graph, abs_node, nr)) if abs_node else None
        if nummer in graph:
            nr_key, buchst_key, dbuchst_key = lettered_nr, dbuchst_key, None   # "Nr. 2a Buchst. b": b is under 2a
            from_graph, depth = from_graph or "nummer_from_graph", len(DEPTHS) - 1
        elif MISSING_PART_RE.match(note):
            return None, "sub_reference_not_found"                         # neither Nr 2a nor Nr 2 Buchst. a

    # 4. Walk down the cited levels.
    path = _cited_path(graph, par, abs_node, satz, nr_key, buchst_key, dbuchst_key, depth, strict=bool(from_graph))

    # 5. The deepest node: with a level from the graph, everything cited from that level down must exist.
    if from_graph == "satz_from_graph" and satz not in graph:
        from_graph = None                                 # the graph has no such Satz either: bundesrecht's Absatz stands
    if from_graph:
        taken = path.index({"absatz_from_graph": abs_node, "satz_from_graph": satz,
                            "nummer_from_graph": nummer}[from_graph])
        if any(p not in graph for p in path[taken:]):
            return None, "sub_reference_not_found"
        return path[-1], from_graph
    for node in reversed(path):
        if node and node in graph:
            return node, "ok"
    return None, "paragraf_not_in_graph"


def _sub_ref_numbers(result) -> dict:
    """Numbers bundesrecht parsed for each level, e.g. {'Abs': '1', 'Satz': '2', 'Nr': '3', 'Buchst': 'a'}.
    A second Buchstabe ("Buchst. b Buchst. aa") is the Doppelbuchstabe."""
    numbers = {}
    para = result.resolved_para
    for sr in (para.sub_refs if para else []):
        level = "Doppelbuchst" if sr.level == "Buchst" and "Buchst" in numbers else sr.level
        numbers.setdefault(level, sr.number.lower().rstrip("."))
    return numbers


def _paragraf_node(graph: nx.DiGraph, result, graph_ids: dict) -> tuple[str | None, str]:
    """The Paragraf node of the § bundesrecht resolved, or (None, reason)."""
    gid = graph_ids.get(result.law_data.jurabk)
    if gid is None:
        return None, "law_not_in_graph"
    if not result.section:
        return None, "not_found_by_bundesrecht"
    label = unit_label(result.section.get("paragraf"))
    par = node_id(gid, label) if label else None
    if par not in graph:
        return None, "paragraf_not_in_graph"
    return par, "ok"


def _resolved_absatz(graph: nx.DiGraph, par: str, result, absatz_index: dict) -> str | None:
    """The node of the Absatz bundesrecht resolved, found again by its corpus text (tree.absatz_key)."""
    abs_node = absatz_index.get((par, absatz_key(result.absatz_data.get("absatz"))))
    if abs_node is None:   # Paragraf with a single Absatz, cited without "Abs.": that Absatz is meant
        absaetze = [n for n in graph.successors(par) if graph.nodes[n]["type"] == ABSATZ]
        abs_node = absaetze[0] if len(absaetze) == 1 else None
    return abs_node


def _cited_path(graph: nx.DiGraph, par: str, abs_node: str | None, satz: str | None, nr_key: str | None,
                buchst_key: str | None, dbuchst_key: str | None, depth: int, strict: bool) -> list[str | None]:
    """The node IDs from the Paragraf down to the cited level, at most `depth` deep (None where none is found).

    strict: a Nummer is taken only from the cited Satz, not searched in the other Sätze (when a level comes from
    the graph, nothing is searched).
    """
    path = [par]
    if not abs_node:
        return path
    path.append(abs_node)
    if depth >= 2 and satz:
        path.append(satz)
    if depth >= 3 and nr_key:
        nr = f"Nr {nr_key}"
        cited = node_id(satz, nr) if satz else None
        if strict and satz:
            path.append(cited)
        else:
            path.append(cited if cited in graph else _find_under_saetze(graph, abs_node, nr))
    if depth >= 4 and buchst_key:
        buchst = f"Buchst {buchst_key}"
        if path[-1] and graph.nodes.get(path[-1], {}).get("type") == NUMMER:
            path.append(node_id(path[-1], buchst))
        else:   # lettered list directly in the Satz ("Abs. 2 Buchst. a")
            path.append(_find_under_saetze(graph, abs_node, buchst))
    if depth >= 5 and dbuchst_key and path[-1]:
        path.append(node_id(path[-1], f"Doppelbuchst {dbuchst_key}"))
    return path


def _find_under_saetze(graph: nx.DiGraph, abs_node: str, child: str) -> str | None:
    """'Abs. 4 Nr. 2' without a Satz: the `child` (e.g. "Nr 2") of the first Satz of the Absatz that has it.

    Same choice as bundesrecht, which reads the Absatz's lists as one flat list and takes the first match.
    """
    for satz in graph.successors(abs_node):
        if graph.nodes[satz].get("type") == SATZ and node_id(satz, child) in graph:
            return node_id(satz, child)
    return None


# =============================================================================================================
# The loop over one code: every text node, every citation in it
# =============================================================================================================

CITATION_WORD_RE = re.compile(r"§|Art|Abs|Satz|Sätz|Nummer|Nr\.|Doppelbuchst")   # quick filter; "Abs" = "Absätze" too
CITED_LEVEL = {"Abs": "Abs.", "Satz": "Satz", "Nr": "Nr.", "Buchst": "Buchst."}   # node ID part -> citation word


def add_citation_edges(graph: nx.DiGraph, lib, code_id: str, jurabk: str, graph_ids: dict,
                       absatz_index: dict, names: dict[str, str], stats: CitationStats,
                       nodes: list[str] | None = None) -> None:
    """Add `cites` edges for every text node of one code (the steps: module docstring).

    graph_ids    : jurabk -> code node ID for every code in the graph (targets outside are counted)
    absatz_index : from tree.add_code, to place a resolved Absatz on its node
    names        : from law_name_index, for laws written out in full
    nodes        : the nodes of this code (build_graph.py passes them, so the graph is not scanned for each code)
    """
    art_law = any(graph.nodes[n].get("label", "").startswith("Art ")
                  for n in graph.successors(code_id) if graph.nodes[n]["type"] != "Titel")
    if nodes is None:
        nodes = [n for n, d in graph.nodes(data=True) if d.get("code") == code_id]
    for src in nodes:
        if graph.nodes[src].get("type") not in TEXT_NODE_TYPES:
            continue
        # A Satz is searched in its own words only: its list items are text nodes of their own (no double counting).
        # A Nummer or Buchstabe is searched in its text and in the text after its own sub-list (`schluss`).
        node = graph.nodes[src]
        text = " ".join(t for t in (node.get("own_text", node.get("text")), node.get("schluss")) if t)
        if not CITATION_WORD_RE.search(text):
            continue
        par, own_abs = _paragraf_and_absatz(graph, src)
        spans = []
        find_citations(text, jurabk, par, own_abs, art_law, names, _own_buchstabe(src, own_abs), spans)
        starts = sorted(s[0] for s in spans)
        for start, end, matched, raws in spans:
            outcomes = []                                    # what became of each reference of this match
            for raw in raws:
                stats.found += 1
                if raw and raw.startswith(ANNEX_MARK):
                    stats.references += 1
                    _link_annex(graph, lib, stats, src, text, raw, code_id, jurabk, graph_ids, outcomes)
                    continue
                lettered = lettered_nummern(raw) if raw else set()   # "Nr. 2a", before normalise() makes it "Nr. 2 Buchst. a"
                for canonical in _canonical_references(raw, stats, src, text, outcomes):
                    stats.references += 1
                    _link_reference(graph, lib, stats, src, text, canonical, lettered, code_id, graph_ids,
                                    absatz_index, outcomes)
            record = _span_record(node, src, start, end, matched, outcomes)
            clause = version_clause_after(text, end)
            if clause:
                _add_version_clause(graph, src, outcomes, record, clause, stats)
            function = reference_function(text, start, end, next((x for x in starts if x >= end), None))
            if function:
                _add_reference_function(graph, src, outcomes, record, function, stats)
            stats.spans.append(record)


def _add_reference_function(graph: nx.DiGraph, src: str, outcomes: list, record: dict, function: str,
                            stats: CitationStats) -> None:
    """What the citation does, read from the words around it ("gilt entsprechend", "im Sinne des", "abweichend von";
    functions.py), goes on the edges this citation created and on its span record."""
    record["reference_function"] = function
    for o in outcomes:
        if o.get("outcome") == "linked":
            graph.edges[src, o["target"]]["reference_function"] = function
            stats.reference_functions[function] += 1


def _add_version_clause(graph: nx.DiGraph, src: str, outcomes: list, record: dict, clause: tuple[str, str],
                        stats: CitationStats) -> None:
    """A version clause right after the cited law ("in der Fassung … vom …", "die zuletzt durch … geändert worden
    ist", "in der jeweils geltenden Fassung"; dates.version_clause_after) goes on the edges this citation created and
    on its span record. Edges created by an earlier citation of the same target keep what they have."""
    kind, day = clause
    record["version_clause"], record["version_date"] = kind, day
    for o in outcomes:
        if o.get("outcome") == "linked":
            graph.edges[src, o["target"]].update(version_clause=kind, version_date=day)
            stats.version_clauses[kind] += 1


def _canonical_references(raw: str | None, stats: CitationStats, src: str, text: str,
                          outcomes: list) -> list[str]:
    """normalise() (bundesrecht): one citation string -> its single canonical references. [] if it is skipped
    (the reason is added to `outcomes`)."""
    if raw is None:
        stats.skip("law_named_but_unknown", src, text, "(law written out, not in the law list)")
        outcomes.append({"ref": None, "outcome": "law_named_but_unknown"})
        return []
    if DOTTED_PARAGRAF_RE.search(raw):                    # bundesrecht would read "§§ 1.10, 1.11" as "§ 1"
        stats.skip("dotted_paragraf", src, text, raw)
        outcomes.append({"ref": raw, "outcome": "dotted_paragraf"})
        return []
    try:
        return normalise(raw) or [raw]
    except Exception:                                     # never let one odd string stop the run
        stats.skip("parse_error", src, text, raw)
        outcomes.append({"ref": raw, "outcome": "parse_error"})
        return []


def _link_reference(graph: nx.DiGraph, lib, stats: CitationStats, src: str, text: str, canonical: str,
                    lettered: set[str], code_id: str, graph_ids: dict, absatz_index: dict, outcomes: list) -> None:
    """query_canonical() (bundesrecht) for one reference, then the edge to its node (or count why there is none).
    What became of the reference is added to `outcomes`."""
    try:
        results = lib.query_canonical(canonical)
    except Exception:
        stats.skip("parse_error", src, text, canonical)
        outcomes.append({"ref": canonical, "outcome": "parse_error"})
        return
    if not results:                                       # law unknown to bundesrecht, or no law
        stats.skip("not_found_by_bundesrecht", src, text, canonical)
        outcomes.append({"ref": canonical, "outcome": "not_found_by_bundesrecht"})
        return
    for result in results:
        note = result.resolution_note or ""
        target, reason = target_node(graph, result, graph_ids, absatz_index, lettered)
        if target is None:
            if reason == "law_not_in_graph":
                stats.laws_not_in_graph[result.law_data.jurabk] += 1
            stats.skip(reason, src, text, canonical, note)
            outcomes.append({"ref": canonical, "outcome": reason, "note": note})
            continue
        linked = {"ref": canonical, "target": target, "note": note, "from_graph": reason if reason in FROM_GRAPH else ""}
        if target == src or graph.has_edge(src, target):
            outcomes.append({**linked, "outcome": "self" if target == src else "already_linked"})
            continue
        outcomes.append({**linked, "outcome": "linked"})
        cross = graph.nodes[target]["code"] != code_id
        graph.add_edge(src, target, relation=CITES, target_level=graph.nodes[target]["type"],
                       cross_code=cross, ref=canonical, bundesrecht_note=note,
                       **{flag: reason == flag for flag in FROM_GRAPH})   # absatz_/satz_/nummer_from_graph
        stats.count_link(code_id, graph.nodes[target]["type"], cross, reason, note, src, target, canonical)


def _link_annex(graph: nx.DiGraph, lib, stats: CitationStats, src: str, text: str, raw: str, code_id: str,
                jurabk: str, graph_ids: dict, outcomes: list) -> None:
    """An annex citation (ANNEX_MARK string): bundesrecht confirms the law, the graph must have the annex."""
    _, label, law, zu = raw.split("\x1f")[1:]
    ref = " ".join(p for p in (label, zu, law) if p)
    if law == jurabk:
        gid = code_id
    else:
        law_data = lib.get_law(law)
        if law_data is None:
            stats.skip("not_found_by_bundesrecht", src, text, ref)
            outcomes.append({"ref": ref, "outcome": "not_found_by_bundesrecht"})
            return
        gid = graph_ids.get(law_data.jurabk)
        if gid is None:
            stats.laws_not_in_graph[law_data.jurabk] += 1
            stats.skip("law_not_in_graph", src, text, ref)
            outcomes.append({"ref": ref, "outcome": "law_not_in_graph"})
            return
    target = node_id(gid, label) if label else None
    if label == "Anlage" or not label:              # "Anlage zu § 1": the law's only annex
        annexes = [n for n in graph.successors(gid) if graph.nodes[n]["type"] == ANLAGE] if gid in graph else []
        target = annexes[0] if len(annexes) == 1 else node_id(gid, "Anlage")
    if target not in graph:
        stats.skip("anlage_not_in_graph", src, text, ref)
        outcomes.append({"ref": ref, "outcome": "anlage_not_in_graph"})
        return
    linked = {"ref": ref, "target": target, "note": "", "from_graph": "anlage_from_graph"}
    if target == src or graph.has_edge(src, target):
        outcomes.append({**linked, "outcome": "self" if target == src else "already_linked"})
        return
    outcomes.append({**linked, "outcome": "linked"})
    cross = graph.nodes[target]["code"] != code_id
    graph.add_edge(src, target, relation=CITES, target_level=ANLAGE, cross_code=cross, ref=ref, bundesrecht_note="",
                   **{flag: flag == "anlage_from_graph" for flag in FROM_GRAPH})
    stats.count_link(code_id, ANLAGE, cross, "anlage_from_graph", "", src, target, ref)


def _paragraf_and_absatz(graph: nx.DiGraph, nid: str) -> tuple[str | None, str | None]:
    """Paragraf label and Absatz number of a text node, read from its ID ("BGB::§ 433::Abs 1::Satz 2" -> "§ 433",
    "1"). The Absatz number is None if the Paragraf has no "(n)" (such an Absatz is not cited by number).
    Both are None for a text outside a § (an annex, a generic unit): it has no own § to cite "Absatz 2" in."""
    parts = nid.split("::")
    par = parts[1]
    if not unit_label(par):
        return None, None
    abs_part = next((p for p in parts[2:] if p.startswith("Abs ")), None)
    abs_node = node_id(*parts[:parts.index(abs_part) + 1]) if abs_part else None
    numbered = abs_node is not None and graph.nodes[abs_node].get("numbered")
    return par, (abs_part[4:] if numbered else None)


def _own_buchstabe(nid: str, own_abs: str | None) -> str | None:
    """The Buchstabe a text node is in, as a citation: 'BGB::§ 309::Abs 1::Satz 1::Nr 8::Buchst b::Doppelbuchst ee'
    -> '§ 309 Abs. 1 Satz 1 Nr. 8 Buchst. b'. None if the text is not inside a Buchstabe, or a level has only a
    position ("Nr (1)" for a dash item), which cannot be cited. Used for "nach dem Doppelbuchstaben ff"."""
    parts = nid.split("::")[1:]
    if not any(p.startswith("Buchst ") for p in parts):
        return None
    out = [parts[0].replace("Art ", "Art. ")]
    for part in parts[1:]:
        level, number = part.split(" ", 1)
        if "(" in number:
            return None
        if level != "Abs" or own_abs is not None:             # an Absatz without "(n)" is not cited
            out.append(f"{CITED_LEVEL[level]} {number}")
        if level == "Buchst":
            return " ".join(out)
    return None


def _span_record(node: dict, src: str, start: int, end: int, matched: str, outcomes: list) -> dict:
    """One found citation for citation_spans.jsonl. The searched text is the node's own words (`own_text`, or
    `text`) and, joined by one space, its `schluss`; the offsets are given relative to the field they fall in."""
    own_field = "own_text" if "own_text" in node else "text"
    own = node.get(own_field) or ""
    field_name, offset = (own_field, 0) if own and start < len(own) else ("schluss", len(own) + 1 if own else 0)
    return {"node": src, "field": field_name, "start": start - offset, "end": end - offset, "text": matched,
            "refs": outcomes}


# =============================================================================================================
# Bookkeeping for the report
# =============================================================================================================

# Why a citation was not linked (shown in the report next to each reason).
NOT_LINKED_REASONS = {
    "law_not_in_graph": "The cited law exists, but it is not part of this build. Build it too to get these edges.",
    "sub_reference_not_found": "The cited Absatz/Nummer/Buchstabe does not exist in the target (neither in "
                               "bundesrecht nor, for an Absatz, in the graph). Usually the citation belongs to "
                               "another law named elsewhere in the sentence, so it is skipped.",
    "not_found_by_bundesrecht": "bundesrecht could not resolve the reference (§ not in the law, unknown law, or a "
                                "form normalise() cannot split, e.g. '§ 491a bis 502 sowie 505a').",
    "law_named_but_unknown": "The text names a law in full ('des …gesetzes'), but the name is not in the law "
                             "list, so the citation is not attributed to any law.",
    "paragraf_not_in_graph": "bundesrecht resolved the §, but the graph has no node for it (layout difference).",
    "parse_error": "bundesrecht raised an error on this string; it is skipped.",
    "anlage_not_in_graph": "An annex citation (\"Anlage 2\", \"Anhang I\") whose law is known, but the graph has no "
                           "such annex of that law (often an annex of an EU act named earlier in the sentence).",
    "dotted_paragraf": "The § is numbered with a dot (\"§ 20.29\" in BinSchStrO 2012 and similar laws). bundesrecht "
                       "reads such numbers only up to the dot (\"§§ 1.10, 1.11\" -> \"§ 1\"), so the reference is "
                       "skipped instead of linked to the wrong §.",
}
MAX_EXAMPLES = 8


@dataclass
class CitationStats:
    """Counts and examples for the report: what was found, linked, and why the rest was not linked."""
    found: int = 0                                             # citation strings found in the texts
    references: int = 0                                        # after normalise() expanded lists/ranges
    linked: int = 0
    by_target: Counter = field(default_factory=Counter)        # target node type -> edges
    cross_code: int = 0
    not_linked: Counter = field(default_factory=Counter)       # reason -> count
    not_linked_by_code: Counter = field(default_factory=Counter)
    linked_by_code: Counter = field(default_factory=Counter)
    laws_not_in_graph: Counter = field(default_factory=Counter)
    examples: dict = field(default_factory=lambda: defaultdict(list))   # reason -> [example dict]
    fallbacks: Counter = field(default_factory=Counter)        # linked, but less deep than cited (bundesrecht note)
    fallback_examples: dict = field(default_factory=lambda: defaultdict(list))
    from_graph: Counter = field(default_factory=Counter)       # Absatz/Satz/Nummer -> links taking it from the graph
    from_graph_examples: dict = field(default_factory=lambda: defaultdict(list))
    spans: list = field(default_factory=list)                  # every citation found, with outcomes (explorer)
    version_clauses: Counter = field(default_factory=Counter)  # edges with a version clause, by kind (dates.py)
    reference_functions: Counter = field(default_factory=Counter)   # edges with a function, by kind (functions.py)

    def skip(self, reason: str, src: str, text: str, ref: str, note: str = "") -> None:
        """Count a citation that was not linked and keep a few examples (source node, text, reference)."""
        self.not_linked[reason] += 1
        self.not_linked_by_code[src.split("::")[0]] += 1
        if len(self.examples[reason]) < MAX_EXAMPLES:
            self.examples[reason].append({"source": src, "text": _excerpt(text, ref), "ref": ref, "note": note})

    def count_link(self, code_id: str, target_type: str, cross: bool, reason: str, note: str, src: str,
                   target: str, ref: str) -> None:
        """Count a new edge; a level taken from the graph, or a link less deep than cited, is noted with examples."""
        if reason in FROM_GRAPH:
            self._example(self.from_graph, self.from_graph_examples, FROM_GRAPH[reason], src, target, ref, note)
        elif note:                                             # e.g. "Satz 3 not found in § 2 Abs. 1" -> pattern
            kind = re.sub(r" in .*", "", re.sub(r"\d+\w*", "N", note.split(" - ")[0]))
            self._example(self.fallbacks, self.fallback_examples, kind, src, target, ref, note)
        self.linked += 1
        self.linked_by_code[code_id] += 1
        self.cross_code += cross
        self.by_target[target_type] += 1

    @staticmethod
    def _example(counter: Counter, examples: dict, kind: str, src: str, target: str, ref: str, note: str) -> None:
        counter[kind] += 1
        if len(examples[kind]) < MAX_EXAMPLES:
            examples[kind].append({"source": src, "target": target, "ref": ref, "note": note})


def _excerpt(text: str, ref: str, width: int = 110) -> str:
    """Short piece of `text` around the cited § (so the example shows the citation in context)."""
    text = " ".join(text.split())
    anchor = re.search(r"§|Art\.?\s*\d|Absatz|Satz|Nummer", text)
    start = max(0, (anchor.start() if anchor else 0) - 30)
    piece = text[start:start + width]
    return ("…" if start else "") + piece + ("…" if start + width < len(text) else "")
