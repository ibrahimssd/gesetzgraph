# GesetzGraph Explorer

A small web app for browsing the statute knowledge graph built by `src/build_graph.sh`. You choose one law,
several laws or all laws, and you see them as an interactive graph. Clicking a node shows its full text in the
inspector, with every citation in the text highlighted. Each citation shows what became of it: linked (click to
follow it) or not linked (hover to see why).

## Start and stop (deployed on this server)

```bash
bundesrecht-kg/explorer/serve.sh start      # starts in the background (loads the graph in ~10 s), prints the addresses
bundesrecht-kg/explorer/serve.sh status     # running or not
bundesrecht-kg/explorer/serve.sh restart    # after a new build of the graph
bundesrecht-kg/explorer/serve.sh stop
```

Once started, the app is reachable at:

| Address | Works from |
|---|---|
| http://&lt;server-ip&gt;:8050 | any machine that can reach the server (network/VPN) |
| http://&lt;server-name&gt;:8050 | machines whose DNS knows the server name |
| http://127.0.0.1:8050 | the server itself, or a laptop with port forwarding (VS Code "Ports", or `ssh -L 8050:localhost:8050 <server>`) |

Settings, given as environment variables in front of `serve.sh start`:

| Variable | Default | Meaning |
|---|---|---|
| `EXPLORER_HOST` | `0.0.0.0` | `127.0.0.1` = this server only |
| `EXPLORER_PORT` | `8050` | |
| `EXPLORER_DATA` | `bundesrecht-kg/data/kg` | a build folder (`codes_graph.pkl`, `citation_spans.jsonl`), e.g. `data/test-20-kg` |
| `EXPLORER_PASSWORD` | (none) | if set, the browser asks for this password (any user name) |

Example: `EXPLORER_PASSWORD=secret bundesrecht-kg/explorer/serve.sh restart`.

- **Logs:** the log is `data/logs/explorer.log`, one line per request with its time; the process ID is in
  `data/logs/explorer.pid`.
- **Reboots:** the app does not restart by itself after a reboot of the server. To make it do so, add
  `@reboot /path/to/gesetzgraph/explorer/serve.sh start` to `crontab -e`.
- **Data:** the app is read-only. It serves only the files in `static/` and the JSON API below.

## Using it

- **Start page (⌂ Home):** the Root of the graph, "Bundesrecht · 4,740 laws", opens into the kinds of law, with
  the citation flows between them (e.g. Verordnungen → Gesetze: 22,533 citations). The inspector shows the
  dashboard:
  - headline numbers;
  - "Start here" examples;
  - bars for nodes per level, kinds of law and laws per decade;
  - what became of the citations found in the texts;
  - the most cited laws and provisions and the largest laws, each clickable.
- **Root › kind › letter › law:** the kinds and letters are groups added by the explorer; they are not part of the
  graph. The kind is read from the title, and the first keyword wins (Bürgerliches **Gesetz**buch → Gesetze).
  - **Ambiguous "…ordnung" titles:** the Zivilprozessordnung is a Gesetz, the Straßenverkehrs-Ordnung a
    Verordnung. For these the opening formula decides ("… verordnet" or "… das folgende Gesetz beschlossen").
  - **No formula:** the 38 laws without one are listed under "Ordnungen (Gesetz oder Verordnung)" rather than
    guessed.
  - **Letters:** Gesetze and Verordnungen are split by initial letter.
  - **Group inspector:** clicking a group shows its largest and most cited laws, and its citation flows to the
    other kinds.
- **Motion:**
  - Opened parts glide out of their parent, and closed parts glide back in.
  - New nodes and arcs fade in, and the view pans and zooms smoothly to what you open or follow. A followed
    provision glows briefly.
  - Pointing at a node dims everything except its citations.
  - With more than 80 arcs, the weaker ones are faint until you point at a node.
  - Nodes can be dragged.
  - Above 600 drawn nodes the app moves without animation; with the system setting "reduce motion" it never
    animates.
- **Overview of all laws:** each law is a node and each arrow is a citation flow between two laws (count on the
  edge). The selector chooses how many of the strongest flows are shown (50–600).
- **Chosen laws:** filter the law list, click laws to choose them, then press "Show chosen laws". A single law
  opens right away.
- **Opening a law:** double-click a node to open or close its parts (Titel → § → Absatz → Satz → Nummer →
  Buchstabe → Doppelbuchstabe).
  - The opened part is drawn as an outline: one row per node, in the order of the law and indented by level,
    with the first words of its text.
  - A double border means the node has parts.
- **Citations:** citations are arcs on the right side of the rows.
  - **Colours:** purple arcs stay within a law. Dashed orange arcs go into another law. Light orange arcs had a
    level taken from the graph (`satz_from_graph` …).
  - **Counts:** a citation that starts or ends inside a closed node is drawn from or to that node. The number on
    an edge is how many citations it stands for; click the edge to see them.
- **Inspector (right):** click any node to see:
  - its path, as clickable breadcrumbs;
  - its texts. For a Satz this is its own words, which are searched for citations, and the full sentence with
    its list items. For an item it is the text after its sub-list (`schluss`);
  - the citations found in the text:
    - **green:** linked; click to go to the target;
    - **amber:** linked, but less deep than cited or with a level from the graph;
    - **red:** not linked; hover to see the reason, e.g. `law_named_but_unknown` or `dotted_paragraf`;
  - the outgoing and incoming citations with bundesrecht's notes, and all attributes;
  - a link to the official text.
- **Find a provision:** type a citation such as `§ 433 BGB`, `BGB § 433 Abs. 1 Satz 2`, `Art 3 GG` or
  `§ 2 Nr. 18 FZV`; levels you leave out are skipped. Any other text searches the chosen laws, or all laws.

## Files

| File | What it does |
|---|---|
| `serve.sh` | start / stop / restart / status / run (foreground) |
| `server.py` | the HTTP server (Python standard library only): static files + JSON API, optional password |
| `graph_api.py` | everything the app asks of the graph, as plain functions (tested) |
| `static/index.html`, `static/app.js`, `static/style.css` | the page; drawing with Cytoscape.js |
| `static/vendor/cytoscape-3.30.2.min.js` | Cytoscape.js 3.30.2 (MIT license), kept here so no CDN is needed |
| `tests/test_explorer.py` | tests of `graph_api.py` and the server |

## API (JSON)

| Request | Answer |
|---|---|
| `GET /api/laws` | every law: id, abbreviation, title, kind, official URL, §§, nodes, citations out and in |
| `GET /api/dashboard` | the numbers of the whole graph for the start page (computed once at start) |
| `GET /api/overview?codes=BGB,HGB` | these laws and the citation counts between them; without `codes`: the `limit` (default 300) strongest flows of all laws |
| `GET /api/children?id=BGB::§ 433` | the child nodes in the order of the law (id, type, label, snippet, number of children); `Root` and groups (`Root/Gesetz`, `Root/Gesetz/B`) give their groups or laws |
| `GET /api/node?id=BGB::§ 433::Abs 1` | one node: path, texts, citation spans with outcomes, citations out and in (200 each), attributes |
| `GET /api/search?q=§ 433 BGB&codes=BGB` | a citation → its node, or a text → up to 50 nodes |
| `POST /api/edges` `{"visible": [ids]}` | the citations among the drawn nodes, each lifted to the nearest drawn ancestor and merged (`count`, up to 10 `examples`) |

The citation spans come from `data/kg/citation_spans.jsonl`, written by the build since 2026-11-09. With an
older build the app still works, but no citations are highlighted in the texts.

## Tests

```bash
source env.sh
python bundesrecht-kg/explorer/tests/test_explorer.py      # 10 tests (~8 s): builds StVO + StVZO + FZV + StVG itself
```

They check:
- the law list and the overview counts;
- children in the order of the law;
- the inspector data, including the cross-law citation of StVO § 2 Abs. 3a Satz 1 and its span "§ 36 Absatz 4";
- that this citation is lifted to one edge `STVO2013::§ 2` → `STVZO2012::§ 36` when only the §§ are drawn;
- citation search, including skipped levels;
- the kind of law from the title and the opening formula;
- the Root opening into kinds and letters;
- the citation flows between groups, which equal the law-to-law counts;
- the dashboard numbers against the graph;
- the HTTP server, including that no file outside `static/` can be read.
