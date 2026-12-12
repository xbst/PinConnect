// The interactive scene's viewBox, focus, trace and hover preview never enter
// the snapshot. Only committed jumper positions cross into the neutral world.
function exportChoices() {
  const choices = scene ? scene.choices() : openingChoices(diagramRecords);
  if (root.dataset.view === "classic" && pinned) {
    const groups = (PANEL ? blk(aId) : ttc).querySelectorAll(".tt-jg");
    choices.set(aId, Array.from(groups, group => Number(group.dataset.cur)));
  }
  return choices;
}

// An SVG loaded as an image cannot use the page's downloaded fonts. Paint
// the already wrapped lines on the document canvas, including the scale and
// translation of each nested connector SVG and the opacity of dimmed pins.
function textRuns(svg) {
  const inverse = svg.getScreenCTM().inverse();
  return Array.from(svg.querySelectorAll("text"), text => {
    const style = getComputedStyle(text);
    const lines = text.children.length ? text.children : [text];
    return {
      matrix: inverse.multiply(text.getScreenCTM()),
      font: `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`,
      color: style.fill, opacity: Number(style.opacity),
      align: style.textAnchor === "middle" ? "center" : style.textAnchor,
      baseline: style.dominantBaseline === "central" ? "middle" : "alphabetic",
      lines: Array.from(lines, line => ({
        x: Number(line.getAttribute("x")), y: Number(line.getAttribute("y")), value: line.textContent,
      })),
    };
  });
}

function paintText(ctx, runs) {
  for (const run of runs) {
    ctx.save();
    const {a, b, c, d, e, f} = run.matrix;
    ctx.transform(a, b, c, d, e, f);
    ctx.font = run.font;
    ctx.fillStyle = run.color;
    ctx.globalAlpha = run.opacity;
    ctx.textAlign = run.align;
    ctx.textBaseline = run.baseline;
    for (const line of run.lines) ctx.fillText(line.value, line.x, line.y);
    ctx.restore();
  }
}

// In a shadow tree :root doesn't match the copied html element. Target its
// data-view attribute with the same specificity, including inside @media.
function scopeRoots(rules) {
  for (const rule of rules) {
    if (rule.selectorText?.includes(":root")) {
      rule.selectorText = rule.selectorText.replace(/:root\b/g, "[data-view]");
    }
    if (rule.cssRules) scopeRoots(rule.cssRules);
  }
}

async function snapshot(choices) {
  // Reuse the scene selectors without duplicating IDs in the live document.
  // The shadow tree inherits the current palette and shares the page's fonts.
  const host = attrs(document.createElement("div"), {class: "png-measure", inert: "", "aria-hidden": true});
  const shadow = host.attachShadow({mode: "closed"});
  for (const style of document.head.querySelectorAll("style")) shadow.append(style.cloneNode(true));
  const pane = document.getElementById("diagram-pane");
  let parent = shadow.appendChild(attrs(root.cloneNode(false), {"data-view": "diagram"}));
  for (const ancestor of [document.body, pane.parentElement, pane]) {
    parent = parent.appendChild(ancestor.cloneNode(false));
  }
  const svg = element(parent, "svg", {id: "diagram-scene", class: "nav-viewport"});
  document.body.append(host);
  let measured, runs, shapes;
  const properties = ["fill", "stroke", "stroke-width", "stroke-linejoin", "stroke-linecap", "opacity", "visibility"];
  try {
    for (const sheet of shadow.styleSheets) scopeRoots(sheet.cssRules);
    const build = () => renderWorld(svg, diagramRecords, pw.querySelector("img"), choices);
    measured = build();
    // The first measurement starts font loads even for an unopened diagram.
    await document.fonts?.ready;
    if (measured.fontsChanged()) measured = build();
    runs = textRuns(svg);
    // Freeze theme colors, symbol strokes, caps, radio dots and pin dimming
    // while the page stylesheet still applies. Keep stroke widths in world units.
    shapes = Array.from(svg.querySelectorAll("path, rect, circle, ellipse, line, polygon, polyline"), node => {
      const style = getComputedStyle(node);
      return [node, properties.map(key => style.getPropertyValue(key))];
    });
  } finally {
    host.remove();
  }
  for (const [node, values] of shapes) properties.forEach((key, i) => node.setAttribute(key, values[i]));
  svg.querySelectorAll("image, text").forEach(node => node.remove());
  const {bounds, board} = measured.geometry;
  attrs(svg, {viewBox: viewBox(bounds), preserveAspectRatio: "none"});
  return {svg, bounds, board, runs, background: getComputedStyle(document.body).backgroundColor};
}

class PhotoError extends Error {}

function pngSize({width, height}, mobile, retry = false) {
  const limit = mobile ? 4096 : 8192;
  const pixels = mobile ? 12_000_000 : 32_000_000;
  const w = Math.ceil(width * 2), h = Math.ceil(height * 2);
  if (!retry && w <= limit && h <= limit && w * h <= pixels) {
    return {width: w, height: h, reduced: false};
  }
  const scale = Math.min(2, limit / Math.max(width, height), Math.sqrt(pixels / (width * height)));
  const down = n => Math.max(1, Math.floor(n * scale / (retry ? 2 : 1)));
  return {width: down(width), height: down(height), reduced: true};
}

async function rasterize({svg, bounds, board, runs, background}, photo, {width, height, reduced}) {
  const shapes = new Image();
  const xml = new XMLSerializer().serializeToString(attrs(svg, {width, height}));
  const url = URL.createObjectURL(new Blob([xml], {type: "image/svg+xml"}));
  const canvas = document.createElement("canvas");
  try {
    canvas.width = width;
    canvas.height = height;
    // Read back both the board and the final PNG. A CPU-backed canvas also
    // avoids tiny GPU rounding differences between otherwise identical saves.
    const ctx = canvas.getContext("2d", {willReadFrequently: true});
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, width, height);
    ctx.scale(width / bounds.width, height / bounds.height);
    ctx.translate(-bounds.x, -bounds.y);
    // Draw the decoded original directly. A file: URL may display correctly
    // yet taint the canvas, so check readback before offering any download.
    try {
      ctx.drawImage(photo, 0, 0, board.width, board.height);
      ctx.getImageData(0, 0, 1, 1);
    } catch (error) {
      if (error.name === "SecurityError" || error.name === "InvalidStateError") throw new PhotoError();
      throw error;
    }
    shapes.src = url;
    await shapes.decode();
    ctx.save();
    ctx.resetTransform();
    ctx.drawImage(shapes, 0, 0);
    ctx.restore();
    paintText(ctx, runs);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
    if (!blob) throw new Error("PNG encoding failed");
    return {blob, width, height, reduced};
  } finally {
    URL.revokeObjectURL(url);
    canvas.width = canvas.height = 0;
  }
}

async function makePNG(choices, file, mobile) {
  const photo = file ? new Image() : pw.querySelector("img");
  if (file) photo.src = URL.createObjectURL(file);
  try {
    await photo.decode().catch(() => { throw new PhotoError(); });
    const data = await snapshot(choices);
    try {
      return await rasterize(data, photo, pngSize(data.bounds, mobile));
    } catch (error) {
      if (error instanceof PhotoError) throw error;
      // Actual canvas capacity also depends on device memory and other tabs.
      return await rasterize(data, photo, pngSize(data.bounds, mobile, true));
    }
  } finally {
    if (file) URL.revokeObjectURL(photo.src);
  }
}

const exportButton = document.getElementById("diagram-export");
const dialog = document.getElementById("png-dialog");
const message = dialog.querySelector("[role=status]");
const recovery = document.getElementById("png-recovery");
const fileInput = recovery.querySelector("input");
const result = document.getElementById("png-result");
const [download, openPNG] = result.querySelectorAll("a");

function releasePNG() {
  if (!download.hasAttribute("href")) return;
  // Give a newly started download or tab time to acquire the blob.
  const url = download.href;
  download.removeAttribute("href");
  openPNG.removeAttribute("href");
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

async function saveDiagram(file) {
  if (exportButton.hasAttribute("aria-busy")) return;
  exportButton.setAttribute("aria-busy", "true");
  fileInput.disabled = true;
  message.textContent = "Preparing PNG…";
  const mobile = matchMedia("(pointer: coarse), (max-width: 600px)").matches;
  try {
    const {blob, width, height, reduced} = await makePNG(exportChoices(), file, mobile);
    if (file && !dialog.open) return;
    recovery.hidden = true;
    result.hidden = false;
    message.textContent = `${width} × ${height} pixels.` + (reduced
      ? " Resolution was reduced to fit this device. The entire diagram is included." : "");
    download.download = (document.title.replace(/[\\/:*?"<>|]/g, "-").trim() || "Diagram") + ".png";
    download.href = openPNG.href = URL.createObjectURL(blob);
    if (mobile || reduced) {
      result.querySelector("p").hidden = !mobile;
      if (!dialog.open) dialog.showModal();
      download.focus();
    } else {
      download.click();
      if (dialog.open) dialog.close();
      releasePNG();
    }
  } catch (error) {
    if (file && !dialog.open) return;
    result.hidden = true;
    recovery.hidden = !(error instanceof PhotoError);
    message.textContent = recovery.hidden
      ? "Could not create the PNG. Try again or use a different browser."
      : "The browser could not read the board photo.";
    if (!dialog.open) dialog.showModal();
  } finally {
    fileInput.disabled = false;
    exportButton.removeAttribute("aria-busy");
  }
}

// Toolbar and dialog actions must not dismiss a pinned classic tooltip or
// clear a diagram selection. A pointer click also leaves keyboard focus alone.
exportButton.addEventListener("mousedown", event => event.preventDefault());
exportButton.addEventListener("click", event => {
  event.stopPropagation();
  saveDiagram();
});
dialog.addEventListener("click", event => event.stopPropagation());
dialog.addEventListener("keydown", event => event.stopPropagation());
dialog.addEventListener("close", releasePNG);
fileInput.addEventListener("change", () => {
  const file = fileInput.files[0];
  fileInput.value = "";
  if (file) saveDiagram(file);
});
