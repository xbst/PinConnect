"""Read a PinConnect page as data. Never run its scripts or open referenced files."""
from __future__ import annotations

import base64
import json
import math
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from .config import Board, board_toml, parse_board


@dataclass
class Recovery:
    board: Board
    image: bytes | None
    mime: str
    warnings: list[str]


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.source: str | None = None
        self.photo: dict | None = None
        self.hotspots: dict[str, dict] = {}
        self.records: dict | None = None
        self._in_board = False
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("name") == "pinconnect-source":
            if self.source is not None:
                raise ValueError("Multiple PinConnect source records in one page.")
            self.source = a.get("content") or ""
        elif tag == "div" and a.get("id") == "pw":
            self._in_board = True
        elif tag == "img" and self._in_board and self.photo is None:
            self.photo = a
        elif tag == "rect" and self._in_board and a.get("class") == "hs":
            self.hotspots[a["data-id"]] = a
        elif tag == "script":
            self._in_script = True

    def handle_endtag(self, tag):
        if tag == "div":
            self._in_board = False
        elif tag == "script":
            self._in_script = False

    def handle_data(self, data):
        if self.source is not None or not self._in_script:
            return
        # Older pages begin a script with a JSON literal. Read only that
        # literal, even if the rest of the script has been modified.
        match = re.match(r"\s*const\s+(C|diagramRecords)\s*=\s*", data)
        if match:
            records, _ = json.JSONDecoder().raw_decode(data, match.end())
            if match[1] == "diagramRecords":
                records = {r["id"]: r for r in records}
            self.records = records


_EXTENSIONS = {
    "image/png": ("png",), "image/jpeg": ("jpg", "jpeg", "jfif"),
    "image/webp": ("webp",), "image/gif": ("gif",), "image/bmp": ("bmp",),
    "image/avif": ("avif",), "image/svg+xml": ("svg",), "image/tiff": ("tif", "tiff"),
    "image/heic": ("heic",), "image/x-icon": ("ico",), "image/apng": ("apng",),
    "image/vnd.microsoft.icon": ("ico",), "image/heif": ("heif",), "image/jxl": ("jxl",),
}


def _image_name(path: str, mime: str) -> str:
    """An untrusted page may suggest a leaf name, never a directory or executable."""
    name = re.split(r"[/\\]", path)[-1]
    stem, dot, ext = name.rpartition(".")
    stem = (stem if dot else name).strip(" .")
    if (not stem or len(stem.encode("utf-8")) > 180
            or re.search(r'[\x00-\x1f<>:"|?*\u202a-\u202e]', stem)
            or re.match(r"(?i)^(?:con|prn|aux|nul|com\d|lpt\d)(?:[ .]|$)", stem)):
        stem = "board"
    allowed = _EXTENSIONS.get(mime, ("bin",))
    return f"{stem}.{ext if ext.lower() in allowed else allowed[0]}"


def _validate(board: Board) -> None:
    # The TOML loader checks required keys, enums and jumper relationships.
    # Also check values normally consumed by the renderer before they can
    # become markup or enter the designer's model.
    strings = [board.title, board.image, board.theme, board.theme_dir, board.connector_dir]
    numbers = [board.width, board.height]
    for c in board.connectors:
        if not c.id:
            raise ValueError("Missing connector ID.")
        strings.extend((c.id, c.name, c.type, c.description, c.symbol))
        numbers.extend((c.x1, c.y1, c.x2, c.y2))
        for pin in c.pins:
            strings.extend((pin.name, pin.color))
            numbers.append(pin.row)
    if not all(isinstance(v, str) for v in strings):
        raise ValueError("Expected text in the recovered board.")
    if not all(type(v) in (int, float) and math.isfinite(v) for v in numbers):
        raise ValueError("Invalid board dimensions, hotspot coordinates or pin row.")


def recover_html(html: str) -> Recovery:
    """Recover editable fields and the original image bytes, if present."""
    page = _Page()
    warnings: list[str] = []
    try:
        page.feed(html)
        page.close()
        if not page.photo or not page.photo.get("src"):
            raise ValueError("No PinConnect board image reference found.")
        src = page.photo["src"]
        if page.source is not None:
            version, _, data = page.source.partition(":")
            if version != "1":
                raise ValueError("Unsupported PinConnect source version.")
            board = parse_board(base64.b64decode(data, validate=True).decode("utf-8"))
        else:
            from .legacy_html import reconstruct
            board = reconstruct(html, page.photo, page.hotspots, page.records, warnings)
            # Apply the same board checks as a new page.
            board = parse_board(board_toml(board))
        _validate(board)
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError) as e:
        raise ValueError("Invalid or incomplete PinConnect board data.") from e

    if src[:5].lower() != "data:":
        warnings.append(f"This page links to {board.image!r}. Supply the image separately.")
        return Recovery(board, None, "", warnings)

    header, _, encoded = src.partition(",")
    mime = header[5:].split(";")[0].lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    if not header.lower().endswith(";base64") or not encoded:
        raise ValueError("Unsupported embedded board image. Expected a base64 image.")
    if mime not in _EXTENSIONS:
        # The CLI uses application/octet-stream for unknown file extensions.
        # Keep the bytes without trusting the page to choose a file extension.
        if mime != "application/octet-stream" and not re.fullmatch(r"image/[a-z0-9.+-]+", mime):
            raise ValueError("Expected an embedded board image.")
        warnings.append("Unknown image format. The image was recovered with a .bin extension.")
    try:
        image = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise ValueError("Invalid base64 in the embedded board image.") from None
    board.image = _image_name(board.image, mime)
    return Recovery(board, image, mime, warnings)
