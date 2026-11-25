# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Abbreviation-aware sentence splitter for German statute text: tree.py uses it to find the Sätze of an Absatz.

Copied from aimotion-parser/src/legal_text_segmenter.py (archived in ~/RAG-KG/aimotion-parser). Changes:
  2026-11-05  a sentence may start with "§"  ("… grober Fahrlässigkeit. § 31a Absatz 1 Satz 3 ist entsprechend …")
  2026-11-05  a sentence may end after a cited number  ("… gemäß § 492 Absatz 6. Enthält …"); other numbers followed
              by a period ("1. Januar", "die 2. Kammer") still do not end a sentence
  2026-11-05  two-letter abbreviations "x. Y." are not split  ("Krankenversicherung e. V. über …", "3 v. H. der …")
  2026-11-06  the unused token-budget option (tokenizer, max_segment_length) was removed
  2026-11-23  gazette and other abbreviations added (GBl., Bundesgesetzbl., Reichsgesetzbl., RGBl., GMBl., VkBl.,
              Unterabs., Nrn., Tab., Abt.): about 1,270 false splits such as "… 1990 (GBl." | "I Nr. 41 S. 618) …"
  2026-11-23  short chunks are merged into a neighbour instead of being dropped, so no word is lost: the closing
              word after a list ("ist.") and a sentence head before a list ("Wer") were dropped before
"""
import re
from typing import List


class LegalTextSegmenter:
    """Split a single legal unit's text into sentence-like chunks.

    Designed for German statute text where the §/Absatz structure has
    already been resolved upstream. Combines four signals:
      1. Multi-word abbreviations (z. B., i. V. m., u. a.) and two-letter ones
         (e. V., v. H., z. A., o. Ä.) — ALL internal periods are hidden before
         any sentence-boundary detection.
      2. Single-word abbreviations (Abs., Nr., Art., ...) — trailing period
         hidden so it does not trigger a sentence end.
      3. Enumeration markers (semicolon + number/letter) — the legally
         meaningful boundaries inside long statute enumerations like § 5 StGB.
      4. Grammatical sentence ends (.!?) followed by a capital letter, digit or "§",
         with a guard that prevents splitting after "N." (list items, dates, ordinals) -
         except after a cited number ("Absatz 6. Enthält", "§ 5. Die"), see cited_number_end_re.
    """

    # Multi-word abbreviations: ALL internal periods must be hidden, not just
    # the trailing one.  Listed longest-first so the most specific form is
    # matched before any shorter prefix.
    MULTI_WORD_ABBREVIATIONS = (
        "i. d. R",    # in der Regel
        "i. V. m",    # in Verbindung mit
        "i. S. d",    # im Sinne des
        "i. S. v",    # im Sinne von
        "m. w. N",    # mit weiteren Nachweisen
        "i. e. S",    # im engeren Sinne
        "i. w. S",    # im weiteren Sinne
        "z. B",       # zum Beispiel
        "u. a",       # unter anderem
        "d. h",       # das heißt
        "o. g",       # oben genannte(n)
        "s. o",       # siehe oben
        "s. u",       # siehe unten
        "u. U",       # unter Umständen
        "a. F",       # alter Fassung
        "n. F",       # neuer Fassung
        "o. ä",       # oder ähnliche(s)
        "m. E",       # meines Erachtens
    )

    # Single-word abbreviations whose trailing period is NOT a sentence end.
    ABBREVIATIONS = (
        # Statute structure
        "Abs", "Nr", "Art", "Buchst", "Halbs", "Hs", "Alt", "Ziff",
        "Abschn", "Kap", "lit", "Rn", "Tz",
        # Publications / references
        "BGBl", "BAnz", "ABl", "ff", "Bek", "Bd", "S",
        # Gazettes of older laws ("vom 27. Juni 1990 (GBl. I Nr. 41 S. 618)") and further structure words
        "GBl", "Bundesgesetzbl", "Reichsgesetzbl", "RGBl", "GMBl", "VkBl", "MinBl", "Gesetzbl",
        "Unterabs", "Nrn", "Tab", "Abt",
        # Common German discourse abbreviations
        "vgl", "ggf", "evtl", "bzw", "bspw", "ca",
        "sog", "usw", "ggü", "gem",
        # Compact legal abbreviations (no spaces)
        "iVm", "iSd", "iSv", "iHv",
        # Titles
        "Dr", "Prof",
    )

    # Sentinel character that does not appear in German legal text.
    # Used to temporarily hide protected periods before sentence splitting.
    _DOT_SENTINEL = "‧"   # U+2027 HYPHENATION POINT

    def __init__(self, min_chunk_chars: int = 5):
        """min_chunk_chars: chunks shorter than this are dropped as noise."""
        self.min_chunk_chars = min_chunk_chars

        # Multi-word abbreviation patterns sorted longest-first to avoid
        # prefix shadowing (e.g. "i. V. m" must precede any shorter prefix).
        self._mw_abbrevs = sorted(
            self.MULTI_WORD_ABBREVIATIONS, key=len, reverse=True
        )
        # Pre-compile: each pattern matches the full abbreviation + trailing '.'.
        self._mw_patterns = [
            (re.compile(re.escape(a) + r"\."), a.replace(".", self._DOT_SENTINEL) + self._DOT_SENTINEL)
            for a in self._mw_abbrevs
        ]
        # Two-letter abbreviations "x. Y." with or without space: "e. V." (eingetragener Verein), "v. H." (vom
        # Hundert), "z. A.", "o. Ä.", "m.b.H.". Both periods are hidden: German capitalises nouns, so a capital
        # letter after them rarely starts a sentence ("3 v. H. Anleihe", "e. V. Mittel zur Verfügung").
        self.short_abbrev_re = re.compile(r"(?<!\w)[a-zäöü]\.\s?[A-ZÄÖÜ]\.")

        # Single-word abbreviation: protect the trailing period only.
        abbrev_alt = "|".join(re.escape(a) for a in self.ABBREVIATIONS)
        self.abbrev_re = re.compile(rf"\b({abbrev_alt})\.")

        # Enumeration boundary: ';' followed by a numbered or lettered item.
        self.enum_re = re.compile(r";\s*(?=\d+[a-z]?\.|[a-z]\))")

        # Grammatical sentence end: .!? + optional whitespace + Capital/digit/"§".
        # \s* (not \s+) handles HTML-stripped text where sentences are concatenated
        # without a space, e.g. "Beeinflussung.Eine weitere Regelung...".
        # (?<!\d\.) guards against splitting after "1." list prefixes, dates ("1. Januar") and
        # ordinals ("die 2. Kammer").
        self.sentence_end_re = re.compile(
            r"(?<!\d\.)(?<=[.!?])\s*(?=[A-ZÄÖÜ\d§])"
        )
        # A number that belongs to a citation can end a sentence: "… gemäß § 492 Absatz 6. Enthält …".
        # (Python lookbehinds need a fixed width, so this is a separate pass; see _split_after_cited_numbers.)
        # Abbreviation dots are already hidden here, hence "Abs‧", "Nr‧", "Art‧", "Buchst‧".
        cite_word = (r"(?:\b(?:Satz|Sätze|Sätzen|Absatz|Absatzes|Absätze|Absätzen|Nummer|Nummern|Artikel|Artikels"
                     r"|Buchstabe|Buchstaben|Anlage)|\b(?:Abs|Nr|Art|Buchst)" + self._DOT_SENTINEL + r"|§§?)")
        self.cited_number_end_re = re.compile(
            # the number may be a list: "Nummer 1 und 2.", "Absatz 3 bis 5.", "§§ 1, 2."
            cite_word + r"\s*\d+[a-z]?(?:\s*(?:,|und|oder|bis)\s*\d+[a-z]?)*(?P<dot>\.)\s+(?=[A-ZÄÖÜ§])"
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def split(self, text: str) -> List[str]:
        """Split a unit's text into sentence-like chunks."""
        if not text or not text.strip():
            return []

        # Normalize whitespace and strip leading "(N)" Absatz marker.
        # The marker is stored in the unit ID upstream; it is not sentence text.
        text = re.sub(r"\s+", " ", text.strip())
        text = re.sub(r"^\(\d+[a-z]?\)\s*", "", text)

        # 1a. Hide ALL periods inside multi-word abbreviations.
        #     "z. B. Die Sache" → "z‧ B‧ Die Sache"
        #     (Both the internal period and the trailing period are sentineled,
        #      so sentence_end_re never fires inside the abbreviation.)
        protected = text
        for pattern, replacement in self._mw_patterns:
            protected = pattern.sub(replacement, protected)
        protected = self.short_abbrev_re.sub(lambda m: m.group(0).replace(".", self._DOT_SENTINEL), protected)

        # 1b. Hide the trailing period of single-word abbreviations.
        #     "Abs. 1" → "Abs‧ 1"
        protected = self.abbrev_re.sub(
            lambda m: m.group(1) + self._DOT_SENTINEL,
            protected,
        )

        # 2. Split on enumeration boundaries (semicolons before items).
        enum_chunks = self.enum_re.split(protected)

        # 3. Split each enumeration chunk on grammatical sentence ends, then after cited numbers.
        chunks: List[str] = []
        for c in enum_chunks:
            for piece in self.sentence_end_re.split(c):
                chunks.extend(self._split_after_cited_numbers(piece))

        # 4. Restore all protected periods.
        chunks = [c.replace(self._DOT_SENTINEL, ".").strip() for c in chunks]

        # 5. Merge very short chunks into a neighbour (the previous one, else the next), so no word is lost.
        return self._merge_short([c for c in chunks if c])

    def _merge_short(self, chunks: List[str]) -> List[str]:
        """Join chunks shorter than min_chunk_chars to the chunk before them (or after, for the first one)."""
        out: List[str] = []
        carry = ""
        for c in chunks:
            if carry:
                c, carry = f"{carry} {c}", ""
            if len(c) < self.min_chunk_chars:
                if out:
                    out[-1] = f"{out[-1]} {c}"
                else:
                    carry = c
                continue
            out.append(c)
        if carry:
            out.append(carry)             # the whole text is shorter than min_chunk_chars: keep it
        return out

    def _split_after_cited_numbers(self, text: str) -> List[str]:
        """Split "… gemäß § 492 Absatz 6. Enthält …" after the cited number's period."""
        pieces, start = [], 0
        for m in self.cited_number_end_re.finditer(text):
            pieces.append(text[start:m.end("dot")])
            start = m.end()
        pieces.append(text[start:])
        return pieces
