"""Best-effort reconstruction of pages from before the source metadata."""
from __future__ import annotations

import html
import re
from pathlib import Path
from xml.etree import ElementTree as ET

from .config import Board, Connector, ConnectorType, Pin, Setting, load_connector_type, load_theme
from .renderer import _render_theme_css, render_connector_svg
from .symbols import SYMBOLS, icon_svg

_PACKAGE = Path(__file__).parent


def _fragment(markup: str) -> ET.Element:
    # The renderer emits plain elements. Reject declarations and entities.
    if "<!" in markup or "<?" in markup:
        raise ValueError("Unexpected declaration in a connector drawing.")
    try:
        return ET.fromstring(markup)
    except ET.ParseError:
        raise ValueError("Could not read a connector drawing or jumper list.") from None


def _settings(markup: str, svg: ET.Element) -> list[Setting]:
    # The tooltip groups choices for display. Use their original indexes to
    # restore interleaved groups and join them with the caps in the drawing.
    pairs = {}
    for cap in svg.findall("{*}g[@data-setting]"):
        pins = [int(n) for n in cap.attrib["data-pins"].split()]
        if len(pins) % 2:
            raise ValueError("Incomplete jumper pin pair.")
        pairs[int(cap.attrib["data-setting"])] = list(zip(pins[::2], pins[1::2]))
    choices = {}
    for row in _fragment(markup).findall("div[@data-def]"):
        group = row.findtext("span", "")
        desc = {int(d.attrib["data-s"]): d.text for d in row.findall(".//div[@data-s]")}
        for button in row.iter("button"):
            i = int(button.attrib["data-s"])
            choices[i] = Setting(button.text, pairs.pop(i, []), "def" in button.get("class", "").split(),
                                 group, desc.get(i, ""))
    if pairs or not choices or sorted(choices) != list(range(len(choices))):
        raise ValueError("Incomplete jumper settings.")
    return [choices[i] for i in range(len(choices))]


def _symbol(markup: str) -> str:
    inner = markup.removeprefix('<span class="tt-sym">').removesuffix("</span>")
    if inner.startswith("<svg"):
        return next((key for key in SYMBOLS if icon_svg(key) == inner), "")
    return html.unescape(inner)


def _wire_side(wire: ET.Element, angle: int) -> str:
    """Undo the body's rotation to read a wire's row from its exit side."""
    a = wire.attrib
    dx, dy = float(a["x2"]) - float(a["x1"]), float(a["y2"]) - float(a["y1"])
    side = (1 if dx < 0 else 3) if dx else (2 if dy < 0 else 0)
    return ("bottom", "left", "top", "right")[(side - angle // 90) % 4]


def _drawing(c: Connector, record: dict, catalog: dict[str, ConnectorType], warnings: list[str]) -> None:
    markup = record["svg"]
    if not markup:
        c.type = record.get("type", "none")
        c.orientation = record.get("orientation", 0)
        return
    svg = _fragment(markup)
    body = svg.find("{*}g")
    transform = body.attrib["transform"]
    rotation = re.search(r"rotate\((\d+)\)", transform)
    c.orientation = record.get("orientation", int(rotation[1]) if rotation else 0)
    # Only the top-level lines and labels are pins. Screws and jumper caps
    # have their own lines nested inside groups.
    wires = svg.findall("{*}line")
    labels = svg.findall("{*}text")
    if len(wires) != len(labels):
        raise ValueError(f"Incomplete pin labels for {c.id!r}.")
    c.pins = [Pin(label.text or "", wire.attrib["stroke"]) for label, wire in zip(labels, wires)]
    if record.get("jumpers"):
        c.settings = _settings(record["jumpers"], svg)

    # pinout-gen stored the display name separately, before PinConnect
    # combined it with the pin count for the tooltip.
    name = record.get("typeName") or record.get("meta", "").rsplit(" · ", 1)[0]
    candidates = [record["type"]] if "type" in record else [
        slug for slug, ct in catalog.items() if ct.name == name
    ]
    if not candidates or candidates[0] not in catalog:
        c.type = record.get("type", name or "unknown")
        warnings.append(f"{c.id}: check the custom type {c.type!r} and pin rows.")
        return

    # Single- and dual-row Micro-Fit share a display name. The final
    # translation centers the unrotated body, giving us half its height
    # even on older pages where wire lengths and other details differ.
    c.type = candidates[0]
    if len(candidates) > 1:
        offset = re.search(r"translate\(-[\d.]+,-([\d.]+)\)$", transform)
        if offset:
            height = 2 * float(offset[1])
            c.type = min(candidates, key=lambda slug: abs(catalog[slug].geometry.height - height))

    ct = catalog[c.type]
    geo = ct.geometry
    sides = [geo.pinout_side, geo.row2_pinout_side, geo.row3_pinout_side][:geo.rows]
    for pin, wire in zip(c.pins, wires):
        side = _wire_side(wire, c.orientation)
        pin.row = sides.index(side) + 1 if side in sides else 1
    for style in ("staggered", "flat", "staircase"):
        c.label_style = style
        try:
            if render_connector_svg(c, ct) == markup:
                return
        except (ValueError, IndexError):
            break
    c.label_style = "staggered"
    warnings.append(f"{c.id}: check the connector type, pin rows and label spacing.")


def _number(text: str) -> int | float:
    value = float(text)
    return int(value) if value.is_integer() else value


def reconstruct(page: str, photo: dict, hotspots: dict, records: dict | None, warnings: list[str]) -> Board:
    if not isinstance(records, dict) or records.keys() != hotspots.keys():
        raise ValueError("No complete set of PinConnect connector records and hotspots found.")
    warnings.append("Older pinout reconstructed from its drawings. Verify the theme, connector types, "
                    "pin rows, jumper settings, symbols and label styles before using it.")
    image = photo["src"]
    if image[:5].lower() == "data:":
        image = "board"
    board = Board(photo["alt"], image, _number(photo["width"]), _number(photo["height"]), "./connectors")
    # Only read our bundled files. Names and paths in the page are untrusted.
    for path in (_PACKAGE / "themes").glob("*.toml"):
        if _render_theme_css(load_theme(path.stem, Path(__file__))) in page:
            board.theme = path.stem
            break
    else:
        warnings.append("Unrecognized theme. Using the default theme.")
    catalog = {p.stem: load_connector_type(p) for p in (_PACKAGE / "connectors").glob("*.toml")}
    for cid, rect in hotspots.items():
        record = records[cid]
        x, y = _number(rect["x"]), _number(rect["y"])
        c = Connector(cid, record["name"], "", [], x, y, x + _number(rect["width"]),
                      y + _number(rect["height"]), description=record.get("description", ""),
                      symbol=_symbol(record.get("symbol", "")))
        _drawing(c, record, catalog, warnings)
        board.connectors.append(c)
    return board
