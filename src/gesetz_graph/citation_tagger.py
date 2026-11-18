# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""The regex that recognises a § citation in running text (citations.py builds on it; bundesrecht cannot find
citations in text).

    _CITE_GROUP         "§ 86 Absatz 1, 2", "§§ 86, 86a", "§ 281 Absatz 1 Satz 3 und Absatz 4", "§ 1.10"
    _EXTERNAL_CITE_RE   a § group followed by the name of its law: "§ 433 Abs. 1 BGB", "§ 5 des Strafgesetzbuches"
    _law_abbr()         the abbreviation of the law an _EXTERNAL_CITE_RE match names

Copied from aimotion-parser/src/citation_tagger.py (archived in ~/RAG-KG/aimotion-parser). Changes:
  2026-11-05  only these three are kept (the in-text tagger, its StVO-specific Zeichen/Anlage tagging and the old
              11-code lookup were removed; bundesrecht now resolves every citation)
  2026-11-05  a list may repeat a level word of its group ("§ 281 Absatz 1 Satz 3 und Absatz 4"); before, the
              repeated part lost its § and was read with the text's own §
  2026-11-06  Doppelbuchstaben are read ("… Buchstabe a Doppelbuchstabe bb"), and numbers with a dot ("§ 20.29") are
              read whole; before, "§ 20.29" was read as "§ 20"
"""
import re

# The level words of a § group. The named groups remember which levels the group has used (_REPEATED_LEVEL).
_SUB_LEVEL = (
    r'(?:(?P<lv_abs>Abs(?:atz|ätzen?|\.))|(?P<lv_satz>Satz|Sätzen?|S\.)|(?P<lv_nr>Nrn?\.|Nummern?)'
    r'|(?P<lv_buchst>Buchst(?:aben?|\.))|Halbsatz|Alt(?:ernative|\.)|Var(?:iante|\.))'
)
# A level word after a list separator continues the group only if the group already used that level:
# "§ 281 Absatz 1 Satz 3 und Absatz 4" is one citation of § 281, but in "§ 218 und Absatz 4 Satz 2"
# Absatz 4 belongs to the text's own §. ("(?(name)yes|(?!))" = match only if group `name` matched before.)
_REPEATED_LEVEL = (
    r'(?:(?(lv_abs)Abs(?:atz|ätzen?|\.)|(?!))|(?(lv_satz)(?:Satz|Sätzen?)|(?!))'
    r'|(?(lv_nr)(?:Nrn?\.|Nummern?)|(?!))|(?(lv_buchst)Buchst(?:aben?|\.)|(?!)))'
)
_NUM_OR_LETTER = r'(?:\d+(?:\.\d+)*[a-z]?\b|[a-z]\b)'      # "2", "2a", "1.10" (dotted § numbers), "a"
# Doppelbuchstabe (the Unterbuchstabe of the graph): the word and its doubled letter, "Doppelbuchstabe aa".
# Only doubled letters count, so list words like "an" or "in" are never read as one.
_DOPPEL = r'Doppelbuchst(?:aben|abe|\.)'
_DOUBLE_LETTER = r'(?:' + '|'.join(c * 2 for c in 'abcdefghijklmnopqrstuvwxyz') + r')\b'
# List separator. A comma needs whitespace after it: HTML stripping glues list items
# onto the preceding text ("... und 237,2.solange"), and that "2" is a Nummer, not a §.
_LIST_SEP = r'(?:,\s+|\s*\b(?:und|oder|sowie|bis)\b\s*)'
# A § citation group: the § and its number, then any number of the parts below, in any order. It stops right
# before whatever follows the citation (a law name, or the rest of the sentence).
_CITE_GROUP = (
    r'§§?\s*\d+(?:\.\d+)*[a-z]?'                                                     # § 5, §§ 86, § 1.10
    r'(?:'
      r'\s+' + _SUB_LEVEL + r'\s*' + _NUM_OR_LETTER +                                # … Absatz 2, … Nr. 3, … Buchst. a
      r'|\s+(?P<lv_dbuchst>' + _DOPPEL + r')\s*' + _DOUBLE_LETTER +                  # … Doppelbuchstabe aa
      r'|' + _LIST_SEP + r'(?(lv_dbuchst)(?:' + _DOPPEL + r'\s*)?' + _DOUBLE_LETTER + r'|(?!))' +   # … aa, bb
      r'|' + _LIST_SEP + r'(?:§§?\s*)?' + _NUM_OR_LETTER +                           # … 1, 2 / … und § 7
      r'|' + _LIST_SEP + _REPEATED_LEVEL + r'\s*' + _NUM_OR_LETTER +                 # … und Absatz 4 (repeated level)
      r'|\s+ff?\.'                                                                    # … f. / ff.
      r'|\s*,?\s*(?:i\.\s?V\.\s?m\.|(?:auch\s+)?in\s+Verbindung\s+mit)\s*§§?\s*\d+[a-z]?'   # … i. V. m. § 7
    r')*'
)

# Written-out names of the graph's codes → bundesrecht abbreviation.
_LAW_NAME_TO_ABBR = {
    r'Strafgesetzbuch(?:e?s)?': 'StGB',
    r'Bürgerlichen\s+Gesetzbuch(?:e?s)?': 'BGB',
    r'Zivilprozessordnung': 'ZPO',
    r'Strafprozessordnung': 'StPO',
    r'Grundgesetz(?:e?s)?': 'GG',
    r'Insolvenzordnung': 'InsO',
    r'Verwaltungsgerichtsordnung': 'VwGO',
    r'Gesetz(?:e?s)?\s+gegen\s+den\s+unlauteren\s+Wettbewerb': 'UWG',
    r'Zweiten\s+Buch(?:e?s)?\s+Sozialgesetzbuch': 'SGB II',
    r'Fünften\s+Buch(?:e?s)?\s+Sozialgesetzbuch': 'SGB V',
}
_LAW_NAME_RE = '|'.join(f'(?:{p})' for p in _LAW_NAME_TO_ABBR)

# What may follow a citation group to make it an explicit reference to a named law:
#   abbr    — abbreviation with >= 2 capitals (BGB, InsO, ArbGG, SGB II); plain
#             capitalised words ("Die", "Nach") have one capital and are rejected
#   name    — written-out name of a graph code ("des Strafgesetzbuches")
#   foreign — any other "des/der <...>gesetz(es)/ordnung" (law outside the graph)
# "dieses Gesetzes" / "des Gesetzes" match none of these and stay same-code.
_EXTERNAL_CITE_RE = re.compile(
    r'(?P<group>' + _CITE_GROUP + r')'
    r'(?P<law>\s+(?:'
      r'(?P<abbr>[A-ZÄÖÜ][A-Za-zÄÖÜäöüß]*[A-ZÄÖÜ][A-Za-zÄÖÜäöüß]*\b(?:\s+[IVX]+\b)?)'
      r'|(?:des|der|dem|im)\s+(?P<name>' + _LAW_NAME_RE + r')\b'
      r'|(?:des|der|dem|im)\s+(?P<foreign>[A-ZÄÖÜ][\w-]*(?:gesetz(?:e?s)?|gesetzbuch(?:e?s)?|ordnung))\b'
    r'))'
)


def _law_abbr(match) -> str:
    """Return the bundesrecht abbreviation for an _EXTERNAL_CITE_RE match, or None
    when the cited law is outside the graph and has no known abbreviation."""
    if match.group('abbr'):
        return match.group('abbr')
    name = match.group('name')
    if name:
        for pattern, abbr in _LAW_NAME_TO_ABBR.items():
            if re.fullmatch(pattern, name):
                return abbr
    return None
