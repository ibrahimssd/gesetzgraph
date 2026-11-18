# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Turn one bundesrecht corpus record (one law) into graph nodes and `contains` edges.

The corpus already has the law's exact structure (Absatz -> Nummer -> Buchstabe -> Unterbuchstabe).
This module copies that structure into a networkx graph and adds the one level the corpus does not
have: the **Satz** (sentence). The hierarchy is strictly

    Code -> Titel -> Paragraf -> Absatz -> Satz -> Nummer -> Buchstabe -> Unterbuchstabe

A Satz is found in the *whole* content of the Absatz (lead text + list items + closing texts): a list
belongs to the sentence that introduces it and never ends a sentence. The Satz `text` is the complete
sentence, list items included. Example for StVO § 2 Abs. 3a (IDs are joined with "::"):

    STVO2013::§ 2::Abs 3a                      Absatz
    ├─ ...::Satz 1                             "Der Führer eines Kraftfahrzeuges ... genügen."
    ├─ ...::Satz 2                             "Satz 1 gilt nicht für 1. Nutzfahrzeuge ... 6. ... verfügbar sind."
    │  └─ ...::Satz 2::Nr 1 … Nr 6
    ├─ ...::Satz 3                             "Kraftfahrzeuge ... die Räder 1. ... 2. ... mit Reifen ... genügen."
    │  └─ ...::Satz 3::Nr 1, Nr 2
    ├─ ...::Satz 4                             "Soweit ... hinaus 1. ... 2. während der Fahrt a) ... b) ..."
    │  └─ ...::Satz 4::Nr 1, Nr 2 (-> Buchst a, Buchst b)
    └─ ...::Satz 5                             "Wer ein kennzeichnungspflichtiges Fahrzeug ..."

Main entry point: `add_code(graph, record, graph_id, segmenter)`. Call order, from the top down:

    add_code            one law: the Code node, its Titel chain, one Paragraf per § / Art.
    └ add_absaetze      the Absätze of one Paragraf ("(4) …" -> Abs 4)
      └ add_block       one corpus block: lead text, then each list followed by its closing text
        ├ add_saetze    text -> Sätze (legal_text_segmenter.py, or explicit Satz numbers "1 Ist … 2 Die …")
        └ add_list      one list -> Nummern (or Buchstaben for a lettered list) under the Satz it belongs to
          └ _add_buchstaben, _add_unterbuchstaben
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

import networkx as nx

# ----------------------------------------------------------------------------- schema
# Node types (German schema: Root · Code · Titel · Paragraf · Absatz · Satz · Nummer · Buchstabe · Unterbuchstabe)
ROOT, CODE, TITEL, PARAGRAF = "Root", "Code", "Titel", "Paragraf"
ABSATZ, SATZ, NUMMER, BUCHSTABE, UNTERBUCHSTABE = "Absatz", "Satz", "Nummer", "Buchstabe", "Unterbuchstabe"
ROOT_ID = "Root"

# Edge relations: the hierarchy is a tree of `contains` edges; citations are `cites` edges (citations.py).
CONTAINS, CITES = "contains", "cites"

# ----------------------------------------------------------------------------- patterns
UNIT_RE = re.compile(r"^\s*(§|Art\.?|Artikel)\s*(\d+(?:\.\d+)*\s*[a-z]?)")    # "§ 7a", "Art. 3", "§ 1.01"
ABSATZ_RE = re.compile(r"^\((\d+[a-z]*)\)(?:\s*(?:bis|und|u\.|,)\s*\(\d+[a-z]*\))*\s*")  # "(4)", "(2) bis (4)"
NUMMER_RE = re.compile(r"^(\d+[a-z]*)\.(?:\s*(?:bis|und|,)\s*(\d+[a-z]*)\.)?")  # "2.", "1a.", "6. bis 8."
LETTER_RE = re.compile(r"^([a-z]{1,2})\s?\)")                                    # "a)", "aa)", "d )"
DOUBLE_LETTER_RE = re.compile(r"^([a-z]{2,3})\)")                                # "aa)"
DASH_CHARS = "-–—•"


def node_id(*parts: str) -> str:
    """Join ID parts: node_id("BGB", "§ 433", "Abs 1") -> "BGB::§ 433::Abs 1"."""
    return "::".join(parts)


def unit_label(paragraf: str) -> str | None:
    """'§ 7a' -> '§ 7a', 'Art. 3' / 'Artikel 3' -> 'Art 3', '§ 1.01' -> '§ 1.01'; None for Anlage, Eingangsformel, ...

    § and Art. sections are the Paragraf-level units of the schema; everything else is skipped. Some laws number
    their §§ with a dot (BinSchStrO 2012: "§ 1.01", "§ 1.02"); the number is kept whole, so every § has its own ID.
    """
    m = UNIT_RE.match(paragraf or "")
    if not m:
        return None
    prefix = "§" if m.group(1) == "§" else "Art"
    return f"{prefix} {m.group(2).replace(' ', '')}"


def absatz_key(text: str) -> str:
    """Key used to find an Absatz node again from its corpus text (citations.py uses it)."""
    return " ".join((text or "").split())[:120]


# ----------------------------------------------------------------------------- bookkeeping
# Layout repairs made while building (shown in the report with examples).
REPAIRS = {
    "satz_continued_after_list": "Text after a list starts in lower case, so it continues the Satz the list belongs to "
                                 "(\"… die Räder [1. 2.] mit Reifen ausgerüstet sind\") instead of starting a new Satz.",
    "block_merged_into_previous_absatz": "A corpus block without \"(n)\" (or with empty text and only a list) inside a "
                                         "numbered Paragraf; it continues the Absatz before it.",
    "letters_as_buchstaben": "A list a), b), … that the corpus stores as Nummern; built as Buchstaben under the Satz, "
                             "and their aa), bb), … items as Unterbuchstaben.",
    "absatz_in_closing_text": "An Absatz the corpus stores as a closing text (listenende, level 'absatz') of the "
                              "Absatz before it, e.g. \"(2a) …\" after the list of SGB 5 § 342 Abs. 2; built as its "
                              "own Absatz, with the list that follows it.",
    "skipped_non_unit_section": "Section that is not a § or Art. (Eingangsformel, Anlage, Schlussformel, untitled "
                                "text); not part of the schema.",
}


@dataclass
class Tally:
    """What was read from the corpus and what was created, so build_graph.py can check nothing got lost."""
    read: Counter = field(default_factory=Counter)      # corpus items consumed: block, nummer, buchstabe, unterbuchstabe
    created: Counter = field(default_factory=Counter)   # nodes created per type
    notes: Counter = field(default_factory=Counter)     # repaired layouts, see REPAIRS
    examples: dict = field(default_factory=dict)        # repair -> a few node IDs where it happened

    def note(self, kind: str, where: str) -> None:
        """Count one layout repair and remember where it happened (up to 5 examples)."""
        self.notes[kind] += 1
        self.examples.setdefault(kind, [])
        if len(self.examples[kind]) < 5:
            self.examples[kind].append(where)


@dataclass
class AbsatzState:
    """Running state while one Absatz is built (an Absatz can span several corpus blocks).

    `open` is True while the last Satz has not ended: its text has no sentence end yet ("Satz 1 gilt
    nicht für", "... sind:") or a list was just added to it. A list joins an open Satz; text that
    continues in lower case after a list is appended to it.
    """
    node: str
    satz_count: int = 0
    last_satz: str | None = None
    open: bool = False


SENTENCE_END_RE = re.compile(r"[.!?][\"“”)]*$")


def _ends_sentence(text: str) -> bool:
    return bool(SENTENCE_END_RE.search(text.strip()))


def _new_satz(graph, tally, state: AbsatzState, code: str, text: str, number: int | None = None) -> str:
    """Start the next Satz of the Absatz (number = explicit Satz number, else the next one)."""
    state.satz_count = number or state.satz_count + 1
    state.last_satz = _add(graph, tally, state.node, node_id(state.node, f"Satz {state.satz_count}"),
                           SATZ, code, number=str(state.satz_count), text=text, own_text=text)
    return state.last_satz


def _append_text(graph, satz: str, text: str, own: bool) -> None:
    """Add text to the end of a Satz.

    `text` is the full sentence (list items included); `own_text` holds only the Satz's own words
    (without its list items) - citations are searched there, so a citation inside a Nummer is not
    found a second time in its Satz.
    """
    if not text:
        return
    node = graph.nodes[satz]
    node["text"] = f"{node['text']} {text}".strip()
    if own:
        node["own_text"] = f"{node['own_text']} {text}".strip()


def _unique(graph: nx.DiGraph, base: str) -> str:
    """Return `base`, or `base (2)`, `base (3)`, ... if the ID is already taken (e.g. a duplicated "(4)")."""
    if base not in graph:
        return base
    i = 2
    while f"{base} ({i})" in graph:
        i += 1
    return f"{base} ({i})"


def _add(graph: nx.DiGraph, tally: Tally, parent: str, nid: str, kind: str, code: str, **attrs) -> str:
    """Add one node below `parent` with a `contains` edge and count it."""
    nid = _unique(graph, nid)
    graph.add_node(nid, type=kind, code=code, **attrs)
    graph.add_edge(parent, nid, relation=CONTAINS)
    tally.created[kind] += 1
    return nid


# ----------------------------------------------------------------------------- Satz splitting
def _explicit_saetze(text: str, first: int) -> list[tuple[int, str]] | None:
    """Split on explicit Satz numbers ("1 Ist ... 2 Die ..."), as some laws (EStG, KStG, ...) print them.

    Returns [(number, text), ...] when the text starts with the expected number `first`, else None.
    A marker only counts if it is the next number in sequence and stands at the start or after a
    sentence end, so ordinary numbers in the text ("§ 2", "2 Jahre") are not mistaken for markers.
    """
    if not re.match(rf"{first}\s+\S", text):
        return None
    starts, number, pos = [(first, 0)], first + 1, 0
    while True:
        m = re.compile(rf"(?<=[.;:!?)“\"]\s){number}\s+(?=[A-ZÄÖÜ„(§])").search(text, pos)
        if not m:
            break
        starts.append((number, m.start()))
        number, pos = number + 1, m.end()
    parts = []
    for i, (num, start) in enumerate(starts):
        end = starts[i + 1][1] if i + 1 < len(starts) else len(text)
        parts.append((num, re.sub(rf"^{num}\s+", "", text[start:end].strip())))
    return parts


def add_saetze(graph: nx.DiGraph, tally: Tally, state: AbsatzState, text: str, segmenter, code: str) -> None:
    """Split one stretch of Absatz text (the lead text or a text after a list) into Sätze.

    Why the numbering keeps counting across the whole Absatz: laws cite "Satz 3" counting every
    sentence of the Absatz, including those written after a list (bundesrecht uses the same rule).
    A piece that starts in lower case while the Satz is still open continues that Satz
    ("... wenn mindestens die Räder [1. 2.] mit Reifen ausgerüstet sind."), instead of becoming a new one.
    """
    text = " ".join(text.split())
    if not text:
        return
    explicit = _explicit_saetze(text, state.satz_count + 1)
    if explicit:
        pieces = explicit
    else:
        pieces = [(None, s) for s in segmenter.split(text)]
    for number, piece in pieces:
        if number is None and state.last_satz and state.open and piece[:1].islower():
            _append_text(graph, state.last_satz, piece, own=True)
            tally.note("satz_continued_after_list", state.last_satz)
        else:
            _new_satz(graph, tally, state, code, piece, number)
        state.open = not _ends_sentence(piece)


# ----------------------------------------------------------------------------- lists
def _prefix_kind(text: str) -> str:
    """Classify a list item by its prefix: 'num' (1.), 'letter' (a)), 'dash' (-) or 'none'."""
    if NUMMER_RE.match(text):
        return "num"
    if LETTER_RE.match(text):
        return "letter"
    if text[:1] in DASH_CHARS:
        return "dash"
    return "none"


def _item_text(item: dict) -> str:
    """Full text of one list item with everything below it (Buchstaben, Unterbuchstaben, closing texts)."""
    parts = [(item.get("text") or "").strip()]
    for sub in (item.get("buchstaben") or []) + (item.get("unterbuchstaben") or []):
        parts.append(_item_text(sub))
    parts += [(e.get("text") or "").strip() for e in item.get("listenende") or []]
    return " ".join(" ".join(p.split()) for p in parts if p and p.strip())


def _satz_for_list(graph, tally, state: AbsatzState, code: str) -> str:
    """The Satz a list belongs to: the open Satz, or a new one if the list starts a sentence itself
    (no lead text, or the previous Satz already ended with '.')."""
    if state.last_satz and state.open:
        return state.last_satz
    return _new_satz(graph, tally, state, code, "")


def _add_unterbuchstaben(graph, tally, parent: str, items: list, code: str) -> None:
    for pos, item in enumerate(items, 1):
        text = (item.get("text") or "").strip()
        tally.read["unterbuchstabe"] += 1
        m = DOUBLE_LETTER_RE.match(text)
        key = m.group(1) if m else f"({pos})"
        _add(graph, tally, parent, node_id(parent, f"Doppelbuchst {key}"), UNTERBUCHSTABE, code,
             number=key, text=text)


def _add_buchstaben(graph, tally, parent: str, items: list, code: str) -> None:
    """Add Buchstabe nodes (a), b), ...) below a Nummer or, for lettered lists, below the Satz."""
    for pos, item in enumerate(items, 1):
        text = (item.get("text") or "").strip()
        tally.read["buchstabe"] += 1
        m = LETTER_RE.match(text)
        key = m.group(1) if m else f"({pos})"
        nid = _add(graph, tally, parent, node_id(parent, f"Buchst {key}"), BUCHSTABE, code,
                   number=key, text=text, **_closing_text(item))
        _add_unterbuchstaben(graph, tally, nid, item.get("unterbuchstaben") or [], code)
        # A lettered list stored as Nummern keeps its "aa)" items in the field `buchstaben` (FlErwV § 12:
        # "a) … aa) … dd)"): they are the Unterbuchstaben of this Buchstabe. The corpus counts them as Buchstaben.
        sub = item.get("buchstaben") or []
        tally.read["buchstabe"] += len(sub)
        tally.read["unterbuchstabe"] -= len(sub)
        _add_unterbuchstaben(graph, tally, nid, sub, code)


def _closing_text(item: dict) -> dict:
    """Text that follows a sub-list inside an item (`listenende`), kept as attribute `schluss`."""
    texts = [" ".join((e.get("text") or "").split()) for e in item.get("listenende") or []]
    texts = [t for t in texts if t]
    return {"schluss": " ".join(texts)} if texts else {}


def add_list(graph: nx.DiGraph, tally: Tally, state: AbsatzState, items: list, code: str) -> None:
    """Add one list of the corpus `nummer` field below the Satz it belongs to.

    Why a list hangs under a Satz: grammatically the list is part of the sentence that introduces it
    ("Satz 1 gilt nicht für 1. ... 6. ... ."), and multi-list Absätze are cited as "Satz 3 Nr. 1".
    The items' full text is added to the Satz text, so the Satz holds the complete sentence.
    Repaired layouts: a list whose items are all lettered (a), b), ...) is stored as Nummern in the
    corpus but is really a Buchstabe list; dash and unnumbered items get positional IDs "Nr (1)".
    """
    if not items:
        return
    parent = _satz_for_list(graph, tally, state, code)
    _append_text(graph, parent, " ".join(_item_text(it) for it in items), own=False)
    state.open = True                                 # text in lower case after the list continues this Satz
    texts = [(it.get("text") or "").strip() for it in items]
    kinds = {_prefix_kind(t) for t in texts if t}

    if kinds == {"letter"}:  # lettered list stored as Nummern -> Buchstaben
        tally.note("letters_as_buchstaben", parent)
        tally.read["nummer"] += len(items)
        tally.read["buchstabe"] -= len(items)        # _add_buchstaben counts them again as Buchstaben
        _add_buchstaben(graph, tally, parent, items, code)
        return

    for pos, (item, text) in enumerate(zip(items, texts), 1):
        tally.read["nummer"] += 1
        m = NUMMER_RE.match(text)
        if m:
            key = m.group(1) + (f" bis {m.group(2)}" if m.group(2) else "")
            marker = "number"
        else:
            key = f"({pos})"
            marker = "dash" if text[:1] in DASH_CHARS else ("empty" if not text else "none")
        nid = _add(graph, tally, parent, node_id(parent, f"Nr {key}"), NUMMER, code,
                   number=key, text=text, marker=marker, **_closing_text(item))
        _add_buchstaben(graph, tally, nid, item.get("buchstaben") or [], code)


# ----------------------------------------------------------------------------- Absatz
def _list_groups(block: dict) -> tuple[list[list], list[str]]:
    """Cut the block's `nummer` field into its separate lists and the texts between/after them.

    The corpus stores several lists of one Absatz as one flat `nummer` list; `listenende` entries
    (level 'absatz') hold the text after a list, with `start` = last item before it and `end` = first
    item after it (None = text after the last list). Returns (lists, texts_after_each_list).
    """
    items = block.get("nummer") or []
    bridges = sorted((e for e in block.get("listenende") or [] if e.get("level") == "absatz"),
                     key=lambda e: e.get("start") or 0)
    cuts, texts = [0], []
    for e in bridges:
        end = e.get("end")
        texts.append(e.get("text") or "")
        if isinstance(end, int) and cuts[-1] < end <= len(items):
            cuts.append(end)
    cuts.append(len(items))
    lists = [items[a:b] for a, b in zip(cuts, cuts[1:])]
    return lists, texts


def _add_text_after_list(graph, tally, state: AbsatzState, text: str, segmenter, code: str) -> AbsatzState:
    """Add the text after a list (a `listenende` entry of level 'absatz') and return the Absatz it belongs to.

    Usually the text continues the current Absatz. If it starts with "(n)", it is the next Absatz: the corpus
    sometimes stores an Absatz that follows a list as a closing text of the Absatz before it (SGB 5 § 342 stores
    "(2a) …", "(2b) …" and "(2c) …" after the lists of Abs. 2). It gets its own node, and the lists after it
    hang under it.
    """
    text = text.strip()
    m = ABSATZ_RE.match(text)
    if m:
        par = state.node.rsplit("::", 1)[0]
        nid = _add(graph, tally, par, node_id(par, f"Abs {m.group(1)}"), ABSATZ, code,
                   number=m.group(1), numbered=True, text=text)
        tally.note("absatz_in_closing_text", nid)
        state, text = AbsatzState(node=nid), text[m.end():]
    add_saetze(graph, tally, state, text, segmenter, code)
    return state


def add_block(graph, tally, state: AbsatzState, block: dict, segmenter, code: str) -> AbsatzState:
    """Add the content of one corpus block: lead Sätze, then each list followed by its closing text.

    Returns the state of the Absatz the block ends in (a closing text "(2a) …" starts a new Absatz).
    """
    lead = ABSATZ_RE.sub("", (block.get("absatz") or "").strip(), count=1)
    add_saetze(graph, tally, state, lead, segmenter, code)
    lists, texts = _list_groups(block)
    for i, items in enumerate(lists):
        add_list(graph, tally, state, items, code)
        if i < len(texts):
            state = _add_text_after_list(graph, tally, state, texts[i], segmenter, code)
    for extra in texts[len(lists):]:          # defensive: more texts than lists
        state = _add_text_after_list(graph, tally, state, extra, segmenter, code)
    if block.get("buchstaben"):              # rare: Buchstaben directly on the block
        parent = _satz_for_list(graph, tally, state, code)
        _append_text(graph, parent, " ".join(_item_text(it) for it in block["buchstaben"]), own=False)
        _add_buchstaben(graph, tally, parent, block["buchstaben"], code)
        state.open = True
    return state


def add_absaetze(graph, tally, par: str, content: list, segmenter, code: str, absatz_index: dict) -> None:
    """Add the Absatz nodes of one Paragraf.

    - Numbered blocks "(4) ..." become "Abs 4".
    - In a Paragraf without any "(n)", every block becomes "Abs 1", "Abs 2", ... (numbered=False).
    - A block without "(n)" inside a numbered Paragraf, and a block with empty text that only carries
      a list, continue the Absatz before them (the corpus sometimes splits one Absatz into blocks).
    - A text after a list that starts with "(n)" is an Absatz of its own (see _add_text_after_list).
    """
    numbered = any(ABSATZ_RE.match((b.get("absatz") or "").strip()) for b in content)
    state: AbsatzState | None = None
    for pos, block in enumerate(content, 1):
        tally.read["block"] += 1
        text = (block.get("absatz") or "").strip()
        m = ABSATZ_RE.match(text)
        continues = state is not None and ((numbered and not m) or (not text and block.get("nummer")))
        if continues:
            tally.note("block_merged_into_previous_absatz", state.node)
        else:
            number = m.group(1) if m else str(pos)
            nid = _add(graph, tally, par, node_id(par, f"Abs {number}"), ABSATZ, code,
                       number=number, numbered=bool(m), text=text)
            state = AbsatzState(node=nid)
        absatz_index[(par, absatz_key(text))] = state.node
        state = add_block(graph, tally, state, block, segmenter, code)


# ----------------------------------------------------------------------------- Code
def _titel_parent(graph, tally, code_node: str, gliederung: list, code: str) -> str:
    """Create the Titel chain (Buch > Abschnitt > Titel ...) of a section and return its last node."""
    parent = code_node
    for g in gliederung or []:
        nid = node_id(code_node, f"Titel {g.get('gliederungskennzahl') or g.get('gliederungsbez')}")
        if nid not in graph:
            label = " ".join(f"{g.get('gliederungsbez') or ''} {g.get('gliederungstitel') or ''}".split())
            graph.add_node(nid, type=TITEL, code=code, label=label, level=(g.get("gliederungsbez") or "").split(" ")[0])
            graph.add_edge(parent, nid, relation=CONTAINS)
            tally.created[TITEL] += 1
        parent = nid
    return parent


def add_code(graph: nx.DiGraph, record: dict, graph_id: str, segmenter) -> tuple[Tally, dict]:
    """Add one law (corpus record) below the Root node.

    Returns (tally, absatz_index). `absatz_index` maps (Paragraf ID, absatz_key(corpus text)) to the
    Absatz node, so citations resolved by bundesrecht can be placed on the right node.
    """
    tally, absatz_index = Tally(), {}
    if ROOT_ID not in graph:
        graph.add_node(ROOT_ID, type=ROOT, label="Bundesrecht statute graph")
    meta = record.get("metadaten") or {}
    graph.add_node(graph_id, type=CODE, code=graph_id, jurabk=record["jurabk"],
                   label=" ".join((meta.get("langtitel") or record["jurabk"]).split()),
                   url=(record.get("quelle") or {}).get("html_url", ""))
    graph.add_edge(ROOT_ID, graph_id, relation=CONTAINS)
    tally.created[CODE] += 1

    for section in record.get("sections") or []:
        label = unit_label(section.get("paragraf"))
        if label is None:          # Anlage, Eingangsformel, (XXXX) text ...: not part of the schema
            tally.note("skipped_non_unit_section", f"{graph_id}: {section.get('paragraf') or '(untitled)'}")
            continue
        parent = _titel_parent(graph, tally, graph_id, section.get("gliederung"), graph_id)
        content = section.get("content") or []
        par = _add(graph, tally, parent, node_id(graph_id, label), PARAGRAF, graph_id,
                   label=label, titel=" ".join((section.get("titel") or "").split()), repealed=not content)
        add_absaetze(graph, tally, par, content, segmenter, graph_id, absatz_index)
    return tally, absatz_index


def corpus_counts(record: dict) -> Counter:
    """Count the corpus items of all §/Art. sections, independently of the builder (for the self-check)."""
    c = Counter()
    for section in record.get("sections") or []:
        if unit_label(section.get("paragraf")) is None:
            continue
        for block in section.get("content") or []:
            c["block"] += 1
            for nr in block.get("nummer") or []:
                c["nummer"] += 1
                for b in nr.get("buchstaben") or []:
                    c["buchstabe"] += 1
                    c["unterbuchstabe"] += len(b.get("unterbuchstaben") or [])
            for b in block.get("buchstaben") or []:
                c["buchstabe"] += 1
                c["unterbuchstabe"] += len(b.get("unterbuchstaben") or [])
    return c
