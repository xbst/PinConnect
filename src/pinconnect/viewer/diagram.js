// Inlined in the same module as layoutDiagram. The world group and geometry
// describe the entire printable scene independently of the viewport's camera.
const svgNS = "http://www.w3.org/2000/svg";
function attrs(node, values) {
  for (const [name, value] of Object.entries(values)) node.setAttribute(name, value);
  return node;
}
function element(parent, name, values = {}) {
  const child = attrs(document.createElementNS(svgNS, name), values);
  parent.append(child);
  return child;
}
function translate(node, {x, y}) {
  node.setAttribute("transform", `translate(${x} ${y})`);
}

// Only renderer-generated, escaped markup enters this template. Authored
// titles, descriptions, group names and choices become SVG text nodes.
function fragment(markup) {
  const template = document.createElement("template");
  template.innerHTML = markup;
  return template.content;
}

function fontMetrics(family) {
  const context = document.createElement("canvas").getContext("2d");
  const widths = new Map();
  function width(text, size, weight) {
    const font = `${weight} ${size}px ${family}`;
    if (!widths.has(font)) widths.set(font, new Map());
    const entries = widths.get(font);
    if (!entries.has(text)) {
      context.font = font;
      entries.set(text, context.measureText(text).width);
    }
    return entries.get(text);
  }
  function changed() {
    for (const [font, entries] of widths) {
      context.font = font;
      for (const [text, before] of entries) {
        if (Math.abs(context.measureText(text).width - before) > 0.01) return true;
      }
    }
    return false;
  }
  return {width, changed};
}

function wrapLines(text, limit, measure) {
  const lines = [];
  for (const paragraph of text.split(/\r?\n/)) {
    let line = "";
    for (const word of paragraph.trim().split(/\s+/)) {
      const next = line ? line + " " + word : word;
      if (measure(next) <= limit) {
        line = next;
        continue;
      }
      if (line) lines.push(line);
      line = "";
      if (measure(word) <= limit) {
        line = word;
        continue;
      }
      for (const char of word) {
        if (line && measure(line + char) > limit) {
          lines.push(line);
          line = "";
        }
        line += char;
      }
    }
    lines.push(line);
  }
  return lines;
}

// Return the occupied height, including leading, in the world's coordinates.
function textBlock(parent, metrics, text, x, y, limit, size, weight, cls) {
  const leading = Math.ceil(size * 1.3);
  const lines = wrapLines(text, limit, s => metrics.width(s, size, weight));
  const node = element(parent, "text", {class: cls, "font-size": size, "font-weight": weight});
  for (const [i, line] of lines.entries()) {
    element(node, "tspan", {x, y: y + size + i * leading}).textContent = line;
    if (i + 1 < lines.length) node.append(document.createTextNode(" "));
  }
  return lines.length * leading;
}

function drawingBounds(svg, original) {
  // The source viewBox includes intentional padding. A wide custom label font
  // can extend beyond it. Include both the padding and the actual SVG ink.
  const ink = svg.getBBox();
  const x = Math.min(original.x, Math.floor(ink.x - 1));
  const y = Math.min(original.y, Math.floor(ink.y - 1));
  return {x, y,
    width: Math.max(original.x + original.width, Math.ceil(ink.x + ink.width + 1)) - x,
    height: Math.max(original.y + original.height, Math.ceil(ink.y + ink.height + 1)) - y};
}
function viewBox({x, y, width, height}) { return [x, y, width, height].join(" "); }

function prepareDrawing(parent, markup) {
  if (!markup) return null;
  const svg = fragment(markup).firstElementChild;
  svg.classList.add("dg-drawing");
  parent.append(svg);
  const original = svg.viewBox.baseVal;
  const box = {x: original.x, y: original.y, width: original.width, height: original.height};
  return {svg, box, scale: svg.width.baseVal.value / box.width};
}

function makeCard(parent, data, drawing, metrics, selected) {
  const pad = 14;
  const card = element(parent, "g", {class: "dg-card", "data-id": data.id,
    role: "group", "aria-label": data.name});
  // A button's descendants are presentational in the accessibility tree.
  // Keep the pinout text and the independent choices outside that button.
  const surface = element(card, "rect", {class: "dg-frame dg-surface", rx: 9, tabindex: 0, role: "button",
    "aria-label": "Trace " + data.name, "aria-pressed": "false"});
  const content = element(card, "g", {"pointer-events": "none"});
  const symbol = data.symbol ? fragment(data.symbol).firstElementChild : null;
  const icon = symbol?.querySelector("svg");
  const heading = symbol && !icon ? symbol.textContent + " " + data.name : data.name;
  const iconWidth = icon ? 24 : 0;
  let drawingWidth = 0, drawingHeight = 0;
  if (drawing) {
    const {svg, scale} = drawing;
    drawingWidth = Math.ceil(drawing.bounds.width * scale);
    drawingHeight = Math.ceil(drawing.bounds.height * scale);
    attrs(svg, {viewBox: viewBox(drawing.bounds), width: drawingWidth, height: drawingHeight});
  }
  const inner = Math.max(drawingWidth, 168, Math.min(332,
    Math.ceil(Math.max(metrics.width(heading, 20, 600) + iconWidth,
      metrics.width(data.meta, 14, 500), (data.groups.length || data.description) ? 230 : 0))));
  const width = inner + 2 * pad;
  let y = pad;
  if (icon) content.append(attrs(icon, {x: pad, y: y + 3, width: 18, height: 18, class: "dg-symbol"}));
  y += textBlock(content, metrics, heading, pad + iconWidth, y, inner - iconWidth, 20, 600, "dg-name");
  if (data.meta) y += textBlock(content, metrics, data.meta, pad, y, inner, 14, 500, "dg-meta");
  if (drawing) {
    y += 9;
    content.append(attrs(drawing.svg, {x: (width - drawingWidth) / 2, y}));
    y += drawingHeight;
  }
  if (data.description) {
    y += 6;
    y += textBlock(content, metrics, data.description, pad, y, inner, 15, 400, "dg-prose");
  }
  if (data.groups.length) {
    y += 10;
    element(content, "line", {class: "dg-rule", x1: pad, x2: width - pad, y1: y, y2: y});
    y += 6;
    y += textBlock(content, metrics, "Jumper settings", pad, y, inner, 16, 600, "dg-group-name");
  }
  for (const [g, group] of data.groups.entries()) {
    const options = element(card, "g", {role: "group", "aria-label": group.name || "Jumper settings"});
    if (group.name) y += textBlock(options, metrics, group.name, pad, y + 3, inner, 15, 600, "dg-meta") + 3;
    for (const choice of group.choices) {
      y += 4;
      const top = y, label = choice.label + (choice.default ? " (default)" : "");
      const button = element(options, "g", {class: "dg-choice", "data-group": g, "data-s": choice.index,
        role: "button", tabindex: 0, "aria-label": label, "aria-pressed": selected[g] === choice.index});
      if (choice.description) button.setAttribute("aria-description", choice.description);
      const rect = element(button, "rect", {class: "dg-option", x: pad, y, rx: 5, width: inner});
      const circle = {cx: pad + 12, cy: y + 16};
      element(button, "circle", {...circle, class: "dg-ring", r: 5});
      element(button, "circle", {...circle, class: "dg-dot", r: 3});
      y += 5;
      y += textBlock(button, metrics, label, pad + 24, y, inner - 32, 15, 600, "dg-choice-label");
      if (choice.description) {
        y += textBlock(button, metrics, choice.description, pad + 24, y, inner - 32, 14, 400, "dg-prose");
      }
      y += 5;
      rect.setAttribute("height", y - top);
    }
    y += 3;
  }
  const size = {width, height: y + pad};
  attrs(surface, size);
  return {card, surface, drawing, size};
}

// Build at one CSS pixel per world unit, before applying any camera.
// Export uses this same layout with a snapshot of the committed choices.
function renderWorld(svg, records, image, committed) {
  svg.removeAttribute("viewBox");
  svg.replaceChildren();
  const nodes = new Map();
  const world = element(svg, "g", {class: "dg-world"});
  const board = {width: Number(image.getAttribute("width")), height: Number(image.getAttribute("height"))};
  element(world, "image", {...board, href: image.getAttribute("src"), preserveAspectRatio: "none"});
  const leaders = element(world, "g", {class: "dg-leaders"});
  const spots = element(world, "g", {class: "dg-spots"});
  const cards = element(world, "g", {class: "dg-cards"});
  const metrics = fontMetrics(getComputedStyle(svg).fontFamily);
  // Attach all drawings before reading their ink bounds, so custom fonts
  // resolve in the same SVG/CSS context as the finished cards.
  const drawings = records.map(d => prepareDrawing(cards, d.svg));
  for (const drawing of drawings) {
    if (drawing) drawing.bounds = drawingBounds(drawing.svg, drawing.box);
  }
  const connectors = records.map((d, i) => {
    const row = makeCard(cards, d, drawings[i], metrics, committed.get(d.id));
    row.spot = element(spots, "rect", {class: "dg-spot", "data-id": d.id, rx: 3,
      tabindex: 0, role: "button", "aria-label": "Trace " + d.name, "aria-pressed": false});
    nodes.set(d.id, row);
    if (d.groups.length) drawJumperCaps(row.drawing?.svg, new Set(committed.get(d.id).map(String)));
    return {id: d.id, type: d.type, orientation: d.orientation, pinCount: d.pinCount,
      hotspot: d.hotspot, card: row.size};
  });
  const title = element(world, "g", {class: "dg-title", role: "heading", "aria-level": 1});
  const titleWidth = Math.max(1, Math.min(Math.max(320, board.width), Math.ceil(metrics.width(document.title, 32, 600)) + 2));
  const titleHeight = textBlock(title, metrics, document.title, titleWidth / 2, 0, titleWidth, 32, 600, "dg-title");
  title.setAttribute("text-anchor", "middle");
  const geometry = layoutDiagram({board, connectors, title: {width: titleWidth, height: titleHeight}});
  translate(title, geometry.title);
  for (const {hotspot, card, path} of geometry.grids) {
    element(leaders, "rect", {class: "dg-outline dg-source", ...hotspot});
    element(leaders, "rect", {class: "dg-outline dg-grid", ...card});
    element(leaders, "path", {class: "dg-leader", d: path});
  }
  for (const [id, row] of nodes) {
    const route = geometry.byId[id];
    translate(row.card, route.card);
    attrs(row.spot, route.hotspot);
    if (route.grid !== undefined) row.spot.classList.add("dg-member");
    else row.leader = element(leaders, "path", {class: "dg-leader", "data-id": id, d: route.path});
  }
  function fontsChanged() {
    return metrics.changed() || [...nodes.values()].some(({drawing}) => drawing &&
      viewBox(drawingBounds(drawing.svg, drawing.box)) !== viewBox(drawing.bounds));
  }
  return {nodes, world, geometry, fontsChanged};
}

function openingChoices(records) {
  return new Map(records.map(d => [d.id, d.groups.map(g => g.opening)]));
}

function createDiagram(svg, records, image) {
  const committed = openingChoices(records);
  let nodes = new Map(), geometry, world, fontsChanged, checkFonts = false;
  let locked = null, hovered = null, focused = null, traced = null, preview = null;
  const selectedCard = () => locked === null ? null : geometry?.byId[locked].card;
  const camera = createCamera(svg, () => geometry?.bounds, selectedCard);

  function highlight() {
    const next = locked ?? hovered ?? focused;
    for (const id of new Set([traced, next])) {
      const row = nodes.get(id);
      if (!row) continue;
      for (const target of [row.card, row.spot, row.leader]) {
        target?.classList.toggle("traced", id === next);
      }
      for (const button of [row.surface, row.spot]) button.setAttribute("aria-pressed", id === locked);
    }
    traced = next;
  }
  function drawChoices(id) {
    const row = nodes.get(id);
    const values = committed.get(id).map(String);
    if (preview && preview.closest(".dg-card") === row.card) values[preview.dataset.group] = preview.dataset.s;
    drawJumperCaps(row.drawing?.svg, new Set(values));
  }
  function previewChoice(button) {
    if (button === preview) return;
    const old = preview;
    preview = button;
    for (const target of [old, button]) {
      if (!target) continue;
      target.classList.toggle("preview", target === button && target.getAttribute("aria-pressed") === "false");
      drawChoices(target.closest(".dg-card").dataset.id);
    }
  }
  function clear() {
    locked = hovered = focused = null;
    previewChoice(null);
    highlight();
  }
  function activate(target) {
    const id = target.closest("[data-id]")?.dataset.id;
    if (id === undefined) { clear(); return; }
    const button = target.closest(".dg-choice");
    if (button) {
      committed.get(id)[button.dataset.group] = Number(button.dataset.s);
      for (const peer of button.parentNode.querySelectorAll(".dg-choice")) {
        peer.setAttribute("aria-pressed", peer === button);
      }
      previewChoice(null);
      drawChoices(id);
    } else if (locked === id) clear();
    else {
      locked = id;
      highlight();
      const drawing = nodes.get(id).drawing;
      const label = drawing?.svg.querySelector("text[font-size]");
      const pinSize = label ? Number(label.getAttribute("font-size")) * drawing.scale : 14;
      camera.reveal(selectedCard(), Math.max(1, 14 / pinSize));
    }
  }
  // Use the physical contact point before a mobile browser adjusts the click
  // toward a nearby button. Choices take their first tap. Adjacent small
  // hotspots share the available hit area according to their actual boxes.
  let contact;
  svg.addEventListener("pointerup", event => {
    contact = event.pointerType === "touch" ? {x: event.clientX, y: event.clientY} : null;
  });
  function touchTarget({x, y}) {
    const visible = document.elementFromPoint(x, y);
    if (visible?.closest(".dg-card,.dg-spot,.dg-leader,.dg-outline")) return visible;
    const p = camera.worldPoint(x, y), radius = 22 / camera.scale;
    // Empty cells, frame insets and the space between physical connectors
    // belong to the grid. Never snap a tap there to an adjacent member.
    const inside = box => p.x >= box.x && p.x <= box.x + box.width
      && p.y >= box.y && p.y <= box.y + box.height;
    if (geometry.grids.some(grid => inside(grid.card) || inside(grid.hotspot))) return svg;
    let nearest, distance = Infinity, centerDistance = Infinity;
    for (const [id, row] of nodes) {
      const route = geometry.byId[id];
      for (const [box, target] of [[route.hotspot, row.spot], [route.card, row.surface]]) {
        const dx = Math.max(box.x - p.x, p.x - box.x - box.width, 0);
        const dy = Math.max(box.y - p.y, p.y - box.y - box.height, 0);
        const d = Math.hypot(dx, dy), c = centerOf(box);
        const dc = Math.hypot(c.x - p.x, c.y - p.y);
        if (d <= radius && (d < distance || (d === distance && dc < centerDistance))) {
          nearest = target;
          distance = d;
          centerDistance = dc;
        }
      }
    }
    return nearest ?? svg;
  }
  svg.addEventListener("click", event => {
    activate(contact && event.detail ? touchTarget(contact) : event.target);
    contact = null;
  });
  svg.addEventListener("keydown", event => {
    if ((event.key === "Enter" || event.key === " ") && event.target.closest('[role="button"]')) {
      event.preventDefault();
      if (!event.repeat) activate(event.target);
    }
  });
  svg.addEventListener("pointerover", event => {
    if (event.pointerType === "touch") return;
    hovered = event.target.closest("[data-id]")?.dataset.id ?? null;
    previewChoice(event.target.closest(".dg-choice"));
    highlight();
  });
  svg.addEventListener("pointerleave", () => { hovered = null; previewChoice(null); highlight(); });
  svg.addEventListener("focusin", event => {
    hovered = null;
    if (event.target !== preview) previewChoice(null);
    focused = event.target.closest("[data-id]")?.dataset.id ?? null;
    highlight();
    if (svg.hasAttribute("data-zoomed") && event.target.matches(".dg-choice:focus-visible")) {
      camera.reveal(geometry.byId[focused].card, 0, event.target.getBBox());
    }
  });
  svg.addEventListener("focusout", () => {
    focused = null;
    highlight();
  });

  function build() {
    const focus = document.activeElement;
    const focusId = focus?.closest(".dg-card,.dg-spot")?.dataset.id;
    previewChoice(null);
    // A font refresh can run at any Fit or reading scale. Chrome rounds
    // nested SVG text bounds at that scale. Measure at one scene unit per
    // CSS pixel, then let camera.resize() reapply the current view below.
    ({nodes, world, geometry, fontsChanged} = renderWorld(svg, records, image, committed));
    camera.resize();
    if (svg.hasAttribute("data-zoomed")) camera.reveal(selectedCard());
    if (nodes.has(focusId)) {
      const row = nodes.get(focusId);
      const next = focus.matches(".dg-choice") ? [...row.card.querySelectorAll(".dg-choice")].find(
        button => button.dataset.s === focus.dataset.s) : focus.matches(".dg-spot") ? row.spot : row.surface;
      next?.focus({preventScroll: true});
    }
    highlight();
  }
  function refreshFonts() {
    if (!checkFonts || document.documentElement.dataset.view !== "diagram") return;
    checkFonts = false;
    if (fontsChanged()) build();
  }
  function show() {
    if (!geometry) {
      build();
      // Measuring the attached SVG starts any needed web fonts. Recheck once
      // they settle, deferring the measurement while the scene is hidden.
      if (document.fonts) document.fonts.ready.then(() => { checkFonts = true; refreshFonts(); });
    } else {
      refreshFonts();
      camera.resize();
    }
  }
  function leave() {
    focused = hovered = null;
    previewChoice(null);
    highlight();
  }
  function choices() {
    return new Map([...committed].map(([id, values]) => [id, values.slice()]));
  }
  return {show, leave, clear, camera, choices, get geometry() { return geometry; }, get world() { return world; }};
}

const switchButton = document.getElementById("view-switch");
let scene;
function escapeDiagram(event) { if (event.key === "Escape") scene.clear(); }
function setView(view) {
  const diagram = view === "diagram";
  root.dataset.view = view;
  if (switchButton) switchButton.textContent = diagram ? "Show classic view" : "Show diagram";
  if (diagram) {
    scene ??= createDiagram(document.getElementById("diagram-scene"), diagramRecords, pw.querySelector("img"));
    scene.show();
    document.addEventListener("keydown", escapeDiagram);
  } else {
    scene?.leave();
    document.removeEventListener("keydown", escapeDiagram);
    classicCamera?.resize();
    reflow();
  }
  relayout();
}
switchButton?.addEventListener("click", event => {
  event.stopPropagation();
  setView(root.dataset.view === "classic" ? "diagram" : "classic");
});
const requestedView = new URLSearchParams(location.search).get("view");
setView(switchButton && ["classic", "diagram"].includes(requestedView) ? requestedView : root.dataset.view);
