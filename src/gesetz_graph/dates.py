# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Dates in the law: the dates of each law (metadata) and the dated expressions in its text.

The corpus is one snapshot (release 1.0.0: 3 Dec 2026), but it carries many dates. This module reads them; it never infers a date
that is not written down.

1. Law dates, from the corpus record (`law_dates`):
       ausfertigung_datum   signing date                    "2013-03-06"
       fundstelle           promulgation reference          "BGBl I 2013, 367"
       stand                every status note, typed, with its dates
                            {"typ": "Stand", "text": "zuletzt geändert durch Art. 3b G v. 19.7.2023 I Nr. 197",
                             "date": "2023-07-19", "effective": ""}
       last_amended         date of the latest amending act named in a "Stand" note
       neugefasst           date of the latest new promulgation ("Neuf": "Neugefasst durch Bek. v. 30.6.2015 I 1095")
       text_valid_from      "(+++ Textnachweis Geltung ab: 1.1.1964 +++)" -> "1964-01-01"
       abrufdatum           the day the law's text was fetched ("03.12.2026" -> "2026-12-03")
       fussnoten            the law's footnotes, one per line
   `date` is the date of the act a note names ("v. 19.7.2023"); `effective` is the date it takes effect when the note
   says so ("mWv 1.1.1995", "mit Ablauf des 31.5.2032").

2. Temporal spans, in any text (`temporal_spans`): every written date, and three phrases that fix which version of
   a cited law is meant. Kinds (descriptive; no legal interpretation is added):
       fassung_vom        "in der Fassung der Bekanntmachung vom 17. Mai 2013", "in der am 1. Januar 2020 geltenden
                          Fassung"                                          the version of that day
       fassung_bis        "in der bis zum 31. Dezember 2007 geltenden Fassung"   the version in force until that day
       fassung_ab         "in der ab dem 1. Januar 2024 geltenden Fassung"       the version in force from that day
       zuletzt_geaendert  "die zuletzt durch Artikel 2 des Gesetzes vom 5. Mai 2020 (BGBl. I S. 99) geändert worden
                          ist"                                              the version as last amended by that act
       jeweils_geltend    "in der jeweils geltenden Fassung"                whatever version applies (no date)
       in_force           a date followed by "in Kraft" / "außer Kraft"     "tritt am 1. Januar 2025 in Kraft"
       until              "bis zum 31. Dezember 2025", "vor dem …", "spätestens am …", "mit Ablauf des …"
       from               "ab dem 1. Juli 2024", "seit dem …", "nach dem …", "mit Wirkung vom …", "vom … bis …"
       act_date           "vom 12. März 2001" after anything else: usually the date of a cited act
       date               any other date
   Dates are written "12. März 2001", "12.3.2001" or "12. 03. 2001"; each span carries the ISO date (none for
   jeweils_geltend).

3. Version clause of a citation (`version_clause_after`): one of the first five kinds that follows the cited law
   directly, with nothing in between but that law's own date and gazette reference:
       "§§ 19 und 20 der Bundeshaushaltsordnung vom 19. August 1969 (BGBl. I S. 1284), die zuletzt durch Artikel 10
        des Gesetzes vom 9. Dezember 2010 (BGBl. I S. 1885) geändert worden ist"
            -> ("zuletzt_geaendert", "2010-12-09")
   A clause further away is not attached (it often belongs to an EU act or a contract named in between); it stays
   a temporal span.
"""
from __future__ import annotations

import re
from datetime import date

MONTHS = {"januar": 1, "jänner": 1, "februar": 2, "märz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7,
          "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12}
_MONTH = r"(?:Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)"
# "12. März 2001", "1.Januar 2025" (written month) or "12.3.2001", "12. 03. 2001" (numbers); never part of a longer
# number ("§ 20.29.2001" does not occur, but "1.10.2.2020" would not be read as a date).
DATE = (r"(?<![\d.])(?:\d{1,2}\.\s?" + _MONTH + r"\s+\d{4}"
        r"|\d{1,2}\.\s?\d{1,2}\.\s?\d{4})(?![\d])")
DATE_RE = re.compile(DATE)
_WORD_DATE_RE = re.compile(r"(\d{1,2})\.\s?(" + _MONTH + r")\s+(\d{4})")
_NUM_DATE_RE = re.compile(r"(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})")


def iso(text: str) -> str | None:
    """The first date in `text` as YYYY-MM-DD, or None. Impossible dates ("31.2.2020") give None.

    >>> iso("Neugefasst durch Bek. v. 30.6.2015 I 1095"), iso("vom 12. März 2001"), iso("§ 3")
    ('2015-06-30', '2001-03-12', None)
    """
    m = DATE_RE.search(text or "")
    if not m:
        return None
    s = m.group(0)
    w = _WORD_DATE_RE.match(s)
    d, mo, y = (int(w.group(1)), MONTHS[w.group(2).lower()], int(w.group(3))) if w else \
        tuple(int(x) for x in _NUM_DATE_RE.match(s).groups())
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


# ----------------------------------------------------------------------------------------------- 1. law dates
_ACT_DATE_RE = re.compile(r"\bv\.\s*(\d{1,2}\.\d{1,2}\.\d{4})")                 # "G v. 19.7.2023"
_EFFECTIVE_RE = re.compile(r"(?:mWv|mit Wirkung vom|mit Ablauf des)\s*(\d{1,2}\.\d{1,2}\.\d{4})")
_TEXT_VALID_RE = re.compile(r"Textnachweis(?:\s+Geltung)?\s+ab:?\s*(\d{1,2}\.\d{1,2}\.\d{4})")


def stand_entry(typ: str, text: str) -> dict:
    """One status note of a law, with the date of the act it names and the date it takes effect.

    >>> stand_entry("Aufh", "V aufgeh. durch § 9a idF d. Art. 2 V v. 8.7.2025 mWv 1.7.2026")
    {'typ': 'Aufh', 'text': 'V aufgeh. durch § 9a idF d. Art. 2 V v. 8.7.2025 mWv 1.7.2026', 'date': '2025-07-08', 'effective': '2026-07-01'}
    """
    text = " ".join((text or "").split())
    act, eff = _ACT_DATE_RE.search(text), _EFFECTIVE_RE.search(text)
    return {"typ": typ or "", "text": text, "date": (iso(act.group(1)) or "") if act else "",
            "effective": (iso(eff.group(1)) or "") if eff else ""}


def law_dates(record: dict) -> dict:
    """The dates of one law, from its corpus record (module docstring, part 1). Missing values are ""."""
    meta = record.get("metadaten") or {}
    fund = meta.get("fundstelle") or {}
    stand = [stand_entry(s.get("standtyp"), s.get("standkommentar")) for s in meta.get("standangaben") or []]
    notes = [" ".join(str(x).split()) for x in record.get("fussnoten") or [] if str(x).strip()]
    valid = next((m.group(1) for n in notes for m in [_TEXT_VALID_RE.search(n)] if m), "")
    abruf = meta.get("abrufdatum") or ""
    return {
        "ausfertigung_datum": meta.get("ausfertigung_datum") or "",
        "fundstelle": " ".join(p for p in (fund.get("periodikum"), fund.get("zitstelle")) if p),
        "stand": stand,
        "last_amended": max((s["date"] for s in stand if s["typ"] == "Stand" and s["date"]), default=""),
        "neugefasst": max((s["date"] for s in stand if s["typ"] == "Neuf" and s["date"]), default=""),
        "text_valid_from": (iso(valid) or "") if valid else "",
        "abrufdatum": (iso(abruf) or "") if abruf else "",
        "fussnoten": "\n".join(notes),
    }


def footnotes(section: dict) -> str:
    """The footnotes of one corpus section (a § / Art., an annex or a text section), one per line; "" if none."""
    return "\n".join(" ".join(str(x).split()) for x in section.get("fussnoten") or [] if str(x).strip())


# ------------------------------------------------------------------------------------------- 2. temporal spans
_POSS = r"(?:der|ihrer|seiner)"
_IN_FORCE_ADJ = r"\s+(?:geltenden|gültigen)\s+Fassung"
FASSUNG_VOM_RE = re.compile(r"\bin\s+" + _POSS + r"\s+(?:Fassung\s+(?:der\s+Bekanntmachung\s+)?vom\s+(?P<d1>" + DATE
                            + r")|am\s+(?P<d2>" + DATE + r")" + _IN_FORCE_ADJ + r")")
FASSUNG_BIS_RE = re.compile(r"\bin\s+" + _POSS + r"\s+bis\s+(?:zum\s+)?(?P<d1>" + DATE + r")" + _IN_FORCE_ADJ)
FASSUNG_AB_RE = re.compile(r"\bin\s+" + _POSS + r"\s+(?:ab\s+(?:dem\s+)?|seit\s+(?:dem\s+)?|vom\s+)(?P<d1>" + DATE
                           + r")(?:\s+an)?" + _IN_FORCE_ADJ)
ZULETZT_RE = re.compile(r"\bzuletzt\s+durch\s+(?:[^;]{0,300}?)\bvom\s+(?P<d1>" + DATE + r")[^;]{0,250}?"
                        r"\bgeändert\s+worden\s+ist")
JEWEILS_RE = re.compile(r"\bin\s+" + _POSS + r"\s+jeweils\s+(?:geltenden|gültigen|aktuellen)\s+Fassung")
VERSION_CLAUSES = (("fassung_vom", FASSUNG_VOM_RE), ("fassung_bis", FASSUNG_BIS_RE), ("fassung_ab", FASSUNG_AB_RE),
                   ("zuletzt_geaendert", ZULETZT_RE), ("jeweils_geltend", JEWEILS_RE))

_UNTIL_BEFORE = re.compile(r"(?:\bbis\s+(?:zum\s+|einschließlich\s+|spätestens\s+(?:zum\s+)?)?|\bspätestens\s+"
                              r"(?:am\s+|bis\s+zum\s+|zum\s+)?|\bvor\s+dem\s+|\b(?:bis\s+zum\s+)?Ablauf\s+des\s+)$")
_FROM_BEFORE = re.compile(r"(?:\bab\s+(?:dem\s+)?|\bseit\s+(?:dem\s+)?|\bmit\s+Wirkung\s+(?:vom|zum|ab)\s+|"
                          r"\bnach\s+dem\s+|\bbeginnend\s+(?:mit\s+dem|am)\s+)$")
_VOM_BEFORE = re.compile(r"\bvom\s+$")
_IN_FORCE_AFTER = re.compile(r"^[^.;]{0,40}?\b(?:in|außer)\s+Kraft\b")
_RANGE_AFTER = re.compile(r"^\s*(?:an\b|bis\b)")


def _date_kind(text: str, start: int, end: int) -> str:
    """The kind of a date that is not part of a version clause, from the words around it."""
    before, after = text[max(0, start - 40):start], text[end:end + 60]
    if _IN_FORCE_AFTER.match(after):
        return "in_force"
    if _UNTIL_BEFORE.search(before):
        return "until"
    if _FROM_BEFORE.search(before):
        return "from"
    if _VOM_BEFORE.search(before):
        return "from" if _RANGE_AFTER.match(after) else "act_date"
    return "date"


def temporal_spans(text: str) -> list[dict]:
    """Every dated expression in `text`, in order (module docstring, part 2).

    >>> [(s["kind"], s["date"]) for s in temporal_spans(
    ...     "Das Gesetz tritt am 1. Januar 2025 in Kraft; Anträge sind bis zum 31.12.2025 zu stellen.")]
    [('in_force', '2025-01-01'), ('until', '2025-12-31')]
    """
    if not text:
        return []
    spans, taken = [], []
    for kind, rx in VERSION_CLAUSES:
        for m in rx.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            d = (m.groupdict().get("d1") or m.groupdict().get("d2")) if kind != "jeweils_geltend" else None
            spans.append({"start": m.start(), "end": m.end(), "text": m.group(0), "kind": kind,
                          "date": (iso(d) or "") if d else ""})
            taken.append((m.start(), m.end()))
    for m in DATE_RE.finditer(text):
        if any(s <= m.start() < e for s, e in taken):        # the date of a version clause is already covered
            continue
        spans.append({"start": m.start(), "end": m.end(), "text": m.group(0),
                      "kind": _date_kind(text, m.start(), m.end()), "date": iso(m.group(0)) or ""})
    return sorted(spans, key=lambda s: (s["start"], s["end"]))


# ------------------------------------------------------------------------------------ 3. version clause of a citation
# Between the cited law and its version clause only the law's own date and its gazette reference may stand:
# " vom 19. August 1969 (BGBl. I S. 1284), die " / " (BGBl. I S. 1274) " / " ".
_TAIL_RE = re.compile(r"(?:\s+vom\s+" + DATE + r")?(?:\s*\((?:[^()]|\([^()]*\))*\))?\s*,?\s*"
                      r"(?:(?:die|das|der)\s+(?=zuletzt\b))?")


def version_clause_after(text: str, end: int) -> tuple[str, str] | None:
    """(kind, ISO date or "") of a version clause that follows a citation ending at `end`, or None.

    >>> t = "nach § 5 des Bundes-Immissionsschutzgesetzes in der Fassung der Bekanntmachung vom 17. Mai 2013 gilt"
    >>> version_clause_after(t, t.index(" in der"))
    ('fassung_vom', '2013-05-17')
    >>> version_clause_after("§ 17 des Atomgesetzes über Auflagen ist in der jeweils geltenden Fassung", 21)
    """
    tail = _TAIL_RE.match(text, end)
    pos = tail.end() if tail else end
    for kind, rx in VERSION_CLAUSES:
        m = rx.match(text, pos)
        if m:
            d = (m.groupdict().get("d1") or m.groupdict().get("d2")) if kind != "jeweils_geltend" else None
            return kind, (iso(d) or "") if d else ""
    return None


# ------------------------------------------------------------------------------------ 4. spans of a graph node
# The fields searched per node type. A Satz is searched in its own words (its list items are nodes of their own),
# as for citations; an Absatz is not searched (its text repeats its Sätze).
_TEXT_TYPES = ("Satz", "Nummer", "Buchstabe", "Unterbuchstabe")
_NOTE_TYPES = ("Code", "Paragraf", "Textabschnitt", "Anlage")


def node_temporal_spans(nid: str, node: dict) -> list[dict]:
    """The temporal spans of one graph node, as records for temporal_spans.jsonl:
    {"node", "field", "start", "end", "text", "kind", "date"} (offsets in characters of `field`)."""
    fields = []
    if node.get("type") in _TEXT_TYPES:
        fields += ["own_text" if "own_text" in node else "text", "schluss"]
    if node.get("type") == "Anlage":
        fields.append("text")
    if node.get("type") in _NOTE_TYPES:
        fields.append("fussnoten")
    return [{"node": nid, "field": f, **span} for f in fields for span in temporal_spans(node.get(f) or "")]
