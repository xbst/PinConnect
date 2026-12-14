"""Config parsing for board pinout and connector type definitions."""
from __future__ import annotations

import base64
import json
import re
import sys
from dataclasses import dataclass, field, fields
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib  # type: ignore[no-redef]


# ── Connector type (geometry definition) ─────────────────────────────

@dataclass
class ConnectorGeometry:
    pin_pitch: float = 10.0
    padding_left: float = 10.0
    padding_right: float = 10.0
    height: float = 23.0
    wall: float = 2.6          # wall thickness
    pin_cy: float = 13.5       # pin center Y from top at 0°
    pin_radius: float = 3.0
    pinout_side: str = "bottom"
    line_length: float = 20.0
    rows: int = 1
    row2_pin_cy: float = 0.0
    row2_pinout_side: str = "top"
    row2_line_length: float = 20.0
    row2_padding_left: float = -1.0
    row2_pin_pitch_y: float = 0.0
    row2_pin_radius: float = -1.0
    # Third row (``rows = 3``): always a vertical column of pins, like the
    # vertical form of row 2.  ``row3_pin_cy`` is the *first* (top) pin's center
    # offset from the top edge; the rest follow every ``row3_pin_pitch_y``.
    # ``row3_padding_left`` puts the column over one of the body's pin positions;
    # negative means the last one.
    row3_padding_left: float = -1.0
    row3_pin_cy: float = 0.0
    row3_pin_pitch_y: float = 10.0
    row3_pin_radius: float = -1.0
    row3_pinout_side: str = "right"
    row3_line_length: float = 20.0
    cavity_size: float = 0.0
    mating_pin_scale: float = 1.0
    flare_max_pins: int = 0    # pin count at/below which the housing flares wider
    flare_width: float = 0.0   # extra body width per side while flared

    def flare_for(self, n_pins: int) -> float:
        """Extra half-width a low-pin-count housing carries.

        Some families keep the same edge-to-first-pin distance at every size but
        widen the moulding below a few ways, because the latch needs more room
        than the pin field gives it.  The widened body is the outer box, so the
        flare has to move the pin centres along with the width.
        """
        if self.flare_max_pins > 0 and n_pins <= self.flare_max_pins:
            return self.flare_width
        return 0.0

    def connector_width(self, n_pins: int) -> float:
        flare = 2 * self.flare_for(n_pins)
        if n_pins < 1:
            return self.padding_left + self.padding_right + flare
        return self.padding_left + (n_pins - 1) * self.pin_pitch + self.padding_right + flare

    def pin_centers_x(self, n_pins: int) -> list[float]:
        left = self.padding_left + self.flare_for(n_pins)
        return [left + i * self.pin_pitch for i in range(n_pins)]

    def row3_x(self, n_per_row: int) -> float:
        """x of the third row's column of pins.

        The column always stands over the body, so a ``row3_padding_left`` past
        either end snaps to the nearest end pin position rather than leaving the
        column's pins outside the body they belong to.
        """
        xs = self.pin_centers_x(n_per_row)
        if not xs:
            return self.padding_left
        if self.row3_padding_left < 0:
            return xs[-1]
        return min(max(self.row3_padding_left, xs[0]), xs[-1])


@dataclass
class ConnectorType:
    name: str
    style: str
    geometry: ConnectorGeometry
    # Pins a new connector of this type starts with (the designer's "New
    # Connector"); empty means a single unnamed pin.
    default_pins: list[Pin] = field(default_factory=list)
    # Where the designer's Type menu lists this type: the group it sits in and
    # its entry there. Empty means "Other" and ``name``. Neither reaches the
    # generated page, whose type line shows ``name``.
    category: str = ""
    menu_name: str = ""


# ── Board config ─────────────────────────────────────────────────────

@dataclass
class Pin:
    name: str
    color: str = "#888888"
    row: int = 1


@dataclass
class Setting:
    """One way of fitting a header's jumpers, e.g. "5V" = a cap on pins 1-4.

    ``jumpers`` holds 1-based pin numbers (positions in the connector's pin
    list), one pair per cap; an empty list is the "no jumper" setting.  Settings
    sharing a ``group`` are alternatives to each other, and each group is chosen
    on its own.
    """
    label: str
    jumpers: list[tuple[int, int]] = field(default_factory=list)
    default: bool = False
    group: str = ""
    description: str = ""


@dataclass
class Connector:
    id: str
    name: str
    type: str
    pins: list[Pin]
    x1: int = 0
    y1: int = 0
    x2: int = 0
    y2: int = 0
    orientation: int = 0
    description: str = ""
    label_style: str = "staggered"
    symbol: str = ""
    settings: list[Setting] = field(default_factory=list)

    def setting_groups(self) -> dict[str, list[int]]:
        """Setting indexes by group, groups in order of first appearance."""
        groups: dict[str, list[int]] = {}
        for i, s in enumerate(self.settings):
            groups.setdefault(s.group, []).append(i)
        return groups

    def shown_settings(self) -> set[int]:
        """The setting each group starts on: its default, else its first."""
        return {
            next((i for i in idxs if self.settings[i].default), idxs[0])
            for idxs in self.setting_groups().values()
        }


@dataclass
class Board:
    title: str
    image: str
    width: int
    height: int
    connector_dir: str
    theme: str = "default"
    theme_dir: str = "./themes"
    connectors: list[Connector] = field(default_factory=list)


def board_toml(board: Board) -> str:
    """Write the editable board fields, without publishing comments or unrelated TOML."""
    lines: list[str] = []

    def table(header, obj, indent=""):
        if lines:
            lines.append("")
        lines.append(indent + header)
        for f in fields(obj):
            value = getattr(obj, f.name)
            if f.name in ("connectors", "pins", "settings"):
                continue  # Separate arrays of tables below.
            if f.name == "jumpers":
                value = [f"{a}-{b}" for a, b in value]
            if value == f.default and f.name not in ("x1", "y1", "x2", "y2"):
                continue
            # JSON strings, booleans, numbers and lists of strings are valid
            # TOML too, except for DEL. Keep each value on one editor line.
            text = json.dumps(value, ensure_ascii=False, allow_nan=False)
            text = (text.replace("\x7f", "\\u007f")
                    .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
            lines.append(f"{indent}{f.name} = {text}")

    table("[board]", board)
    for c in board.connectors:
        table("[[connector]]", c)
        for pin in c.pins:
            table("[[connector.pin]]", pin, "  ")
        for setting in c.settings:
            table("[[connector.setting]]", setting, "  ")
    return "\n".join(lines) + "\n"


# ── Loading ──────────────────────────────────────────────────────────

def _require(table: dict, key: str, ctx: str):
    """Fetch a required key, raising a clear ValueError (not a bare KeyError)
    naming the missing field and where it belongs. The board TOML is meant to
    be hand-editable, so a missing key must read as a message, not a traceback.
    """
    try:
        return table[key]
    except (KeyError, TypeError):
        raise ValueError(f"{ctx}: missing required key '{key}'") from None


# Enum-like fields: an unlisted value used to silently change the drawing
# (label_style/style fell through to a default) or crash deep in rendering
# (pinout_side -> sides.index ValueError). Validate them at load time instead.
_LABEL_STYLES = frozenset({"staggered", "staircase", "flat"})
_BODY_STYLES = frozenset({
    "box", "latch", "grid", "header-male", "screw-terminal", "barrier", "button", "xt30",
    "sherlock", "slide-switch", "stepstick",
    # "none" draws nothing at all: the connector is only a labeled hotspot on
    # the board, for marking things that have no pinout to show.
    "none",
})
_PINOUT_SIDES = frozenset({"bottom", "left", "top", "right"})


def load_board(path: Path) -> Board:
    return parse_board(path.read_bytes().decode("utf-8"), path.name)


def parse_board(text: str, filename: str = "board.toml") -> Board:
    """Read a board without resolving any of its file references."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"invalid TOML in {filename}: {e}") from None

    if "board" not in raw:
        raise ValueError(f"{filename}: missing required [board] table")
    b = raw["board"]

    width = _require(b, "width", "[board]")
    height = _require(b, "height", "[board]")
    image = _require(b, "image", "[board]")
    for dim, val in (("width", width), ("height", height)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
            raise ValueError(
                f"[board]: {dim} must be a positive number (got {val!r}); "
                f"set width/height to the board image's pixel dimensions"
            )
    if not image:
        raise ValueError("[board]: 'image' must name the board image the pinout overlays")

    board = Board(
        title=b.get("title", "Pinout"),
        image=image, width=width, height=height,
        connector_dir=b.get("connector_dir", "./connectors"),
        theme=b.get("theme", "default"),
        theme_dir=b.get("theme_dir", "./themes"),
    )

    connectors_raw = raw.get("connector", [])
    if isinstance(connectors_raw, dict):
        # A single `[connector]` table instead of `[[connector]]` (array of
        # tables) is a classic TOML slip; tomllib parses it as a dict.
        raise ValueError(
            "connectors must be written as '[[connector]]' (an array of tables), not '[connector]'"
        )

    seen_ids: set[str] = set()
    for i, c in enumerate(connectors_raw):
        cid = _require(c, "id", f"[[connector]] #{i + 1}")
        # Ids key the connector data, the hotspot rects, and the sidebar entries
        # in the generated page; a duplicate would silently overwrite one
        # connector's pinout and mis-target hover/click. Reject it up front.
        if cid in seen_ids:
            raise ValueError(
                f"duplicate connector id '{cid}': every [[connector]] must have a unique id"
            )
        seen_ids.add(cid)
        ctx = f"connector '{cid}'"
        pins = [
            Pin(name=_require(p, "name", f"{ctx} pin #{j + 1}"),
                color=p.get("color", "#888888"), row=p.get("row", 1))
            for j, p in enumerate(c.get("pin", []))
        ]
        orientation = c.get("orientation", 0)
        if isinstance(orientation, bool) or not isinstance(orientation, (int, float)) \
                or orientation % 90 != 0:
            raise ValueError(f"{ctx}: orientation must be a multiple of 90 (got {orientation!r})")
        label_style = c.get("label_style", "staggered")
        if label_style not in _LABEL_STYLES:
            raise ValueError(
                f"{ctx}: label_style must be one of {sorted(_LABEL_STYLES)} (got {label_style!r})"
            )
        board.connectors.append(Connector(
            id=cid,
            name=_require(c, "name", ctx), type=_require(c, "type", ctx), pins=pins,
            x1=_require(c, "x1", ctx), y1=_require(c, "y1", ctx),
            x2=_require(c, "x2", ctx), y2=_require(c, "y2", ctx),
            orientation=orientation,
            description=c.get("description", ""),
            label_style=label_style,
            symbol=c.get("symbol", ""),
            settings=parse_settings(c.get("setting", []), ctx, len(pins)),
        ))
    return board


_SETTING_KEYS = frozenset({"label", "jumpers", "default", "group", "description"})
_JUMPER_RE = re.compile(r"^\s*([0-9]+)\s*-\s*([0-9]+)\s*$")


def setting_name(label: str, group: str = "") -> str:
    """A setting as error messages name it.  Labels are unique only within a
    group, so "On" alone could be any of several; the group says which."""
    return f"'{label}' (group '{group}')" if group else f"'{label}'"


def parse_settings(raw: object, ctx: str, n_pins: int) -> list[Setting]:
    """Parse and check a connector's ``[[connector.setting]]`` tables.

    Unknown keys are rejected rather than ignored: a misspelled ``jumpers``
    would otherwise load as a setting with no jumper at all, and the pinout
    would show a header as open that should be bridged.
    """
    if isinstance(raw, dict):
        raise ValueError(
            f"{ctx}: settings must be written as '[[connector.setting]]' "
            "(an array of tables), not '[connector.setting]'"
        )
    if not isinstance(raw, list):
        raise ValueError(f"{ctx}: 'setting' must be a list of [[connector.setting]] tables")

    settings: list[Setting] = []
    for i, s in enumerate(raw):
        where = f"{ctx} setting #{i + 1}"
        if not isinstance(s, dict):
            raise ValueError(f"{where} must be a table")
        unknown = sorted(set(s) - _SETTING_KEYS)
        if unknown:
            raise ValueError(
                f"{where}: unknown key(s): {', '.join(unknown)} "
                f"(valid: {', '.join(sorted(_SETTING_KEYS))})"
            )
        if "label" not in s:
            raise ValueError(f"{where}: missing required key 'label' (a nonempty string)")
        label = s["label"]
        if not isinstance(label, str) or not label.strip():
            raise ValueError(f"{where}: label must be a nonempty string (got {label!r})")
        for key in ("group", "description"):
            if not isinstance(s.get(key, ""), str):
                raise ValueError(f"{ctx} setting '{label}': {key} must be a string (got {s[key]!r})")
        where = f"{ctx} setting {setting_name(label, s.get('group', ''))}"
        default = s.get("default", False)
        if not isinstance(default, bool):
            raise ValueError(f"{where}: default must be true or false (got {default!r})")

        raw_jumpers = s.get("jumpers", [])
        if not isinstance(raw_jumpers, list):
            raise ValueError(
                f"{where}: jumpers must be a list like [\"1-2\"] (got {raw_jumpers!r})"
            )
        jumpers: list[tuple[int, int]] = []
        used: set[int] = set()
        for j in raw_jumpers:
            m = _JUMPER_RE.match(j) if isinstance(j, str) else None
            if not m:
                raise ValueError(
                    f"{where}: jumper {j!r} must be two pin numbers joined by a hyphen, like \"1-2\""
                )
            a, b = int(m.group(1)), int(m.group(2))
            if a == b:
                raise ValueError(f"{where}: jumper '{j}' joins pin {a} to itself")
            for p in (a, b):
                if not 1 <= p <= n_pins:
                    raise ValueError(
                        f"{where}: jumper '{j}' names pin {p}, but the connector has "
                        f"{n_pins} pin{'s' if n_pins != 1 else ''} (pins are numbered "
                        "from 1 in the order they are listed)"
                    )
                if p in used:
                    raise ValueError(
                        f"{where}: pin {p} carries two jumpers; a pin holds only one cap"
                    )
                used.add(p)
            jumpers.append((a, b))
        settings.append(Setting(label=label, jumpers=jumpers, default=default,
                                group=s.get("group", ""), description=s.get("description", "")))

    # Checks across settings, one group at a time.
    groups: dict[str, list[Setting]] = {}
    for s in settings:
        groups.setdefault(s.group, []).append(s)
    for group, members in groups.items():
        in_group = f" in group '{group}'" if group else ""
        labels = [s.label for s in members]
        dupes = sorted({x for x in labels if labels.count(x) > 1})
        if dupes:
            raise ValueError(f"{ctx}: two settings{in_group} are labeled '{dupes[0]}'")
        defaults = [s.label for s in members if s.default]
        if len(defaults) > 1:
            raise ValueError(
                f"{ctx}: settings '{defaults[0]}' and '{defaults[1]}'{in_group} are both "
                "marked default; a group has at most one"
            )
    # The pinout opens with every group on its default (or first) setting, all
    # drawn at once, so those have to fit on the header together.
    owner: dict[int, str] = {}
    for members in groups.values():
        start = next((s for s in members if s.default), members[0])
        name = setting_name(start.label, start.group)
        for p in {p for pair in start.jumpers for p in pair}:
            if p in owner:
                raise ValueError(
                    f"{ctx}: settings {owner[p]} and {name} are shown together "
                    f"when the pinout opens, and both put a jumper on pin {p}"
                )
            owner[p] = name
    return settings


def _load_default_pins(raw: object, fname: str, rows: int) -> list[Pin]:
    """Parse `default_pins`: a list of {name, color?, row?} tables, as in a board."""
    ctx = f"{fname}: [connector] default_pins"
    if not isinstance(raw, list):
        raise ValueError(f"{ctx} must be a list of pin tables like {{ name = \"GND\", row = 1 }}")
    pins = []
    for i, p in enumerate(raw):
        if not isinstance(p, dict) or not isinstance(p.get("name"), str):
            raise ValueError(f"{ctx} #{i + 1} must be a table with a 'name'")
        # Same stance as [geometry]: a typo fails here instead of being dropped.
        unknown = sorted(set(p) - {"name", "color", "row"})
        if unknown:
            raise ValueError(f"{ctx} #{i + 1}: unknown key(s): {', '.join(unknown)}")
        if not isinstance(p.get("color", ""), str):
            raise ValueError(f"{ctx} #{i + 1}: color must be a string like \"#2C3E50\" (got {p['color']!r})")
        row = p.get("row", 1)
        if isinstance(row, bool) or not isinstance(row, int) or not 1 <= row <= max(rows, 1):
            raise ValueError(f"{ctx} #{i + 1}: row must be 1 to {max(rows, 1)} (got {row!r})")
        pins.append(Pin(name=p["name"], color=p.get("color", "#888888"), row=row))
    return pins


def _check_stepstick_tower(geo: ConnectorGeometry, fname: str) -> None:
    """The two-pin tower must fit between the headers, or the outline folds over itself."""
    if geo.rows < 3:
        return
    upper_cy, lower_cy = sorted((geo.pin_cy, geo.row2_pin_cy))
    upper_bottom = 2 * upper_cy                    # headers are flush with the body's edges
    lower_top = 2 * lower_cy - geo.height
    pitch = geo.row3_pin_pitch_y
    first, last = geo.row3_pin_cy, geo.row3_pin_cy + pitch
    if pitch <= 0 or first - pitch / 2 <= upper_bottom or last >= lower_top:
        raise ValueError(
            f"{fname}: [geometry] the stepstick tower (row3_pin_cy {first:g}, "
            f"row3_pin_pitch_y {pitch:g}) must fit between the headers, from y {upper_bottom:g} "
            f"to y {lower_top:g}"
        )


def load_connector_type(path: Path) -> ConnectorType:
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"invalid TOML in {path.name}: {e}") from None

    if "connector" not in raw:
        raise ValueError(f"{path.name}: missing required [connector] table")
    info = raw["connector"]
    geo_raw = raw.get("geometry", {})

    # A misspelled geometry key used to be silently dropped, so the field kept
    # its default and the connector drew wrong with no warning. Reject unknown
    # keys, and coerce each value to its field's type so a wrong-typed value is
    # a clear error here rather than a deep TypeError during rendering.
    fields = ConnectorGeometry.__dataclass_fields__
    unknown = sorted(k for k in geo_raw if k not in fields)
    if unknown:
        raise ValueError(f"{path.name}: unknown [geometry] key(s): {', '.join(unknown)}")
    geo_kwargs = {}
    for k, v in geo_raw.items():
        target = type(fields[k].default)
        try:
            geo_kwargs[k] = target(v)
        except (TypeError, ValueError):
            raise ValueError(
                f"{path.name}: [geometry] '{k}' must be {target.__name__}, got {v!r}"
            ) from None

    style = info.get("style", "box")
    if style not in _BODY_STYLES:
        raise ValueError(
            f"{path.name}: unknown connector style {style!r}; valid: {sorted(_BODY_STYLES)}"
        )
    for side_key in ("pinout_side", "row2_pinout_side", "row3_pinout_side"):
        if side_key in geo_kwargs and geo_kwargs[side_key] not in _PINOUT_SIDES:
            raise ValueError(
                f"{path.name}: [geometry] {side_key} must be one of "
                f"{sorted(_PINOUT_SIDES)} (got {geo_kwargs[side_key]!r})"
            )

    default_pins = _load_default_pins(info.get("default_pins", []), path.name,
                                      geo_kwargs.get("rows", 1))
    geometry = ConnectorGeometry(**geo_kwargs)
    if style == "stepstick":
        _check_stepstick_tower(geometry, path.name)

    menu = {}
    for key in ("category", "menu_name"):
        value = info.get(key, "")
        if not isinstance(value, str):
            raise ValueError(f"{path.name}: [connector] '{key}' must be a string, got {value!r}")
        menu[key] = value.strip()

    return ConnectorType(
        name=_require(info, "name", f"{path.name} [connector]"),
        style=style,
        geometry=geometry,
        default_pins=default_pins,
        **menu,
    )


_BUNDLED_CONNECTORS = Path(__file__).parent / "connectors"


def load_all_connector_types(board: Board, board_path: Path) -> dict[str, ConnectorType]:
    connector_dir = (board_path.parent / board.connector_dir).resolve()
    types: dict[str, ConnectorType] = {}
    for type_name in {c.type for c in board.connectors}:
        toml_path = connector_dir / f"{type_name}.toml"
        if not toml_path.exists():
            toml_path = _BUNDLED_CONNECTORS / f"{type_name}.toml"
        if not toml_path.exists():
            raise FileNotFoundError(f"Connector type '{type_name}' not found at {connector_dir} or {_BUNDLED_CONNECTORS}")
        types[type_name] = load_connector_type(toml_path)
    return types


# ── Theme ────────────────────────────────────────────────────────────

# Built-in default palette: the colours PinConnect used before theming.
# A theme TOML overrides only the tokens it names; unnamed tokens fall back
# here, so a board with no theme (or a minimal one) renders unchanged.
_DEFAULT_COLORS_LIGHT: dict[str, str] = {
    "bg": "#ffffff", "text": "#1a1a1a",
    "tip-bg": "#ffffff", "tip-border": "#d0d0d0", "tip-shadow": "rgba(0,0,0,.12)",
    "hs-hover": "rgba(59,130,246,.13)", "hs-stroke": "rgba(59,130,246,.5)",
    "hs-active": "rgba(59,130,246,.22)",
    "hint-bg": "rgba(30,30,30,.75)", "hint-text": "#fff",
    "divider": "#e5e5e5",
    "conn-body": "#e8e8e0", "conn-cavity": "#d0d0c8", "conn-stroke": "#555",
    "line-color": "#777", "label-color": "#333",
    "desc-color": "#555", "type-color": "#888",
    "scroll-thumb": "rgba(0,0,0,.22)", "scroll-track": "transparent",
    "jumper": "#2f6fdf", "jumper-stroke": "#163f8f",
}
_DEFAULT_COLORS_DARK: dict[str, str] = {
    "bg": "#131313", "text": "#e0e0e0",
    "tip-bg": "#1e1e1e", "tip-border": "#3a3a3a", "tip-shadow": "rgba(0,0,0,.4)",
    "hs-hover": "rgba(96,165,250,.15)", "hs-stroke": "rgba(96,165,250,.5)",
    "hs-active": "rgba(96,165,250,.25)",
    "hint-bg": "rgba(240,240,240,.85)", "hint-text": "#131313",
    "divider": "#333",
    "conn-body": "#3a3a35", "conn-cavity": "#2e2e28", "conn-stroke": "#aaa",
    "line-color": "#888", "label-color": "#ddd",
    "desc-color": "#aaa", "type-color": "#888",
    "scroll-thumb": "rgba(255,255,255,.20)", "scroll-track": "transparent",
    "jumper": "#3b7cf0", "jumper-stroke": "#9cc0ff",
}


# ── Theme colors ─────────────────────────────────────────────────────

# The CSS named colors, plus the keywords a color token may legitimately hold.
# Used only to tell a real color from a typo: a value that matches nothing here
# and is not a hex or a function gets a warning, not an error.
_CSS_COLOR_KEYWORDS: frozenset[str] = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond
blue blueviolet brown burlywood cadetblue chartreuse chocolate coral
cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray
darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid
darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey
darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue
firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod
gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon
lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue
lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue
mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen
mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin
navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod
palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum
powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon
sandybrown seagreen seashell sienna silver skyblue slateblue slategray
slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet
wheat white whitesmoke yellow yellowgreen
transparent currentcolor inherit initial unset revert
""".split())

_BARE_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]+$")
# rgb(), hsl(), oklch(), color-mix(), var(), linear-gradient() and friends.
_FUNC_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9-]*\(.*\)$", re.DOTALL)


def _check_color(token: str, value: str, scope: str, known: bool,
                 warnings: list[str]) -> str:
    """Sanity-check one ``[colors.*]`` value, returning the value to emit.

    Colors reach the stylesheet verbatim, and CSS drops a custom property that
    does not parse only where it is *used* -- so a malformed color does not
    fail, it silently turns the element it paints transparent/unstyled.  Two
    checks, both non-fatal, because unknown tokens are a documented extension
    point and the color syntax keeps growing:

    * A bare hex (``f8f8f8``) is never valid CSS in any position, so it is
      unambiguously a missing ``#``: fix it and say so.
    * Anything else that looks like no color at all is reported only for the
      built-in tokens, whose meaning we know.  A custom token may legitimately
      hold any CSS the theme's ``[extra_css]`` cares to use.
    """
    where = f"[colors.{scope}] {token}"
    if not isinstance(value, str):
        warnings.append(f"{where} = {value!r} is not a string; ignoring it.")
        return ""
    v = value.strip()
    if v.lower() in _CSS_COLOR_KEYWORDS or _FUNC_RE.match(v):
        return v
    if _BARE_HEX_RE.match(v) and len(v) in (3, 4, 6, 8):
        warnings.append(
            f"{where} = \"{v}\" is missing its '#', which makes it invalid CSS "
            f"(the element would render transparent); using \"#{v}\"."
        )
        return f"#{v}"
    if _HEX_RE.match(v):
        if len(v) - 1 in (3, 4, 6, 8):
            return v
        warnings.append(
            f"{where} = \"{v}\" is not a valid hex color "
            "(it needs 3, 4, 6 or 8 digits)."
        )
        return v
    if known:
        warnings.append(
            f"{where} = \"{v}\" is not a recognized CSS color, so the element "
            "it paints will render unstyled."
        )
    return v


def _theme_colors(raw: object, scope: str, warnings: list[str]) -> dict[str, str]:
    """Check and normalize one ``[colors.light]`` / ``[colors.dark]`` table."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for token, value in raw.items():
        known = token in _DEFAULT_COLORS_LIGHT
        checked = _check_color(str(token), value, scope, known, warnings)
        if checked:
            out[str(token)] = checked
    return out


@dataclass
class ThemeFont:
    """A font a theme uses.  ``source`` is ``google`` (loaded via a Fonts <link>),
    ``bundled`` (a font file embedded as a base64 @font-face, so output stays
    self-contained), or ``system`` (``family`` is used verbatim as a CSS stack).
    ``data_uri``/``fmt`` are filled in by :func:`_parse_font` for bundled fonts."""
    family: str = "Roboto"
    source: str = "google"
    weights: str = "400;500;600"
    data_uri: str = ""
    fmt: str = ""

    def css_family(self, generic: str = "system-ui,sans-serif") -> str:
        """The CSS ``font-family`` value: a system stack verbatim, otherwise the
        quoted family followed by a generic fallback."""
        if self.source == "system":
            return self.family
        return f"'{self.family}',{generic}"


@dataclass
class ThemeBehavior:
    """How the pinout's chrome behaves.  Defaults reproduce the original layout:
    a collapsed 240px sidebar, no narrow-screen restacking."""
    sidebar_default_open: bool = False       # start with the connector list shown
    sidebar_max_width: int = 340             # max sidebar width in px; the panel sizes to its
                                             # content up to this (and 40vw), wrapping only if longer
    sidebar_responsive_stack: bool = False   # below the breakpoint, list moves below the image
    sidebar_stack_breakpoint: int = 640      # px width at/under which stacking kicks in
    show_symbols: bool = True                # show per-connector symbols in the list & tooltip
    symbol_style_fallback: bool = False      # symbol-less connectors fall back to a style default
    font_scale: float = 1.0                  # multiplier for the list / tooltip / bottom-bar text
    symbol_size: int = 16                    # connector-symbol icon size in px
    tooltip_box_scale: float = 1.5           # tooltip drawing's long side, as a multiple of the
                                             # connector's on-screen box; 0 disables (natural size)
    tooltip_min_scale: float = 0.5           # never shrink the drawing below this fraction of its
                                             # natural size, so pin labels stay readable
    hint_autohide: float = 0.0               # seconds until the "click or tap" hint fades out, leaving
                                             # only the credit; 0 keeps it on screen
    hint_placement: str = "overlay"          # "overlay": the pill floats over the board area's bottom
                                             # edge; "below": it sits in flow under the board, never over it
    tooltip_placement: str = "auto"          # "float": beside its connector; "below": under the board;
                                             # "auto": below on narrow screens when the board leaves room;
                                             # "panel": a permanent box under the board instead of a tooltip
    tooltip_below_breakpoint: int = 768      # px width at/under which "auto" may go below the board
    tooltip_max_width: int = 420             # tooltip box max width in px (always capped by the viewport)
    tooltip_panel_min_height: int = 0        # floor for the "panel" box height; it is otherwise as tall
                                             # as the tallest connector's pinout, so it never scrolls
    fullscreen_button: bool = True           # fullscreen button beside the list toggle (falls back to
                                             # opening the page in a new tab where fullscreen is unavailable)
    default_view: str = "classic"
    view_switch_button: bool = False
    classic_pan_zoom: bool = False
    diagram_export_button: bool = False


@dataclass
class Theme:
    """A resolved theme.  Field defaults reproduce PinConnect's built-in look, so
    ``Theme()`` == no theme."""
    name: str = "Default"
    colors_light: dict[str, str] = field(default_factory=lambda: dict(_DEFAULT_COLORS_LIGHT))
    colors_dark: dict[str, str] = field(default_factory=lambda: dict(_DEFAULT_COLORS_DARK))
    font: ThemeFont = field(default_factory=ThemeFont)
    label_font: ThemeFont | None = None
    behavior: ThemeBehavior = field(default_factory=ThemeBehavior)
    extra_css: str = ""
    # Non-fatal complaints from loading, e.g. a color that will not parse as CSS.
    # The CLI prints these; the designer shows them in the Generate dialog.
    warnings: list[str] = field(default_factory=list)


_BUNDLED_THEMES = Path(__file__).parent / "themes"

_FONT_MIME = {"woff2": "font/woff2", "woff": "font/woff", "ttf": "font/ttf", "otf": "font/otf"}
_FONT_FORMAT = {"woff2": "woff2", "woff": "woff", "ttf": "truetype", "otf": "opentype"}


def _parse_font(d: dict, base_dir: Path) -> ThemeFont:
    """Build a ThemeFont from a theme's [font] (or [font.label]) table.  For a
    bundled font, read the file (relative to the theme file) and embed it as a
    base64 data URI so the generated HTML stays self-contained."""
    source = d.get("source", "google")
    if source not in ("google", "bundled", "system"):
        raise ValueError(f"font source must be google|bundled|system, got '{source}'")
    font = ThemeFont(
        family=d.get("family", "Roboto"),
        source=source,
        weights=str(d.get("weights", "400;500;600")),
    )
    if source == "bundled":
        fname = d.get("file", "")
        if not fname:
            raise ValueError(f"bundled font '{font.family}' needs a 'file' path")
        fpath = (base_dir / fname).resolve()
        if not fpath.exists():
            raise FileNotFoundError(f"font file not found: {fpath}")
        ext = fpath.suffix.lower().lstrip(".")
        mime = _FONT_MIME.get(ext, "font/woff2")
        font.fmt = _FONT_FORMAT.get(ext, "woff2")
        b64 = base64.b64encode(fpath.read_bytes()).decode("ascii")
        font.data_uri = f"data:{mime};base64,{b64}"
    return font


def load_theme(name: str, board_path: Path, theme_dir: str = "./themes") -> Theme:
    """Resolve a theme by name.

    Looks in the board-local ``theme_dir`` first, then the themes bundled with
    the package.  Tokens the file omits fall back to the built-in default
    palette, so a minimal theme only needs to state what differs.  The built-in
    ``default`` needs no file; any other unknown name is an error.
    """
    theme = Theme()
    search = [
        (board_path.parent / theme_dir).resolve() / f"{name}.toml",
        _BUNDLED_THEMES / f"{name}.toml",
    ]
    toml_path = next((p for p in search if p.exists()), None)
    if toml_path is None:
        if name and name != "default":
            raise FileNotFoundError(
                f"Theme '{name}' not found in {search[0].parent} or {_BUNDLED_THEMES}"
            )
        return theme

    with open(toml_path, "rb") as f:
        raw = tomllib.load(f)

    t = raw.get("theme", {})
    theme.name = t.get("name", name)
    colors = raw.get("colors", {}) if isinstance(raw.get("colors"), dict) else {}
    theme.colors_light.update(_theme_colors(colors.get("light"), "light", theme.warnings))
    theme.colors_dark.update(_theme_colors(colors.get("dark"), "dark", theme.warnings))
    fdict = raw.get("font", {})
    if isinstance(fdict, dict) and fdict:
        theme.font = _parse_font(fdict, toml_path.parent)
        label = fdict.get("label")
        if isinstance(label, dict):
            theme.label_font = _parse_font(label, toml_path.parent)

    bdict = raw.get("behavior", {})
    if isinstance(bdict, dict) and bdict:
        beh = theme.behavior
        beh.sidebar_default_open = bool(bdict.get("sidebar_default_open", beh.sidebar_default_open))
        beh.sidebar_max_width = int(bdict.get("sidebar_max_width", beh.sidebar_max_width))
        beh.sidebar_responsive_stack = bool(bdict.get("sidebar_responsive_stack", beh.sidebar_responsive_stack))
        beh.sidebar_stack_breakpoint = int(bdict.get("sidebar_stack_breakpoint", beh.sidebar_stack_breakpoint))
        beh.show_symbols = bool(bdict.get("show_symbols", beh.show_symbols))
        beh.symbol_style_fallback = bool(bdict.get("symbol_style_fallback", beh.symbol_style_fallback))
        beh.font_scale = float(bdict.get("font_scale", beh.font_scale))
        beh.symbol_size = int(bdict.get("symbol_size", beh.symbol_size))
        beh.tooltip_box_scale = max(0.0, float(bdict.get("tooltip_box_scale", beh.tooltip_box_scale)))
        beh.tooltip_min_scale = min(1.0, max(0.0, float(
            bdict.get("tooltip_min_scale", beh.tooltip_min_scale))))
        beh.hint_autohide = max(0.0, float(bdict.get("hint_autohide", beh.hint_autohide)))
        placement = str(bdict.get("hint_placement", beh.hint_placement))
        if placement not in ("overlay", "below"):
            raise ValueError(f"hint_placement must be overlay|below, got '{placement}'")
        beh.hint_placement = placement
        tt_place = str(bdict.get("tooltip_placement", beh.tooltip_placement))
        if tt_place not in ("auto", "float", "below", "panel"):
            raise ValueError(f"tooltip_placement must be auto|float|below|panel, got '{tt_place}'")
        beh.tooltip_placement = tt_place
        beh.tooltip_below_breakpoint = int(bdict.get("tooltip_below_breakpoint", beh.tooltip_below_breakpoint))
        beh.tooltip_max_width = int(bdict.get("tooltip_max_width", beh.tooltip_max_width))
        beh.tooltip_panel_min_height = int(bdict.get("tooltip_panel_min_height", beh.tooltip_panel_min_height))
        beh.fullscreen_button = bool(bdict.get("fullscreen_button", beh.fullscreen_button))
        beh.default_view = bdict.get("default_view", beh.default_view)
        if beh.default_view not in ("classic", "diagram"):
            raise ValueError(f"default_view must be classic|diagram, got {beh.default_view!r}")
        for key in ("view_switch_button", "classic_pan_zoom", "diagram_export_button"):
            value = bdict.get(key, getattr(beh, key))
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false, got {value!r}")
            setattr(beh, key, value)

    extra = raw.get("extra_css", {})
    if isinstance(extra, dict):
        theme.extra_css = extra.get("css", "")
    elif isinstance(extra, str):
        theme.extra_css = extra

    theme.warnings = [f"{toml_path.name}: {w}" for w in theme.warnings]
    return theme
