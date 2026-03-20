from __future__ import annotations

import base64
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path

from logger import log


@dataclass
class ParsedInput:
    text: str = ""
    images: list[dict] = field(default_factory=list)  # Claude vision content blocks
    source_name: str = ""


def parse_file(path: Path) -> ParsedInput:
    """Parse a file into normalized text + images for Claude consumption."""
    ext = path.suffix.lower()
    log.info(f"Parsing input file: {path.name} (type: {ext})")

    if ext in (".md", ".txt", ".json", ".yaml", ".yml", ".toml"):
        return ParsedInput(
            text=path.read_text(encoding="utf-8"),
            source_name=path.name,
        )

    if ext == ".pdf":
        return _parse_pdf(path)

    if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
        return _parse_image(path)

    if ext == ".docx":
        return _parse_docx(path)

    # Fallback: try reading as text
    log.warning(f"Unknown file type {ext}, attempting text read")
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        return ParsedInput(text=text, source_name=path.name)
    except Exception as e:
        log.error(f"Failed to read {path}: {e}")
        return ParsedInput(text=f"[Could not read file: {path.name}]", source_name=path.name)


def parse_text(text: str, source_name: str = "direct-input") -> ParsedInput:
    """Wrap raw text into a ParsedInput."""
    return ParsedInput(text=text, source_name=source_name)


def _parse_pdf(path: Path) -> ParsedInput:
    import fitz  # PyMuPDF

    doc = fitz.open(str(path))
    pages = []
    for i, page in enumerate(doc):
        text = page.get_text()
        if text.strip():
            pages.append(f"--- Page {i + 1} ---\n{text}")
    doc.close()
    return ParsedInput(text="\n\n".join(pages), source_name=path.name)


def _parse_image(path: Path) -> ParsedInput:
    data = base64.b64encode(path.read_bytes()).decode()
    mime = mimetypes.guess_type(str(path))[0] or "image/png"
    image_block = {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": mime,
            "data": data,
        },
    }
    return ParsedInput(
        text="[See attached image — extract all requirements, UI layout, and architecture details from it]",
        images=[image_block],
        source_name=path.name,
    )


def _parse_docx(path: Path) -> ParsedInput:
    from docx import Document

    doc = Document(str(path))
    paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
    return ParsedInput(text="\n\n".join(paragraphs), source_name=path.name)


def to_claude_content(parsed: ParsedInput) -> list:
    """Convert ParsedInput to Claude API user content blocks."""
    content = []
    for img in parsed.images:
        content.append(img)
    if parsed.text:
        content.append({"type": "text", "text": parsed.text})
    return content
