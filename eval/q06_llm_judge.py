# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""V7 Let one open-weight LLM judge the citation edges, locally with vLLM (no data leaves the machine).

Run in the separate vLLM environment (it does not import the project):

    $BGKG_TEMP/envs/vllm/bin/python eval/q06_llm_judge.py --model deepseek-ai/DeepSeek-V4-Flash-0731
    $BGKG_TEMP/envs/vllm/bin/python eval/q06_llm_judge.py --model Qwen/Qwen3.5-397B-A17B-FP8
    … --sets calibration --limit 10       # a quick look first: 10 items of each stratum

Reads data/eval/judge/{sample,calibration}.jsonl (eval/q06_judge_sets.py), asks the model the question in
eval/judge_prompt.md for each item and writes data/eval/judge/<model name>.jsonl: one line per item with the
verdict ("correct" / "partly" / "wrong"), the model's one-sentence reason, token counts, and the model's exact
revision. Greedy decoding (temperature 0) with a fixed seed. Even so, a rerun with the same settings on the same
GPUs changed about 1 % of the verdicts, because GPU arithmetic is not exactly repeatable. The models
reason before answering; only the final JSON object is used. An answer without a valid verdict is asked once more.
The models are used as they are: nothing is trained or tuned on GesetzGraph.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("BGKG_DATA", ROOT / "data"))
DIR = DATA / "eval" / "judge"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SNAPSHOT                                     # noqa: E402  the date of the texts shown

PROMPT = (Path(__file__).resolve().parent / "judge_prompt.md").read_text(encoding="utf-8")
PROMPT = PROMPT.replace("{snapshot}", SNAPSHOT)
PROMPT_SHA = hashlib.sha256(PROMPT.encode("utf-8")).hexdigest()[:12]   # which prompt version judged
VERDICTS = ("correct", "partly", "wrong")
JSON_RE = re.compile(r"\{[^{}]*\"verdict\"\s*:\s*\"(correct|partly|wrong)\"[^{}]*\}", re.S)


def revision(model: str) -> str:
    """The commit of the model snapshot in the Hugging Face cache (for the paper: which weights were used)."""
    hub = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    snaps = hub / f"models--{model.replace('/', '--')}" / "snapshots"
    found = sorted(snaps.iterdir()) if snaps.exists() else []
    return found[-1].name if found else ""


def build_tools() -> None:
    """vLLM compiles some GPU kernels when it loads a model (DeepGEMM and FlashInfer, for FP8): it needs `ninja`,
    `nvcc` and the CUDA libraries to link against. Put this environment's bin/ on PATH (as activating it would) and
    keep FlashInfer's build cache in XDG_CACHE_HOME when that is set. Without a system CUDA toolkit, use the one pip
    installed with vLLM (site-packages/nvidia/cu13): it has lib/ and only versioned names (libcudart.so.13), while the
    builds expect lib64/ and libcudart.so, so a CUDA_HOME of symlinks is made once in <env>/cuda."""
    import importlib.util
    import sys
    os.environ["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}"
    if os.environ.get("XDG_CACHE_HOME"):
        os.environ.setdefault("FLASHINFER_WORKSPACE_BASE", os.environ["XDG_CACHE_HOME"])
    if os.environ.get("CUDA_HOME"):
        return
    spec = importlib.util.find_spec("nvidia")
    bases = [Path(b) / "cu13" for b in (spec.submodule_search_locations or [])] if spec else []
    pip_cuda = next((b for b in bases if (b / "bin" / "nvcc").exists()), None)
    if pip_cuda is None:
        return
    home = Path(sys.prefix) / "cuda"
    lib64 = home / "lib64"
    if not lib64.exists():
        lib64.mkdir(parents=True)
        for name in ("bin", "include", "nvvm"):
            (home / name).symlink_to(pip_cuda / name)
        for so in sorted((pip_cuda / "lib").iterdir()):
            (lib64 / so.name).symlink_to(so)
            plain = re.match(r"(lib\w+\.so)\.\d+$", so.name)              # libcudart.so.13 -> libcudart.so
            if plain and not (lib64 / plain.group(1)).exists():
                (lib64 / plain.group(1)).symlink_to(so)
    os.environ["CUDA_HOME"] = str(home)
    os.environ["PATH"] = f"{home / 'bin'}{os.pathsep}{os.environ['PATH']}"


def parse(text: str, finished: bool = True) -> dict | None:
    """The last JSON object with a valid verdict in the answer after the reasoning (`</think>`). Without `</think>`,
    only a finished answer counts (a cut-off one may end inside the reasoning, with a draft verdict)."""
    if "</think>" in text:
        answer = text.split("</think>")[-1]
    elif finished:
        answer = text
    else:
        return None
    matches = list(JSON_RE.finditer(answer))
    if not matches:
        return None
    raw = matches[-1].group(0)
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:            # e.g. an unescaped quote inside the reason (German „…")
        reason = re.search(r'"reason"\s*:\s*"(.*)"\s*\}$', raw, re.S)
        obj = {"verdict": matches[-1].group(1), "reason": reason.group(1) if reason else ""}
    return obj if obj.get("verdict") in VERDICTS else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--sets", nargs="+", default=["calibration", "sample"])
    ap.add_argument("--limit", type=int, default=0, help="only the first N items of each stratum (a quick look)")
    ap.add_argument("--tp", type=int, default=8, help="tensor parallel size (GPUs)")
    ap.add_argument("--pp", type=int, default=1, help="pipeline parallel size; GPUs used = tp * pp. On this machine's "
                    "PCIe H100s, NVLinked in pairs, --tp 2 --pp 4 avoids an 8-GPU all-reduce over PCIe in every layer")
    ap.add_argument("--max-model-len", type=int, default=32768)
    ap.add_argument("--max-tokens", type=int, default=16384, help="reasoning + answer")
    ap.add_argument("--chat-kwargs", default="{}", help='JSON for the chat template, e.g. {"enable_thinking": true}')
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    build_tools()
    from vllm import LLM, SamplingParams

    items = []
    for name in args.sets:
        rows = [json.loads(line) for line in (DIR / f"{name}.jsonl").open(encoding="utf-8")]
        if args.limit:
            seen = Counter()
            for r in rows:
                seen[r["stratum"]] += 1
                r["_keep"] = seen[r["stratum"]] <= args.limit
            rows = [r for r in rows if r.pop("_keep")]
        items += rows
    llm = LLM(model=args.model, tensor_parallel_size=args.tp, pipeline_parallel_size=args.pp,
              max_model_len=args.max_model_len, seed=0,
              trust_remote_code=True)
    params = SamplingParams(temperature=0.0, max_tokens=args.max_tokens, seed=0)
    chat_kwargs = json.loads(args.chat_kwargs)

    def ask(batch: list[dict], reminder: bool = False):
        convs = []
        for it in batch:
            text = PROMPT.format(**{k: it[k] for k in ("citing_location", "citing_text", "target_location",
                                                         "target_text")})
            if reminder:
                text += "\n\nReply with the JSON object only."
            convs.append([{"role": "user", "content": text}])
        return llm.chat(convs, params, use_tqdm=True, chat_template_kwargs=chat_kwargs or None)

    start = time.time()
    outs = ask(items)
    results, retry = {}, []
    def read(out) -> tuple:
        o = out.outputs[0]
        return parse(o.text, o.finish_reason == "stop"), o.text, len(out.prompt_token_ids), len(o.token_ids), \
            o.finish_reason

    for it, out in zip(items, outs):
        results[it["id"]] = read(out)
        if results[it["id"]][0] is None:
            retry.append(it)
    if retry:
        for it, out in zip(retry, ask(retry, reminder=True)):
            results[it["id"]] = read(out)

    rev = revision(args.model)
    out_path = Path(args.out) if args.out else DIR / f"{args.model.split('/')[-1]}.jsonl"
    with out_path.open("w", encoding="utf-8") as f:
        for it in items:
            verdict, text, n_in, n_out, finish = results[it["id"]]
            f.write(json.dumps({"id": it["id"], "set": it["set"], "stratum": it["stratum"],
                                "verdict": verdict["verdict"] if verdict else None,
                                "reason": (verdict or {}).get("reason", ""), "retried": it in retry,
                                "answer_tail": text[-600:], "tokens_in": n_in, "tokens_out": n_out,
                                "finish": finish, "model": args.model, "revision": rev,
                                "chat_kwargs": chat_kwargs, "max_tokens": args.max_tokens, "prompt_sha": PROMPT_SHA,
                                "parallel": f"tp{args.tp}-pp{args.pp}"},
                               ensure_ascii=False) + "\n")
    bad = sum(1 for v in results.values() if v[0] is None)
    cut = sum(1 for v in results.values() if v[4] != "stop")
    n_out = sorted(v[3] for v in results.values())
    print(f"{len(items)} items in {time.time() - start:.0f} s, {len(retry)} asked again, {bad} without a verdict, "
          f"{cut} cut off; output tokens median {n_out[len(n_out) // 2]}, max {n_out[-1]} -> {out_path}")


if __name__ == "__main__":
    main()
