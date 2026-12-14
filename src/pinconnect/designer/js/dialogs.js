// HTML and PNG previews and the About box.
//
// Generate renders through the same code path as the `pinconnect` command, so
// what the preview shows is what the downloaded file contains.

import * as runtime from "./runtime.js";

const REPO_URL = "https://github.com/xbst/PinConnect";
const DOCS_URL = "https://doctools.isiks.tech/pinconnect/";
const ABOUT_SEEN_KEY = "pinconnect.about.seen";

function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
                  .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

/** A modal shell. Returns the body element plus a close function. */
function openModal(title, { wide = false } = {}) {
  const backdrop = document.createElement("div");
  backdrop.className = "modal-backdrop";
  backdrop.innerHTML =
    `<div class="modal${wide ? " modal-wide" : ""}" role="dialog" aria-modal="true" aria-label="${esc(title)}">` +
    `<div class="modal-head"><span class="modal-title">${esc(title)}</span>` +
    `<button class="modal-close" title="Close">&times;</button></div>` +
    `<div class="modal-body"></div></div>`;

  const cleanups = [];
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    for (const fn of cleanups) { try { fn(); } catch (e) { /* keep closing */ } }
    document.removeEventListener("keydown", onKey);
    backdrop.remove();
  };
  const onKey = (e) => { if (e.key === "Escape") close(); };

  backdrop.querySelector(".modal-close").addEventListener("click", close);
  backdrop.addEventListener("mousedown", (e) => { if (e.target === backdrop) close(); });
  document.addEventListener("keydown", onKey);
  document.body.appendChild(backdrop);

  return { body: backdrop.querySelector(".modal-body"), close, onClose: (fn) => cleanups.push(fn) };
}

function saveFile(text, suggestedName, mime) {
  const blob = new Blob([text], { type: mime });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = suggestedName;
  a.click();
  // Revoke on the next frame; revoking immediately can cancel the download.
  setTimeout(() => URL.revokeObjectURL(a.href), 0);
}

// ── Shared preview ──────────────────────────────────────────────────

function openPreview(state, title, controls, note) {
  const { body, close, onClose } = openModal(title, { wide: true });
  const themes = state.themes.slice();
  const current = state.board?.theme || "default";
  if (!themes.some((t) => t.name === current)) {
    themes.push({ name: current, display: current });
  }

  body.innerHTML =
    `<div class="gen-bar">` +
    `<label class="gen-theme">Theme <select id="gen-theme">` +
    themes.map((t) =>
      `<option value="${esc(t.name)}"${t.name === current ? " selected" : ""}>${esc(t.display)}</option>`
    ).join("") +
    `</select></label>` +
    controls +
    `</div>` +
    `<p class="gen-warn" id="gen-warn" hidden></p>` +
    `<div class="gen-preview" id="gen-preview"></div>` +
    `<p class="gen-note">${note}</p>`;

  const previewEl = body.querySelector("#gen-preview");
  const themeEl = body.querySelector("#gen-theme");
  const warningEl = body.querySelector("#gen-warn");
  // Keep Tab and Enter in the preview while the toolbar is covered.
  const opener = document.activeElement;
  const app = document.querySelector(".app");
  app.inert = true;
  themeEl.focus();
  let previewUrl = null;
  onClose(() => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    app.inert = false;
    opener.focus();
  });

  const showPage = ({ html, warnings }, frameTitle) => {
    if (!body.isConnected) return;
    warningEl.hidden = !warnings.length;
    warningEl.textContent = warnings.join(" ");
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = URL.createObjectURL(new Blob([html], { type: "text/html" }));
    const frame = document.createElement("iframe");
    frame.title = frameTitle;
    frame.src = previewUrl;
    previewEl.replaceChildren(frame);
    return frame;
  };
  const showError = (e) => {
    warningEl.hidden = true;
    previewEl.innerHTML = `<pre class="gen-error" role="alert">${esc(e.message || e)}</pre>`;
  };
  return { body, close, onClose, previewEl, themeEl, showPage, showError };
}

// ── PNG ─────────────────────────────────────────────────────────────

// The viewer handles the snapshot, jumper choices and mobile download dialog.
// Keep the temporary theme override and page out of the board and HTML export.
export async function openPng(state, boardToml) {
  const { body, close, themeEl, showPage, showError } = openPreview(
    state, "Export PNG",
    `<label class="gen-theme">Colors <select id="png-colors">` +
    `<option value="light">Light</option><option value="dark">Dark</option></select></label>`,
    "Theme and color changes apply only to this PNG. Use <strong>Save diagram as PNG</strong> " +
    "or the download icon to save the full diagram at any zoom level."
  );
  body.classList.add("png-export");
  const colors = body.querySelector("#png-colors");
  colors.value = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const applyColors = () => {
    body.querySelector("iframe")?.contentWindow.postMessage({ pinconnectTheme: colors.value }, location.origin);
  };
  const refresh = async () => {
    try {
      const out = await runtime.generate(boardToml, {
        imageDataUri: state.imageDataUrl, themeName: themeEl.value, pngPreview: true,
      });
      showPage(out, "PNG diagram preview")?.addEventListener("load", applyColors);
    } catch (e) {
      showError(e);
    }
  };
  themeEl.addEventListener("change", refresh);
  colors.addEventListener("change", applyColors);
  await refresh();
  return close;
}

// ── Generate HTML ───────────────────────────────────────────────────

// getToml returns the config as it stands. The dialog's Theme dropdown edits
// that config, so each render has to read it afresh.
export async function openGenerate(state, getToml) {
  const board = state.board;
  const hasImage = !!state.imageDataUrl;
  const { body, close, onClose, previewEl, themeEl, showPage, showError } = openPreview(
    state, "Generate pinout",
    `<label class="gen-embed"><input type="checkbox" id="gen-embed"` +
    `${hasImage ? " checked" : " disabled"}> Embed image</label>` +
    `<span class="gen-status" id="gen-status">Rendering…</span>` +
    `<span class="gen-spacer"></span>` +
    `<button id="gen-download" class="primary">Download</button>`,
    hasImage
      ? "Embedding gives one self-contained file. Without it the page is smaller but loads the board image from beside it."
      : "No board image is loaded, so the page will reference the image named in the config."
  );
  const statusEl = body.querySelector("#gen-status");
  const embedEl = body.querySelector("#gen-embed");

  // Honor the height protocol the generated page speaks, the same one
  // md-iframe's listener implements. A theme that stacks the connector list
  // below the board reports its content height and hides its own scrollbar,
  // expecting whoever embeds it to grow the frame. A fixed-height frame just
  // clipped it, with no way to scroll to the rest. Ocean stacks at every width,
  // so it clipped every time; Midnight and Workbench do it on narrow screens.
  const onMessage = (e) => {
    const frame = previewEl.querySelector("iframe");
    if (!frame || e.source !== frame.contentWindow) return;
    const data = e.data;
    if (!data || typeof data !== "object" || !("pinconnectHeight" in data)) return;
    const h = Number(data.pinconnectHeight);
    // Zero means "not stacked": drop back to filling the box.
    frame.style.height = h > 0 ? `${h}px` : "";
  };
  addEventListener("message", onMessage);
  onClose(() => removeEventListener("message", onMessage));

  // No theme override: the page renders from the config alone, so what you
  // download is what pinconnect makes from the config you save.
  const render = async (embed) =>
    runtime.generate(getToml(), { imageDataUri: embed && hasImage ? state.imageDataUrl : "" });

  const kb = (html) => `${(html.length / 1024).toFixed(0)} KB`;

  // The preview is always embedded: a referenced image cannot resolve from a
  // blob URL, so the board would show as broken art. The size shown is the
  // size of what Download would give you, which is not the same thing.
  //
  // embeddedHtml is only ever read while `ok` is true. Without that flag a
  // failed render left the previous page in the variable, and Download handed
  // it over as though it were current: a file for the wrong theme, or — on the
  // first render — a file containing the word "null".
  let embeddedHtml = null;
  let ok = false;
  const downloadBtn = body.querySelector("#gen-download");

  const setOk = (value) => {
    ok = value;
    downloadBtn.disabled = !value;
    downloadBtn.title = value ? "" : "Nothing to download until the pinout renders.";
  };
  setOk(false);

  const showSize = async () => {
    if (!ok) return;
    try {
      statusEl.textContent = embedEl.checked
        ? kb(embeddedHtml)
        : kb((await render(false)).html);
    } catch (e) {
      statusEl.textContent = "Failed";
    }
  };

  const refresh = async () => {
    statusEl.textContent = "Rendering…";
    try {
      const out = await render(true);
      embeddedHtml = out.html;
      setOk(true);
      showPage(out, "Pinout preview");
      await showSize();
    } catch (e) {
      setOk(false);
      showError(e);
      statusEl.textContent = "Failed";
    }
  };

  const stem = (board && board.image ? board.image.replace(/\.[^.]+$/, "") : "") || "board";

  // The dropdown is the board's theme, the same setting as the toolbar's
  // selector. Pending TOML that does not parse refuses the change, so put the
  // dropdown back on the theme that stands.
  themeEl.addEventListener("change", () => {
    if (state.setTheme(themeEl.value, "visual")) refresh();
    else themeEl.value = (state.board && state.board.theme) || "default";
  });
  embedEl.addEventListener("change", showSize);
  downloadBtn.addEventListener("click", async () => {
    if (!ok) return;
    try {
      const html = embedEl.checked ? embeddedHtml : (await render(false)).html;
      saveFile(html, `${stem}.pinout.html`, "text/html");
    } catch (e) {
      statusEl.textContent = "Failed";
    }
  });

  await refresh();
  return close;
}

// ── About ───────────────────────────────────────────────────────────

export function openAbout() {
  const { body } = openModal("About PinConnect");
  body.innerHTML =
    `<p>PinConnect turns an image of a circuit board into an interactive pinout ` +
    `diagram. Load a board image, draw a box over each connector, label the pins, ` +
    `then choose <strong>Generate HTML</strong> for an interactive page or ` +
    `<strong>Export PNG</strong> for an image of the full diagram.</p>` +
    `<p>This designer runs the real generator in your browser, so nothing is ` +
    `uploaded. There is also a <code>pinconnect</code> command for regenerating ` +
    `pinouts from a saved config.</p>` +
    `<p class="about-links">` +
    `<a href="${DOCS_URL}" target="_blank" rel="noopener">Documentation</a>` +
    `<a href="${REPO_URL}" target="_blank" rel="noopener">Source on GitHub</a>` +
    `</p>`;
}

/** Show the About box once per browser, for someone arriving with no context. */
export function maybeShowAboutOnFirstVisit() {
  let seen = null;
  try { seen = localStorage.getItem(ABOUT_SEEN_KEY); } catch (e) { seen = "1"; }
  if (seen) return;
  try { localStorage.setItem(ABOUT_SEEN_KEY, "1"); } catch (e) { /* private window */ }
  openAbout();
}
