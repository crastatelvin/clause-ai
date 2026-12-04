"""Plain-text decoding with a deterministic fallback chain."""

from __future__ import annotations

from dataclasses import dataclass

from .errors import DocumentCorrupt


@dataclass(frozen=True, slots=True)
class DecodedText:
    text: str
    encoding: str


def decode_text(data: bytes) -> DecodedText:
    """Decode bytes as UTF (BOM-aware), then Windows-1252, then Latin-1.

    Contracts are overwhelmingly UTF-8 or a Windows codepage. Latin-1 is the
    final fallback because it cannot fail, so a single odd byte never makes a
    readable document unparseable.
    """
    if not data:
        return DecodedText(text="", encoding="utf-8")

    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return DecodedText(text=_decode(data, "utf-32"), encoding="utf-32")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return DecodedText(text=_decode(data, "utf-16"), encoding="utf-16")

    try:
        # Parse the BOM if present, but report the family name users recognise.
        return DecodedText(text=data.decode("utf-8-sig"), encoding="utf-8")
    except UnicodeDecodeError:
        pass
    for encoding in ("cp1252", "latin-1"):
        try:
            return DecodedText(text=data.decode(encoding), encoding=encoding)
        except UnicodeDecodeError:
            continue

    raise DocumentCorrupt("could not decode the text file")  # pragma: no cover


def _decode(data: bytes, encoding: str) -> str:
    try:
        return data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise DocumentCorrupt(f"file is not valid {encoding}", detail=str(exc)) from exc


def extract_text(data: bytes) -> DecodedText:
    decoded = decode_text(data)
    if "\x00" in decoded.text:
        raise DocumentCorrupt(
            "file appears to be binary, not text",
            detail="decoded content contains NUL bytes",
        )
    return decoded


__all__ = ["DecodedText", "decode_text", "extract_text"]
