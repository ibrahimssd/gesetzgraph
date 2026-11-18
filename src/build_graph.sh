#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
# Build the statute knowledge graph from the bundesrecht corpus (see gesetz_graph/README.md).
#
#   bundesrecht-kg/src/build_graph.sh                 default codes: StVO and BGB
#   bundesrecht-kg/src/build_graph.sh StVO BGB        these codes
#   bundesrecht-kg/src/build_graph.sh --all           every code that has § / Art. units (--all 100: the first 100)
#   bundesrecht-kg/src/build_graph.sh StVO --out DIR  write somewhere else (default: bundesrecht-kg/data/kg)
#
# Works from any folder; a relative --out is taken from the folder you run it in.
# Output: data/kg/ (graph, structure, report); log: data/logs/build_graph_<time>.log
# Before the first build: preprocess/filter_codes.py and preprocess/extract_law_codes.py (in this folder).
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"           # bundesrecht-kg/src/
if [ -f "$SRC_DIR/../../env.sh" ]; then source "$SRC_DIR/../../env.sh"; fi  # optional local setup: venv + caches, sets BGKG_DATA
export PYTHONPATH="$SRC_DIR${PYTHONPATH:+:$PYTHONPATH}"            # find the gesetz_graph package without changing folder
exec python -m gesetz_graph.build_graph "$@"
