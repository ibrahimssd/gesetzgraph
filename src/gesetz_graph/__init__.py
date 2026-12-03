# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Statute knowledge graph built from the official XML of gesetze-im-internet.de, parsed into records in the
bundesrecht format (see gesetz_graph/README.md).

Modules, in the order a build uses them:
    build_graph.py            command line; a build has two phases: trees, then citations (+ checks)
    tree.py                   corpus record -> nodes + `contains` edges (Titel ... Unterbuchstabe, incl. Satz level)
    legal_text_segmenter.py   the sentence splitter tree.py uses
    citations.py              find citations in the texts, have bundesrecht resolve them -> `cites` edges
    citation_tagger.py        the regex for a § citation in running text
    output.py                 write the graph (pkl + readable JSON), the structure file and the report

legal_text_segmenter.py and citation_tagger.py were copied from aimotion-parser (archived in
~/RAG-KG/aimotion-parser); their headers list what was changed since.
"""
