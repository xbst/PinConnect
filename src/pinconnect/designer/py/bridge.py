"""The designer's bridge into pinconnect, running under Pyodide.

Everything crossing into JavaScript is a JSON string or plain text, so the
browser side never holds a Python proxy it has to free.  This module is the
only Python the designer adds; it is a thin shim over the package so the
generator itself stays a pure CLI concern.
"""
from __future__ import annotations

import base64
import json
import re
from dataclasses import fields
from pathlib import Path

import pinconnect.config as _config
from pinconnect.config import (
    Board,
    Connector,
    ConnectorType,
    Pin,
    board_toml,
    load_all_connector_types,
    load_connector_type,
    load_theme,
    parse_board,
    parse_settings,
)
from pinconnect.renderer import generate_html, render_connector_svg
from pinconnect.recovery import recover_html
from pinconnect.symbols import SYMBOLS, render_symbol

_PKG = Path(_config.__file__).resolve().parent
_BUNDLED_CONNECTORS = _PKG / "connectors"
_BUNDLED_THEMES = _PKG / "themes"

# Resolve relative theme and connector directories from an empty location
# so lookups fall through to the bundled sets. The TOML stays in memory.
WORK = Path("/pinconnect/work")
BOARD_PATH = WORK / "board.toml"

_CUSTOM_DIR_HINT = (
    "The designer can only use the connector types and themes bundled with "
    "PinConnect. A board that points connector_dir or theme_dir at its own "
    "files has to be rendered with the pinconnect command line tool."
)

_type_cache: dict[str, ConnectorType] = {}


def _slugs(directory: Path) -> list[str]:
    """TOML stems in a stable, human order.

    Sorting Path objects is not portable: Windows compares them case-insensitively
    and other platforms do not, so the designer's dropdowns would be ordered one
    way locally and another way on the hosted site. Sorting the stem also keeps
    a type next to its variants, which comparing full filenames does not, because
    the hyphen in "HDR-127-2R.toml" sorts ahead of the dot in "HDR-127.toml".
    """
    return sorted((p.stem for p in directory.glob("*.toml")), key=str.lower)


def _connector_type(slug: str) -> ConnectorType | None:
    if slug not in _type_cache:
        path = _BUNDLED_CONNECTORS / f"{slug}.toml"
        if not path.is_file():
            return None
        _type_cache[slug] = load_connector_type(path)
    return _type_cache[slug]


# ── Catalogs backing the designer's dropdowns ────────────────────────

_OTHER = "Other"


def _natural(text: str) -> list:
    """Sort key that puts "2.54mm" before "10mm": digit runs compare as numbers."""
    parts = re.split(r"(\d+)", text.casefold())
    return [int(p) if i % 2 else p for i, p in enumerate(parts)]


def connector_catalog() -> str:
    """Every bundled connector type, as the designer's type list needs it.

    Listed in the order of the designer's Type menu: grouped by category,
    alphabetically with "Other" last, and by menu name within a group. The
    defaults are filled in here, so a type without a category is in "Other"
    and one without a menu name is listed by its name.

    The geometry is walked off the dataclass rather than hand-listed, so a new
    geometry field reaches the designer without a second edit.
    """
    out = []
    for slug in _slugs(_BUNDLED_CONNECTORS):
        ct = _connector_type(slug)
        if ct is None:
            continue
        geo = ct.geometry
        out.append({
            "slug": slug,
            "name": ct.name,
            "category": ct.category or _OTHER,
            "menu_name": ct.menu_name or ct.name or slug,
            "style": ct.style,
            "default_pins": [{"name": p.name, "color": p.color, "row": p.row} for p in ct.default_pins],
            "geometry": {f.name: getattr(geo, f.name) for f in fields(geo)},
        })
    out.sort(key=lambda c: (c["category"] == _OTHER, _natural(c["category"]), _natural(c["menu_name"])))
    return json.dumps(out)


def theme_catalog() -> str:
    """Bundled theme names and display names, default first."""
    themes = []
    for slug in _slugs(_BUNDLED_THEMES):
        theme = load_theme(slug, BOARD_PATH)
        themes.append({"name": slug, "display": theme.name or slug})
    themes.sort(key=lambda t: (t["name"] != "default", t["display"].lower()))
    return json.dumps(themes)


def symbol_catalog() -> str:
    """Named icons available to a connector's symbol field."""
    return json.dumps(sorted(SYMBOLS))


# ── Rendering ────────────────────────────────────────────────────────

def preview_symbol(symbol: str) -> str:
    """The same safe icon or escaped glyph used in the generated pinout."""
    return render_symbol(symbol)


def _connector_from_dict(data: dict) -> Connector:
    pins = [
        Pin(
            name=p.get("name", ""),
            color=p.get("color", "#888888"),
            row=int(p.get("row", 1) or 1),
        )
        for p in data.get("pins", [])
    ]
    cid = data.get("id", "")
    # The designer drops keys a setting has no field for and lists their names
    # in "unknown"; put them back so parse_settings rejects them by name.
    settings = [
        {**{k: None for k in s.get("unknown", [])}, **{k: v for k, v in s.items() if k != "unknown"}}
        if isinstance(s, dict) else s
        for s in data.get("settings", [])
    ]
    return Connector(
        id=cid,
        name=data.get("name", ""),
        type=data.get("type", ""),
        pins=pins,
        # Checked exactly as load_board checks them, so the preview fails with
        # the message Generate would give rather than drawing something it won't.
        settings=parse_settings(settings, f"connector '{cid}'", len(pins)),
        x1=int(data.get("x1", 0)), y1=int(data.get("y1", 0)),
        x2=int(data.get("x2", 0)), y2=int(data.get("y2", 0)),
        orientation=int(data.get("orientation", 0)),
        description=data.get("description", ""),
        label_style=data.get("label_style", "staggered"),
        symbol=data.get("symbol", ""),
    )


def preview_connector_svg(conn_json: str) -> str:
    """The connector editor's live preview, drawn by the real renderer."""
    data = json.loads(conn_json)
    conn_type = _connector_type(data.get("type", ""))
    if conn_type is None:
        return ""
    return render_connector_svg(_connector_from_dict(data), conn_type)


_DEFAULT_CONNECTOR_DIR = "./connectors"
_DEFAULT_THEME_DIR = "./themes"


def _local_dir_warnings(board: Board) -> list[str]:
    """Warn when the board points at files the browser cannot read.

    A board-local directory silently loses to the bundled set here, because
    nothing was copied into the virtual filesystem alongside the config. When
    the name it defines also exists in the bundled set, no loader ever fails:
    the page just renders with the wrong definition. The CLI, which can read
    the directory, would produce a different file. Say so rather than hand back
    output that quietly disagrees with it.
    """
    out = []
    if board.connector_dir and board.connector_dir != _DEFAULT_CONNECTOR_DIR:
        out.append(
            f"This board reads connector types from '{board.connector_dir}', which "
            "the designer cannot open. Any type defined there was drawn with the "
            "bundled definition of the same name instead, so pinconnect would "
            "produce a different file."
        )
    if board.theme_dir and board.theme_dir != _DEFAULT_THEME_DIR:
        out.append(
            f"This board reads themes from '{board.theme_dir}', which the designer "
            "cannot open. A theme defined there was replaced by the bundled theme "
            "of the same name, or by the default."
        )
    return out


def recover(page: str) -> str:
    """Import a saved pinout without ever loading it as a web page."""
    result = recover_html(page)
    uri = ""
    if result.image is not None:
        encoded = base64.b64encode(result.image).decode("ascii")
        uri = f"data:{result.mime};base64,{encoded}"
    return json.dumps({
        "toml": board_toml(result.board),
        "imageDataUrl": uri,
        "warnings": result.warnings,
    })


def generate(board_toml: str, image_data_uri: str = "", theme_name: str = "",
             png_preview: bool = False) -> str:
    """Render a board TOML to a finished pinout page.

    By default the result matches ``pinconnect`` byte for byte for the same input.
    A PNG preview uses the selected theme with diagram export enabled. Returns
    JSON holding the page, plus any warnings from the designer or theme.
    """
    board = parse_board(board_toml)
    try:
        connector_types = load_all_connector_types(board, BOARD_PATH)
    except FileNotFoundError as e:
        raise RuntimeError(f"{e}\n\n{_CUSTOM_DIR_HINT}") from None
    try:
        board.theme = theme_name or board.theme
        theme = load_theme(board.theme, BOARD_PATH, board.theme_dir)
    except FileNotFoundError as e:
        raise RuntimeError(f"{e}\n\n{_CUSTOM_DIR_HINT}") from None

    if png_preview:
        # load_theme returns a fresh theme for each render. Only the temporary
        # PNG preview needs the viewer's diagram and its canvas exporter.
        theme.behavior.default_view = "diagram"
        theme.behavior.view_switch_button = False
        theme.behavior.diagram_export_button = True
        # The fullscreen fallback needs a page URL that accepts query parameters.
        theme.behavior.fullscreen_button = False

    html = generate_html(
        board, connector_types,
        theme=theme,
        image_data_uri=image_data_uri or None,
    )
    return json.dumps({
        "html": html,
        "warnings": _local_dir_warnings(board) + theme.warnings,
    })
