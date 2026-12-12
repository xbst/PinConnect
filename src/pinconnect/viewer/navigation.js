// Both viewports use an SVG viewBox. Zoom is CSS pixels per world unit.
// A null scale follows Fit through resize and fullscreen.
const cameras = new Map();
const clampCamera = (n, low, high) => Math.max(low, Math.min(n, high));
const centerOf = r => ({x: r.x + r.width / 2, y: r.y + r.height / 2});

function createCamera(svg, bounds, selection, onChange = () => {}) {
  let center, scale = null, width = 0, height = 0;
  function fitScale() {
    const b = bounds();
    return Math.min(width / b.width, height / b.height);
  }
  function paint() {
    const b = bounds();
    if (!b || !width || !height) return;
    let box = b;
    if (scale !== null && scale > fitScale() * (1 + 1e-9)) {
      const w = width / scale, h = height / scale;
      // Keep at least part of the world in reach at its outermost cards.
      center.x = clampCamera(center.x, b.x, b.x + b.width);
      center.y = clampCamera(center.y, b.y, b.y + b.height);
      box = {x: center.x - w / 2, y: center.y - h / 2, width: w, height: h};
    } else {
      scale = null;
      center = centerOf(b);
    }
    svg.setAttribute("viewBox", [box.x, box.y, box.width, box.height].join(" "));
    svg.toggleAttribute("data-zoomed", scale !== null);
    onChange();
  }
  function fit() { scale = null; paint(); }
  function worldPoint(clientX, clientY) {
    return new DOMPoint(clientX, clientY).matrixTransform(svg.getScreenCTM().inverse());
  }
  function move(anchor, x, y, nextScale) {
    const r = svg.getBoundingClientRect(), min = fitScale();
    scale = clampCamera(nextScale, min, Math.max(4, min * 16));
    center = {x: anchor.x - (x - r.left - width / 2) / scale,
              y: anchor.y - (y - r.top - height / 2) / scale};
    paint();
  }
  function zoom(factor, point) {
    if (!point) {
      const r = svg.getBoundingClientRect(), selected = selection();
      point = centerOf(r);
      if (selected) {
        const c = centerOf(selected);
        const anchor = new DOMPoint(c.x, c.y).matrixTransform(svg.getScreenCTM());
        if (anchor.x >= r.left && anchor.x <= r.right && anchor.y >= r.top && anchor.y <= r.bottom) point = anchor;
      }
    }
    move(worldPoint(point.x, point.y), point.x, point.y, (scale ?? fitScale()) * factor);
  }
  function pan(dx, dy) {
    if (scale === null) return;
    center.x -= dx / scale;
    center.y -= dy / scale;
    paint();
  }
  function reveal(box, readingScale = 0, detail = null) {
    if (!box || !width || !height) return;
    const previous = scale ?? fitScale();
    const next = Math.max(previous, readingScale);
    const w = width / next, h = height / next, pad = 12 / next;
    // If the whole card won't fit, prioritize its focused control.
    if (detail && (box.width + 2 * pad > w || box.height + 2 * pad > h)) {
      box = {x: box.x + detail.x, y: box.y + detail.y, width: detail.width, height: detail.height};
    }
    // Oversize cards open at their heading and first pin labels.
    function position(start, size, span, current) {
      if (size + 2 * pad > span) return start - pad + span / 2;
      if (next !== previous) return start + size / 2;
      return clampCamera(current, start + size + pad - span / 2, start - pad + span / 2);
    }
    scale = next;
    center = {x: position(box.x, box.width, w, center.x),
              y: position(box.y, box.height, h, center.y)};
    paint();
  }
  function resize() {
    const r = svg.getBoundingClientRect();
    if (!r.width || !r.height || !bounds()) return;
    const changed = width !== r.width || height !== r.height;
    width = r.width;
    height = r.height;
    paint();
    if (changed && scale !== null) reveal(selection());
  }
  svg.classList.add("nav-viewport");
  svg.setAttribute("tabindex", "0");
  svg.setAttribute("aria-description", "Use arrow keys to pan when zoomed. Control or Command plus scroll zooms at the pointer.");
  const camera = {fit, resize, zoom, reveal, worldPoint, get scale() { return scale ?? fitScale(); }};
  cameras.set(svg, camera);
  resize();
  new ResizeObserver(resize).observe(svg);
  bindCameraGestures(svg, camera, move, pan);
  svg.addEventListener("keydown", event => {
    if (scale === null || event.target !== svg || event.altKey || event.ctrlKey || event.metaKey) return;
    const delta = event.shiftKey ? 180 : 56;
    switch (event.key) {
      case "ArrowLeft": pan(delta, 0); break;
      case "ArrowRight": pan(-delta, 0); break;
      case "ArrowUp": pan(0, delta); break;
      case "ArrowDown": pan(0, -delta); break;
      default: return;
    }
    event.preventDefault();
  });
  return camera;
}

function bindCameraGestures(svg, camera, move, pan) {
  const pointers = new Map();
  let pinch, suppressClick = false;
  function pair() {
    const [a, b] = pointers.values();
    return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2,
            distance: Math.max(1, Math.hypot(a.x - b.x, a.y - b.y))};
  }
  function startPinch() {
    const p = pair();
    pinch = {distance: p.distance, scale: camera.scale, anchor: camera.worldPoint(p.x, p.y)};
    suppressClick = true;
  }
  // At Fit the browser owns a one-finger vertical scroll. Claim a two-finger
  // start before the browser can turn it into page scroll or page zoom.
  svg.addEventListener("touchstart", event => {
    if (event.touches.length >= 2 && event.cancelable) event.preventDefault();
  }, {passive: false});
  svg.addEventListener("pointerdown", event => {
    if (event.button !== 0) return;
    if (!pointers.size) suppressClick = false;
    const x = event.clientX, y = event.clientY;
    pointers.set(event.pointerId, {x, y, startX: x, startY: y});
    // Capture on the original child so that an ordinary tap still clicks it.
    event.target.setPointerCapture(event.pointerId);
    if (pointers.size === 2) startPinch();
  });
  svg.addEventListener("pointermove", event => {
    const p = pointers.get(event.pointerId);
    if (!p) return;
    const x = event.clientX, y = event.clientY;
    // A pinch needs the latest contact even while a tap is still possible.
    // The first drag delta includes the distance traveled inside the threshold.
    const dx = x - (suppressClick ? p.x : p.startX), dy = y - (suppressClick ? p.y : p.startY);
    p.x = x;
    p.y = y;
    if (!suppressClick && Math.hypot(dx, dy) < 6) return;
    suppressClick = true;
    if (pointers.size >= 2) {
      const mid = pair();
      move(pinch.anchor, mid.x, mid.y, pinch.scale * mid.distance / pinch.distance);
    } else pan(dx, dy);
  });
  function end(event) {
    const p = pointers.get(event.pointerId);
    if (!p) return;
    pointers.delete(event.pointerId);
    if (event.type !== "pointerup" || Math.hypot(event.clientX - p.startX, event.clientY - p.startY) >= 6) {
      suppressClick = true;
    }
    if (pointers.size >= 2) startPinch();
  }
  // Font remeasurement can replace the captured child mid-gesture. The
  // browser then delivers lostpointercapture to the document.
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) document.addEventListener(type, end, true);
  svg.addEventListener("click", event => {
    if (suppressClick && event.detail) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
  svg.addEventListener("wheel", event => {
    if (!event.ctrlKey && !event.metaKey) return;
    event.preventDefault();
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? svg.clientHeight : 1;
    camera.zoom(Math.exp(clampCamera(-event.deltaY * unit * 0.003, -1, 1)), {x: event.clientX, y: event.clientY});
  }, {passive: false});
}

const root = document.documentElement;
root.toggleAttribute("data-embedded", EMBEDDED);
const classicSvg = pw.querySelector(".po");
let classicCamera;
if (root.hasAttribute("data-classic-navigation")) {
  // Keep the original image in flow for the classic theme's intrinsic sizing.
  // The visible photo and hotspot rects share one clipped SVG coordinate system.
  const photo = pw.querySelector("img"), vb = classicSvg.viewBox.baseVal;
  const board = {x: 0, y: 0, width: vb.width, height: vb.height};
  const bitmap = document.createElementNS("http://www.w3.org/2000/svg", "image");
  bitmap.setAttribute("href", photo.getAttribute("src"));
  bitmap.setAttribute("width", board.width);
  bitmap.setAttribute("height", board.height);
  bitmap.setAttribute("preserveAspectRatio", "none");
  classicSvg.prepend(bitmap);
  classicSvg.setAttribute("aria-label", photo.alt);
  classicSvg.setAttribute("role", "group");
  photo.style.visibility = "hidden";
  classicCamera = createCamera(classicSvg, () => board, () => pinned && hs(aId)?.getBBox(), reflow);
  sb.addEventListener("click", event => {
    const item = event.target.closest(".cl-i");
    if (item && classicSvg.hasAttribute("data-zoomed")) classicCamera.reveal(hs(item.dataset.id)?.getBBox());
  }, true);
}

document.querySelector(".nav-tools").addEventListener("click", event => {
  const button = event.target.closest("[data-nav]");
  if (!button) return;
  event.stopPropagation();
  const svg = root.dataset.view === "diagram" ? document.getElementById("diagram-scene") : classicSvg;
  const camera = cameras.get(svg);
  if (button.dataset.nav === "fit") camera.fit();
  else camera.zoom(button.dataset.nav === "in" ? 1.5 : 1 / 1.5);
});
