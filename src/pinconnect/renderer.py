"""SVG and HTML generation for interactive pinout diagrams."""
from __future__ import annotations

import base64
import html
import json
import math
from dataclasses import replace
from pathlib import Path

from .config import Board, Connector, ConnectorGeometry, ConnectorType, Pin, Theme, board_toml, setting_name
from .symbols import render_symbol

SCALE = 3.0


def _rotate_cw(dx: float, dy: float, deg: int) -> tuple[float, float]:
    """Rotate offset (dx,dy) clockwise in screen space (SVG y-down)."""
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return dx * c - dy * s, dx * s + dy * c


# ── Body path generators (all draw at 0° orientation) ────────────────

def _body_path_latch(geo: ConnectorGeometry, n_per_row: int) -> str:
    W = geo.connector_width(n_per_row)
    H = geo.height
    wall = geo.wall
    if n_per_row < 2:
        return f"M 0,0 L {W:.1f},0 L {W:.1f},{H:.1f} L 0,{H:.1f} Z"
    pxs = geo.pin_centers_x(n_per_row)
    fp, lp = pxs[0], pxs[-1]
    ns1 = max(0, fp - 2); ne1 = min(W, fp + 4)
    ns2 = max(ne1, lp - 4); ne2 = min(W, lp + 2)
    hy = H - wall
    if ns2 <= ne1 + wall:
        return (
            f"M 0,0 L {W:.1f},0 L {W:.1f},{H:.1f} "
            f"L {ne2:.1f},{H:.1f} L {ne2:.1f},{hy:.1f} "
            f"L {ns1:.1f},{hy:.1f} L {ns1:.1f},{H:.1f} "
            f"L 0,{H:.1f} Z"
        )
    return (
        f"M 0,0 L {W:.1f},0 L {W:.1f},{H:.1f} "
        f"L {ne2:.1f},{H:.1f} L {ne2:.1f},{hy:.1f} "
        f"L {ns2:.1f},{hy:.1f} L {ns2:.1f},{H:.1f} "
        f"L {ne1:.1f},{H:.1f} L {ne1:.1f},{hy:.1f} "
        f"L {ns1:.1f},{hy:.1f} L {ns1:.1f},{H:.1f} "
        f"L 0,{H:.1f} Z"
    )


def _body_path_box(geo: ConnectorGeometry, n_per_row: int) -> str:
    W = geo.connector_width(n_per_row)
    H = geo.height
    r = min(2.0, geo.wall)
    return (
        f"M {r:.1f},0 L {W-r:.1f},0 A {r:.1f},{r:.1f} 0 0 1 {W:.1f},{r:.1f} "
        f"L {W:.1f},{H-r:.1f} A {r:.1f},{r:.1f} 0 0 1 {W-r:.1f},{H:.1f} "
        f"L {r:.1f},{H:.1f} A {r:.1f},{r:.1f} 0 0 1 0,{H-r:.1f} "
        f"L 0,{r:.1f} A {r:.1f},{r:.1f} 0 0 1 {r:.1f},0 Z"
    )


def _body_path_grid(geo: ConnectorGeometry, n_per_row: int) -> str:
    W = geo.connector_width(n_per_row)
    H = geo.height
    cx = W / 2
    key_h = 4.0; key_hw = 4.2
    kx1 = max(0, cx - key_hw); kx2 = min(W, cx + key_hw)
    mb_top = key_h; mb_bot = H - 2.0
    nw = 3.2; ng = 1.6
    n1x1 = max(0, cx-ng-nw); n1x2 = cx-ng
    n2x1 = cx+ng; n2x2 = min(W, cx+ng+nw)
    return (
        f"M 0,{mb_top:.1f} "
        f"L {kx1:.1f},{mb_top:.1f} L {kx1:.1f},0 "
        f"L {kx2:.1f},0 L {kx2:.1f},{mb_top:.1f} "
        f"L {W:.1f},{mb_top:.1f} L {W:.1f},{mb_bot:.1f} "
        f"L {n2x2:.1f},{mb_bot:.1f} L {n2x2:.1f},{H:.1f} "
        f"L {n2x1:.1f},{H:.1f} L {n2x1:.1f},{mb_bot:.1f} "
        f"L {n1x2:.1f},{mb_bot:.1f} L {n1x2:.1f},{H:.1f} "
        f"L {n1x1:.1f},{H:.1f} L {n1x1:.1f},{mb_bot:.1f} "
        f"L 0,{mb_bot:.1f} Z"
    )


def _body_path_button(geo: ConnectorGeometry, n_per_row: int) -> str:
    W = geo.connector_width(n_per_row)
    H = geo.height
    r = min(1.0, min(W, H) * 0.08)
    return (
        f"M {r:.1f},0 L {W-r:.1f},0 A {r:.1f},{r:.1f} 0 0 1 {W:.1f},{r:.1f} "
        f"L {W:.1f},{H-r:.1f} A {r:.1f},{r:.1f} 0 0 1 {W-r:.1f},{H:.1f} "
        f"L {r:.1f},{H:.1f} A {r:.1f},{r:.1f} 0 0 1 0,{H-r:.1f} "
        f"L 0,{r:.1f} A {r:.1f},{r:.1f} 0 0 1 {r:.1f},0 Z"
    )


def _body_path_header_male(geo: ConnectorGeometry, n_per_row: int) -> str:
    """Male header housing with pitch-scaled chamfers and keyed joints."""
    W, H = geo.connector_width(n_per_row), geo.height
    chamfer = min(geo.pin_pitch * 0.10, W / 4, H / 4)
    notch = min(geo.pin_pitch * 0.20, H / 3)
    notch_half_width = geo.pin_pitch * 0.10
    points: list[tuple[float, float]] = [(0, chamfer), (chamfer, 0)]
    for slot in range(1, n_per_row):
        x = geo.padding_left + (slot - 0.5) * geo.pin_pitch
        points.extend([(x - notch_half_width, 0), (x, notch), (x + notch_half_width, 0)])
    points.extend([(W - chamfer, 0), (W, chamfer), (W, H - chamfer), (W - chamfer, H)])
    for slot in range(n_per_row - 1, 0, -1):
        x = geo.padding_left + (slot - 0.5) * geo.pin_pitch
        points.extend([(x + notch_half_width, H), (x, H - notch), (x - notch_half_width, H)])
    points.extend([(chamfer, H), (0, H - chamfer)])
    d = f"M {points[0][0]:.1f},{points[0][1]:.1f}"
    for x, y in points[1:]:
        d += f" L {x:.1f},{y:.1f}"
    return d + " Z"


def _header_male_cavities(geo: ConnectorGeometry, n_per_row: int) -> str:
    """One square post cross-section per position, on every row the type has."""
    cavity = geo.cavity_size if geo.cavity_size > 0 else min(geo.pin_pitch * 0.25, geo.height * 0.25)
    half = cavity / 2
    fill = 'fill="var(--conn-cavity,#d0d0c8)"'
    stk = 'stroke="var(--conn-stroke,#555)" stroke-width="0.7"'
    row_cys = [geo.pin_cy]
    if geo.rows >= 2:
        row_cys.append(geo.row2_pin_cy)
    return '\n'.join(
        f'<rect x="{px - half:.1f}" y="{rcy - half:.1f}" '
        f'width="{cavity:.1f}" height="{cavity:.1f}" {fill} {stk}/>'
        for px in geo.pin_centers_x(n_per_row)
        for rcy in row_cys
    )


def _poly_d(points: list[tuple[float, float]]) -> str:
    d = f"M {points[0][0]:.1f},{points[0][1]:.1f}"
    for x, y in points[1:]:
        d += f" L {x:.1f},{y:.1f}"
    return d + " Z"


def _sherlock_outlines(
    geo: ConnectorGeometry, n_per_row: int
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Outer and wall-inset outlines of a Sherlock housing.

    Every size carries two latch ears on the bottom edge.  Housings up to
    ``flare_max_pins`` ways are too narrow to seat those ears at the pin
    field's own width, so the mating half steps in behind a pair of chamfered
    shoulders; wider ones are a plain box.  The inset outline is the moulding's
    inner wall, so it follows whichever profile the outer one took.
    """
    W, H, p = geo.connector_width(n_per_row), geo.height, geo.pin_pitch
    w = max(0.0, min(geo.wall, W / 4, H / 4))
    ear_w = min(p * 0.90, W / 2)
    ear_h = min(p * 0.40, H / 3)
    ear_y = H - ear_h
    flare = min(geo.flare_for(n_per_row), W / 4)

    if flare <= 0:
        return (
            [(0.0, 0.0), (W, 0.0), (W, H), (W - ear_w, H), (W - ear_w, ear_y),
             (ear_w, ear_y), (ear_w, H), (0.0, H)],
            [(w, w), (W - w, w), (W - w, H - w), (W - ear_w + w, H - w),
             (W - ear_w + w, ear_y - w), (ear_w - w, ear_y - w), (ear_w - w, H - w), (w, H - w)],
        )

    sh_hi = min(p * 1.20, ear_y)
    sh_lo = min(p * 1.65, ear_y)
    outer = [
        (flare, 0.0), (W - flare, 0.0), (W - flare, sh_hi), (W, sh_lo), (W, H),
        (W - ear_w, H), (W - ear_w, ear_y), (ear_w, ear_y), (ear_w, H),
        (0.0, H), (0.0, sh_lo), (flare, sh_hi),
    ]

    # The inner wall runs parallel to the shoulder chamfer, so its corners land
    # where that offset line crosses the inset side walls -- not at the outer
    # corners pushed straight inwards.
    rise = sh_lo - sh_hi
    span = math.hypot(flare, rise)
    ox, oy = flare + w * rise / span, sh_hi + w * flare / span
    y_top = oy - rise * (flare + w - ox) / flare
    y_bot = oy - rise * (w - ox) / flare
    inner = [
        (flare + w, w), (W - flare - w, w), (W - flare - w, y_top), (W - w, y_bot), (W - w, H - w),
        (W - ear_w + w, H - w), (W - ear_w + w, ear_y - w), (ear_w - w, ear_y - w), (ear_w - w, H - w),
        (w, H - w), (w, y_bot), (flare + w, y_top),
    ]
    return outer, inner


def _body_path_sherlock(geo: ConnectorGeometry, n_per_row: int) -> str:
    return _poly_d(_sherlock_outlines(geo, n_per_row)[0])


def _sherlock_cavity(geo: ConnectorGeometry, n_per_row: int) -> str:
    return (
        f'<path d="{_poly_d(_sherlock_outlines(geo, n_per_row)[1])}" '
        f'fill="var(--conn-cavity,#d0d0c8)" stroke="var(--conn-stroke,#555)" '
        f'stroke-width="0.7" stroke-linejoin="round"/>'
    )


def _body_path_screw_terminal(geo: ConnectorGeometry, n_per_row: int) -> str:
    """Compact screw-terminal housing with subtly radiused corners."""
    W, H = geo.connector_width(n_per_row), geo.height
    r = min(geo.pin_pitch * 0.06, geo.wall, W / 4, H / 4)
    return (
        f"M {r:.1f},0 L {W-r:.1f},0 A {r:.1f},{r:.1f} 0 0 1 {W:.1f},{r:.1f} "
        f"L {W:.1f},{H-r:.1f} A {r:.1f},{r:.1f} 0 0 1 {W-r:.1f},{H:.1f} "
        f"L {r:.1f},{H:.1f} A {r:.1f},{r:.1f} 0 0 1 0,{H-r:.1f} "
        f"L 0,{r:.1f} A {r:.1f},{r:.1f} 0 0 1 {r:.1f},0 Z"
    )


def _screw_terminal_cavities(geo: ConnectorGeometry, n_per_row: int) -> str:
    """Moulded sections, recessed slotted screws, and front wire entries."""
    W, H = geo.connector_width(n_per_row), geo.height
    screw_r = min((geo.cavity_size / 2 if geo.cavity_size > 0 else geo.pin_pitch * 0.40), geo.pin_pitch * 0.44)
    fill = 'fill="var(--conn-cavity,#d0d0c8)"'
    stk = 'stroke="var(--conn-stroke,#555)" stroke-width="0.7"'
    parts: list[str] = []
    edge = geo.pin_pitch * 0.06
    rail_inset = geo.pin_pitch * 0.08
    rear_depth = geo.pin_pitch * 0.64
    front_depth = geo.pin_pitch * 0.61

    # Broad rear/front moulded bands and cell dividers reproduce the modular
    # plastic housing seen from above.
    parts.append(
        f'<rect x="{edge:.1f}" y="{edge:.1f}" width="{W - 2 * edge:.1f}" '
        f'height="{rear_depth - edge:.1f}" '
        f'fill="var(--conn-stroke,#555)" fill-opacity="0.10" stroke="none"/>'
    )
    parts.append(
        f'<rect x="{edge:.1f}" y="{H - front_depth:.1f}" width="{W - 2 * edge:.1f}" '
        f'height="{front_depth - edge:.1f}" '
        f'fill="var(--conn-stroke,#555)" fill-opacity="0.08" stroke="none"/>'
    )
    parts.append(
        f'<path d="M {rail_inset:.1f},{rear_depth:.1f} L {rail_inset:.1f},{rail_inset:.1f} '
        f'L {W - rail_inset:.1f},{rail_inset:.1f} L {W - rail_inset:.1f},{rear_depth:.1f}" '
        f'fill="none" stroke="var(--conn-stroke,#555)" stroke-width="0.7" stroke-opacity="0.65"/>'
    )
    for slot in range(1, n_per_row):
        x = geo.padding_left + (slot - 0.5) * geo.pin_pitch
        parts.append(
            f'<line x1="{x:.1f}" y1="{geo.pin_pitch * 0.10:.1f}" '
            f'x2="{x:.1f}" y2="{H - geo.pin_pitch * 0.10:.1f}" '
            f'stroke="var(--conn-stroke,#555)" stroke-width="0.6" stroke-opacity="0.55"/>'
        )

    for px in geo.pin_centers_x(n_per_row):
        # Recess, metal screw head, and screwdriver slot.
        parts.append(
            f'<circle cx="{px:.1f}" cy="{geo.pin_cy:.1f}" r="{screw_r + geo.pin_pitch * 0.07:.1f}" '
            f'fill="var(--conn-body,#e8e8e0)" {stk}/>'
        )
        parts.append(f'<circle cx="{px:.1f}" cy="{geo.pin_cy:.1f}" r="{screw_r:.1f}" {fill} {stk}/>')
        parts.append(
            f'<line x1="{px - screw_r * 0.62:.1f}" y1="{geo.pin_cy:.1f}" '
            f'x2="{px + screw_r * 0.62:.1f}" y2="{geo.pin_cy:.1f}" '
            f'stroke="var(--conn-stroke,#555)" stroke-width="1.4" stroke-linecap="round"/>'
        )

        # Dark wire mouth with the metal clamp visible inside it.
        mouth_w = geo.pin_pitch * 0.55
        mouth_h = geo.pin_pitch * 0.21
        mouth_x = px - mouth_w / 2
        mouth_y = H - mouth_h
        parts.append(
            f'<rect x="{mouth_x:.1f}" y="{mouth_y:.1f}" width="{mouth_w:.1f}" height="{mouth_h:.1f}" '
            f'fill="var(--conn-stroke,#555)" stroke="var(--conn-stroke,#555)" stroke-width="0.7"/>'
        )
        clamp_w = min(geo.pin_pitch * 0.39 * geo.mating_pin_scale, mouth_w * 0.88)
        clamp_h = min(geo.pin_pitch * 0.10 * geo.mating_pin_scale, mouth_h * 0.78)
        parts.append(
            f'<rect x="{px - clamp_w / 2:.1f}" y="{mouth_y + geo.pin_pitch * 0.01:.1f}" '
            f'width="{clamp_w:.1f}" height="{clamp_h:.1f}" {fill}/>'
        )
    return '\n'.join(parts)


def _body_path_barrier(geo: ConnectorGeometry, n_per_row: int) -> str:
    """Rectangular outer frame for a barrier screw terminal strip."""
    W, H = geo.connector_width(n_per_row), geo.height
    return f"M 0,0 L {W:.1f},0 L {W:.1f},{H:.1f} L 0,{H:.1f} Z"


def _barrier_details(geo: ConnectorGeometry, n_per_row: int) -> str:
    """Metal cages, frame rails, and cross-drive screw heads."""
    W, H, p = geo.connector_width(n_per_row), geo.height, geo.pin_pitch
    screw_r = min(geo.cavity_size / 2 if geo.cavity_size > 0 else p * 0.40, p * 0.42)
    frame_fill = 'fill="var(--conn-body,#e8e8e0)"'
    metal_fill = 'fill="var(--conn-cavity,#d0d0c8)"'
    stk = 'stroke="var(--conn-stroke,#555)" stroke-width="0.7"'
    parts: list[str] = []

    rail_h, side_w = p * 0.11, p * 0.08
    parts.append(f'<rect x="0" y="0" width="{W:.1f}" height="{rail_h:.1f}" {frame_fill} {stk}/>')
    parts.append(f'<rect x="0" y="{H - rail_h:.1f}" width="{W:.1f}" height="{rail_h:.1f}" {frame_fill} {stk}/>')
    parts.append(f'<rect x="0" y="0" width="{side_w:.1f}" height="{H:.1f}" {frame_fill} {stk}/>')
    parts.append(f'<rect x="{W - side_w:.1f}" y="0" width="{side_w:.1f}" height="{H:.1f}" {frame_fill} {stk}/>')

    for slot in range(1, n_per_row):
        x = geo.padding_left + (slot - 0.5) * p
        parts.append(
            f'<rect x="{x - side_w / 2:.1f}" y="0" width="{side_w:.1f}" height="{H:.1f}" '
            f'{frame_fill} {stk}/>'
        )

    cage_w, cage_y = p * 0.82, p * 0.23
    cage_h = H - 2 * cage_y
    clamp_w, clamp_h = p * 0.64, p * 0.10
    for px in geo.pin_centers_x(n_per_row):
        parts.append(
            f'<rect x="{px - cage_w / 2:.1f}" y="{cage_y:.1f}" width="{cage_w:.1f}" '
            f'height="{cage_h:.1f}" rx="{p * 0.03:.1f}" {metal_fill} {stk}/>'
        )
        parts.append(
            f'<rect x="{px - clamp_w / 2:.1f}" y="{p * 0.20:.1f}" width="{clamp_w:.1f}" '
            f'height="{clamp_h:.1f}" {frame_fill} {stk}/>'
        )
        parts.append(
            f'<rect x="{px - clamp_w / 2:.1f}" y="{H - p * 0.30:.1f}" width="{clamp_w:.1f}" '
            f'height="{clamp_h:.1f}" {frame_fill} {stk}/>'
        )

        parts.append(f'<circle cx="{px:.1f}" cy="{geo.pin_cy:.1f}" r="{screw_r:.1f}" {frame_fill} {stk}/>')
        parts.append(
            f'<circle cx="{px:.1f}" cy="{geo.pin_cy:.1f}" r="{screw_r * 0.73:.1f}" '
            f'{metal_fill} {stk}/>'
        )
        arm = screw_r * 0.60
        parts.append(
            f'<path d="M {px - arm:.1f},{geo.pin_cy:.1f} L {px + arm:.1f},{geo.pin_cy:.1f} '
            f'M {px:.1f},{geo.pin_cy - arm:.1f} L {px:.1f},{geo.pin_cy + arm:.1f}" '
            f'stroke="var(--conn-stroke,#555)" stroke-width="{p * 0.11:.1f}" stroke-linecap="round"/>'
        )
        parts.append(
            f'<circle cx="{px:.1f}" cy="{geo.pin_cy:.1f}" r="{p * 0.09:.1f}" '
            f'{frame_fill} {stk}/>'
        )
    return '\n'.join(parts)


def _button_cavities(geo: ConnectorGeometry, n_per_row: int) -> str:
    W = geo.connector_width(n_per_row)
    H = geo.height
    cx, cy = W / 2, H / 2
    parts: list[str] = []
    fill = 'fill="var(--conn-cavity,#d0d0c8)"'
    stk = 'stroke="var(--conn-stroke,#555)" stroke-width="0.7"'

    cr = min(W, H) * 0.34
    parts.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{cr:.1f}" {fill} {stk}/>'
    )

    pad_w = max(0.4, W * 0.016)
    pad_h = H * 0.48
    pad_y = cy - pad_h / 2
    pad_offset = W * 0.177
    parts.append(
        f'<rect x="{pad_offset - pad_w / 2:.1f}" y="{pad_y:.1f}" '
        f'width="{pad_w:.1f}" height="{pad_h:.1f}" {fill} {stk}/>'
    )
    parts.append(
        f'<rect x="{W - pad_offset - pad_w / 2:.1f}" y="{pad_y:.1f}" '
        f'width="{pad_w:.1f}" height="{pad_h:.1f}" {fill} {stk}/>'
    )
    return '\n'.join(parts)


def _body_path_slide_switch(geo: ConnectorGeometry, n_per_row: int) -> str:
    """Slide-switch housing: a squared-off block with the corners barely broken."""
    W, H = geo.connector_width(n_per_row), geo.height
    r = min(H * 0.06, W * 0.06)
    return (
        f"M {r:.1f},0 L {W-r:.1f},0 A {r:.1f},{r:.1f} 0 0 1 {W:.1f},{r:.1f} "
        f"L {W:.1f},{H-r:.1f} A {r:.1f},{r:.1f} 0 0 1 {W-r:.1f},{H:.1f} "
        f"L {r:.1f},{H:.1f} A {r:.1f},{r:.1f} 0 0 1 0,{H-r:.1f} "
        f"L 0,{r:.1f} A {r:.1f},{r:.1f} 0 0 1 {r:.1f},0 Z"
    )


_SLIDE_SWITCH_RIBS = 6   # grip ribs across the actuator face


def _slide_switch_details(geo: ConnectorGeometry, n_per_row: int) -> str:
    """Recessed actuator track with the knurled slider drawn at every position.

    A slide switch carries one actuator, but what a pinout labels are the places
    it can sit, so each pin gets its own slider block and the label under it
    reads as "slider here means this".  The track is derived from the pin field
    rather than from a padding, so it always ends half an actuator past the
    outermost position however the type is sized; with no pins at all the switch
    still draws, actuator centred.
    """
    W, H = geo.connector_width(n_per_row), geo.height
    pxs = geo.pin_centers_x(n_per_row) or [W / 2]
    ty = max(0.5, min(geo.wall, H / 3))
    track_h = H - 2 * ty
    clr = track_h * 0.024                     # actuator-to-track clearance
    knob_h = max(0.5, track_h - 2 * clr)
    knob_w = geo.cavity_size if geo.cavity_size > 0 else knob_h
    if len(pxs) > 1:
        # Neighbouring detents must stay separate blocks, not merge into a bar.
        knob_w = min(knob_w, geo.pin_pitch * 0.92)
    knob_w = max(0.5, min(knob_w, W - 2 * ty - 2 * clr))
    tx1 = max(ty, pxs[0] - knob_w / 2 - clr)
    tx2 = min(W - ty, pxs[-1] + knob_w / 2 + clr)

    body_fill = 'fill="var(--conn-body,#e8e8e0)"'
    cav_fill = 'fill="var(--conn-cavity,#d0d0c8)"'
    stk = 'stroke="var(--conn-stroke,#555)" stroke-width="0.7"'

    parts = [
        f'<rect x="{tx1:.1f}" y="{ty:.1f}" width="{tx2 - tx1:.1f}" height="{track_h:.1f}" '
        f'rx="{min(1.0, track_h * 0.06):.1f}" {cav_fill} {stk}/>'
    ]
    for px in pxs:
        kx, ky = px - knob_w / 2, ty + clr
        parts.append(
            f'<rect x="{kx:.1f}" y="{ky:.1f}" width="{knob_w:.1f}" height="{knob_h:.1f}" '
            f'rx="{min(0.8, knob_w * 0.05):.1f}" {body_fill} {stk}/>'
        )
        for rib in range(1, _SLIDE_SWITCH_RIBS):
            lx = kx + rib * knob_w / _SLIDE_SWITCH_RIBS
            parts.append(
                f'<line x1="{lx:.1f}" y1="{ky:.1f}" x2="{lx:.1f}" y2="{ky + knob_h:.1f}" '
                f'stroke="var(--conn-stroke,#555)" stroke-width="0.45" stroke-opacity="0.55"/>'
            )
    return '\n'.join(parts)


def _body_path_xt30(geo: ConnectorGeometry, n_per_row: int) -> str:
    """XT30(2+2): rectangular body with centred guide tabs on left & right."""
    W = geo.connector_width(n_per_row)
    H = geo.height
    sx = W / 15.5
    sy = H / 5.2
    mb_l = round(0.800 * sx, 1)
    mb_r = round(14.700 * sx, 1)
    gt_t = round(H - 2.900 * sy, 1)
    gt_b = round(H - 2.300 * sy, 1)
    return (
        f"M {mb_l:.1f},0 L {mb_r:.1f},0 "
        f"L {mb_r:.1f},{gt_t:.1f} L {W:.1f},{gt_t:.1f} "
        f"L {W:.1f},{gt_b:.1f} L {mb_r:.1f},{gt_b:.1f} "
        f"L {mb_r:.1f},{H:.1f} L {mb_l:.1f},{H:.1f} "
        f"L {mb_l:.1f},{gt_b:.1f} L 0,{gt_b:.1f} "
        f"L 0,{gt_t:.1f} L {mb_l:.1f},{gt_t:.1f} Z"
    )


def _xt30_cavities(geo: ConnectorGeometry, n_per_row: int) -> str:
    """Generate SVG rects/paths for the signal and power cavities."""
    W = geo.connector_width(n_per_row)
    H = geo.height
    sx = W / 15.5
    sy = H / 5.2
    parts: list[str] = []
    fill = 'fill="var(--conn-cavity,#d0d0c8)"'
    stk = 'stroke="var(--conn-stroke,#555)" stroke-width="0.7"'

    s_x1 = 1.900 * sx; s_x2 = 4.300 * sx
    s_y1 = H - 4.600 * sy; s_y2 = H - 0.600 * sy
    parts.append(
        f'<rect x="{s_x1:.1f}" y="{s_y1:.1f}" '
        f'width="{s_x2 - s_x1:.1f}" height="{s_y2 - s_y1:.1f}" '
        f'{fill} {stk}/>'
    )

    def p(x, y):
        return round(x * sx, 1), round(H - y * sy, 1)

    v = [
        p(5.100, 3.600),
        p(6.100, 4.600),
        p(9.700, 4.600),
        p(9.700, 4.250),
        p(10.500, 4.250),
        p(10.500, 4.600),
        p(14.100, 4.600),
        p(14.100, 0.600),
        p(6.100, 0.600),
        p(5.100, 1.600),
    ]
    d = f'M {v[0][0]},{v[0][1]}'
    for vx, vy in v[1:]:
        d += f' L {vx},{vy}'
    d += ' Z'
    parts.append(f'<path d="{d}" {fill} {stk} stroke-linejoin="round"/>')
    return '\n'.join(parts)


# ── StepStick: two 8-way sockets and a two-pin tower ──────────────────
#
# The female side of a StepStick driver, seen from its mating face.  A socket
# strip is a plain rectangle holding one square socket with a funneled entry per
# way.  The two-pin tower stands on the lower header, over the pin column
# ``row3_padding_left``, and reaches toward the upper one.  It is drawn only when
# the connector has tower pins, since plain A4988 / DRV8825 sockets have none.
# Where the tower stands is the one thing that tells you which way round the
# connector goes.

_STEPSTICK_SOCKET = 1.40         # square socket at the funnel's mouth, in mm
_STEPSTICK_SOCKET_BORE = 0.64    # ... and its bore, as a fraction of the mouth


def _drop_straight(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Remove repeated points and points in the middle of a straight run (closed outline)."""
    out = [p for i, p in enumerate(pts) if p != pts[i - 1]]
    keep = []
    for i, (x, y) in enumerate(out):
        px, py = out[i - 1]
        nx, ny = out[(i + 1) % len(out)]
        if abs((x - px) * (ny - y) - (y - py) * (nx - x)) > 1e-9:
            keep.append((x, y))
    return keep


def _stepstick_outline(
    geo: ConnectorGeometry, n_per_row: int, n_tower: int, tower_x: float
) -> list[list[tuple[float, float]]]:
    """The two moldings: the upper header, and the lower header with its tower."""
    W, H = geo.connector_width(n_per_row), geo.height
    upper_cy, lower_cy = sorted((geo.pin_cy, geo.row2_pin_cy))
    upper = [(0.0, 0.0), (W, 0.0), (W, 2 * upper_cy), (0.0, 2 * upper_cy)]

    top = 2 * lower_cy - H           # the lower header is flush with the bottom edge
    lower = [(0.0, top)]
    if n_tower > 0:
        # As wide as one way of the header, but never past its ends.
        half = geo.pin_pitch / 2
        tip = geo.row3_pin_cy - geo.row3_pin_pitch_y / 2
        lower += [(max(0.0, tower_x - half), top), (max(0.0, tower_x - half), tip),
                  (min(W, tower_x + half), tip), (min(W, tower_x + half), top)]
    lower += [(W, top), (W, H), (0.0, H)]
    return [upper, _drop_straight(lower)]


def _body_path_stepstick(geo: ConnectorGeometry, n_per_row: int, n_tower: int, tower_x: float) -> str:
    return " ".join(_poly_d(pts) for pts in _stepstick_outline(geo, n_per_row, n_tower, tower_x))


def _stepstick_sockets(geo: ConnectorGeometry, n_per_row: int, n_tower: int, tower_x: float) -> str:
    """Every square socket: the funnel's mouth, the bore, and the funnel walls."""
    q = geo.cavity_size if geo.cavity_size > 0 else _STEPSTICK_SOCKET * geo.pin_pitch / 2.54
    h = q / 2
    t = h * _STEPSTICK_SOCKET_BORE
    centers = [(x, y) for y in (geo.pin_cy, geo.row2_pin_cy) for x in geo.pin_centers_x(n_per_row)]
    centers += [(tower_x, geo.row3_pin_cy + k * geo.row3_pin_pitch_y) for k in range(n_tower)]
    stk = 'stroke="var(--conn-stroke,#555)"'
    parts = []
    for cx, cy in centers:
        parts.append(
            f'<rect x="{cx - h:.1f}" y="{cy - h:.1f}" width="{q:.1f}" height="{q:.1f}" '
            f'fill="var(--conn-cavity,#d0d0c8)" {stk} stroke-width="0.5"/>'
        )
        parts.append(
            f'<path d="M {cx - t:.1f},{cy - t:.1f} h {2 * t:.1f} v {2 * t:.1f} h {-2 * t:.1f} Z" '
            f'fill="var(--conn-stroke,#555)" fill-opacity="0.45" {stk} stroke-width="0.4"/>'
        )
        parts.append(
            f'<path d="M {cx - h:.1f},{cy - h:.1f} L {cx - t:.1f},{cy - t:.1f} '
            f'M {cx + h:.1f},{cy - h:.1f} L {cx + t:.1f},{cy - t:.1f} '
            f'M {cx + h:.1f},{cy + h:.1f} L {cx + t:.1f},{cy + t:.1f} '
            f'M {cx - h:.1f},{cy + h:.1f} L {cx - t:.1f},{cy + t:.1f}" '
            f'fill="none" {stk} stroke-width="0.3"/>'
        )
    return '\n'.join(parts)


# ── Jumpers: a shunt cap over two neighboring header pins ─────────────
#
# A cap is drawn in the finished drawing's coordinates, from the two pin
# centres, so it needs no case per orientation.  It covers both pins with a
# margin, shows a grip ridge across its middle, and has an opening over each
# pin, through which the pin's coloured dot (drawn later, on top) shows.

_CAP_WIDTH = 0.92   # cap width as a fraction of the pitch: caps on neighboring pins stay apart


def _jumper_cap(p1: tuple[float, float], p2: tuple[float, float], width: float) -> str:
    (x1, y1), (x2, y2) = p1, p2
    horiz = abs(x2 - x1) >= abs(y2 - y1)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    # The two pins share a row or a column, so one of these terms is zero.
    length = abs(x2 - x1) + abs(y2 - y1) + width
    w, h = (length, width) if horiz else (width, length)
    stk = 'stroke="var(--jumper-stroke,#163f8f)"'
    grip = width * 0.32
    gx1, gy1, gx2, gy2 = (cx, cy - grip, cx, cy + grip) if horiz else (cx - grip, cy, cx + grip, cy)
    hole = width * 0.46
    parts = [
        f'<rect x="{cx - w / 2:.1f}" y="{cy - h / 2:.1f}" width="{w:.1f}" height="{h:.1f}" '
        f'rx="{width * 0.13:.1f}" fill="var(--jumper,#2f6fdf)" {stk} stroke-width="0.7"/>',
        f'<line x1="{gx1:.1f}" y1="{gy1:.1f}" x2="{gx2:.1f}" y2="{gy2:.1f}" '
        f'{stk} stroke-width="0.6" stroke-opacity="0.8"/>',
    ]
    for px, py in (p1, p2):
        parts.append(
            f'<rect x="{px - hole / 2:.1f}" y="{py - hole / 2:.1f}" width="{hole:.1f}" '
            f'height="{hole:.1f}" rx="{hole * 0.12:.1f}" fill="var(--conn-cavity,#d0d0c8)" '
            f'{stk} stroke-width="0.4"/>'
        )
    return '\n'.join(parts)


def _check_jumpers(connector: Connector, pin_map: dict[int, tuple[int, int]]) -> None:
    """Every jumper must bridge neighbors: one slot apart in a row, or the same
    slot in rows 1 and 2.  A cap cannot reach further, and a drawing of one
    spanning a third pin would tell the reader to short the wrong pins."""
    for s in connector.settings:
        for a, b in s.jumpers:
            (sa, ra), (sb, rb) = pin_map[a - 1], pin_map[b - 1]
            if (ra == rb and abs(sa - sb) == 1) or ({ra, rb} == {1, 2} and sa == sb):
                continue
            raise ValueError(
                f"connector '{connector.id}' setting {setting_name(s.label, s.group)}: "
                f"jumper '{a}-{b}' joins pins "
                "that are not next to each other on the header; a jumper cap only bridges "
                "neighboring pins"
            )


# ── Render one connector's pinout SVG ────────────────────────────────

def render_connector_svg(connector: Connector, conn_type: ConnectorType) -> str:
    if connector.settings and conn_type.style != "header-male":
        raise ValueError(
            f"connector '{connector.id}': jumper settings need a pin header type "
            f"(style header-male), but '{connector.type}' is drawn as '{conn_type.style}'"
        )
    # The "none" style has no body and no pinout: the connector is only a
    # hotspot marking something on the board, so there is nothing to draw.
    if conn_type.style == "none":
        return ""
    geo = conn_type.geometry
    pins = connector.pins
    n = len(pins)
    ori = connector.orientation % 360

    # ── Separate pins by row ──
    # Row 3 only exists on three-row types; anywhere else its pins join row 1.
    row_of = [3 if p.row == 3 and geo.rows >= 3 else 2 if p.row == 2 else 1 for p in pins]
    r1_global = [i for i in range(n) if row_of[i] == 1]
    r2_global = [i for i in range(n) if row_of[i] == 2]
    r3_global = [i for i in range(n) if row_of[i] == 3]

    if geo.rows >= 2 and r2_global and geo.row2_pin_pitch_y > 0:
        n_per_row = max(len(r1_global), 1)
    elif geo.rows >= 2 and r2_global:
        n_per_row = max(len(r1_global), len(r2_global), 1)
    else:
        n_per_row = n - len(r3_global)

    pin_map: dict[int, tuple[int, int]] = {}
    for row_idx, gi in enumerate(r1_global):
        pin_map[gi] = (row_idx, 1)
    for row_idx, gi in enumerate(r2_global):
        pin_map[gi] = (row_idx, 2)
    for row_idx, gi in enumerate(r3_global):
        pin_map[gi] = (row_idx, 3)
    _check_jumpers(connector, pin_map)

    # ── Connector dims at 0° ──
    pxs0 = geo.pin_centers_x(n_per_row)
    row3_x = geo.row3_x(n_per_row)
    conn_w = geo.connector_width(n_per_row)
    conn_h = geo.height
    cx0, cy0 = conn_w / 2, conn_h / 2

    if ori in (0, 180):
        rot_w, rot_h = conn_w, conn_h
    else:
        rot_w, rot_h = conn_h, conn_w

    # ── Pin position helpers ──
    def _pin_offset(pin_idx: int) -> tuple[float, float]:
        """Rotated offset of a pin from the body centre; independent of
        padding, so it can size the padding itself and later place pins."""
        row_slot, row_num = pin_map[pin_idx]
        if row_num == 3:
            px0 = row3_x
            py0 = geo.row3_pin_cy + row_slot * geo.row3_pin_pitch_y
        elif row_num == 2 and geo.row2_pin_pitch_y > 0:
            r2_pl = geo.row2_padding_left if geo.row2_padding_left >= 0 else geo.padding_left
            px0 = r2_pl
            n_r2 = len(r2_global)
            py0 = geo.row2_pin_cy + (row_slot - (n_r2 - 1) / 2) * geo.row2_pin_pitch_y
        else:
            px0 = pxs0[row_slot]
            py0 = geo.pin_cy if row_num != 2 else geo.row2_pin_cy
        return _rotate_cw(px0 - cx0, py0 - cy0, ori)

    def _pin_pos(pin_idx: int) -> tuple[float, float]:
        rdx, rdy = _pin_offset(pin_idx)
        return conn_cx + rdx, conn_cy + rdy

    # ── Effective pinout directions ──
    sides = ["bottom", "left", "top", "right"]
    r1_eff = sides[(sides.index(geo.pinout_side) + ori // 90) % 4]
    r1_line = geo.line_length
    if r2_global and geo.rows >= 2:
        r2_eff = sides[(sides.index(geo.row2_pinout_side) + ori // 90) % 4]
        r2_line = geo.row2_line_length
    else:
        r2_eff, r2_line = r1_eff, r1_line
    if r3_global:
        r3_eff = sides[(sides.index(geo.row3_pinout_side) + ori // 90) % 4]
        r3_line = geo.row3_line_length
    else:
        r3_eff, r3_line = r1_eff, r1_line
    row_eff = {1: r1_eff, 2: r2_eff, 3: r3_eff}
    row_line = {1: r1_line, 2: r2_line, 3: r3_line}
    row_radius = {1: geo.pin_radius,
                  2: geo.row2_pin_radius if geo.row2_pin_radius >= 0 else geo.pin_radius,
                  3: geo.row3_pin_radius if geo.row3_pin_radius >= 0 else geo.pin_radius}

    # ── SVG layout ──
    margin = 5
    body_stroke_w = 1.3
    max_name = max((len(p.name) for p in pins), default=3)
    char_w = 0.6
    font_sz = 6.0
    text_h = font_sz + 3
    max_text_w = max_name * font_sz * char_w + 4

    side_counts = {s: 0 for s in sides}
    label_steps: dict[int, int] = {}
    label_style = connector.label_style
    for i in range(n):
        row_num = row_of[i]
        eff = row_eff[row_num]
        if eff not in ("bottom", "top") or label_style == "flat":
            label_steps[i] = 0
        elif label_style == "staggered":
            label_steps[i] = side_counts[eff] % 2
        else:
            label_steps[i] = side_counts[eff]
        side_counts[eff] += 1

    pad = {s: margin for s in sides}
    for i in range(n):
        row_num = row_of[i]
        eff = row_eff[row_num]
        ll = row_line[row_num]
        label_extent = text_h if eff in ("bottom", "top") else max_text_w
        pad[eff] = max(pad[eff], ll + label_steps[i] * text_h + label_extent)
        if eff in ("bottom", "top"):
            # Middle-anchored labels extend horizontally past the body on edge
            # pins; widen the side paddings by the overhang so they aren't cropped.
            half_w = len(pins[i].name) * font_sz * char_w / 2 + 2
            rdx, _ = _pin_offset(i)
            pad["left"] = max(pad["left"], margin + half_w - (rot_w / 2 + rdx))
            pad["right"] = max(pad["right"], margin + half_w - (rot_w / 2 - rdx))

    svg_w = pad["left"] + rot_w + pad["right"]
    svg_h = pad["top"] + rot_h + pad["bottom"]
    conn_cx = pad["left"] + rot_w / 2
    conn_cy = pad["top"] + rot_h / 2

    body_top = conn_cy - rot_h / 2
    body_bot = conn_cy + rot_h / 2
    body_lft = conn_cx - rot_w / 2
    body_rgt = conn_cx + rot_w / 2

    px_w, px_h = round(svg_w * SCALE), round(svg_h * SCALE)

    parts: list[str] = []
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {svg_w:.1f} {svg_h:.1f}" '
        f'width="{px_w}" height="{px_h}" '
        f'style="font-family:var(--label-font,Roboto,sans-serif)">'
    )

    # ── 1. Body group (rotated) ──
    parts.append(
        f'<g transform="translate({conn_cx:.1f},{conn_cy:.1f}) '
        f'rotate({ori}) translate({-cx0:.1f},{-cy0:.1f})">'
    )

    style = conn_type.style
    if style == "latch":
        path_d = _body_path_latch(geo, n_per_row)
    elif style == "grid":
        path_d = _body_path_grid(geo, n_per_row)
    elif style == "xt30":
        path_d = _body_path_xt30(geo, n_per_row)
    elif style == "header-male":
        path_d = _body_path_header_male(geo, n_per_row)
    elif style == "screw-terminal":
        path_d = _body_path_screw_terminal(geo, n_per_row)
    elif style == "barrier":
        path_d = _body_path_barrier(geo, n_per_row)
    elif style == "button":
        path_d = _body_path_button(geo, n_per_row)
    elif style == "slide-switch":
        path_d = _body_path_slide_switch(geo, n_per_row)
    elif style == "sherlock":
        path_d = _body_path_sherlock(geo, n_per_row)
    elif style == "stepstick":
        path_d = _body_path_stepstick(geo, n_per_row, len(r3_global), row3_x)
    else:
        path_d = _body_path_box(geo, n_per_row)

    parts.append(
        f'<path d="{path_d}" '
        f'fill="var(--conn-body,#e8e8e0)" stroke="var(--conn-stroke,#555)" '
        f'stroke-width="{body_stroke_w}" stroke-linejoin="round"/>'
    )

    # Inner cavities
    w = geo.wall
    if style == "xt30":
        parts.append(_xt30_cavities(geo, n_per_row))
    elif style == "header-male":
        parts.append(_header_male_cavities(geo, n_per_row))
    elif style == "screw-terminal":
        parts.append(_screw_terminal_cavities(geo, n_per_row))
    elif style == "barrier":
        parts.append(_barrier_details(geo, n_per_row))
    elif style == "button":
        parts.append(_button_cavities(geo, n_per_row))
    elif style == "slide-switch":
        parts.append(_slide_switch_details(geo, n_per_row))
    elif style == "sherlock":
        parts.append(_sherlock_cavity(geo, n_per_row))
    elif style == "stepstick":
        parts.append(_stepstick_sockets(geo, n_per_row, len(r3_global), row3_x))
    elif style == "grid" and geo.cavity_size > 0:
        half = geo.cavity_size / 2
        row_cys = [geo.pin_cy]
        if geo.rows >= 2:
            row_cys.append(geo.row2_pin_cy)
        for slot in range(n_per_row):
            px = pxs0[slot]
            for rcy in row_cys:
                parts.append(
                    f'<rect x="{px - half:.1f}" y="{rcy - half:.1f}" '
                    f'width="{geo.cavity_size:.1f}" height="{geo.cavity_size:.1f}" '
                    f'fill="var(--conn-cavity,#d0d0c8)" '
                    f'stroke="var(--conn-stroke,#555)" stroke-width="0.7"/>'
                )
    else:
        iw, ih = conn_w - 2 * w, conn_h - 2 * w
        if iw > 0 and ih > 0:
            parts.append(
                f'<rect x="{w:.1f}" y="{w:.1f}" width="{iw:.1f}" height="{ih:.1f}" '
                f'fill="var(--conn-cavity,#d0d0c8)" '
                f'stroke="var(--conn-stroke,#555)" stroke-width="0.7"/>'
            )

    parts.append('</g>')

    # ── 1b. Jumper caps, one group per setting (on the body, under the wires) ──
    # Every setting is drawn; the ones a group does not open on are hidden, so
    # the drawing on its own shows the starting setup and the page only toggles
    # which groups display.  data-pins lists the pins a setting bridges.
    if connector.settings:
        shown = connector.shown_settings()
        cap_w = geo.pin_pitch * _CAP_WIDTH
        for si, s in enumerate(connector.settings):
            if not s.jumpers:
                continue
            bridged = " ".join(str(p) for pair in s.jumpers for p in pair)
            hidden = "" if si in shown else ' display="none"'
            parts.append(f'<g data-setting="{si}" data-pins="{bridged}"{hidden}>')
            parts.extend(_jumper_cap(_pin_pos(a - 1), _pin_pos(b - 1), cap_w) for a, b in s.jumpers)
            parts.append('</g>')
    # Pin numbers on each pin's wire, dot and label let the page dim the pins
    # a setting leaves alone.  Only jumper headers carry them.
    def pin_attr(i: int) -> str:
        return f' data-pin="{i + 1}"' if connector.settings else ""

    # ── 2. Colored wires (over the connector body) ──
    for i in range(n):
        row_num = row_of[i]
        eff = row_eff[row_num]
        ll = row_line[row_num]
        stair_offset = label_steps[i] * text_h
        rpx, rpy = _pin_pos(i)
        col = html.escape(pins[i].color)
        if eff == "bottom":   lx2, ly2 = rpx, body_bot + ll + stair_offset
        elif eff == "top":    lx2, ly2 = rpx, body_top - ll - stair_offset
        elif eff == "right":  lx2, ly2 = body_rgt + ll + stair_offset, rpy
        else:                 lx2, ly2 = body_lft - ll - stair_offset, rpy
        parts.append(
            f'<line{pin_attr(i)} x1="{rpx:.1f}" y1="{rpy:.1f}" '
            f'x2="{lx2:.1f}" y2="{ly2:.1f}" '
            f'stroke="{col}" stroke-width="1" stroke-opacity="0.65"/>'
        )

    # ── 3. Pin circles + labels (top z) ──
    for i in range(n):
        row_num = row_of[i]
        eff = row_eff[row_num]
        ll = row_line[row_num]
        stair_offset = label_steps[i] * text_h
        rpx, rpy = _pin_pos(i)
        col = html.escape(pins[i].color)
        name = html.escape(pins[i].name)

        pr = row_radius[row_num]
        marker_stroke_w = min(0.9, max(0.3, pr * 0.5))
        parts.append(
            f'<circle{pin_attr(i)} cx="{rpx:.1f}" cy="{rpy:.1f}" r="{pr:.1f}" '
            f'fill="{col}" stroke="var(--conn-stroke,#555)" stroke-width="{marker_stroke_w:.1f}"/>'
        )

        if eff == "bottom":
            tx, ty, ta, tb = rpx, body_bot + ll + stair_offset + text_h - 2, "middle", "auto"
        elif eff == "top":
            tx, ty, ta, tb = rpx, body_top - ll - stair_offset - 3, "middle", "auto"
        elif eff == "right":
            tx, ty, ta, tb = body_rgt + ll + stair_offset + 3, rpy, "start", "central"
        else:
            tx, ty, ta, tb = body_lft - ll - stair_offset - 3, rpy, "end", "central"

        parts.append(
            f'<text{pin_attr(i)} x="{tx:.1f}" y="{ty:.1f}" font-size="{font_sz}" font-weight="500" '
            f'text-anchor="{ta}" dominant-baseline="{tb}" '
            f'fill="var(--label-color,#333)">{name}</text>'
        )

    parts.append('</svg>')
    return '\n'.join(parts)


# ── Full HTML page ───────────────────────────────────────────────────

def _meta_line(connector: Connector, conn_type: ConnectorType) -> str:
    """The "<type> · <n>-pin" line under a connector's name.

    Empty for the "none" style, which has neither a type worth naming nor pins
    to count -- such a connector is a plain marker carrying only a name and a
    description.
    """
    if conn_type.style == "none":
        return ""
    # A slide switch's "pins" are the places its actuator can sit, so it counts
    # positions rather than calling them pins.
    unit = "position" if conn_type.style == "slide-switch" else "pin"
    return f"{conn_type.name} · {len(connector.pins)}-{unit}"


def _setting_groups(connector: Connector) -> list[dict]:
    shown = connector.shown_settings()
    return [
        {"name": name, "opening": next(i for i in indexes if i in shown),
         "choices": [{"index": i, "label": connector.settings[i].label,
                      "default": connector.settings[i].default,
                      "description": connector.settings[i].description} for i in indexes]}
        for name, indexes in connector.setting_groups().items()
    ]


def _settings_html(groups: list[dict]) -> str:
    """The tooltip's "Jumper settings" strip: a row of buttons per group.

    Each group records the setting it opens on (``data-def``) and the one now
    shown (``data-cur``); the page's script moves ``data-cur`` and redraws.  A
    group's descriptions share one grid cell, so switching settings never
    changes the tooltip's height.
    """
    rows: list[str] = []
    for group in groups:
        start = group["opening"]
        buttons = []
        descs = []
        for choice in group["choices"]:
            i = choice["index"]
            cls = "tt-jc" + (" def" if choice["default"] else "") + (" sel" if i == start else "")
            buttons.append(f'<button type="button" class="{cls}" data-s="{i}">'
                           f'{html.escape(choice["label"])}</button>')
            if choice["description"]:
                on = ' class="on"' if i == start else ""
                descs.append(f'<div data-s="{i}"{on}>{html.escape(choice["description"])}</div>')
        label = f'<span class="tt-jl">{html.escape(group["name"])}</span>' if group["name"] else ""
        rows.append(
            f'<div class="tt-jg{"" if label else " nl"}" data-def="{start}" data-cur="{start}">'
            f'{label}<div class="tt-jb">{"".join(buttons)}</div>'
            + (f'<div class="tt-jd">{"".join(descs)}</div>' if descs else "")
            + '</div>'
        )
    return f'<div class="tt-j"><div class="tt-jh">Jumper settings</div>{"".join(rows)}</div>'


def _theme_fonts(theme: Theme) -> list:
    """The theme's fonts (main first, then a distinct label font if any)."""
    fonts = [theme.font]
    if theme.label_font is not None:
        fonts.append(theme.label_font)
    return fonts


def _render_font_head(theme: Theme) -> str:
    """<head> markup to load the theme's Google fonts (preconnect + one css2
    link).  Bundled fonts ship as @font-face in the main stylesheet and system
    fonts need nothing, so those contribute no head markup here."""
    specs: list[str] = []
    seen: set[str] = set()
    for f in _theme_fonts(theme):
        if f.source != "google" or f.family in seen:
            continue
        seen.add(f.family)
        fam = f.family.replace(" ", "+")
        specs.append(f"{fam}:wght@{f.weights}" if f.weights else fam)
    if not specs:
        return ""
    href = "https://fonts.googleapis.com/css2?family=" + "&family=".join(specs) + "&display=swap"
    return (
        '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
        f'<link href="{href}" rel="stylesheet">'
    )


def _render_theme_css(theme: Theme) -> str:
    """Emit a theme's CSS: @font-face for any bundled fonts, the font-family
    variables (--ui-font, --label-font), then the colour custom-property blocks
    (light on :root, dark under both prefers-color-scheme and [data-theme=dark],
    an explicit [data-theme=light] override), then any raw extra CSS.

    Each colour block also declares ``color-scheme``.  A browser only lets an
    iframe's canvas stay transparent while the embedded document's used
    color-scheme matches the embedder's, so without this a ``bg`` of
    ``transparent`` paints opaque white inside a dark host page."""
    def block(selector: str, colors: dict[str, str], scheme: str) -> str:
        decls = "".join(f"--{k}:{v};" for k, v in colors.items())
        return f"{selector}{{{decls}color-scheme:{scheme}}}"

    parts: list[str] = []

    seen_faces: set[str] = set()
    for f in _theme_fonts(theme):
        if f.source == "bundled" and f.data_uri and f.family not in seen_faces:
            seen_faces.add(f.family)
            parts.append(
                f"@font-face{{font-family:'{f.family}';"
                f"src:url({f.data_uri}) format('{f.fmt}');font-display:swap}}"
            )

    ui_font = theme.font.css_family("system-ui,sans-serif")
    label_font = theme.label_font.css_family("sans-serif") if theme.label_font else "var(--ui-font)"
    parts.append(f":root{{--ui-font:{ui_font};--label-font:{label_font}}}")

    light, dark = theme.colors_light, theme.colors_dark
    parts.extend([
        block(":root", light, "light"),
        f"@media(prefers-color-scheme:dark){{{block(':root', dark, 'dark')}}}",
        block(':root[data-theme="dark"]', dark, "dark"),
        block(':root[data-theme="light"]', light, "light"),
    ])
    css = "\n".join(parts)
    if theme.extra_css.strip():
        css += "\n" + theme.extra_css.strip()
    return css


def _render_behavior_css(theme: Theme) -> str:
    """Behaviour-driven CSS: the sidebar-width variable, the hint pill's
    placement, plus — when the theme opts in — a narrow-screen media query that
    switches the layout to a column so the connector list flows below the board
    image instead of beside it.  Emitted at the end of the stylesheet so its
    rules override the base layout."""
    b = theme.behavior
    parts = [
        f":root{{--sb-max:min({b.sidebar_max_width}px,40vw);"
        f"--sym-size:{b.symbol_size}px;--font-scale:{b.font_scale};"
        f"--tt-max:{b.tooltip_max_width}px;--panel-min:{b.tooltip_panel_min_height}px}}"
    ]
    if b.tooltip_placement == "panel":
        # The panel is a column item under the board.  Side by side the image
        # wrapper is the only thing allowed to shrink, so the image yields
        # exactly the height the panel needs (a flexed item's box is definite,
        # so the percentage max-height resolves), and its auto margins take
        # any free space, which keeps the panel at the bottom of the column,
        # level with the sidebar.  Stacked, the page just grows.
        parts.append(
            ".bd{flex-direction:column;padding-top:8px}"
            ".pw{flex:0 1 auto;min-height:0;margin:auto 0}"
            ".pw img{max-height:100%}"
        )
    elif b.hint_placement == "below":
        # (Not in panel mode: there the pill lives inside the panel, and these
        # rules would only fight the panel's image cap.)
        # Take the hint pill out of the overlay and stack it under the board.
        # Side by side, the image gives up one pill height plus margins so the
        # pair still fits the viewport; the stacked block below lifts that cap
        # again (there the page just grows).
        parts.append(
            ".bd{flex-direction:column}"
            ".bb{position:static;flex:none;margin:8px auto}"
            ".pw img{max-height:calc(100vh - 32px - 16px*var(--font-scale))}"
        )
    if b.sidebar_responsive_stack:
        parts.append(
            f"@media(max-width:{b.sidebar_stack_breakpoint}px){{"
            "html,body{height:auto}"
            "body{overflow:visible;flex-direction:column;padding-bottom:8px}"
            # overflow:visible so a tooltip taller than the (now short) board
            # isn't clipped at the board's bottom edge, where the stacked list
            # begins -- clipped tooltips read as the list overlapping them.
            ".bd{flex:none;height:auto;min-height:0;overflow:visible;padding-top:0}"
            ".pw img{max-height:none}"
            ".sb{width:auto;max-width:none;height:auto;max-height:none;overflow:hidden;flex:none;margin:0 8px}"
            ".sb.hid{display:none}"
            ".sb-in{width:auto;max-width:none;min-width:0;height:auto;overflow:visible}"
            "}"
        )
    return "\n".join(parts)


def _render_height_script(theme: Theme) -> str:
    """When the theme stacks the list on narrow screens, emit a script that
    reports the document height to an embedding page so its listener can grow
    the iframe to fit.  Posts 0 when not stacked (wide screens), which tells the
    parent to revert to the author's fixed height.

    One message carries the height under two keys: ``mdIframeHeight`` for the
    md-iframe Markdown extension, and ``pinconnectHeight`` for sites still on
    pinout-embed, which listens for that key alone."""
    if not theme.behavior.sidebar_responsive_stack:
        return ""
    bp = theme.behavior.sidebar_stack_breakpoint
    return (
        "<script>\n"
        "(function(){\n"
        f"  var BP={bp},last=-1,embedded=(window.parent!==window);\n"
        "  function stacked(){return document.documentElement.dataset.view!=='diagram'&&"
        "window.matchMedia('(max-width:'+BP+'px)').matches;}\n"
        "  function report(){\n"
        "    /* Embedded + stacked: hide our own scrollbar. The parent iframe grows to\n"
        "       fit, so a scrollbar would only shrink the width and oscillate. */\n"
        "    if(embedded)document.documentElement.style.overflow=\n"
        "      (stacked()&&!document.fullscreenElement&&!document.webkitFullscreenElement?'hidden':'');\n"
        "    /* Report body.scrollHeight, not documentElement's (which is floored at the\n"
        "       viewport height, so it could never shrink when the list closes). */\n"
        "    var v=0,b=document.body;if(stacked()&&b)v=Math.ceil(b.scrollHeight);\n"
        "    if(Math.abs(v-last)<=2)return;last=v;\n"
        "    try{parent.postMessage({pinconnectHeight:v,mdIframeHeight:v},'*');}catch(e){}\n"
        "  }\n"
        "  addEventListener('load',report);addEventListener('resize',report);\n"
        "  /* The page fires this when a tooltip parked under the board appears or\n"
        "     goes away: that changes the scroll height without resizing the body. */\n"
        "  addEventListener('pinconnect-relayout',report);\n"
        "  if(window.ResizeObserver){try{new ResizeObserver(report).observe(document.body);}catch(e){}}\n"
        "  report();\n"
        "})();\n"
        "</script>"
    )


# The "Click or tap" hint + credit pill.  Normally an overlay at the bottom of
# the board area; in panel mode it lives inside the panel as its idle content.
_HINT_PILL = (
    '<div class="bb" id="bb">\n'
    '    <span class="bb-h">Click or tap a connector to see its pinout</span>\n'
    '    <span class="bb-c">Created with <a href="https://pinconnect.isiks.tech" '
    'target="_blank" rel="noopener">PinConnect</a></span>\n'
    '  </div>'
)


def generate_html(board: Board, connector_types: dict[str, ConnectorType], *,
                   theme: Theme | None = None,
                   image_data_uri: str | None = None) -> str:
    if theme is None:
        theme = Theme()
    export = theme.behavior.diagram_export_button
    diagram = export or theme.behavior.default_view == "diagram" or theme.behavior.view_switch_button
    classic_nav = theme.behavior.classic_pan_zoom
    # Where the tooltip element lives: floating inside the image wrapper, or --
    # in panel mode -- as a permanent box in the board column, holding the pill.
    tt_body = '<div class="tt-c" id="tt-c"></div>'
    if theme.behavior.tooltip_placement == "panel":
        tooltip_in_board = ""
        tooltip_panel = f'  <div class="tt panel" id="tt">{tt_body}\n  {_HINT_PILL}\n  </div>'
    else:
        tooltip_in_board = f'    <div class="tt off" id="tt">{tt_body}</div>'
        tooltip_panel = f"  {_HINT_PILL}"
    show_sym = theme.behavior.show_symbols
    style_fb = theme.behavior.symbol_style_fallback
    sym_html: dict[str, str] = {}
    connector_data: dict[str, dict] = {}
    # A diagram, its PNG and the classic view share the same resolved pinout.
    # Preserve the original handling of an empty pin list without diagram features.
    connectors = [replace(c, pins=connector_types[c.type].default_pins)
                  if diagram and not c.pins and connector_types[c.type].default_pins else c
                  for c in board.connectors]
    for conn in connectors:
        ct = connector_types[conn.type]
        svg = render_connector_svg(conn, ct)
        sym = render_symbol(conn.symbol, ct.style, style_fallback=style_fb,
                            jumpers=bool(conn.settings)) if show_sym else ""
        sym_html[conn.id] = sym
        connector_data[conn.id] = {
            "name": conn.name, "svg": svg, "description": conn.description,
            "meta": _meta_line(conn, ct),
            "symbol": f'<span class="tt-sym">{sym}</span>' if sym else "",
        }
        groups = _setting_groups(conn) if conn.settings else []
        if groups:
            connector_data[conn.id]["jumpers"] = _settings_html(groups)
        if diagram:
            connector_data[conn.id].update(
                id=conn.id, type=conn.type, orientation=conn.orientation % 360,
                pinCount=len(conn.pins),
                hotspot={"x1": conn.x1 / board.width, "y1": conn.y1 / board.height,
                         "x2": conn.x2 / board.width, "y2": conn.y2 / board.height},
                groups=groups,
            )
    hotspot_rects: list[str] = []
    for conn in board.connectors:
        x, y = min(conn.x1, conn.x2), min(conn.y1, conn.y2)
        w, h = abs(conn.x2 - conn.x1), abs(conn.y2 - conn.y1)
        hotspot_rects.append(
            f'    <rect class="hs" data-id="{html.escape(conn.id)}" '
            f'x="{x}" y="{y}" width="{w}" height="{h}" rx="3"/>'
        )
    any_symbols = any(sym_html.values())
    sidebar_items: list[str] = []
    for conn in connectors:
        ct = connector_types[conn.type]
        sym = sym_html.get(conn.id, "")
        # When any connector has a symbol, reserve the (possibly empty) slot on the
        # others too, so every connector name left-aligns.
        sym_span = f'<span class="cl-sym">{sym}</span>' if any_symbols else ""
        meta = (f'<span class="cl-t">{html.escape(ct.name)} &middot; '
                f'{len(conn.pins)}p</span>') if ct.style != "none" else ""
        sidebar_items.append(
            f'    <div class="cl-i" data-id="{html.escape(conn.id)}">'
            f'{sym_span}<span class="cl-n">{html.escape(conn.name)}</span>'
            f'{meta}</div>'
        )
    image_src = image_data_uri if image_data_uri is not None else board.image
    # Escape <, > and & inside the JSON so no string value (e.g. a description
    # containing "</script>") can terminate or inject into the script block.
    data_json = (
        json.dumps(list(connector_data.values()) if diagram else connector_data, ensure_ascii=False)
        .replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    )
    viewer = Path(__file__).parent / "viewer"
    assets = ["navigation.js"] if diagram or classic_nav else []
    styles = []
    if diagram:
        assets.extend(["layout.js", "diagram.js"])
        styles.append("diagram.css")
    if export:
        assets.append("export.js")
        styles.append("export.css")
    scripts = "\n".join(viewer.joinpath(name).read_text(encoding="utf-8") for name in assets)
    destination = "Show classic view" if theme.behavior.default_view == "diagram" else "Show diagram"
    # Keep the authored pins and settings, before diagram defaults and theme
    # visibility rules. The photo itself lives only in the board's img tag.
    source = base64.b64encode(board_toml(board).encode("utf-8")).decode("ascii")
    return _HTML_TEMPLATE.format(
        source=source,
        title=html.escape(board.title), image_path=html.escape(image_src),
        img_w=board.width, img_h=board.height,
        theme_css=_render_theme_css(theme),
        font_head=_render_font_head(theme),
        behavior_css=_render_behavior_css(theme),
        height_script=_render_height_script(theme),
        sb_hidden="" if theme.behavior.sidebar_default_open else " hid",
        sb_stack="true" if theme.behavior.sidebar_responsive_stack else "false",
        sb_bp=theme.behavior.sidebar_stack_breakpoint,
        tt_box_scale=theme.behavior.tooltip_box_scale,
        tt_min_scale=theme.behavior.tooltip_min_scale,
        hint_autohide=theme.behavior.hint_autohide,
        tt_place=theme.behavior.tooltip_placement,
        tt_bp=theme.behavior.tooltip_below_breakpoint,
        tooltip_in_board=tooltip_in_board,
        tooltip_panel=tooltip_panel,
        fs_btn="true" if theme.behavior.fullscreen_button else "false",
        hotspots='\n'.join(hotspot_rects),
        connector_list='\n'.join(sidebar_items),
        connector_script=(f'const diagramRecords={data_json};\n'
                          'const C=Object.fromEntries(diagramRecords.map(d=>[d.id,d]));'
                          if diagram else f'const C={data_json};'),
        view_attr=f' data-view="{theme.behavior.default_view}"' if diagram else "",
        diagram_css="".join(viewer.joinpath(name).read_text(encoding="utf-8") for name in styles),
        navigation_css=viewer.joinpath("navigation.css").read_text(encoding="utf-8") if assets else "",
        navigation_buttons=_NAV_BUTTONS if assets else "",
        classic_nav_attr=' data-classic-navigation' if classic_nav else "",
        diagram_script=f'<script type="module">\n{scripts}\n</script>' if scripts else "",
        view_button=(f'<button type="button" id="view-switch">{destination}</button>'
                     if theme.behavior.view_switch_button else ""),
        export_button=_EXPORT_BUTTON if export else "",
        export_dialog=_EXPORT_DIALOG if export else "",
        diagram_view=_DIAGRAM_VIEW.format(hint="Select a connector to trace its pinout"
                                          if connectors else "No connectors on this board") if diagram else "",
    )


_NAV_BUTTONS = '''<div class="nav-tools" role="group" aria-label="Zoom controls">
      <button type="button" data-nav="out" aria-label="Zoom out" title="Zoom out">−</button>
      <button type="button" data-nav="in" aria-label="Zoom in" title="Zoom in">+</button>
      <button type="button" data-nav="fit" title="Fit to viewport">Fit</button>
    </div>'''


_EXPORT_BUTTON = '''<button type="button" id="diagram-export" aria-label="Save diagram as PNG" title="Save diagram as PNG">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/></svg>
      <span>Save diagram as PNG</span>
    </button>'''


_EXPORT_DIALOG = '''<dialog id="png-dialog" aria-labelledby="png-title">
  <form method="dialog">
    <h2 id="png-title">Save diagram as PNG</h2>
    <button type="submit">Close</button>
  </form>
  <p role="status"></p>
  <div id="png-recovery" hidden>
    <p>Choose the original board photo to retry locally, or regenerate the page with <code>pinconnect board.toml -i</code> to embed the photo.</p>
    <input type="file" accept="image/*" aria-label="Board photo">
  </div>
  <div id="png-result" hidden>
    <p>To save to Photos, open the PNG and touch and hold the image.</p>
    <a download>Download PNG</a> <a target="_blank" rel="noopener">Open PNG</a>
  </div>
</dialog>'''


_DIAGRAM_VIEW = '''<div id="diagram-pane">
    <svg id="diagram-scene" xmlns="http://www.w3.org/2000/svg" tabindex="0" role="group" aria-label="Connector diagram"></svg>
    <div class="diagram-footer"><span>{hint}</span>
      <span class="nav-mouse-hint">Ctrl or ⌘ + scroll to zoom</span>
      <span class="nav-touch-hint">Pinch to zoom<span class="nav-scroll-hint"> · Fit to scroll</span></span>
      <a href="https://pinconnect.isiks.tech" target="_blank" rel="noopener">Created with PinConnect</a></div>
  </div>'''


_HTML_TEMPLATE = '''\
<!DOCTYPE html>
<html lang="en"{view_attr}{classic_nav_attr}>
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="pinconnect-source" content="1:{source}">
<title>{title}</title>
{font_head}
<style>
{theme_css}
*,*::before,*::after{{margin:0;padding:0;box-sizing:border-box}}
html,body{{height:100%;background:var(--bg);color:var(--text);
  font-family:var(--ui-font)}}
body{{display:flex;height:100%;overflow:hidden}}
.bd{{flex:1;display:flex;align-items:center;justify-content:center;
  min-width:0;height:100%;overflow:hidden;position:relative}}
.pw{{position:relative;display:inline-block;line-height:0;max-width:100%}}
.pw img{{display:block;width:auto;height:auto;max-width:100%;max-height:100vh;user-select:none;-webkit-user-drag:none}}
.po{{position:absolute;inset:0;width:100%;height:100%}}
.hs{{fill:transparent;stroke:transparent;stroke-width:2;cursor:pointer;transition:fill .18s,stroke .18s}}
.hs.pulse{{fill:var(--hs-hover);stroke:var(--hs-stroke)}}
@media(hover:hover){{.hs:hover{{fill:var(--hs-hover);stroke:var(--hs-stroke)}}}}
.hs.active{{fill:var(--hs-active);stroke:var(--hs-stroke)}}
.tt{{position:absolute;background:var(--tip-bg);border:1px solid var(--tip-border);
  border-radius:10px;padding:14px 16px;box-shadow:0 6px 20px var(--tip-shadow);
  z-index:1000;opacity:0;pointer-events:none;transition:opacity .15s ease;
  max-width:min(var(--tt-max,420px),calc(100vw - 12px));max-height:calc(100vh - 16px);
  overflow-y:auto;overscroll-behavior:auto;
  line-height:1.4;font-family:var(--ui-font)}}
.tt.vis{{opacity:1}}
.tt.pin{{pointer-events:auto}}
.tt.off{{display:none}}
/* Always laid out and merely invisible until pinned, so pinning a hovered
   tooltip doesn't change its width. */
.tt-x{{visibility:hidden;align-self:center;border:0;background:none;color:var(--type-color);
  font:inherit;font-size:calc(18px*var(--font-scale));line-height:1;cursor:pointer;
  padding:4px 6px;margin:-6px -8px -6px 0}}
/* Only the shown block's button: in panel mode the other blocks are
   visibility:hidden, and an unscoped rule would surface their buttons too
   (visible as a second X wherever a long name wraps its header). */
.tt.pin .tt-c>.tt-h .tt-x,.tt.pin .tt-b.on .tt-x{{visibility:visible}}
.tt-x:hover{{color:var(--text)}}
.tt-s svg{{max-width:100%;max-height:min(300px,55vh);width:auto;height:auto}}
.tt-h{{display:flex;justify-content:space-between;align-items:baseline;gap:12px;
  margin-bottom:10px;padding-bottom:8px;border-bottom:1px solid var(--divider)}}
.tt-n{{font-weight:600;font-size:calc(14px*var(--font-scale));color:var(--text);margin-right:auto}}
.tt-t{{font-size:calc(11px*var(--font-scale));color:var(--type-color);white-space:nowrap}}
.tt-s{{display:flex;justify-content:center;padding:4px 0}}
.tt-d{{font-size:calc(12.5px*var(--font-scale));color:var(--desc-color);margin-top:10px;padding-top:8px;
  border-top:1px solid var(--divider);line-height:1.5}}
/* A block with no drawing between them (the "none" style) would otherwise put
   the header's rule and the description's rule back to back with nothing in
   between, or trail the header's rule under nothing at all. */
.tt-h:last-child{{margin-bottom:0;padding-bottom:0;border-bottom:0}}
.tt-h+.tt-d{{border-top:0;padding-top:0}}
/* Jumper settings under a jumper header's drawing.  The groups dissolve into
   one two-column grid, so group names line up and so do their buttons. */
.tt-j{{display:grid;grid-template-columns:auto 1fr;gap:6px 10px;align-items:center;
  margin-top:10px;padding-top:8px;border-top:1px solid var(--divider)}}
.tt-jh{{grid-column:1/-1;font-size:calc(11px*var(--font-scale));letter-spacing:.04em;
  text-transform:uppercase;color:var(--type-color)}}
/* The buttons only respond in a pinned tooltip, so say how to get one. */
.tt:not(.pin) .tt-jh::after{{content:" · click the connector to choose";text-transform:none;letter-spacing:0}}
.tt-jg{{display:contents}}
.tt-jl{{font-size:calc(12px*var(--font-scale));color:var(--desc-color)}}
.tt-jb{{display:flex;flex-wrap:wrap;gap:6px}}
.tt-jd{{grid-column:2;display:grid;font-size:calc(12.5px*var(--font-scale));color:var(--desc-color);line-height:1.5}}
.tt-jg.nl .tt-jb,.tt-jg.nl .tt-jd{{grid-column:1/-1}}
/* Hide the others rather than force the shown one visible: in panel mode a
   forced visibility:visible would show through its hidden block. */
.tt-jd>div{{grid-area:1/1}}
.tt-jd>div:not(.on){{visibility:hidden}}
.tt-jc{{font:inherit;font-size:calc(12.5px*var(--font-scale));color:var(--text);background:none;
  border:1px solid var(--tip-border);border-radius:999px;padding:3px 11px;cursor:pointer;
  transition:background .15s,border-color .15s}}
@media(hover:hover){{.tt-jc:hover{{background:var(--hs-hover)}}}}
.tt-jc.sel{{background:var(--hs-active);border-color:var(--hs-stroke);font-weight:500}}
.tt-jc.def::after{{content:"default";margin-left:6px;font-size:calc(10px*var(--font-scale));
  font-weight:400;color:var(--type-color)}}
/* Pins a shown jumper does not touch fade back. */
.tt-s [data-pin]{{transition:opacity .15s}}
.tt-s svg.pc-dim [data-pin]{{opacity:.3}}
.tt-s svg.pc-dim [data-pin].pc-on{{opacity:1}}
/* Centered with inset + auto margins rather than left:50%/translate: an
   absolutely positioned box's shrink-to-fit width is capped by the room to the
   right of its `left`, so the translate trick halved the pill and wrapped it
   onto five lines on a phone. */
.bb{{position:absolute;bottom:10px;left:0;right:0;margin:0 auto;width:fit-content;
  max-width:calc(100% - 20px);
  background:var(--tip-bg);color:var(--type-color);border:1px solid var(--tip-border);
  padding:7px 18px;border-radius:12px;font-size:calc(12px*var(--font-scale));font-family:var(--ui-font);
  box-shadow:0 2px 8px var(--tip-shadow);text-align:center;
  display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:4px 8px}}
.bb a{{color:var(--text);text-decoration:none;font-weight:500}}
.bb a:hover{{text-decoration:underline}}
.bb-h{{transition:opacity .35s ease}}
.bb-c::before{{content:"·";margin-right:8px}}
/* Narrow: hint and credit on their own lines, with no separator to dangle. */
@media(max-width:480px){{.bb{{flex-direction:column;gap:2px}}.bb-c::before{{content:none}}}}
/* hint_autohide: fade the hint (.hf), then drop it from layout (.hh) so the
   pill collapses to the credit. */
.bb.hf .bb-h{{opacity:0}}
.bb.hh .bb-h{{display:none}}
.bb.hh .bb-c::before{{content:none}}
/* Board-area buttons (fullscreen, list toggle), pinned to the top right of
   the board column rather than the image, so they stay put when the image
   sits lower in the column. */
.bd-btns{{position:absolute;top:10px;right:10px;z-index:600;display:flex;gap:8px}}
.bd-btns button{{width:36px;height:36px;padding:0;
  background:var(--tip-bg);border:1px solid var(--tip-border);border-radius:8px;
  cursor:pointer;box-shadow:0 2px 8px var(--tip-shadow);font-size:18px;font-family:inherit;
  color:var(--text);display:flex;align-items:center;justify-content:center;
  line-height:1;transition:background .15s;opacity:.85}}
.bd-btns button:hover{{opacity:1;background:var(--hs-hover)}}
.fs-btn svg{{width:18px;height:18px;display:block}}
.fs-btn .i-min{{display:none}}
:root.fs .fs-btn .i-max{{display:none}}
:root.fs .fs-btn .i-min{{display:block}}
.sb{{width:fit-content;max-width:var(--sb-max);height:calc(100% - 16px);flex-shrink:0;overflow:hidden;
  background:var(--tip-bg);border:1px solid var(--tip-border);border-radius:12px;
  margin:8px 8px 8px 0;box-shadow:0 2px 8px var(--tip-shadow);
  transition:max-width .2s ease,margin .2s ease,opacity .2s ease,border-width .2s ease}}
.sb.hid{{max-width:0;margin-right:0;margin-left:0;opacity:0;border-width:0}}
.sb-in{{width:max-content;min-width:9rem;max-width:var(--sb-max);height:100%;overflow-y:auto;padding:12px 0}}
.sb-in,.tt{{scrollbar-width:thin;scrollbar-color:var(--scroll-thumb) var(--scroll-track)}}
.sb-in::-webkit-scrollbar,.tt::-webkit-scrollbar{{width:8px;height:8px}}
.sb-in::-webkit-scrollbar-thumb,.tt::-webkit-scrollbar-thumb{{background:var(--scroll-thumb);border-radius:8px}}
.sb-in::-webkit-scrollbar-track,.tt::-webkit-scrollbar-track{{background:var(--scroll-track)}}
.sb-t{{font-weight:600;font-size:calc(13px*var(--font-scale));padding:0 14px 8px;
  border-bottom:1px solid var(--divider);margin-bottom:4px;color:var(--text)}}
.cl-i{{display:flex;align-items:center;
  padding:8px 14px;cursor:pointer;transition:background .15s;gap:8px}}
.cl-i:hover,.cl-i.active{{background:var(--hs-hover)}}
.cl-n{{font-weight:500;font-size:calc(13px*var(--font-scale))}}
.cl-t{{font-size:calc(11px*var(--font-scale));color:var(--type-color);white-space:nowrap;margin-left:auto}}
.cl-sym,.tt-sym{{display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;
  vertical-align:middle;width:var(--sym-size);font-size:var(--sym-size);line-height:1;color:var(--label-color)}}
.cl-sym svg,.tt-sym svg{{width:var(--sym-size);height:var(--sym-size);display:block}}
.tt-sym{{margin-right:6px}}
/* tooltip_placement="panel": the tooltip is a permanent box under the board
   (between board and list when stacked).  It shows the hint pill until a
   connector is hovered or tapped, then that connector's pinout. */
.tt.panel{{position:static;flex:none;align-self:stretch;width:auto;max-width:none;
  min-height:var(--panel-min,0px);max-height:none;margin:8px;opacity:1;pointer-events:auto;
  overflow:visible;overscroll-behavior:auto;
  border-radius:12px;display:grid;align-items:center;justify-items:center}}
/* Every connector's block is pre-rendered into the same grid cell, so the box
   is always as tall as the tallest of them: nothing ever scrolls or shifts. */
.tt.panel .tt-c{{grid-area:1/1;align-self:stretch;display:grid;width:100%}}
.tt.panel .tt-b{{grid-area:1/1;visibility:hidden}}
.tt.panel .tt-b.on{{visibility:visible}}
.tt.panel .bb{{grid-area:1/1;position:static;margin:0;border:0;background:none;box-shadow:none}}
.tt.panel.has .bb{{visibility:hidden}}
{behavior_css}
{diagram_css}
{navigation_css}
</style>
<script>
/* Theme sync: ?theme=dark|light forces a theme; otherwise follow the embedding
   page's toggle (MkDocs Material / Zensical set data-md-color-scheme on body,
   "slate" = dark) via same-origin parent access + MutationObserver, or a
   {{pinconnectTheme:"dark"|"light"}} postMessage for cross-origin embeds.
   With no signal, data-theme stays unset and prefers-color-scheme applies. */
(function(){{
  var root=document.documentElement;
  function apply(t){{
    if(t==='dark'||t==='light')root.setAttribute('data-theme',t);
    else root.removeAttribute('data-theme');
  }}
  window.addEventListener('message',function(e){{
    if(e.data&&typeof e.data==='object'&&'pinconnectTheme' in e.data)apply(e.data.pinconnectTheme);
  }});
  var forced=null;
  try{{forced=new URLSearchParams(location.search).get('theme')}}catch(err){{}}
  if(forced==='dark'||forced==='light'){{apply(forced);return}}
  function fromParent(){{
    try{{
      if(window.parent===window)return null;
      var pd=window.parent.document;
      var md=(pd.body&&pd.body.getAttribute('data-md-color-scheme'))||
             pd.documentElement.getAttribute('data-md-color-scheme');
      if(md)return md==='slate'?'dark':'light';
      var dt=pd.documentElement.getAttribute('data-theme')||
             (pd.body&&pd.body.getAttribute('data-theme'));
      if(dt==='dark'||dt==='light')return dt;
      if(pd.documentElement.classList.contains('dark')||
         (pd.body&&pd.body.classList.contains('dark')))return 'dark';
      return null;
    }}catch(err){{return null}}
  }}
  function sync(){{var t=fromParent();if(t)apply(t)}}
  sync();
  try{{
    if(window.parent!==window){{
      var pd=window.parent.document;
      var mo=new MutationObserver(sync);
      mo.observe(pd.documentElement,{{attributes:true}});
      if(pd.body)mo.observe(pd.body,{{attributes:true}});
    }}
  }}catch(err){{}}
}})();
</script>
</head>
<body>
<div class="bd">
  <div class="pw" id="pw">
    <img src="{image_path}" alt="{title}" width="{img_w}" height="{img_h}">
    <svg class="po" viewBox="0 0 {img_w} {img_h}" preserveAspectRatio="xMidYMid meet">
{hotspots}
    </svg>
{tooltip_in_board}
  </div>
  <div class="bd-btns">
    {navigation_buttons}
    {view_button}{export_button}
    <button class="fs-btn" id="fs-btn" title="Fullscreen" aria-label="Fullscreen">
      <svg class="i-max" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 3H5a2 2 0 0 0-2 2v3M16 3h3a2 2 0 0 1 2 2v3M8 21H5a2 2 0 0 1-2-2v-3M16 21h3a2 2 0 0 0 2-2v-3"/></svg>
      <svg class="i-min" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 3v3a2 2 0 0 1-2 2H3M21 8h-3a2 2 0 0 1-2-2V3M3 16h3a2 2 0 0 1 2 2v3M16 21v-3a2 2 0 0 1 2-2h3"/></svg>
    </button>
    <button class="sb-btn" id="sb-btn" title="Toggle connector list" aria-label="Toggle connector list">&#9776;</button>
  </div>
{tooltip_panel}
{diagram_view}
</div>
<div class="sb{sb_hidden}" id="sb">
  <div class="sb-in">
    <div class="sb-t">Connectors</div>
{connector_list}
  </div>
</div>
<script>
{connector_script}
const pw=document.getElementById('pw'),tt=document.getElementById('tt'),ttc=document.getElementById('tt-c'),
      sb=document.getElementById('sb'),sbBtn=document.getElementById('sb-btn');
let aId=null,pinned=false;
/* hint_autohide: after HINT_HIDE seconds on screen, or as soon as a connector
   is hovered or tapped, fade the hint and collapse the pill to its credit.
   0 = keep it. */
const HINT_HIDE={hint_autohide},bb=document.getElementById('bb');
let hintDone=false,hintTimer=null;
function hideHint(){{if(hintDone||!(HINT_HIDE>0))return;hintDone=true;
  bb.classList.add('hf');setTimeout(()=>{{bb.classList.add('hh');bb.classList.remove('hf')}},380)}}
/* Count from when the board is actually visible, not from load: an embed below
   the fold loads early (lazy iframes fetch well ahead of the viewport) and
   would otherwise lose its hint before the reader scrolls to it. */
function hintCountdown(){{if(hintTimer===null)hintTimer=setTimeout(hideHint,HINT_HIDE*1000)}}
if(HINT_HIDE>0){{
  if(window.IntersectionObserver){{try{{
    const io=new IntersectionObserver(es=>{{if(es.some(e=>e.isIntersecting)){{hintCountdown();io.disconnect()}}}});
    io.observe(pw);
  }}catch(e){{hintCountdown()}}}}else hintCountdown();
}}
/* When the list is stacked below the board, animate its height (expand down /
   shrink up) instead of snapping.  Embedded, the iframe auto-height tracks the
   animating body height frame-by-frame. */
const SB_STACK={sb_stack},SB_BP={sb_bp};
function sbAnim(){{return SB_STACK&&window.matchMedia('(max-width:'+SB_BP+'px)').matches}}
function sbEnd(cb){{let done=false;
  function h(e){{if(e&&e.propertyName&&e.propertyName!=='height')return;if(done)return;
    done=true;sb.removeEventListener('transitionend',h);cb()}}
  sb.addEventListener('transitionend',h);setTimeout(()=>h(),380)}}
function toggleSb(){{
  if(!sbAnim()){{sb.classList.toggle('hid');return}}
  const opening=sb.classList.contains('hid');sb.style.overflow='hidden';
  if(opening){{
    sb.classList.remove('hid');sb.style.height='0px';const t=sb.scrollHeight;void sb.offsetHeight;
    requestAnimationFrame(()=>{{sb.style.transition='height .28s ease';sb.style.height=t+'px'}});
    sbEnd(()=>{{sb.style.height='';sb.style.transition='';sb.style.overflow=''}});
  }}else{{
    sb.style.height=sb.scrollHeight+'px';void sb.offsetHeight;
    requestAnimationFrame(()=>{{sb.style.transition='height .28s ease';sb.style.height='0px'}});
    sbEnd(()=>{{sb.classList.add('hid');sb.style.height='';sb.style.transition='';sb.style.overflow=''}});
  }}
}}
sbBtn.addEventListener('click',e=>{{e.stopPropagation();toggleSb();reflow();}});
/* Fullscreen button: the Fullscreen API where available (an embed needs
   allowfullscreen on its iframe); otherwise -- iPhone Safari, or an embed
   without that permission -- open the standalone page in a new tab, which
   gets the whole screen and pinch-zoom.  Removed when neither can work. */
const FS_BTN={fs_btn},fsBtn=document.getElementById('fs-btn'),EMBEDDED=window.parent!==window;
function fsEl(){{return document.fullscreenElement||document.webkitFullscreenElement||null}}
function fsApi(){{return !!(document.fullscreenEnabled||document.webkitFullscreenEnabled)}}
function openFull(){{
  const u=new URL(location.href);
  if(document.getElementById('view-switch'))u.searchParams.set('view',document.documentElement.dataset.view);
  u.searchParams.set('theme',document.documentElement.getAttribute('data-theme')||
    (matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light'));
  window.open(u.href,'_blank','noopener');
}}
if(!FS_BTN||(!fsApi()&&!EMBEDDED))fsBtn.remove();
else fsBtn.addEventListener('click',e=>{{e.stopPropagation();
  if(fsEl()){{(document.exitFullscreen||document.webkitExitFullscreen).call(document);return}}
  if(!fsApi()){{openFull();return}}
  const de=document.documentElement,p=(de.requestFullscreen||de.webkitRequestFullscreen).call(de);
  if(p&&p.catch)p.catch(openFull);
}});
function fsChange(){{document.documentElement.classList.toggle('fs',!!fsEl());reflow()}}
document.addEventListener('fullscreenchange',fsChange);document.addEventListener('webkitfullscreenchange',fsChange);
/* Match by data-id in JS rather than a `[data-id="..."]` selector, so an id
   containing a quote or backslash can't produce an invalid selector (which
   throws and kills hover/click for that connector). */
function hs(id){{return [...document.querySelectorAll('.hs')].find(e=>e.dataset.id===id)||null}}
function li(id){{return [...document.querySelectorAll('.cl-i')].find(e=>e.dataset.id===id)||null}}
function mark(id){{const h=hs(id),l=li(id);if(h)h.classList.add('active');if(l)l.classList.add('active')}}
function unmark(){{document.querySelectorAll('.hs.active,.cl-i.active').forEach(e=>e.classList.remove('active'))}}
function esc(s){{return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
  .replace(/>/g,'&gt;').replace(/"/g,'&quot;')}}
/* meta and svg are both empty for a connector whose type draws nothing (the
   "none" style): such a block is just a name and a description, so the type
   line and the drawing slot are left out rather than rendered blank. */
function block(d){{
  let dh=d.description?`<div class="tt-d">${{esc(d.description)}}</div>`:'';
  let mh=d.meta?`<span class="tt-t">${{esc(d.meta)}}</span>`:'';
  let sh=d.svg?`<div class="tt-s">${{d.svg}}</div>`:'';
  return `<div class="tt-h"><span class="tt-n">${{d.symbol||''}}${{esc(d.name)}}</span>`+mh+
    `<button class="tt-x" type="button" title="Close" aria-label="Close">&times;</button></div>`+
    sh+(d.jumpers||'')+dh;
}}
/* Jumper settings.  Each group (.tt-jg) holds the setting it shows in
   data-cur.  jDraw shows those settings' caps -- a hovered button stands in for
   its group's choice -- dims the pins none of them bridge, and marks the
   buttons and the shown description. */
function jDraw(b,hov){{
  const act=new Set(),svg=b.querySelector('.tt-s>svg');
  b.querySelectorAll('.tt-jg').forEach(g=>{{
    const s=hov&&hov.closest('.tt-jg')===g?hov.dataset.s:g.dataset.cur;act.add(s);
    g.querySelectorAll('.tt-jc').forEach(c=>c.classList.toggle('sel',c.dataset.s===g.dataset.cur));
    g.querySelectorAll('.tt-jd>[data-s]').forEach(t=>t.classList.toggle('on',t.dataset.s===s));
  }});
  drawJumperCaps(svg,act);
}}
function drawJumperCaps(svg,act){{
  if(!svg)return;
  const on=new Set();
  svg.querySelectorAll('[data-setting]').forEach(e=>{{
    if(!act.has(e.dataset.setting)){{e.setAttribute('display','none');return}}
    e.removeAttribute('display');e.dataset.pins.split(' ').forEach(p=>on.add(p));
  }});
  svg.classList.toggle('pc-dim',on.size>0);
  svg.querySelectorAll('[data-pin]').forEach(e=>e.classList.toggle('pc-on',on.has(e.dataset.pin)));
}}
/* Every open starts from the defaults: this is a reference, not a configurator. */
function jReset(b){{if(!b)return;b.querySelectorAll('.tt-jg').forEach(g=>{{g.dataset.cur=g.dataset.def}});jDraw(b)}}
function jBox(c){{return c.closest('.tt-b')||ttc}}
ttc.addEventListener('click',e=>{{if(e.target.closest('.tt-x')){{e.stopPropagation();hide();return}}
  const c=e.target.closest('.tt-jc');if(c&&pinned){{c.closest('.tt-jg').dataset.cur=c.dataset.s;jDraw(jBox(c))}}}});
ttc.addEventListener('pointerover',e=>{{const c=e.target.closest('.tt-jc');if(c&&pinned&&e.pointerType!=='touch')jDraw(jBox(c),c)}});
ttc.addEventListener('pointerout',e=>{{const c=e.target.closest('.tt-jc');if(c&&e.pointerType!=='touch')jDraw(jBox(c))}});
function blk(id){{return [...ttc.querySelectorAll('.tt-b')].find(b=>b.dataset.id===id)||null}}
function show(id,el){{
  const d=C[id]; if(!d) return; hideHint();
  if(PANEL){{
    /* Panel mode: every block is already in the box; showing one just makes
       it visible in place of the hint pill (the .has class). */
    ttc.querySelectorAll('.tt-b.on').forEach(b=>b.classList.remove('on'));
    const b=blk(id);if(b)b.classList.add('on');
    jReset(b);
    tt.classList.add('has');
  }}else{{
    clearTimeout(ttOff); tt.classList.remove('off');
    ttc.innerHTML=block(d);
    jReset(ttc);
    pos(el);
  }}
  tt.classList.add('vis'); tt.classList.toggle('pin',pinned); aId=id;
  relayout();
  /* Jumper buttons only work in a pinned tooltip, so keep them out of the Tab
     order until then: pointer-events never stopped the keyboard. */
  ttc.querySelectorAll('.tt-jc').forEach(c=>{{c.tabIndex=pinned?0:-1}});
}}
/* A hidden tooltip leaves the layout once its fade is over, so one parked under
   the board can't hold an embed's height open; relayout() tells the embed's
   height script to re-measure around both changes. */
let ttOff=null;
function hide(){{tt.classList.remove('vis','pin','has');unmark();aId=null;pinned=false;
  if(PANEL){{ttc.querySelectorAll('.tt-b.on').forEach(b=>b.classList.remove('on'));return}}
  clearTimeout(ttOff);ttOff=setTimeout(()=>{{if(!tt.classList.contains('vis')){{tt.classList.add('off');relayout()}}}},180)}}
function relayout(){{try{{dispatchEvent(new Event('pinconnect-relayout'))}}catch(e){{}}}}
/* Scale the tooltip's connector drawing off the connector's box on the board:
   the drawing's long side tracks TT_BOX x the box's on-screen long side, so it
   shrinks with the board instead of holding its generated pixel size and
   swamping a small screen.  Only the width is set -- the stylesheet's
   height:auto keeps the aspect ratio and its max-* caps still apply.  Clamped to
   the natural size (never upscale) and to TT_MIN of it (labels stay readable). */
const TT_BOX={tt_box_scale},TT_MIN={tt_min_scale};
const TT_PLACE='{tt_place}',TT_BP={tt_bp},PANEL=TT_PLACE==='panel';
/* Panel mode: render every connector into the box up front, stacked in one
   grid cell, so the box is as tall as the tallest and never has to scroll. */
if(PANEL)ttc.innerHTML=Object.keys(C).map(id=>`<div class="tt-b" data-id="${{esc(id)}}">${{block(C[id])}}</div>`).join('');
/* Viewport height that matters: the embedding page's when it can be read
   (same origin), else our own. */
function vpH(){{try{{if(window.frameElement&&!fsEl())return parent.innerHeight}}catch(e){{}}return innerHeight}}
/* Park the tooltip under the board instead of beside its connector: always
   for "below", never for "float", and for "auto" on screens up to TT_BP wide
   whenever the board is short enough that a tooltip under it stays in view.
   (Beside a board that fills the screen -- a phone held sideways -- "below"
   would land off screen, so that keeps floating.) */
function belowMode(){{
  if(TT_PLACE==='below')return true;
  if(TT_PLACE!=='auto')return false;
  if(!matchMedia('(max-width:'+TT_BP+'px)').matches)return false;
  return pw.getBoundingClientRect().height<=vpH()*0.6;
}}
function fit(el){{
  const g=tt.querySelector('.tt-s>svg');if(!g||!TT_BOX)return;
  const nw=+g.getAttribute('width'),nh=+g.getAttribute('height');
  const rect=el.getBoundingClientRect(),box=Math.max(rect.width,rect.height);
  if(!(nw>0&&nh>0))return;
  const s=Math.max(TT_MIN,Math.min(1,TT_BOX*box/Math.max(nw,nh)));
  g.style.width=(nw*s).toFixed(1)+'px';
}}
function pos(el){{
  fit(el);
  tt.style.left='0';tt.style.top='0';tt.style.visibility='hidden';tt.classList.add('vis');
  const wr=pw.getBoundingClientRect(),tr=tt.getBoundingClientRect();
  const spot=el.getBoundingClientRect(),pt=spot.top-wr.top,
        pcx=spot.left+spot.width/2-wr.left,pb=spot.bottom-wr.top;
  let l=pcx-tr.width/2,t=0,below=false;
  if(belowMode()){{
    /* Under the board -- and under the hint pill too when that sits in flow
       beneath the board, so the pill isn't left half covered. */
    const bd=pw.parentElement,br=bd.getBoundingClientRect();
    const base=getComputedStyle(bb).position==='static'?bb.getBoundingClientRect().bottom:wr.bottom;
    t=base-wr.top+10;
    /* Side by side the board area clips its overflow, so only go below when
       the tooltip really fits there. */
    below=getComputedStyle(bd).overflowY==='visible'||wr.top+t+tr.height<=br.bottom-6;
  }}
  if(!below){{
    t=pb+10;
    if(t+tr.height>wr.height+20) t=pt-tr.height-10;
    if(t<0) t=10;
  }}
  l=Math.max(6,Math.min(l,wr.width-tr.width-6));
  tt.classList.toggle('below',below);
  tt.style.left=l+'px';tt.style.top=t+'px';tt.style.visibility='';
}}
document.querySelectorAll('.hs').forEach(el=>{{
  const id=el.dataset.id;
  el.addEventListener('pointerenter',e=>{{if(e.pointerType!=='touch'&&!pinned){{mark(id);show(id,el)}}}});
  el.addEventListener('pointerleave',e=>{{if(e.pointerType!=='touch'&&!pinned){{unmark();hide()}}}});
  el.addEventListener('click',e=>{{e.stopPropagation();if(pinned&&aId===id){{hide();return}}
    hide();pinned=true;mark(id);show(id,el)}});
}});
document.querySelectorAll('.cl-i').forEach(el=>{{
  const id=el.dataset.id;
  el.addEventListener('pointerenter',e=>{{if(e.pointerType!=='touch'&&!pinned){{const h=hs(id);if(h){{mark(id);show(id,h)}}}}}});
  el.addEventListener('pointerleave',e=>{{if(e.pointerType!=='touch'&&!pinned){{unmark();hide()}}}});
  el.addEventListener('click',e=>{{e.stopPropagation();const h=hs(id);if(!h)return;
    if(pinned&&aId===id){{hide();return}}hide();pinned=true;mark(id);show(id,h)}});
}});
document.addEventListener('click',e=>{{
  if(document.documentElement.dataset.view==='diagram')return;
  if(pinned&&!tt.contains(e.target)&&!e.target.closest('.cl-i')&&!e.target.closest('.hs'))hide();
}});
document.querySelectorAll('.hs').forEach(el=>{{el.classList.add('pulse');setTimeout(()=>el.classList.remove('pulse'),2000)}});
function reflow(){{if(document.documentElement.dataset.view!=='diagram'&&aId&&!PANEL){{const el=hs(aId);if(el)pos(el)}}}}
window.addEventListener('resize',reflow);
/* Re-fit a pinned tooltip once the sidebar's show/hide transition settles the
   board layout -- the immediate reflow above runs before the .2s transition. */
sb.addEventListener('transitionend',reflow);
/* The board also resizes without a window resize (sidebar toggle, iframe
   auto-height, container reflow) -- re-fit the tooltip whenever it does. */
if(window.ResizeObserver){{try{{new ResizeObserver(reflow).observe(pw)}}catch(e){{}}}}
</script>
{diagram_script}{export_dialog}
{height_script}
</body>
</html>
'''
