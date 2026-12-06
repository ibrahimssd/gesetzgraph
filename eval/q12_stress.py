# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""Q15 Stress tests: loading, API latency, citation round trip and negative tests, fuzzing, HTTP load, closure.

    python eval/q12_stress.py            all parts  -> data/eval/q12_stress.json
    python eval/q12_stress.py http       one part (load | api | roundtrip | fuzz | http | closure)

load       time and peak memory to load the pickle, the JSON export and GraphAPI (each in a fresh process)
api        latency of node / children / path / resolve_citation / search / visible_edges on random nodes
roundtrip  every level: node -> citation string in 5 spellings -> GraphAPI.resolve_citation and the build's
           pipeline -> same node? Negative tests: citations of things that do not exist must give nothing
fuzz       5,000 malformed, huge or unicode inputs: exceptions and slowest call
http       a second explorer on 127.0.0.1:8051 (the deployed one is not touched), 1-128 concurrent clients
closure    citation closure from 10,000 random citing nodes: 1, 2, 3 hops and all reachable (node and § level)
"""
from __future__ import annotations

import json
import random
import resource
import statistics
import string
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict, deque
from pathlib import Path

from common import KG, OUT, ROOT, children, pct, write_result

PARTS = ("load", "api", "roundtrip", "fuzz", "http", "closure")
LEVEL_TYPES = ("Paragraf", "Absatz", "Satz", "Nummer", "Buchstabe", "Unterbuchstabe")
ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV"]


def ms(values: list[float]) -> dict:
    v = sorted(values)
    q = lambda p: round(1000 * v[min(len(v) - 1, int(p * len(v)))], 3)
    return {"n": len(v), "p50_ms": q(.5), "p95_ms": q(.95), "p99_ms": q(.99), "max_ms": round(1000 * v[-1], 3),
            "mean_ms": round(1000 * statistics.fmean(v), 3)}


def timed(fn, *args):
    t = time.perf_counter()
    out = fn(*args)
    return out, time.perf_counter() - t


# ------------------------------------------------------------------------------------------------ load
LOAD_SNIPPETS = {
    "pickle": "import pickle; g = pickle.load(open(r'{kg}/codes_graph.pkl', 'rb'))",
    "json_export": "import json; d = json.load(open(r'{kg}/codes_graph.json', encoding='utf-8'))",
    "graph_api": "import sys; sys.path.insert(0, r'{explorer}'); from pathlib import Path; "
                 "from graph_api import GraphAPI; a = GraphAPI.load(Path(r'{kg}')); a.dashboard()",
}


def part_load() -> dict:
    out = {}
    for name, code in LOAD_SNIPPETS.items():
        script = ("import time, resource; t = time.perf_counter(); " + code.format(kg=KG, explorer=ROOT / "explorer")
                  + "; print(time.perf_counter() - t, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)")
        res = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
        if res.returncode:
            out[name] = {"error": res.stderr[-500:]}
            continue
        secs, rss_kb = res.stdout.split()[-2:]
        out[name] = {"seconds": round(float(secs), 1), "peak_rss_gb": round(int(rss_kb) / 1024 ** 2, 2)}
        print(f"load {name}: {out[name]}")
    out["files_mb"] = {p.name: round(p.stat().st_size / 1e6) for p in KG.iterdir() if p.is_file()}
    return out


# ------------------------------------------------------------------------------------------------ citations
def citation_forms(api, node: str) -> dict[str, str]:
    """The citation of `node` in five spellings, leaving out levels a lawyer would leave out (the only Absatz
    of a §, Satz 1 above a list when the Absatz has one Satz)."""
    g = api.graph
    parts = node.split("::")
    code, unit = parts[0], parts[1]
    law = g.nodes[code]["jurabk"]
    levels = []                                  # (kind, number) after the §
    for i, part in enumerate(parts[2:], start=2):
        kind, _, num = part.partition(" ")
        parent = "::".join(parts[:i])
        if kind == "Abs":
            absaetze = [c for c in children(g, parent) if g.nodes[c]["type"] == "Absatz"]
            if len(absaetze) == 1 and not g.nodes[absaetze[0]].get("is_absatz_numbered"):
                continue
        if kind == "Satz" and i + 1 < len(parts):
            saetze = [c for c in children(g, parent) if g.nodes[c]["type"] == "Satz"]
            if len(saetze) == 1:
                continue
        levels.append((kind, num))
    u = "§" if unit.startswith("§") else "Art."
    num = unit.split(" ", 1)[1]
    word = {"Abs": ("Abs.", "Absatz"), "Satz": ("Satz", "Satz"), "Nr": ("Nr.", "Nummer"),
            "Buchst": ("Buchst.", "Buchstabe"), "Doppelbuchst": ("Doppelbuchst.", "Doppelbuchstabe")}
    f1 = " ".join([f"{u} {num}"] + [f"{word[k][0]} {n}" for k, n in levels] + [law])
    f2 = " ".join([f"{u} {num}"] + [f"{word[k][1]} {n}" for k, n in levels] + [law])
    short = []
    for k, n in levels:
        if k == "Abs" and n.isdigit() and int(n) < len(ROMAN):
            short.append(ROMAN[int(n)])
        elif k == "Satz":
            short.append(n)
        elif k == "Buchst" and short and short[-1].startswith("Nr."):
            short[-1] += n
        else:
            short.append(f"{word[k][0]} {n}")
    f3 = " ".join([f"{u} {num}"] + short + [law])
    f4 = f"{u}{num} " + " ".join(f"{dict(Abs='Abs.', Satz='S.', Nr='Nr.', Buchst='lit.', Doppelbuchst='lit.')[k]}{n}"
                                 for k, n in levels) + f" {law}"
    f5 = " ".join([law, f"{u} {num}"] + [f"{word[k][0]} {n}" for k, n in levels])
    return {"canonical": f1, "spelled_out": f2, "roman_short": f3, "compact": " ".join(f4.split()), "law_first": f5}


def compare(pred, gold) -> str:
    if not pred:
        return "none"
    if pred == gold:
        return "exact"
    if gold.startswith(pred + "::"):
        return "ancestor"
    if pred.startswith(gold + "::"):
        return "descendant"
    return "wrong"


def part_roundtrip(api, n_per_type: int = 400) -> dict:
    from q11_external_gold import Pipeline
    g = api.graph
    random.seed(1)
    by_type = defaultdict(list)
    for n, d in g.nodes(data=True):
        if d["type"] in LEVEL_TYPES and " (" not in n and "(" not in n.split("::")[-1]:
            by_type[d["type"]].append(n)
    pipe = Pipeline(api)
    res = defaultdict(lambda: defaultdict(Counter))
    examples = defaultdict(list)
    for t in LEVEL_TYPES:
        for node in random.sample(by_type[t], min(n_per_type, len(by_type[t]))):
            for form, text in citation_forms(api, node).items():
                got = api.resolve_citation(text)
                outcome = compare(got, node)
                res[f"resolver:{form}"][t][outcome] += 1
                targets = [x for _, x, _ in pipe.resolve(text) if x]
                p_out = "none" if not targets else next(
                    (o for o in ("exact", "descendant", "ancestor", "wrong") if o in {compare(x, node) for x in targets}))
                res[f"pipeline:{form}"][t][p_out] += 1
                for who, o, got_ in (("resolver", outcome, got), ("pipeline", p_out, targets[:2])):
                    if o in ("wrong", "none") and len(examples[f"{who}:{form}:{o}"]) < 6:
                        examples[f"{who}:{form}:{o}"].append({"text": text, "gold": node, "got": got_})
    summary = {k: {t: {**dict(c), "exact_pct": pct(c["exact"], sum(c.values()))} for t, c in v.items()}
               for k, v in res.items()}
    overall = {k: pct(sum(c["exact"] for c in v.values()), sum(sum(c.values()) for c in v.values()))
               for k, v in res.items()}
    negatives = negative_tests(api, pipe, by_type)
    return {"per_type": summary, "exact_pct_overall": overall, "negatives": negatives, "examples": examples}


def _negative_outcome(targets: list[str], parent: str | None) -> str:
    """Nothing = rejected (right); the existing parent or one of its ancestors = silently accepted one level up;
    anything else = a wrong node."""
    if not targets:
        return "rejected"
    if parent and all(parent == t or parent.startswith(t + "::") for t in targets):
        return "partial_ancestor"
    return "wrong_node"


def negative_tests(api, pipe, by_type: dict, n: int = 500) -> dict:
    """Citations of things that do not exist: the right answer is nothing."""
    g = api.graph
    random.seed(2)
    cases = defaultdict(list)
    for par in random.sample(by_type["Paragraf"], n):
        code, unit = par.split("::")[:2]
        law, u = g.nodes[code]["jurabk"], ("§" if unit.startswith("§") else "Art.")
        num = unit.split(" ", 1)[1]
        cases["paragraf_does_not_exist"].append((f"{u} {int(''.join(c for c in num if c.isdigit()) or 0) + 5000} {law}", None))
        cases["unknown_law"].append((f"{u} {num} XqzG", None))
        absaetze = [c for c in children(g, par) if g.nodes[c]["type"] == "Absatz"]
        cases["absatz_does_not_exist"].append((f"{u} {num} Abs. {len(absaetze) + 7} {law}", par))
    for satz in random.sample(by_type["Satz"], n):
        parts = satz.split("::")
        code, unit = parts[0], parts[1]
        law, u, num = g.nodes[code]["jurabk"], ("§" if unit.startswith("§") else "Art."), unit.split(" ", 1)[1]
        absatz = "::".join(parts[:3])
        saetze = [c for c in children(g, absatz) if g.nodes[c]["type"] == "Satz"]
        abs_num = parts[2].split(" ", 1)[1]
        cases["satz_does_not_exist"].append((f"{u} {num} Abs. {abs_num} Satz {len(saetze) + 5} {law}", absatz))
        items = [c for c in children(g, satz) if g.nodes[c]["type"] == "Nummer"]
        if items:
            cases["nummer_does_not_exist"].append(
                (f"{u} {num} Abs. {abs_num} Satz {parts[3].split(' ')[1]} Nr. {len(items) + 9} {law}", satz))
    out = {}
    for kind, items in cases.items():
        r, p = Counter(), Counter()
        for text, parent in items:
            got = api.resolve_citation(text)
            r[_negative_outcome([got] if got else [], parent)] += 1
            p[_negative_outcome([x for _, x, _ in pipe.resolve(text) if x], parent)] += 1
        out[kind] = {"cases": len(items), "resolver": dict(r), "pipeline": dict(p),
                     "resolver_rejects_pct": pct(r["rejected"], len(items)),
                     "pipeline_rejects_pct": pct(p["rejected"], len(items))}
    return out


# ------------------------------------------------------------------------------------------------ api
def part_api(api) -> dict:
    g = api.graph
    random.seed(3)
    by_type = defaultdict(list)
    for n, d in g.nodes(data=True):
        by_type[d["type"]].append(n)
    sample = [n for t in LEVEL_TYPES + ("Code",) for n in random.sample(by_type[t], min(2000, len(by_type[t])))]
    out = {}
    for name, fn in (("node", api.node), ("children", api.children), ("path", api.path)):
        out[name] = ms([timed(fn, n)[1] for n in sample])
    texts = [citation_forms(api, n)["canonical"] for n in random.sample(by_type["Satz"], 2000)]
    out["resolve_citation"] = ms([timed(api.resolve_citation, t)[1] for t in texts])
    out["search_citation"] = ms([timed(api.search, t)[1] for t in texts[:500]])
    words = ["Fahrerlaubnis", "Kraftfahrzeug", "Xylophonbauer", "qqqzzzx", "der", "Finanzbehörde"]
    out["search_text"] = {w: round(1000 * timed(api.search, w)[1], 1) for w in words}
    big = [n for c in ("BGB", "STGB", "SGB5") for n in [c, *[x for x in children(g, c)]]]
    pars = [n for n in by_type["Paragraf"] if n.split("::")[0] in ("BGB", "STGB", "SGB5")]
    out["visible_edges"] = {
        "3_laws_top_level_nodes": round(1000 * timed(api.visible_edges, big)[1], 1),
        f"{len(pars)}_paragrafen_of_3_laws": round(1000 * timed(api.visible_edges, pars)[1], 1),
        "all_laws": round(1000 * timed(api.visible_edges, list(g.successors("Root")))[1], 1)}
    api._dashboard = None
    out["dashboard_cold_ms"] = round(1000 * timed(api.dashboard)[1], 1)
    out["overview_all_ms"] = round(1000 * timed(api.overview)[1], 1)
    return out


# ------------------------------------------------------------------------------------------------ fuzz
def part_fuzz(api, n: int = 5000) -> dict:
    random.seed(4)
    alphabet = string.printable + "§äöüßÄÖÜ–—„“… ​\U0001F600" + "Abs.Satz Nr.Buchst.Art."
    inputs = []
    for i in range(n):
        kind = i % 5
        if kind == 0:
            s = "".join(random.choice(alphabet) for _ in range(random.randint(0, 200)))
        elif kind == 1:
            s = "§ " + " ".join(random.choice(["Abs.", "Satz", "Nr.", "Buchst.", "lit.", "S.", str(random.randint(0, 10 ** 6)),
                                              random.choice(string.ascii_lowercase), "BGB", "StGB", "§", "Art."])
                                for _ in range(random.randint(1, 60)))
        elif kind == 2:
            s = random.choice(["§", "Art. ", "Abs. ", "Nr. ", "("]) * random.randint(1000, 20000)
        elif kind == 3:
            s = "§ " + "1" * random.randint(50, 5000) + " BGB"
        else:
            s = "§ 433 Abs. 1 " + "Satz 1 " * random.randint(10, 3000) + "BGB"
        inputs.append(s)
    errors, slow = Counter(), []
    times = {"resolve_citation": [], "node": [], "search": []}
    for i, s in enumerate(inputs):
        for name, fn in (("resolve_citation", api.resolve_citation), ("node", api.node)):
            try:
                _, dt = timed(fn, s)
                times[name].append(dt)
                if dt > 0.5:
                    slow.append({"fn": name, "len": len(s), "s": s[:80], "seconds": round(dt, 2)})
            except KeyError:
                pass                                          # unknown node ID: the expected answer
            except Exception as e:                            # noqa: BLE001
                errors[f"{name}:{type(e).__name__}"] += 1
        if i % 25 == 0:                                       # search scans the whole graph: a subsample
            try:
                _, dt = timed(api.search, s)
                times["search"].append(dt)
            except Exception as e:                            # noqa: BLE001
                errors[f"search:{type(e).__name__}"] += 1
    return {"inputs": len(inputs), "errors": dict(errors), "slow_calls_over_0_5s": slow[:20],
            "latency": {k: ms(v) for k, v in times.items() if v}}


# ------------------------------------------------------------------------------------------------ http
def part_http(api, port: int = 8051) -> dict:
    proc = subprocess.Popen([sys.executable, str(ROOT / "explorer" / "server.py"), "--data", str(KG), "--port", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    start = time.time()
    while time.time() - start < 180:
        try:
            urllib.request.urlopen(f"{base}/api/laws", timeout=5).read()
            break
        except Exception:                                     # noqa: BLE001
            time.sleep(1)
    startup = round(time.time() - start, 1)
    random.seed(5)
    g = api.graph
    nodes = random.sample(list(g.nodes), 20000)
    texts = [citation_forms(api, n)["canonical"] for n in random.sample(
        [n for n, d in g.nodes(data=True) if d["type"] == "Absatz" and "(" not in n], 2000)]
    bgb = [n for n in children(g, "BGB")][:60]

    def request():
        r = random.random()
        if r < .5:
            return urllib.request.Request(f"{base}/api/node?id={urllib.parse.quote(random.choice(nodes))}")
        if r < .7:
            return urllib.request.Request(f"{base}/api/children?id={urllib.parse.quote(random.choice(nodes))}")
        if r < .9:
            return urllib.request.Request(f"{base}/api/search?q={urllib.parse.quote(random.choice(texts))}")
        body = json.dumps({"visible": random.sample(bgb, min(30, len(bgb)))}).encode()
        return urllib.request.Request(f"{base}/api/edges", data=body, headers={"Content-Type": "application/json"})

    out = {"startup_seconds": startup}
    try:
        for clients in (1, 8, 32, 128):
            lat, errors, stop = [], Counter(), time.time() + 20
            lock = threading.Lock()

            def worker():
                while time.time() < stop:
                    req = request()
                    t = time.perf_counter()
                    try:
                        urllib.request.urlopen(req, timeout=60).read()
                        dt = time.perf_counter() - t
                        with lock:
                            lat.append(dt)
                    except Exception as e:                    # noqa: BLE001
                        with lock:
                            errors[type(e).__name__] += 1
            threads = [threading.Thread(target=worker) for _ in range(clients)]
            t0 = time.time()
            for th in threads:
                th.start()
            for th in threads:
                th.join()
            wall = time.time() - t0
            out[f"clients_{clients}"] = {"requests": len(lat), "req_per_s": round(len(lat) / wall, 1),
                                         "errors": dict(errors), **ms(lat)}
            print(f"http {clients:>3} clients: {out[f'clients_{clients}']}")
        heavy = {}
        for name, url in (("search_full_scan_no_hit", f"{base}/api/search?q=qqqzzzx"),
                          ("overview_all_laws", f"{base}/api/overview"), ("dashboard", f"{base}/api/dashboard"),
                          ("laws", f"{base}/api/laws")):
            t = time.perf_counter()
            urllib.request.urlopen(name and url, timeout=120).read()
            heavy[name] = round(1000 * (time.perf_counter() - t), 1)
        out["single_heavy_requests_ms"] = heavy
        alive = urllib.request.urlopen(f"{base}/api/laws", timeout=10).status == 200
        out["alive_after_load"] = alive
    finally:
        proc.terminate()
        proc.wait(timeout=30)
    return out


# ------------------------------------------------------------------------------------------------ closure
def part_closure(api, n: int = 10000) -> dict:
    g = api.graph
    random.seed(6)
    cites = defaultdict(list)
    for s, t, e in g.edges(data=True):
        if e["relation"] == "cites":
            cites[s].append(t)
    par_of = {}

    def paragraf(n_):
        if n_ in par_of:
            return par_of[n_]
        cur = n_
        while g.nodes[cur]["type"] not in ("Paragraf", "Code", "Root"):
            cur = api.parent[cur]
        par_of[n_] = cur
        return cur

    # node-level closure follows cites edges; a cited node also stands for its subtree (what it says includes
    # its items), so the walk continues from every text node below a cited node.
    below = {}

    def text_nodes_below(n_):
        if n_ not in below:
            out, stack = [], [n_]
            while stack:
                x = stack.pop()
                if x in cites:
                    out.append(x)
                stack.extend(c for c in children(g, x))
            below[n_] = out
        return below[n_]

    sources = random.sample(list(cites), min(n, len(cites)))
    hops = {1: [], 2: [], 3: []}
    full_nodes, full_pars, times = [], [], []
    for src in sources:
        t0 = time.perf_counter()
        seen, frontier, depth = {src}, deque([(src, 0)]), {}
        reached_by_hop = Counter()
        while frontier:
            x, d = frontier.popleft()
            for tgt in cites.get(x, []):
                for y in [tgt, *text_nodes_below(tgt)]:
                    if y not in seen:
                        seen.add(y)
                        reached_by_hop[d + 1] += 1
                        frontier.append((y, d + 1))
        times.append(time.perf_counter() - t0)
        for h in (1, 2, 3):
            hops[h].append(sum(v for k, v in reached_by_hop.items() if k <= h))
        full_nodes.append(len(seen) - 1)
        full_pars.append(len({paragraf(y) for y in seen} - {paragraf(src)}))

    def dist(v):
        v = sorted(v)
        return {"p50": v[len(v) // 2], "p90": v[int(.9 * len(v))], "p99": v[int(.99 * len(v))], "max": v[-1],
                "mean": round(statistics.fmean(v), 1)}
    return {"sources": len(sources), "nodes_within_hops": {h: dist(v) for h, v in hops.items()},
            "all_reachable_nodes": dist(full_nodes), "all_reachable_paragrafen": dist(full_pars),
            "share_reaching_over_1000_paragrafen_pct": pct(sum(1 for x in full_pars if x > 1000), len(full_pars)),
            "bfs_time": ms(times)}


def main() -> None:
    wanted = sys.argv[1:] or list(PARTS)
    path = OUT / "q12_stress.json"
    result = json.loads(path.read_text()) if path.exists() else {}
    if "load" in wanted:
        result["load"] = part_load()
    if set(wanted) - {"load"}:
        from common import load_api
        api = load_api()
        for part, fn in (("api", part_api), ("roundtrip", part_roundtrip), ("fuzz", part_fuzz),
                         ("http", part_http), ("closure", part_closure)):
            if part in wanted:
                t = time.time()
                result[part] = fn(api)
                print(f"{part}: done in {time.time() - t:.0f} s")
                write_result("q12_stress", result)
    write_result("q12_stress", result)


if __name__ == "__main__":
    main()
