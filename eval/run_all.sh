#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
# Run all quality experiments and stress tests (see README.md). Results: data/eval/*.json
#
#   bundesrecht-kg/eval/run_all.sh            everything
#   bundesrecht-kg/eval/run_all.sh --judges   also the LLM judges (Q6: 8 GPUs, the vLLM env, the models in $HF_HOME)
#
# The official XML the experiments read is the snapshot the release was parsed from
# ($BGKG_TEMP/gii-snapshots/<date>/, src/preprocess/fetch_gii_snapshot.py); nothing is downloaded here.
# Q5 and Q7 read the exported release (data/release/) and Q2 and Q7 the layers (data/eli/, data/decisions/): after a new
# build, run gesetz_graph.eli, gesetz_graph.decisions and gesetz_graph.export first.
set -euo pipefail

JUDGES=0
for a in "$@"; do
  case "$a" in
    --judges) JUDGES=1 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"            # bundesrecht-kg/eval/
if [ -f "$HERE/../../env.sh" ]; then source "$HERE/../../env.sh"; fi
cd "$HERE"

python -I q01_official_xml.py                                    # Q1, Q9
python q02_neuris.py                                             # Q2, Q10-Q12
python q03_citations.py
python q04_external_gold.py
python -I q05_open_legal_data.py $( [ -d "${BGKG_TEMP:-}/eval/openlegaldata" ] || echo --download )
python q06_judge_sample.py
python q07_courts.py                                             # Q7, Q16; after q05: it reads the same Open Legal Data download
python q08_source_fidelity.py
python q13_structure.py
python -I q14_gii_converter.py
python q15_stress.py
"$HERE/../src/build_graph.sh" --all --out "${BGKG_TEMP:-$HERE/../data/eval/tmp}/eval/rebuild"
python q17_reproducibility.py
python -I q18_coverage.py

if [ "$JUDGES" = 1 ]; then
  V="$BGKG_TEMP/envs/vllm/bin/python"
  python -I q06_judge_sets.py
  HF_HUB_OFFLINE=1 "$V" q06_llm_judge.py --model deepseek-ai/DeepSeek-V4-Flash-0731
  HF_HUB_OFFLINE=1 "$V" q06_llm_judge.py --model Qwen/Qwen3.5-397B-A17B-FP8 --tp 2 --pp 4
  python -I q06_judge_report.py
fi
