// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Ibrahim Siddig
// GesetzGraph Explorer: draws the part of the statute graph the user opens, and shows one node in the inspector.
// The server (server.py) does the graph work; this file only asks it and draws the answers with Cytoscape.
//
// Views: the start page (Root › kinds of law, with the dashboard), the overview of all laws (laws as nodes, the
// strongest citation flows), and the outline (one row per node in the order of the law, citations as arcs).

const COLORS = {Root: "#111827", Group: "#5b6b82", Code: "#1f3a5f", Titel: "#7a8aa0", Paragraf: "#2a78d6",
                Textabschnitt: "#3d68b0", Anlage: "#6b5ca5",
                Absatz: "#2f9c9c", Satz: "#4f9d4f", Nummer: "#d9962b", Buchstabe: "#d0663a", Unterbuchstabe: "#a8426b"};
const TYPES = Object.keys(COLORS);
const LEVEL_NAMES = {Root: "Root (all federal law)", Group: "Group (kind of law, letter)", Code: "Law (Code)"};
const REASONS = {      // why a citation was not linked (gesetz_graph/citations.py NOT_LINKED_REASONS, shortened)
  law_named_but_unknown: "the text names a law in full, but the name is not in the law list",
  not_found_by_bundesrecht: "bundesrecht could not resolve it (§ not in the law, unknown law, or an unusual form)",
  sub_reference_not_found: "the cited Absatz/Nummer/Buchstabe does not exist there (usually another law is meant)",
  dotted_paragraf: "the § is numbered with a dot; bundesrecht would read it only up to the dot",
  paragraf_not_in_graph: "bundesrecht resolved the §, but the graph has no node for it",
  law_not_in_graph: "the cited law is not part of this build",
  parse_error: "bundesrecht raised an error on the string",
  already_linked: "the same target is already linked from this node",
  self: "the citation points to the node itself",
};
const MAX_NODES = 1500;
const MOTION = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const ANIMATE_LIMIT = 600;                       // above this many drawn nodes, move without animation
const T = {move: MOTION ? 380 : 0, fade: MOTION ? 260 : 0, camera: MOTION ? 450 : 0};
const EASE = "ease-in-out-cubic";

const state = {laws: [], lawById: {}, lawOrder: {}, chosen: new Set(), expanded: new Set(), dashboard: null, pending: 0};
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const fmt = (n) => Number(n || 0).toLocaleString("en-US");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(path, body) {
  busy(+1);
  try {
    const res = await fetch(path, body ? {method: "POST", headers: {"Content-Type": "application/json"},
                                         body: JSON.stringify(body)} : {});
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || res.statusText);
    return data;
  } finally { busy(-1); }
}
const q = (params) => new URLSearchParams(params).toString();
function busy(delta) {
  state.pending += delta;
  $("busy").classList.toggle("on", state.pending > 0);
}

// ------------------------------------------------------------------------------------------------ the canvas
// Node boxes are as wide as their label (measured with a canvas, as Cytoscape draws it), up to a maximum.
const measure = document.createElement("canvas").getContext("2d");
function labelBox(n) {
  const type = n.data("type"), outline = n.hasClass("outline");
  let size = 11, bold = false, max = outline ? 460 : 160, text = n.data(outline ? "long" : "label") || "";
  if (type === "Code") { bold = true; size = outline ? 14 : 18 + Math.min(14, Math.sqrt(n.data("paragrafen") || 1)); }
  if (type === "Root") { bold = true; size = 15; text = n.data("label"); max = 600; }
  if (type === "Group") { bold = true; size = 12; text = n.data("label"); }
  if (type === "Titel") max = outline ? 460 : 220;
  measure.font = `${bold ? "bold " : ""}${size}px "Helvetica Neue", Helvetica, sans-serif`;
  return Math.min(max, Math.ceil(measure.measureText(text).width) + 2);
}

const cy = cytoscape({
  container: $("cy"),
  minZoom: 0.05,
  maxZoom: 3,
  style: [
    {selector: "node", style: {
      "shape": "round-rectangle", "background-color": (n) => COLORS[n.data("type")] || "#999",
      "label": "data(label)", "color": "#fff", "font-size": 11, "text-valign": "center", "text-halign": "center",
      "width": labelBox, "height": 22, "padding": "6px", "text-wrap": "ellipsis", "text-max-width": 160,
      "border-width": 1, "border-color": "rgba(255,255,255,0.35)",
      "transition-property": "opacity, background-color, border-width, border-color, underlay-opacity",
      "transition-duration": MOTION ? 0.18 : 0}},
    {selector: "node[type = 'Code']", style: {"font-size": (n) => 18 + Math.min(14, Math.sqrt(n.data("paragrafen") || 1)),
      "font-weight": "bold", "height": (n) => 30 + Math.min(40, Math.sqrt(n.data("paragrafen") || 1) * 2), "padding": "12px"}},
    {selector: "node[type = 'Titel']", style: {"text-max-width": 220}},
    {selector: "node[type = 'Root']", style: {"font-size": 15, "font-weight": "bold", "height": 34, "padding": "12px"}},
    {selector: "node[type = 'Group']", style: {"font-size": 12, "font-weight": "bold", "height": 24, "padding": "8px"}},
    {selector: "node.expandable", style: {"border-width": 2, "border-color": "#ffffff", "border-style": "double"}},
    {selector: "node:selected", style: {"underlay-color": "#2a78d6", "underlay-opacity": 0.35, "underlay-padding": 7,
      "underlay-shape": "round-rectangle"}},
    {selector: "node.pulse", style: {"underlay-color": "#f4c430", "underlay-opacity": 0.9, "underlay-padding": 12}},
    {selector: "edge.contains", style: {"width": 1, "line-color": "#c4c4c4", "curve-style": "taxi",
      "taxi-direction": "rightward", "target-arrow-shape": "none"}},
    {selector: "edge.cites", style: {
      "width": (e) => Math.min(8, 1 + Math.log2(e.data("count"))), "line-color": "#6b5bd6",
      "target-arrow-color": "#6b5bd6", "target-arrow-shape": "triangle", "curve-style": "unbundled-bezier",
      "control-point-distances": 40, "opacity": 0.75, "arrow-scale": 0.8,
      "label": (e) => (e.data("count") > 1 ? fmt(e.data("count")) : ""), "font-size": 10, "color": "#3d3487",
      "text-background-color": "#fff", "text-background-opacity": 0.8, "text-background-padding": 1,
      "transition-property": "opacity, width, line-color", "transition-duration": MOTION ? 0.18 : 0}},
    {selector: "edge.cites.cross", style: {"line-style": "dashed", "line-color": "#c2410c", "target-arrow-color": "#c2410c",
      "color": "#8a2f08"}},
    {selector: "edge.cites.fromgraph", style: {"line-color": "#e69500", "target-arrow-color": "#e69500"}},
    {selector: "edge.cites.overview", style: {"curve-style": "bezier", "control-point-distances": 0}},
    {selector: "node.outline", style: {"label": "data(long)", "text-max-width": 460, "height": 20, "font-size": 11}},
    {selector: "node.outline[type = 'Code']", style: {"height": 24, "font-size": 14, "padding": "6px"}},
    {selector: "node.outline[type = 'Root']", style: {"label": "data(label)", "height": 26, "font-size": 15, "padding": "6px"}},
    {selector: "node.outline[type = 'Group']", style: {"label": "data(label)", "height": 20, "font-size": 12, "padding": "4px"}},
    {selector: "edge.cites.outline", style: {"curve-style": "unbundled-bezier", "control-point-distances": "data(bend)",
      "control-point-weights": 0.5, "source-endpoint": "50% 0%", "target-endpoint": "50% 0%"}},
    {selector: "edge.contains.outline", style: {"curve-style": "straight", "line-color": "#d9d9d9"}},
    // hover focus: the pointed element and its citations stay, the rest steps back
    {selector: "edge.cites.minor", style: {"opacity": 0.07, "label": ""}},
    {selector: ".faded", style: {"opacity": 0.18}},
    {selector: "edge.cites.focus", style: {"opacity": 1, "width": (e) => Math.min(10, 2.5 + Math.log2(e.data("count"))), "z-index": 10}},
    {selector: "edge:selected", style: {"opacity": 1, "line-color": "#1d1d1b", "target-arrow-color": "#1d1d1b"}},
    {selector: ".hidden", style: {"display": "none"}},
  ],
});

function nodeData(card, ord) {
  const words = card.type === "Titel" || card.type === "Root" || card.type === "Group" || !card.snippet ? "" : "  " + card.snippet;
  const long = card.label + (words.length > 52 ? words.slice(0, 51) + "…" : words);
  return {group: "nodes", data: {id: card.id, type: card.type, label: card.label, long, snippet: card.snippet,
                                children: card.children, code: card.code, paragrafen: card.paragrafen, ord}};
}

function addCard(card, ord = 0, from = null) {
  let n = cy.getElementById(card.id);
  if (!n.length) {
    n = cy.add(nodeData(card, ord));
    if (from) n.position({...from});               // new nodes start where their parent is, then glide out
    n.addClass("fresh");
  }
  n.toggleClass("expandable", card.children > 0 && !state.expanded.has(card.id));
  return n;
}

const cssEsc = (s) => s.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
function containsDescendants(id) {        // all nodes below `id` that hang on drawn contains edges
  const out = [];
  const stack = [id];
  while (stack.length) {
    const cur = stack.pop();
    cy.edges(`.contains[source = "${cssEsc(cur)}"]`).forEach((e) => { out.push(e.target()); stack.push(e.target().id()); });
  }
  return cy.collection(out);
}

async function expand(id, {layout = true} = {}) {
  if (state.expanded.has(id)) return;
  const kids = await api("/api/children?" + q({id}));
  state.expanded.add(id);
  const parent = cy.getElementById(id);
  parent.removeClass("expandable");
  const from = parent.position();
  cy.batch(() => {
    kids.forEach((k, i) => {
      addCard(k, i, from);
      const eid = `c|${id}|${k.id}`;
      if (!cy.getElementById(eid).length) cy.add({group: "edges", data: {id: eid, source: id, target: k.id}, classes: "contains"});
    });
  });
  if (layout) { await refreshEdges(); await arrange(); }
}

async function collapse(id) {
  const below = containsDescendants(id);
  below.forEach((n) => state.expanded.delete(n.id()));
  state.expanded.delete(id);
  const parent = cy.getElementById(id);
  if (animating(below.length)) {                   // the parts glide back into their parent and fade out
    const to = parent.position();
    cy.edges(".cites").filter((e) => below.contains(e.source()) || below.contains(e.target())).style("opacity", 0);
    await Promise.all(below.map((n) => n.animation({position: {...to}, style: {opacity: 0}},
                                                   {duration: T.move * 0.8, easing: EASE}).play().promise()));
  }
  cy.remove(below);
  parent.addClass("expandable");
  await refreshEdges();
  await arrange();
}

async function toggle(id) {
  const n = cy.getElementById(id);
  if (!n.length || !n.data("children")) return;
  if (state.expanded.has(id)) await collapse(id); else await expand(id);
  if (state.expanded.size) focusOn(cy.getElementById(id), {keepZoom: true});
  else fitAll();
}

// Citations between the drawn nodes (lifted to the nearest drawn ancestor by the server).
async function refreshEdges() {
  const old = cy.edges("edge.cites");
  if (!$("showCites").checked || !cy.nodes().length) { cy.remove(old); return applyFilters(); }
  const edges = await api("/api/edges", {visible: cy.nodes().map((n) => n.id())});
  const keep = new Set(edges.map((e) => `x|${e.source}|${e.target}`));
  const gone = old.filter((e) => !keep.has(e.id()));
  if (animating(gone.length) && gone.length) {
    gone.animate({style: {opacity: 0}}, {duration: T.fade});
    setTimeout(() => cy.remove(gone), T.fade);
  } else cy.remove(gone);
  cy.batch(() => {
    for (const e of edges) {
      const id = `x|${e.source}|${e.target}`;
      const cls = ["cites", e.cross_code ? "cross" : "", e.from_graph ? "fromgraph" : "",
                   state.expanded.size ? "outline" : ""].join(" ");
      const ex = cy.getElementById(id);
      if (ex.length) { ex.data({count: e.count, from_graph: e.from_graph, examples: e.examples}); ex.classes(cls); continue; }
      cy.add({group: "edges", classes: cls + " fresh", data: {id, source: e.source, target: e.target, count: e.count,
                                                             from_graph: e.from_graph, examples: e.examples, bend: 40}});
    }
  });
  markMinor();
  applyFilters();
}

// With more than MAX_ARCS arcs, only the strongest are drawn fully; the others stay faint until a node is hovered.
const MAX_ARCS = 80;
function markMinor() {
  const arcs = cy.edges(".cites");
  arcs.removeClass("minor");
  if (arcs.length <= MAX_ARCS) return;
  arcs.sort((a, b) => b.data("count") - a.data("count")).slice(MAX_ARCS).addClass("minor");
}

function applyFilters() {
  cy.edges(".contains").toggleClass("hidden", !$("showContains").checked);
  cy.edges(".cites").toggleClass("hidden", !$("showCites").checked);
  if ($("onlyCross").checked) cy.edges(".cites:not(.cross)").addClass("hidden");
  const n = cy.nodes().length;
  $("warning").textContent = n > MAX_NODES ? `${fmt(n)} nodes drawn: collapse some parts to keep the picture readable` : "";
  $("empty").style.display = n ? "none" : "block";
}

const animating = (count) => MOTION && cy.nodes().length + count <= ANIMATE_LIMIT;

// Fade in what was just added (nodes and arcs carry the class "fresh").
function fadeInFresh() {
  const fresh = cy.elements(".fresh");
  fresh.removeClass("fresh");
  if (!animating(0)) return;
  fresh.forEach((el) => {
    const end = el.isEdge() ? 0.75 : 1;
    el.style("opacity", 0);
    el.animation({style: {opacity: end}}, {duration: T.fade, easing: EASE}).play().promise()
      .then(() => el.removeStyle("opacity"));
  });
}

// Overview (only laws): force layout. As soon as something is opened: an outline, one row per node in the order of
// the law, indented by level (like a table of contents); citations are drawn as arcs on the right of the rows.
const INDENT = 34, ROW = 30;
async function arrange() {
  const outline = state.expanded.size > 0;
  cy.elements().toggleClass("outline", outline);
  if (!outline) {
    const layout = cy.layout({name: "cose", animate: MOTION ? "end" : false, animationDuration: T.camera,
                              animationEasing: "ease-out-cubic", nodeRepulsion: () => 90000, idealEdgeLength: () => 140,
                              nodeOverlap: 20, gravity: 0.6, numIter: 1500, fit: true, padding: 30});
    const done = layout.promiseOn("layoutstop");
    layout.run();
    await done;
    fadeInFresh();
    return;
  }
  // rows: every drawn node without a drawn parent starts a block (the Root first, then laws in picker order)
  const hasParent = new Set(cy.edges(".contains").map((e) => e.target().id()));
  const roots = cy.nodes().filter((n) => !hasParent.has(n.id()))
    .sort((a, b) => rank(a) - rank(b));
  const rows = [];
  const visit = (n, depth) => {
    rows.push([n, depth]);
    if (!state.expanded.has(n.id())) return;
    cy.edges(`.contains[source = "${cssEsc(n.id())}"]`).targets()
      .sort((a, b) => a.data("ord") - b.data("ord")).forEach((k) => visit(k, depth + 1));
  };
  roots.forEach((n) => visit(n, 0));
  const target = new Map();
  let y = 0;
  rows.forEach(([n, depth]) => {
    if (depth === 0 && y) y += ROW;                         // a gap before each block
    const h = Math.max(ROW, n.outerHeight() + 8);
    target.set(n.id(), {x: depth * INDENT + n.outerWidth() / 2, y: y + h / 2});
    y += h;
  });
  cy.edges(".cites").forEach((e) => {                         // arcs to the right, wider for longer jumps
    const dy = target.get(e.target().id())?.y - target.get(e.source().id())?.y || 0;
    e.data("bend", (dy >= 0 ? -1 : 1) * Math.min(400, 30 + Math.abs(dy) * 0.12));
  });
  if (animating(0)) {
    await Promise.all(rows.map(([n]) => n.animation({position: target.get(n.id())}, {duration: T.move, easing: EASE})
      .play().promise()));
  } else {
    cy.batch(() => rows.forEach(([n]) => n.position(target.get(n.id()))));
  }
  fadeInFresh();
}
const rank = (n) => (n.data("type") === "Root" ? -1 : n.data("type") === "Group" ? 0 : 1 + (state.lawOrder[n.id()] ?? n.data("ord") ?? 0));

// ------------------------------------------------------------------------------------------------ camera
function fitAll(eles) {
  const bb = (eles || cy.elements()).boundingBox();
  if (!isFinite(bb.w) || bb.w === 0) return;
  const pad = 30, z = Math.min(1.2, (cy.width() - 2 * pad) / bb.w, (cy.height() - 2 * pad) / bb.h);
  const pan = {x: cy.width() / 2 - (bb.x1 + bb.w / 2) * z, y: Math.max(pad - bb.y1 * z, cy.height() / 2 - (bb.y1 + bb.h / 2) * z)};
  cy.animate({zoom: z, pan}, {duration: T.camera, easing: EASE});
}

function focusOn(n, {keepZoom = false, zoom = 1} = {}) {
  if (!n || !n.length) return;
  const z = keepZoom && cy.zoom() >= 0.6 && cy.zoom() <= 1.4 ? cy.zoom() : zoom;
  const p = n.position();
  const pan = {x: cy.width() / 2 - p.x * z, y: cy.height() / 2 - p.y * z};
  cy.animate({zoom: z, pan}, {duration: T.camera, easing: EASE});
}

async function pulse(n) {                         // a short glow, so the eye finds the node
  if (!MOTION) return;
  await sleep(T.camera);
  for (let i = 0; i < 2; i++) {
    n.addClass("pulse"); await sleep(260);
    n.removeClass("pulse"); await sleep(200);
  }
}

// ------------------------------------------------------------------------------------------------ views
async function home() {
  state.expanded.clear();
  cy.elements().remove();
  const root = await api("/api/node?" + q({id: "Root"}));
  addCard(root, 0).position({x: 0, y: 0});
  await expand("Root", {layout: false});
  await refreshEdges();
  await arrange();
  fitAll();
  cy.getElementById("Root").select();
  showDashboard();
}

async function showLaws(codes) {
  state.expanded.clear();
  cy.elements().remove();
  const ov = await api("/api/overview?" + q(codes ? {codes: codes.join(",")} : {limit: $("flows").value}));
  cy.batch(() => {
    for (const card of ov.nodes) addCard({...card, paragrafen: state.lawById[card.id]?.paragrafen}, state.lawOrder[card.id]);
    for (const e of ov.edges) {
      cy.add({group: "edges", data: {id: `x|${e.source}|${e.target}`, source: e.source, target: e.target,
                                     count: e.count, examples: []}, classes: "cites cross overview fresh"});
    }
  });
  applyFilters();
  await arrange();
  if (codes && codes.length === 1) { await expand(codes[0]); fitAll(); }   // one law: open it right away
  if (!codes) inspectOverview(ov);
}

// Make a node visible: draw its law, open every ancestor, select it, glide there.
async function reveal(id) {
  if (id === "Root" || id.startsWith("Root/")) return openGroup(id);
  const info = await api("/api/node?" + q({id}));
  const path = info.path.map((p) => p.id);
  addCard(info.path[0], state.lawOrder[info.path[0].id]);
  for (const anc of path.slice(0, -1)) await expand(anc, {layout: false});
  await refreshEdges();
  await arrange();
  const n = cy.getElementById(id);
  cy.elements().unselect();
  n.select();
  focusOn(n);
  pulse(n);
  showNode(info);
}

// Open the start page's groups down to `gid` ("Root/Gesetz/B") and select it.
async function openGroup(gid) {
  if (!cy.getElementById("Root").length) await home();
  const parts = gid.split("/");
  for (let i = 1; i < parts.length; i++) await expand(parts.slice(0, i).join("/"), {layout: false});
  await refreshEdges();
  await arrange();
  const n = cy.getElementById(gid);
  cy.elements().unselect();
  n.select();
  focusOn(n, {keepZoom: true});
  pulse(n);
  inspect(gid);
}

async function inspect(id) {
  if (id === "Root") return showDashboard();
  const info = await api("/api/node?" + q({id}));
  if (info.group) showGroup(info); else showNode(info);
}

// ------------------------------------------------------------------------------------------------ inspector
const badge = (type) => `<span class="badge" style="background:${COLORS[type] || "#999"}">${esc(type === "Code" ? "Law" : type)}</span>`;
const go = (id, label) => `<a class="go" data-go="${esc(id)}" title="${esc(id)}">${esc(label || id)}</a>`;

function render(html) {                           // new inspector content fades and slides in
  const el = $("inspector");
  el.classList.remove("muted", "enter");
  el.innerHTML = html;
  void el.offsetWidth;
  el.classList.add("enter");
  el.scrollTop = 0;
}

function bars(rows, {color = "#2a78d6", label = (r) => r.label, value = (r) => r.count, click = null} = {}) {
  const max = Math.max(1, ...rows.map(value));
  return `<div class="bars">${rows.map((r) => `<div class="bar-row"${click ? ` ${click(r)}` : ""}>
      <span class="bar-label">${esc(label(r))}</span>
      <span class="bar-track"><span class="bar" style="width:${(100 * value(r) / max).toFixed(1)}%;background:${typeof color === "function" ? color(r) : color}"></span></span>
      <span class="bar-value">${fmt(value(r))}</span></div>`).join("")}</div>`;
}

async function showDashboard() {
  if (!state.dashboard) { render(`<p class="muted">loading the numbers …</p>`); state.dashboard = await api("/api/dashboard"); }
  const d = state.dashboard;
  const o = d.outcomes || {};
  const found = Object.values(o).reduce((a, b) => a + b, 0);
  const notLinked = Object.entries(o).filter(([k]) => !["linked", "already_linked", "self"].includes(k)).sort((a, b) => b[1] - a[1]);
  const linkedShare = found ? (100 * (o.linked + (o.already_linked || 0) + (o.self || 0)) / found).toFixed(1) : "–";
  const tiles = [["laws", d.laws], ["§§ and articles", d.levels[0].count], ["sentences (Sätze)", d.levels[2].count],
                 ["citation edges", d.cites], ["between laws", d.cross_law], ["references linked", linkedShare + " %"]];
  render(`
    ${badge("Root")}<span class="muted small">the whole graph</span>
    <h3>German federal law as a graph</h3>
    <p class="lead">Every law is a tree (law › § › Absatz › Satz › Nummer › Buchstabe › Doppelbuchstabe), and every
      citation in the text is an arrow to the provision it names.</p>
    <div class="tiles">${tiles.map(([k, v]) => `<div class="tile"><b>${typeof v === "number" ? fmt(v) : esc(v)}</b><span>${esc(k)}</span></div>`).join("")}</div>

    <h4>Start here</h4>
    <div class="examples">${d.examples.map((x) => `<button class="example" data-go="${esc(x.id)}">${esc(x.label)}</button>`).join("")}</div>
    <div class="howto"><b>How to explore</b>
      <ul><li><b>Double-click</b> a node to open it (Root › kind of law › letter › law › § › …).</li>
          <li><b>Click</b> a node for its text and citations here; <b>click a green citation</b> to follow it.</li>
          <li><b>Search</b> on the left: “§ 433 BGB”, “Art 3 GG” or any words.</li>
          <li><b>Hover</b> a node to see only its citations; drag nodes to make room.</li></ul></div>

    <h4>Kinds of law</h4>
    ${bars(d.kinds, {color: COLORS.Group, click: (r) => `data-open="${esc(r.id)}"`})}
    <h4>Nodes per level</h4>
    ${bars(d.levels, {label: (r) => r.type, color: (r) => COLORS[r.type]})}
    <h4>Citations found in the texts</h4>
    ${bars([{label: "linked", count: (o.linked || 0) + (o.already_linked || 0) + (o.self || 0)},
            ...notLinked.map(([k, v]) => ({label: k.replaceAll("_", " "), count: v}))],
           {color: (r) => (r.label === "linked" ? "#4f9d4f" : "#c2410c")})}
    <h4>Most cited laws <span class="muted small">(number of other laws citing them)</span></h4>
    ${bars(d.most_cited_laws, {label: (r) => r.jurabk, value: (r) => r.citing_laws, color: COLORS.Code,
                               click: (r) => `data-go="${esc(r.id)}" title="${esc(r.title)}"`})}
    <h4>Most cited provisions</h4>
    ${bars(d.most_cited_provisions, {label: (r) => r.id.replace(/::/g, " ").replace(/Satz 1 /, ""), value: (r) => r.cited,
                                     color: COLORS.Paragraf, click: (r) => `data-go="${esc(r.id)}" title="${esc(r.snippet)}"`})}
    <h4>Largest laws <span class="muted small">(§§)</span></h4>
    ${bars(d.largest, {label: (r) => r.jurabk, value: (r) => r.paragrafen, color: COLORS.Code,
                       click: (r) => `data-go="${esc(r.id)}" title="${esc(r.title)}"`})}
    ${d.decades.length ? `<h4>Laws by decade of enactment</h4>${bars(d.decades, {color: "#7a8aa0"})}` : ""}
    <h4>How the laws hang together</h4>
    <p class="small">${fmt(d.network.pairs)} pairs of laws cite each other. ${fmt(d.network.giant)} laws form one connected
      network; ${fmt(d.network.isolated)} laws have no linked citation to or from another law
      ${d.laws_without_sections ? `; ${d.laws_without_sections} laws have no §§ in the graph yet (Roman-numbered articles)` : ""}.</p>`);
}

function showGroup(g) {
  const crumbs = g.groups.map((p) => go(p.id, p.label)).join(" › ");
  render(`
    ${badge(g.type)}<span class="muted small">${esc(g.snippet)}</span>
    <h3>${esc(g.label)}</h3>
    ${crumbs ? `<div class="crumbs">${crumbs}</div>` : ""}
    <div class="actions"><button data-toggle="${esc(g.id)}">${state.expanded.has(g.id) ? "Collapse" : "Open"} (${fmt(g.children)} parts)</button></div>
    <div class="tiles"><div class="tile"><b>${fmt(g.laws)}</b><span>laws</span></div>
      <div class="tile"><b>${fmt(g.paragrafen)}</b><span>§§ and articles</span></div></div>
    <h4>Largest laws</h4>
    ${bars(g.largest, {label: (r) => r.jurabk, value: (r) => r.paragrafen, color: COLORS.Code, click: (r) => `data-go="${esc(r.id)}" title="${esc(r.title)}"`})}
    <h4>Most cited laws <span class="muted small">(citing laws)</span></h4>
    ${bars(g.most_cited, {label: (r) => r.jurabk, value: (r) => r.citing_laws, color: COLORS.Code, click: (r) => `data-go="${esc(r.id)}" title="${esc(r.title)}"`})}
    ${g.flows.length ? `<h4>Citations to and from other kinds of law</h4>
      ${bars(g.flows, {label: (r) => (r.direction === "out" ? "→ " : "← ") + r.kind, color: "#c2410c"})}` : ""}`);
}

function spanClass(span) {
  const refs = span.refs || [];
  const ok = refs.filter((r) => ["linked", "already_linked"].includes(r.outcome));
  if (!ok.length) return "missing";
  const partial = ok.length < refs.length || ok.some((r) => r.note || r.from_graph);
  return partial ? "partial" : "linked";
}

function spanTitle(span) {
  return (span.refs || []).map((r) => {
    if (r.target) return `${r.ref} → ${r.target}${r.from_graph ? ` (${r.from_graph})` : ""}${r.note ? ` — bundesrecht: ${r.note}` : ""}`;
    return `${r.ref || span.text}: not linked — ${REASONS[r.outcome] || r.outcome}`;
  }).join("\n");
}

function markSpans(text, spans) {   // the text with each found citation highlighted
  let html = "", pos = 0;
  for (const s of [...spans].sort((a, b) => a.start - b.start)) {
    if (s.start < pos) continue;
    const target = (s.refs || []).find((r) => r.target)?.target;
    html += esc(text.slice(pos, s.start));
    html += `<span class="span ${spanClass(s)}" title="${esc(spanTitle(s))}"${target ? ` data-go="${esc(target)}"` : ""}>${esc(text.slice(s.start, s.end))}</span>`;
    pos = s.end;
  }
  return html + esc(text.slice(pos));
}

function outcomeBadge(r) {
  if (r.outcome === "linked" || r.outcome === "already_linked") {
    const cls = r.note || r.from_graph ? "partial" : "linked";
    return `<span class="outcome ${cls}">${r.outcome === "linked" ? "linked" : "already linked"}</span>`;
  }
  return `<span class="outcome missing" title="${esc(REASONS[r.outcome] || "")}">${esc(r.outcome)}</span>`;
}

function citationRows(list, total, direction) {
  if (!list.length) return `<p class="muted small">none</p>`;
  const rows = list.map((c) => `<tr><td>${badge(c.type)}${go(c.id, c.id.replace(/::/g, " › "))}
      <div class="muted small">${esc(c.snippet)}</div></td>
      <td>${esc(c.ref)}${c.cross_code ? ' <span class="muted small">(other law)</span>' : ""}
      ${c.from_graph.length ? `<div class="note">${esc(c.from_graph.join(", "))} taken from the graph</div>` : ""}
      ${c.note ? `<div class="note">bundesrecht: ${esc(c.note)}</div>` : ""}</td></tr>`).join("");
  const more = total > list.length ? `<p class="muted small">${total - list.length} more ${direction} not listed</p>` : "";
  return `<table><tr><th>${direction === "outgoing" ? "Cited node" : "Citing node"}</th><th>Reference</th></tr>${rows}</table>${more}`;
}

function showNode(n) {
  const crumbs = [...(n.groups || []), ...n.path].map((p) => go(p.id, p.label)).join(" › ");
  const law = state.lawById[n.code];
  const spansBy = {};
  for (const s of n.spans) (spansBy[s.field] = spansBy[s.field] || []).push(s);
  const fields = [["own_text", "Own words (searched for citations)"], ["text", n.texts.own_text ? "Full sentence, with its list items" : "Text"],
                  ["schluss", "Text after its sub-list (searched with it)"]];
  const texts = fields.filter(([f]) => n.texts[f]).map(([f, title]) =>
    `<h4>${title}</h4><div class="text">${markSpans(n.texts[f], spansBy[f] || [])}</div>`).join("");
  const spanTable = n.spans.length ? `<h4>Citations found in this text (${n.spans.length})</h4><table>
      <tr><th>In the text</th><th>Reference → result</th></tr>${n.spans.map((s) => `<tr><td>${esc(s.text)}</td><td>${
        (s.refs || []).map((r) => `${outcomeBadge(r)} ${esc(r.ref || "(law not identified)")}${r.target ? " → " + go(r.target) : ""}${
          r.from_graph ? `<div class="note">${esc(r.from_graph)}</div>` : ""}${r.note ? `<div class="note">bundesrecht: ${esc(r.note)}</div>` : ""}`).join("<br>")
      }</td></tr>`).join("")}</table>` : "";
  const attrs = Object.entries(n.attributes).map(([k, v]) => `<tr><td class="k">${esc(k)}</td><td>${esc(v)}</td></tr>`).join("");
  const canToggle = n.children > 0;
  render(`
    ${badge(n.type)}<span class="muted small">${law ? esc(law.jurabk + " — " + law.title) : ""}</span>
    <h3>${esc(n.label)}${(n.type === "Paragraf" || n.type === "Anlage") && n.snippet ? ` <span class="muted" style="font-size:14px">${esc(n.snippet)}</span>` : ""}</h3>
    <div class="nodeid">${esc(n.id)}</div>
    <div class="crumbs">${crumbs}</div>
    <div class="actions">
      ${canToggle ? `<button data-toggle="${esc(n.id)}">${state.expanded.has(n.id) ? "Collapse" : "Expand"} (${n.children} parts)</button>` : ""}
      <button data-reveal="${esc(n.id)}">Show in graph</button>
      ${law?.url ? `<a class="go" href="${esc(law.url)}" target="_blank" rel="noopener">official text ↗</a>` : ""}
    </div>
    ${texts}${spanTable}
    <h4>Cites (${n.cites_out_total})</h4>${citationRows(n.cites_out, n.cites_out_total, "outgoing")}
    <h4>Cited by (${n.cites_in_total})</h4>${citationRows(n.cites_in, n.cites_in_total, "incoming")}
    <h4>Attributes</h4><table>${attrs}</table>`);
}

function showEdge(e) {
  const ex = e.data("examples") || [];
  render(`<h3>${fmt(e.data("count"))} citation${e.data("count") > 1 ? "s" : ""}</h3>
    <div class="crumbs">${go(e.data("source"))} → ${go(e.data("target"))}</div>
    <p class="muted small">Drawn between the visible nodes; each citation below starts or ends inside them.</p>
    ${ex.length ? `<table><tr><th>From</th><th>To</th><th>Reference</th></tr>${ex.map((x) => `<tr><td>${go(x.source)}</td>
      <td>${go(x.target)}</td><td>${esc(x.ref)}${x.note ? `<div class="note">bundesrecht: ${esc(x.note)}</div>` : ""}</td></tr>`).join("")}</table>
      ${e.data("count") > ex.length ? `<p class="muted small">first ${ex.length} of ${fmt(e.data("count"))}</p>` : ""}`
      : `<p class="muted small">Citations between laws or groups of laws. Open them (double-click) to see where the citations start and end.</p>`}`);
}

function inspectOverview(ov) {
  render(`<h3>All laws</h3>
    <p>${fmt(ov.total_laws)} laws; ${fmt(ov.total_pairs)} pairs of laws are connected by citations.
    The picture shows the ${ov.edges.length} strongest flows and the ${ov.nodes.length} laws they connect.</p>
    <p class="muted small">Double-click a law to open it. Choose laws on the left to see only them.</p>`);
}

// ------------------------------------------------------------------------------------------------ left panel
function renderLawList() {
  const f = $("lawFilter").value.trim().toLowerCase();
  const rows = state.laws.filter((l) => !f || l.jurabk.toLowerCase().includes(f) || l.title.toLowerCase().includes(f)).slice(0, 300);
  $("lawList").innerHTML = rows.map((l) => `<div class="row ${state.chosen.has(l.id) ? "on" : ""}" data-law="${esc(l.id)}">
      <span class="abbr">${esc(l.jurabk)}</span> <span class="muted small">${l.paragrafen} §§ · ${fmt(l.cites_out)} citations</span>
      <span class="title">${esc(l.title)}</span></div>`).join("");
  $("chosen").innerHTML = [...state.chosen].map((id) => `<span class="chip" data-unchoose="${esc(id)}" title="remove">${esc(state.lawById[id].jurabk)} ✕</span>`).join("");
}

function renderLegend() {
  $("legend").innerHTML = TYPES.map((t) => `<div><span class="dot" style="background:${COLORS[t]}"></span>${esc(LEVEL_NAMES[t] || t)}</div>`).join("") +
    `<div class="muted small">A double border: the node has parts (double-click to open).</div>`;
}

async function runSearch(ev) {
  ev.preventDefault();
  const text = $("searchBox").value.trim();
  if (!text) return;
  const hits = await api("/api/search?" + q({q: text, codes: [...state.chosen].join(",")}));
  $("searchHits").innerHTML = hits.length ? hits.map((h) => `<div class="row" data-go="${esc(h.id)}">${badge(h.type)}
      <span class="abbr">${esc(h.id.replace(/::/g, " › "))}</span><span class="title">${esc(h.snippet)}</span></div>`).join("")
    : `<div class="row muted">nothing found</div>`;
  if (hits.length === 1) reveal(hits[0].id);
}

// ------------------------------------------------------------------------------------------------ hover focus
function focusHover(el) {
  const keep = el.isNode()
    ? el.union(el.connectedEdges(".cites")).union(el.connectedEdges(".cites").connectedNodes())
    : el.union(el.connectedNodes());
  cy.batch(() => {
    cy.elements().not(keep).addClass("faded");
    keep.removeClass("faded");
    keep.edges().addClass("focus").removeClass("minor");
  });
}
function clearHover() {
  cy.batch(() => { cy.elements().removeClass("faded"); cy.edges().removeClass("focus"); markMinor(); });
}

// ------------------------------------------------------------------------------------------------ events
function wire() {
  $("home").addEventListener("click", home);
  $("lawFilter").addEventListener("input", renderLawList);
  $("searchForm").addEventListener("submit", runSearch);
  $("showChosen").addEventListener("click", () => state.chosen.size ? showLaws([...state.chosen]) : null);
  $("showAll").addEventListener("click", () => showLaws(null));
  $("flows").addEventListener("change", () => showLaws(null));
  $("fit").addEventListener("click", () => fitAll());
  $("relayout").addEventListener("click", () => arrange());
  $("collapseAll").addEventListener("click", async () => {
    const hasParent = new Set(cy.edges(".contains").map((e) => e.target().id()));
    for (const n of cy.nodes().filter((x) => !hasParent.has(x.id())).map((x) => x.id())) if (state.expanded.has(n)) await collapse(n);
    fitAll();
  });
  for (const id of ["showContains", "onlyCross"]) $(id).addEventListener("change", applyFilters);
  $("showCites").addEventListener("change", refreshEdges);

  document.body.addEventListener("click", (ev) => {
    const el = ev.target.closest("[data-go],[data-law],[data-unchoose],[data-toggle],[data-reveal],[data-open]");
    if (!el) return;
    if (el.dataset.law) {
      state.chosen.has(el.dataset.law) ? state.chosen.delete(el.dataset.law) : state.chosen.add(el.dataset.law);
      renderLawList();
    } else if (el.dataset.unchoose) {
      state.chosen.delete(el.dataset.unchoose); renderLawList();
    } else if (el.dataset.toggle) {
      toggle(el.dataset.toggle).then(() => inspect(el.dataset.toggle));
    } else if (el.dataset.open) {
      openGroup(el.dataset.open);
    } else if (el.dataset.reveal) {
      reveal(el.dataset.reveal);
    } else if (el.dataset.go) {
      reveal(el.dataset.go);
    }
  });

  cy.on("tap", "node", (ev) => inspect(ev.target.id()));
  cy.on("dbltap", "node", (ev) => toggle(ev.target.id()));
  cy.on("tap", "edge.cites", (ev) => showEdge(ev.target));
  const tip = $("tooltip");
  cy.on("mouseover", "node", (ev) => {
    const d = ev.target.data();
    tip.innerHTML = `<b>${esc(d.label)}</b> <span style="opacity:.7">${esc(d.type === "Code" ? "law" : d.type)}</span><br>${esc(d.snippet || "")}` +
      (d.children ? `<br><span style="opacity:.7">${fmt(d.children)} parts · double-click to ${state.expanded.has(d.id) ? "collapse" : "open"}</span>` : "");
    tip.style.display = "block";
    focusHover(ev.target);
  });
  cy.on("mouseover", "edge.cites", (ev) => focusHover(ev.target));
  cy.on("mouseout", "node, edge", () => { tip.style.display = "none"; clearHover(); });
  cy.on("mousemove", (ev) => { tip.style.left = ev.renderedPosition.x + 16 + "px"; tip.style.top = ev.renderedPosition.y + 48 + "px"; });
  cy.on("grab", "node", () => { tip.style.display = "none"; clearHover(); });
}

async function init() {
  renderLegend();
  wire();
  state.laws = await api("/api/laws");
  state.laws.forEach((l, i) => { state.lawById[l.id] = l; state.lawOrder[l.id] = i; });
  const cites = state.laws.reduce((s, l) => s + l.cites_out, 0);
  $("stats").textContent = `${fmt(state.laws.length)} laws · ${fmt(cites)} citations`;
  renderLawList();
  await home();
}

init().catch((e) => { $("stats").textContent = "error: " + e.message; });
