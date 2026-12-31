"""Ingesta de archivos (.txt, .md, .pdf, .srt, .vtt) y texto libre + limpieza YouTube y chunking."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

from src.database.repositories import GorkiaRepository

SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf", ".srt", ".vtt"}

_YT_TIME_LINE_RE = re.compile(r"^\s*(?:\d{1,2}:)?\d{1,2}:\d{2}\s*$")
_DATE_IN_NAME_RE = re.compile(r"(20\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])")


@dataclass
class IngestionResult:
    source_id: int
    title: str
    chunk_count: int
    char_count: int
    duplicate_of: dict | None = None


def compute_content_hash(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text.strip())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def infer_date_from_filename(filename: str) -> str:
    """Detecta fechas YYYY-MM-DD o YYYYMMDD en nombres de archivos de transcripción."""
    m = _DATE_IN_NAME_RE.search(filename)
    if not m:
        return ""
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def clean_pasted_youtube_transcript(raw: str) -> str:
    """Limpia transcripciones pegadas directamente desde el panel de YouTube (líneas 01:23 / 1:04:12)."""
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    time_lines = sum(1 for ln in lines if _YT_TIME_LINE_RE.match(ln))
    # Solo aplicar si realmente parece una transcripción con múltiples marcas de tiempo sueltas
    if time_lines < 4:
        return raw.replace("\r\n", "\n").strip()

    cleaned_lines: list[str] = []
    prev = ""
    for ln in lines:
        s = ln.strip()
        if not s or _YT_TIME_LINE_RE.match(s):
            continue
        if s != prev:
            cleaned_lines.append(s)
            prev = s

    paragraphs: list[str] = []
    buf: list[str] = []
    for item in cleaned_lines:
        buf.append(item)
        if len(" ".join(buf)) >= 380 and (len(buf) >= 6 or item.endswith((".", "?", "!"))):
            paragraphs.append(" ".join(buf))
            buf = []
    if buf:
        paragraphs.append(" ".join(buf))
    return "\n\n".join(paragraphs)


def clean_subtitle_text(raw: str) -> str:
    """Limpia archivos .srt / .vtt manteniendo bloques legibles sin timestamps ni etiquetas HTML."""
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cleaned: list[str] = []
    timestamp_re = re.compile(
        r"^\s*\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}"
    )
    tag_re = re.compile(r"<[^>]+>")

    prev_line = ""
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.upper().startswith("WEBVTT") or stripped.startswith("NOTE"):
            continue
        if stripped.isdigit():
            continue
        if timestamp_re.match(stripped):
            continue
        text = tag_re.sub("", stripped).strip()
        if text and text != prev_line:
            cleaned.append(text)
            prev_line = text

    paragraphs: list[str] = []
    buf: list[str] = []
    for item in cleaned:
        buf.append(item)
        if len(buf) >= 8 or item.endswith((".", "?", "!")):
            if len(" ".join(buf)) >= 320:
                paragraphs.append(" ".join(buf))
                buf = []
    if buf:
        paragraphs.append(" ".join(buf))
    return "\n\n".join(paragraphs)


def extract_text_from_file(file_path: Path) -> tuple[str, str]:
    """Extrae texto limpio de .txt, .md, .pdf, .srt o .vtt y devuelve (texto, source_type)."""
    ext = file_path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Formato no soportado ({ext}). Formatos admitidos: .txt, .md, .pdf, .srt, .vtt"
        )

    if ext == ".pdf":
        reader = PdfReader(str(file_path))
        pages: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").strip()
            if page_text:
                pages.append(f"[Página {idx}]\n{page_text}")
        full_text = "\n\n".join(pages).strip()
        if not full_text:
            raise ValueError(
                f"No se pudo extraer texto de '{file_path.name}' (puede ser un PDF escaneado como imagen)."
            )
        return full_text, "pdf"

    try:
        raw = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = file_path.read_text(encoding="latin-1", errors="replace")

    if ext in (".srt", ".vtt"):
        return clean_subtitle_text(raw), ext.lstrip(".")

    return clean_pasted_youtube_transcript(raw), ext.lstrip(".")


def chunk_text(
    text: str,
    *,
    chunk_size: int = 1200,
    overlap: int = 200,
) -> list[tuple[int, str, int, int]]:
    """Divide texto en fragmentos manejables con solapamiento respetando párrafos/frases."""
    cleaned = text.strip()
    if not cleaned:
        return []

    if len(cleaned) <= chunk_size:
        return [(0, cleaned, 0, len(cleaned))]

    chunks: list[tuple[int, str, int, int]] = []
    total_len = len(cleaned)
    start = 0
    idx = 0

    while start < total_len:
        end = min(start + chunk_size, total_len)

        if end < total_len:
            window = cleaned[start:end]
            cut = -1
            min_cut = int(chunk_size * 0.55)
            for sep in ("\n\n", "\n", ". ", "? ", "! ", "; ", " "):
                pos = window.rfind(sep)
                if pos >= min_cut:
                    cut = pos + len(sep)
                    break
            if cut != -1:
                end = start + cut

        fragment = cleaned[start:end].strip()
        if fragment:
            chunks.append((idx, fragment, start, end))
            idx += 1

        if end >= total_len:
            break

        next_start = max(end - overlap, start + 1)
        if next_start > 0 and next_start < total_len and cleaned[next_start - 1] not in " \n\t":
            space_pos = cleaned.find(" ", next_start, min(next_start + 40, total_len))
            if space_pos != -1:
                next_start = space_pos + 1
        start = next_start

    return chunks


def ingest_text(
    repo: GorkiaRepository,
    *,
    title: str,
    raw_content: str,
    source_type: str = "transcript",
    origin_tag: str = "YouTube @eldividendo3101",
    source_url: str = "",
    source_date: str = "",
    file_name: str = "",
    speaker_mode: str = "solo_gorka",
    other_speakers: str = "",
    authority_level: int = 1,
    extraction_focus: str = "general",
    custom_instructions: str = "",
    allow_duplicate: bool = False,
) -> IngestionResult:
    """Limpia, trocea e indexa en SQLite FTS5 una fuente nueva."""
    cleaned = clean_pasted_youtube_transcript(raw_content)
    if not cleaned:
        raise ValueError("El contenido de la fuente está vacío.")

    content_hash = compute_content_hash(cleaned)
    if not allow_duplicate:
        existing = repo.find_source_by_hash(content_hash)
        if existing:
            return IngestionResult(
                source_id=int(existing["id"]),
                title=str(existing["title"]),
                chunk_count=0,
                char_count=len(cleaned),
                duplicate_of=existing,
            )

    chunks = chunk_text(cleaned)
    source_id = repo.add_source_with_chunks(
        title=title.strip() or "Fuente sin título",
        source_type=source_type,
        origin_tag=origin_tag,
        source_url=source_url,
        source_date=source_date,
        file_name=file_name,
        speaker_mode=speaker_mode,
        other_speakers=other_speakers,
        authority_level=authority_level,
        extraction_focus=extraction_focus,
        custom_instructions=custom_instructions,
        raw_content=cleaned,
        content_hash=content_hash,
        chunks=chunks,
    )
    return IngestionResult(
        source_id=source_id,
        title=title.strip() or "Fuente sin título",
        chunk_count=len(chunks),
        char_count=len(cleaned),
    )


def ingest_file(
    repo: GorkiaRepository,
    file_path: Path,
    *,
    title: str | None = None,
    origin_tag: str = "YouTube @eldividendo3101",
    source_url: str = "",
    source_date: str = "",
    speaker_mode: str = "solo_gorka",
    other_speakers: str = "",
    authority_level: int = 1,
    extraction_focus: str = "general",
    custom_instructions: str = "",
    allow_duplicate: bool = False,
) -> IngestionResult:
    text, source_type = extract_text_from_file(file_path)
    resolved_title = (title or "").strip() or file_path.stem.replace("_", " ").strip()
    resolved_date = source_date.strip() or infer_date_from_filename(file_path.name)
    return ingest_text(
        repo,
        title=resolved_title,
        raw_content=text,
        source_type=source_type,
        origin_tag=origin_tag,
        source_url=source_url,
        source_date=resolved_date,
        file_name=file_path.name,
        speaker_mode=speaker_mode,
        other_speakers=other_speakers,
        authority_level=authority_level,
        extraction_focus=extraction_focus,
        custom_instructions=custom_instructions,
        allow_duplicate=allow_duplicate,
    )


def scan_inbox_files(inbox_dir: Path) -> list[Path]:
    """Lista archivos compatibles presentes en la carpeta portable inbox_contexto/."""
    if not inbox_dir.exists() or not inbox_dir.is_dir():
        return []
    return [
        p
        for p in sorted(inbox_dir.iterdir())
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
