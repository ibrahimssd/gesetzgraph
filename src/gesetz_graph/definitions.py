# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Legal definitions (Legaldefinitionen): the terms a law defines, and where.

Only definitions the text marks explicitly are read; a term is never guessed from the meaning of a sentence. Six
patterns, from the most to the least certain:

    pattern        where                                   example (term in brackets)
    list_quoted    an item of a definition list            "8. „[Energiebedarfsausweis]“ ein Energieausweis, der …"
    list_colon     an item of a definition list            "25. [Landwein]: Wein mit geschützter geografischer Angabe …"
    im_sinne       a sentence                              "[Nachtzeit] im Sinne dieses Gesetzes ist die Zeit von 23 bis
                                                            6 Uhr …", "Im Sinne dieses Gesetzes ist [Kraftfahrzeug] jedes …"
    titled         the first sentences of a § whose title  BGB § 13 "Verbraucher": "[Verbraucher] ist jede natürliche
                   is the term itself, or of a definition   Person, …"; in "Begriffsbestimmungen": "[Mediation] ist ein
                   § ("Begriffsbestimmungen")               vertrauliches … Verfahren"
    list_plain     an item of a definition list, the term   "3. [Schiff] jedes seegehende Fahrzeug;"
                   followed by a determiner
    parenthetical  a short name in brackets after what it   "… Bundesnetzagentur für Elektrizität, Gas, Telekommunikation,
                   names                                    Post und Eisenbahnen ([Bundesnetzagentur])"

A definition list is the list of a § titled "Begriffsbestimmung(en)", "Definition(en)" or "Begriffe", or a list
introduced by "Im Sinne dieses Gesetzes/dieser Verordnung … (ist|sind|bedeutet|bedeuten)", "… gelten als", "…
bedeuten", "… bezeichnet". Its items that start with an article or a pronoun ("3. die zu den Nummern 1 und 2
gehörigen …") define nothing and are skipped.

The scope says how far a definition reaches, from the words used: "dieses Gesetzes", "dieser Verordnung", "dieses
Buches" … → `law` (also for definition §§ without such words); "dieser Vorschrift", "dieses Paragraphen" → `section`;
"dieses Abschnitts", "dieses Kapitels", "dieses Teils", "dieses Unterabschnitts" → `part`.

Each definition: {"term", "term_key" (lower case, no quotes or hyphen breaks), "node", "field", "start", "end"
(the term's offsets in the field), "pattern", "scope"}.
"""
from __future__ import annotations

import re

DEFINITION_TITLE_RE = re.compile(r"Begriffsbestimmung|Definition|^Begriffe\b|Begriffe$", re.IGNORECASE)
_SCOPE_WORDS = (r"(?:dieses|dieser)\s+(?P<scope>Gesetzes|Gesetzbuchs|Gesetzbuches|Verordnung|Rechtsverordnung|"
                r"Buches|Teils|Teiles|Kapitels|Abschnitts|Unterabschnitts|Titels|Vorschrift|Vorschriften|"
                r"Paragraphen|Paragrafen|Anordnung|Bekanntmachung|Satzung|Ordnung|Richtlinie|Regelung|Regelungen)")
SCOPE = {"vorschrift": "section", "vorschriften": "section", "paragraphen": "section", "paragrafen": "section",
         "teils": "part", "teiles": "part", "kapitels": "part", "abschnitts": "part", "unterabschnitts": "part",
         "titels": "part", "regelung": "section", "regelungen": "section"}
_VERB = r"(?:ist|sind|bedeutet|bedeuten|bezeichnet|bezeichnen|umfasst|umfassen|gilt|gelten)"
# A definition names its term and continues with a nominative determiner ("Schiff jedes seegehende Fahrzeug");
# "Umstellung einer Feuerungsanlage" (genitive) is not a definition.
_DET = r"(?:der|die|das|ein|eine|jede|jeder|jedes|alle|solche|sämtliche)"
# A term: one to five words, the first capitalised or an adjective before a capitalised noun ("prioritäre natürliche
# Lebensraumtypen"); words may be joined by hyphens.
_TERM = r"(?:[a-zäöüß][\wäöüß-]*\s+){0,3}[A-ZÄÖÜ][\wäöüßÄÖÜ-]*(?:\s+[A-ZÄÖÜa-zäöüß][\wäöüßÄÖÜ-]*){0,3}?"
# The stricter term of an unpunctuated list item: adjectives and one noun, nothing after it ("prioritäre natürliche
# Lebensraumtypen"), so "verpackte gefährliche Güter in oder auf …" is not read as a term.
_TERM_PLAIN = r"(?:[a-zäöüß][\wäöüß-]*\s+){0,3}[A-ZÄÖÜ][\wäöüßÄÖÜ-]*"
_ITEM_VERB = r"(?:(?:ist|sind|bedeutet|bedeuten)\s+)?"
# Before a colon the term may be longer and contain numbers ("Unternehmen der Land- und Forstwirtschaft:",
# "Milch der Kategorie 2:"): the colon marks its end.
_TERM_COLON = r"(?:[a-zäöüß][\wäöüß-]*\s+){0,3}[A-ZÄÖÜ][\wäöüßÄÖÜ-]*(?:\s+[\wäöüßÄÖÜ-]+){0,6}?"
# After the term of an unpunctuated item, "der" is almost always a genitive ("Ausfall der Hauptmaschinen").
_DET_PLAIN = r"(?:die|das|ein|eine|jede|jeder|jedes|alle|solche|sämtliche)"

# Sentences that introduce a definition list ("Im Sinne dieses Gesetzes sind", "In diesem Kapitel gelten als").
LIST_INTRO_RE = re.compile(r"(?:\b[Ii]m\s+Sinne\s+" + _SCOPE_WORDS + r"|\bgelten\s+als\b|\bbedeuten\b|\bbedeutet\b|"
                           r"\bbezeichnet\b|\bbezeichnen\b|\bBegriffsbestimmungen\b)")
_ITEM_NUM = r"^\s*(?:\(?\d+[a-z]?[.)]|[a-z]{1,2}\)|-|–)\s*"
LIST_QUOTED_RE = re.compile(_ITEM_NUM + r"(?:(?:ist|sind|bedeutet|ist\s+ein|sind\s+die)\s+)?„(?P<term>[^“”\"]{2,80})[“”\"]")
LIST_COLON_RE = re.compile(_ITEM_NUM + _ITEM_VERB + r"(?P<term>" + _TERM_COLON + r"):\s")
LIST_PLAIN_RE = re.compile(_ITEM_NUM + _ITEM_VERB + r"(?P<term>" + _TERM_PLAIN + r")\s+" + _DET_PLAIN + r"\s")
_ITEM_SKIP_RE = re.compile(_ITEM_NUM + r"(?:der|die|das|den|dem|des|ein|eine|einer|eines|einem|einen|jede|jeder|"
                           r"jedes|alle|zu|deren|dessen|wie|welche|er|sie|es|soweit|wenn|wer|bei|für|in|im|an|auf|nach|zur|zum|"
                           r"von|mit|ohne|durch|unter|über|als|dass|daß|ob|nicht|auch|sowie|oder|und)\b", re.IGNORECASE)
# "Als Arbeitsstätte im Sinne … gilt", "Unter Kammern im Sinne … sind … zu verstehen": the word before the term is not
# part of it. "Für Verfahren im Sinne … gilt", "Bei …", "Keine … sind" state a rule or an exclusion, not a definition.
_LEAD = r"(?:(?:Der|Die|Das|Ein|Eine|Als|Unter)\s+)?"
_NOT_A_TERM = r"(?!(?:Im|In|Bei|Für|Zu|Zur|Zum|Kein|Keine|Nicht|Auch|Nur|Soweit|Wer|Wenn)\b)"
IM_SINNE_TERM_FIRST_RE = re.compile(r"^" + _LEAD + _NOT_A_TERM + r"(?P<term>" + _TERM + r")\s+im\s+Sinne\s+"
                                    + _SCOPE_WORDS + r"\s+" + _VERB + r"\b")
IM_SINNE_TERM_AFTER_RE = re.compile(r"^[Ii]m\s+Sinne\s+" + _SCOPE_WORDS + r"\s+" + _VERB + r"\s+(?:(?:der|die|das)\s+)?"
                                    r"(?P<term>" + _TERM + r")\s+" + _DET + r"\s")
TITLED_RE = re.compile(r"^(?:(?:Der|Die|Das|Ein|Eine)\s+)?" + _NOT_A_TERM + r"(?P<term>" + _TERM + r")\s+(?:ist|sind)\s+"
                       + _DET + r"\s")
PARENTHETICAL_RE = re.compile(r"[a-zäöüß,]\s+\((?P<term>[A-ZÄÖÜ][a-zäöüß][\wäöüß]*(?:[- ][A-ZÄÖÜa-zäöüß][\wäöüß]*){0,2})\)")
# Brackets that are not names: editorial notes and words that are not definitions.
# Words in brackets that label a column, a measure or a region, not a short name for what precedes them (seen in coin
# announcements and tables: "(Feingold)", "(Gewicht)", "(Bemerkungen)", "(Ost)").
_PAREN_NOT_NAMES = {"Bemerkungen", "Bemerkung", "Gewicht", "Feingold", "Feingehalt", "Durchmesser", "Stückzahl", "Ost",
                    "West", "Nord", "Süd", "Mitte", "Hinweis", "Hinweise", "Anmerkung", "Anmerkungen", "Beispiel",
                    "Beispiele", "Spalte", "Tabelle", "Zeile", "Rand", "Vorderseite", "Rückseite", "Bildseite",
                    "Wertseite", "Legierung", "Prägung", "Gesamtgewicht"}
_PAREN_SKIP = {"weggefallen", "aufgehoben", "Fundstelle", "Anlage", "Anhang", "Muster", "Artikel", "Absatz", "Satz",
               "Nummer", "Buchstabe", "Teil", "Abschnitt", "Kapitel", "Tabelle", "Spalte", "Zeile"}


def term_key(term: str) -> str:
    """'„Technische Spezifikationen“' -> 'technische spezifikationen' (for matching uses of a term)."""
    return " ".join(term.strip("„“”\"' ").replace("- ", "").lower().split())


def scope_of(text: str) -> str:
    """`law`, `part` or `section`, from the "dieses …" words of the defining text (default `law`)."""
    m = re.search(_SCOPE_WORDS, text or "")
    return SCOPE.get(m.group("scope").lower(), "law") if m else "law"


def _record(m: re.Match, pattern: str, scope: str) -> dict:
    term = " ".join(m.group("term").split())
    return {"term": term, "term_key": term_key(term), "start": m.start("term"), "end": m.end("term"),
            "pattern": pattern, "scope": scope}


def item_definition(text: str, intro: str, definition_section: bool) -> dict | None:
    """The definition in one list item (Nummer, Buchstabe), if the list is a definition list.

    intro: the text of the sentence that introduces the list; definition_section: the § is titled
    "Begriffsbestimmungen" (or similar).

    >>> item_definition("25. Landwein: Wein mit geschützter Angabe", "Im Sinne dieser Verordnung ist", False)["term"]
    'Landwein'
    >>> item_definition("3. Schiff jedes seegehende Fahrzeug;", "", True)["pattern"]
    'list_plain'
    >>> item_definition("3. die zu den Nummern 1 und 2 gehörigen Maßnahmen,", "", True) is None
    True
    """
    if not (definition_section or LIST_INTRO_RE.search(intro or "")):
        return None
    scope = scope_of(intro)
    m = LIST_QUOTED_RE.match(text)
    if m:
        return _record(m, "list_quoted", scope)
    if _ITEM_SKIP_RE.match(text):
        return None
    for pattern, rx in (("list_colon", LIST_COLON_RE), ("list_plain", LIST_PLAIN_RE)):
        m = rx.match(text)
        if m:
            return _record(m, pattern, scope)
    return None


def sentence_definitions(text: str, paragraf_title: str, first_in_paragraf: bool) -> list[dict]:
    """The definitions in one sentence (Satz own text).

    >>> [d["term"] for d in sentence_definitions("Nachtzeit im Sinne dieses Gesetzes ist die Zeit von 23 bis 6 Uhr.", "", False)]
    ['Nachtzeit']
    >>> [d["pattern"] for d in sentence_definitions("Verbraucher ist jede natürliche Person, die …", "Verbraucher", True)]
    ['titled']
    >>> [d["term"] for d in sentence_definitions("… für Elektrizität, Gas und Post (Bundesnetzagentur) zuständig.", "", False)]
    ['Bundesnetzagentur']
    """
    out = []
    for rx in (IM_SINNE_TERM_FIRST_RE, IM_SINNE_TERM_AFTER_RE):
        m = rx.match(text)
        if m:
            out.append(_record(m, "im_sinne", scope_of(text)))
            break
    if not out:
        title_is_term = term_key(paragraf_title) != "" and first_in_paragraf
        m = TITLED_RE.match(text)
        if m and ((title_is_term and term_key(m.group("term")) == term_key(paragraf_title))
                  or DEFINITION_TITLE_RE.search(paragraf_title or "")):
            out.append(_record(m, "titled", "law"))
    for m in PARENTHETICAL_RE.finditer(text):
        term = m.group("term")
        if (term.split()[0].split("-")[0] not in _PAREN_SKIP and term not in _PAREN_NOT_NAMES
                and not re.search(r"\d", term) and len(term) >= 4):
            out.append(_record(m, "parenthetical", "law"))
    return out


# ------------------------------------------------------------------------------------------------ in the graph
_UNIT_TYPES = ("Paragraf", "Textabschnitt", "Anlage")


def _contains_parent(graph, nid: str) -> str | None:
    return next((p for p in graph.predecessors(nid) if graph.edges[p, nid]["relation"] == "contains"), None)


def graph_definitions(graph, nodes: list[str]) -> list[dict]:
    """The definitions of one law, from its nodes in reading order (build_graph.py passes them).

    Sätze are read for `im_sinne`, `titled` and `parenthetical`; Nummern and Buchstaben for the list patterns, with the
    sentence (or Nummer) that introduces their list and the title of their § as context."""
    out, unit, seen_units = [], {}, set()
    for nid in nodes:
        d = graph.nodes[nid]
        kind = d.get("type")
        if kind not in ("Satz", "Nummer", "Buchstabe"):
            continue
        field = "own_text" if "own_text" in d else "text"
        text = d.get(field) or ""
        if not text:
            continue
        parent = _contains_parent(graph, nid)
        u = parent
        while u is not None and graph.nodes[u].get("type") not in _UNIT_TYPES:
            u = unit.get(u) or _contains_parent(graph, u)
        unit[nid] = u
        title = graph.nodes[u].get("titel", "") if u else ""
        if kind == "Satz":
            first = u not in seen_units
            seen_units.add(u)
            found = sentence_definitions(text, title, first)
        else:
            p = graph.nodes[parent] if parent else {}
            intro = p.get("own_text", p.get("text")) or ""
            found = [x for x in [item_definition(text, intro, bool(DEFINITION_TITLE_RE.search(title)))] if x]
        out += [{"node": nid, "field": field, **x} for x in found]
    return out
