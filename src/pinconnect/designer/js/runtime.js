// Loads pinconnect into the page under Pyodide.
//
// The designer used to carry a hand-written JavaScript copy of the renderer,
// which meant every connector style had to be drawn twice and the two copies
// could disagree. Running the real package instead means the preview and the
// downloaded file come from the same code as the `pinconnect` command.

export const PYODIDE_VERSION = "v314.0.6";

const PYODIDE_BASE = `https://cdn.jsdelivr.net/pyodide/${PYODIDE_VERSION}/full/`;
const PAYLOAD_URL = "pinconnect.zip";
const ROOT_DIR = "/pinconnect";
const PKG_DIR = `${ROOT_DIR}/pkg`;

let _boot = null;
let _bridge = null;
let _failure = null;
const _listeners = [];

/** Subscribe to boot progress. Phases: runtime, package, ready, error. */
export function onProgress(cb) {
  _listeners.push(cb);
  return () => {
    const i = _listeners.indexOf(cb);
    if (i >= 0) _listeners.splice(i, 1);
  };
}

function emit(phase, detail = "") {
  for (const cb of _listeners) {
    try { cb(phase, detail); } catch (e) { /* a bad listener must not stop boot */ }
  }
}

async function boot() {
  emit("runtime");
  let loadPyodide;
  try {
    ({ loadPyodide } = await import(/* @vite-ignore */ `${PYODIDE_BASE}pyodide.mjs`));
  } catch (e) {
    throw new Error(
      "Could not download the Python runtime from cdn.jsdelivr.net. Check your " +
      "network or allowlist that host, or use the pinconnect command line tool."
    );
  }
  const py = await loadPyodide({ indexURL: PYODIDE_BASE });

  emit("package");
  const resp = await fetch(PAYLOAD_URL, { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(
      `Could not load ${PAYLOAD_URL} (HTTP ${resp.status}). If you are serving ` +
      "this folder yourself, run python -m pinconnect.payload " +
      `<this folder>/${PAYLOAD_URL} first, or open the designer with the ` +
      "pinconnect command, which serves it for you."
    );
  }
  const bytes = new Uint8Array(await resp.arrayBuffer());

  // Extract with Python's own zipfile rather than a Pyodide helper, so this
  // depends only on the filesystem API, which is stable across releases.
  py.FS.mkdirTree(ROOT_DIR);
  py.FS.writeFile(`${ROOT_DIR}/payload.zip`, bytes);
  py.runPython(`
import sys, zipfile
with zipfile.ZipFile("${ROOT_DIR}/payload.zip") as z:
    z.extractall("${PKG_DIR}")
if "${PKG_DIR}" not in sys.path:
    sys.path.insert(0, "${PKG_DIR}")
`);

  _bridge = py.pyimport("bridge");
  emit("ready");
  return py;
}

/** Resolves once pinconnect is importable. Safe to call repeatedly. */
export function ready() {
  if (!_boot) {
    _boot = boot().catch((e) => {
      // Keep the rejected promise so a blocked CDN does not restart the whole
      // download on every keystroke. Recovery goes through retry().
      _failure = e;
      emit("error", e && e.message ? e.message : String(e));
      throw e;
    });
  }
  return _boot;
}

/** Discard a failed boot and start over, for a Retry control. */
export function retry() {
  _boot = null;
  _failure = null;
  return ready();
}

export function failure() {
  return _failure;
}

async function bridge() {
  await ready();
  return _bridge;
}

/** True once pinconnect is importable, for callers that cannot await. */
export function isReady() {
  return _bridge !== null;
}

// ── Catalogs ────────────────────────────────────────────────────────

export async function connectorCatalog() {
  return JSON.parse((await bridge()).connector_catalog());
}

export async function themeCatalog() {
  return JSON.parse((await bridge()).theme_catalog());
}

export async function symbolCatalog() {
  return JSON.parse((await bridge()).symbol_catalog());
}

// ── Rendering ───────────────────────────────────────────────────────

/**
 * SVG for one connector, drawn by the same renderer the CLI uses.
 *
 * Deliberately synchronous: this sits on the connector editor's redraw path,
 * which builds its markup in one pass, and a render measures well under a
 * millisecond. Returns null before the runtime is ready, so callers show a
 * placeholder and redraw when it lands.
 */
export function previewConnectorSvg(connector) {
  if (!_bridge) return null;
  try {
    return _bridge.preview_connector_svg(JSON.stringify(connector));
  } catch (e) {
    // A connector the generator rejects (a jumper on pins that are not
    // neighbors, say) is an everyday state while editing: say why, briefly.
    throw new Error(pythonMessage(e));
  }
}

// Keep named icons and aliases in Python alongside the generator's symbols.
// Null means startup is still pending; an empty string means no symbol.
export function previewSymbol(symbol) {
  return _bridge ? _bridge.preview_symbol(symbol) : null;
}

/**
 * Turn a Python exception into something worth showing someone.
 *
 * Pyodide puts the whole traceback in .message, so the sentence bridge.py
 * raises on purpose ends up last, behind frames and virtual filesystem paths
 * the reader has never seen. Keep the final line, which is the message.
 */
function pythonMessage(e) {
  const raw = (e && e.message ? e.message : String(e)).trim();
  if (!raw.includes("Traceback (most recent call last)")) return raw;
  const lines = raw.split("\n").filter((l) => l.trim() && !/^\s+/.test(l));
  const last = lines[lines.length - 1] || raw;
  // Drop the exception class, keep what it says. Multi-line messages keep
  // their tail, which is where bridge.py puts the actionable half.
  const body = last.replace(/^\w[\w.]*(Error|Exception):\s*/, "");
  const tail = raw.slice(raw.indexOf(last) + last.length).trim();
  return tail ? `${body}\n${tail}` : body;
}

export async function recoverHtml(page) {
  try {
    return JSON.parse((await bridge()).recover(page));
  } catch (e) {
    throw new Error(pythonMessage(e));
  }
}

/**
 * Render a board TOML to a finished pinout page.
 * Passing an image data URI embeds the image; omitting it leaves the page
 * referencing the image by the relative path in the config. pngPreview
 * enables diagram export only for the designer's temporary preview.
 *
 * Resolves to {html, warnings}. A warning means the board asked for something
 * the browser cannot do, such as reading connector types from a local folder,
 * so the page rendered but would not match what the CLI produces -- or that the
 * theme holds a color that will not parse as CSS.
 */
export async function generate(boardToml, { imageDataUri = "", themeName = "", pngPreview = false } = {}) {
  let raw;
  try {
    raw = (await bridge()).generate(boardToml, imageDataUri, themeName, pngPreview);
  } catch (e) {
    throw new Error(pythonMessage(e));
  }
  const out = JSON.parse(raw);
  return { html: out.html, warnings: out.warnings || [] };
}
