# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""What a citation does, read from the legislator's own words around it (`reference_function`).

German statutes mark the role of a cross-reference with fixed phrases. They are read here as written; no legal
interpretation is added, and a citation without such a phrase gets no function (None).

    function         words                                                   example
    entsprechend     "gilt/gelten … entsprechend", "ist/sind … entsprechend   "§ 5 Abs. 2 gilt entsprechend."
                     anzuwenden", "finden entsprechende Anwendung",
                     "in entsprechender Anwendung des …"                      (analogous application)
    im_sinne         "im Sinne des/der …", "i. S. d. …"                      "Verbraucher im Sinne des § 13"
                                                                              (the meaning is taken from there: a
                                                                              definition, or a unit that describes
                                                                              the thing, "Renten im Sinne des § 55")
    abweichend       "abweichend von …"                                       "Abweichend von § 3 …" (an exception)
    nach_massgabe    "nach Maßgabe des/der …"                                 "nach Maßgabe des § 7"
    unberuehrt       "… bleibt/bleiben unberührt"                             "§ 4 bleibt unberührt."
    vorbehaltlich    "vorbehaltlich des/der …"                                "vorbehaltlich des § 9"
    unbeschadet      "unbeschadet des/der …"                                  "unbeschadet des § 10"

"entsprechend § 5" alone ("in accordance with") and "ist entsprechend zu ändern" ("accordingly") are not `entsprechend`:
with "ist/sind" only "entsprechend anzuwenden" counts, with "findet/finden" only "entsprechende Anwendung".

The verb phrases ("gilt … entsprechend", "bleibt … unberührt") belong to the citation that is their subject: the one
right before the verb ("§ 5 Abs. 2 gilt entsprechend") or right after it ("gilt § 5 entsprechend", "bleiben die §§ 3
und 4 unberührt"). In "Für die Anwendung des § 5 gilt Absatz 2 entsprechend" only "Absatz 2" is `entsprechend`; in
"§ 3 gilt für Verfahren nach § 5 entsprechend" only "§ 3" is. A phrase right before the citation ("im Sinne des")
wins over a verb phrase. Everything is read within the clause: up to ";" or a full stop that ends a sentence (not "Abs.", "Nr.").
"""
from __future__ import annotations

import re

FUNCTIONS = ("entsprechend", "im_sinne", "abweichend", "nach_massgabe", "unberuehrt", "vorbehaltlich", "unbeschadet")

_ART = r"(?:des|der|dem|den|von)"
# Phrases that end right before the citation ("im Sinne des " + "§ 13").
BEFORE = (
    ("entsprechend", re.compile(r"\bin\s+entsprechender\s+Anwendung\s+(?:" + _ART + r"\s+)?$")),
    ("im_sinne", re.compile(r"(?:\bim\s+Sinne|\bi\.\s?S\.(?:\s?[dv]\.)?)\s+(?:" + _ART + r"\s+)?$")),
    ("abweichend", re.compile(r"\b[Aa]bweichend\s+von\s+(?:(?:den|dem|der)\s+)?$")),
    ("nach_massgabe", re.compile(r"\bnach\s+Maßgabe\s+(?:" + _ART + r"\s+)?$")),
    ("vorbehaltlich", re.compile(r"\b[Vv]orbehaltlich\s+(?:" + _ART + r"\s+)?$")),
    ("unbeschadet", re.compile(r"\b[Uu]nbeschadet\s+(?:" + _ART + r"\s+)?$")),
)
# Verb phrases: the verb, and what must follow it in the clause for each verb.
_DET = r"(?:(?:die|der|das|den|dem)\s+)?"
VERBS = (
    ("entsprechend", r"gilt|gelten", re.compile(r"\bentsprechend\b(?!\s+zu\s)")),
    ("entsprechend", r"ist|sind", re.compile(r"\bentsprechend\s+anzuwenden\b")),
    ("entsprechend", r"findet|finden", re.compile(r"\bentsprechende\s+Anwendung\b")),
    ("unberuehrt", r"bleibt|bleiben", re.compile(r"\bunberührt\b")),
)
_UNBERUEHRT_FIRST = re.compile(r"\b[Uu]nberührt\s+(?:bleibt|bleiben)\s+" + _DET + r"$")   # "Unberührt bleibt § 4"
_BEFORE_WINDOW, _AFTER_WINDOW = 40, 200
# The end of a clause: ";" or a full stop after a word (not "Abs.", "Nr.", "BGBl.", …) before a capital letter or the end.
_CLAUSE_END = re.compile(r";|(?<![A-ZÄÖÜ])(?<=[a-zäöüß]{4})\.(?=\s+[A-ZÄÖÜ]|\s*$)(?<!Buchst\.)(?<!Doppelbuchst\.)")


def _clause_after(text: str, end: int) -> str:
    """The words after a citation, up to the end of its clause (at most _AFTER_WINDOW characters)."""
    window = text[end:end + _AFTER_WINDOW]
    m = _CLAUSE_END.search(window)
    return window[:m.start()] if m else window


def reference_function(text: str, start: int, end: int, next_start: int | None = None) -> str | None:
    """The function of the citation text[start:end] (module docstring), or None.

    next_start: where the next citation in the same text begins. A verb right after this citation that is itself
    followed by the next citation belongs to that one ("des § 5 gilt Absatz 2 entsprechend").

    >>> t = "Für die Anwendung des § 5 gilt Absatz 2 entsprechend."
    >>> reference_function(t, 22, 25, 31), reference_function(t, 31, 39)
    (None, 'entsprechend')
    >>> t = "Verbraucher im Sinne des § 13 ist, wer …"
    >>> reference_function(t, t.index("§"), t.index("§") + 4)
    'im_sinne'
    >>> reference_function("entsprechend § 5 ist zu verfahren", 13, 16) is None
    True
    """
    before = text[max(0, start - _BEFORE_WINDOW):start]
    for name, rx in BEFORE:
        if rx.search(before):
            return name
    if _UNBERUEHRT_FIRST.search(before):
        return "unberuehrt"
    after = _clause_after(text, end)
    for name, verbs, needed in VERBS:
        m = re.match(r"\s*(?:" + verbs + r")\b\s*" + _DET, after)
        # "§ 5 gilt entsprechend" - unless another citation follows the verb ("des § 5 gilt Absatz 2 entsprechend")
        if m and not (next_start is not None and next_start <= end + m.end()) and needed.search(after, m.end()):
            return name
        # "gilt § 5 entsprechend", "bleiben die §§ 3 und 4 unberührt"
        if re.search(r"\b(?:" + verbs + r")\s+" + _DET + r"$", before) and needed.search(after):
            return name
    return None
