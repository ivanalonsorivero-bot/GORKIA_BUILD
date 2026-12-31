"""Extracción ligera de transcripciones y metadatos desde URLs de YouTube (sin descargar vídeo)."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx

try:
    from youtube_transcript_api import YouTubeTranscriptApi
except ImportError:  # pragma: no cover
    YouTubeTranscriptApi = None  # type: ignore[assignment]


class YouTubeTranscriptError(RuntimeError):
    """Error controlado al descargar la transcripción de un vídeo de YouTube."""


@dataclass
class YouTubeTranscriptData:
    video_id: str
    canonical_url: str
    title: str
    channel_name: str
    publish_date: str
    language: str
    is_generated: bool
    transcript_text: str
    snippet_count: int


_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_NOISE_TAG_RE = re.compile(r"\[(?:música|musica|aplausos|risas|music|applause)\]", re.IGNORECASE)
_PUBLISH_DATE_PATTERNS = [
    re.compile(r'"publishDate"\s*:\s*"(\d{4}-\d{2}-\d{2})'),
    re.compile(r'"uploadDate"\s*:\s*"(\d{4}-\d{2}-\d{2})'),
    re.compile(r'itemprop="datePublished"\s+content="(\d{4}-\d{2}-\d{2})'),
    re.compile(r'itemprop="uploadDate"\s+content="(\d{4}-\d{2}-\d{2})'),
]


def extract_youtube_video_id(url_or_id: str) -> str:
    """Extrae el ID de 11 caracteres desde cualquier URL de YouTube (watch, youtu.be, live, shorts, embed)."""
    raw = (url_or_id or "").strip()
    if not raw:
        raise YouTubeTranscriptError("Introduce una URL de YouTube válida.")

    if _VIDEO_ID_RE.match(raw):
        return raw

    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw

    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    path = parsed.path or ""

    if host in ("youtu.be", "www.youtu.be"):
        candidate = path.strip("/").split("/")[0]
        if _VIDEO_ID_RE.match(candidate):
            return candidate

    if "youtube.com" in host or "youtube-nocookie.com" in host:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            candidate = qs["v"][0].strip()
            if _VIDEO_ID_RE.match(candidate):
                return candidate

        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("live", "shorts", "embed", "v"):
            candidate = parts[1].strip()
            if _VIDEO_ID_RE.match(candidate):
                return candidate

    raise YouTubeTranscriptError(
        "No se pudo reconocer un vídeo de YouTube en esa URL.\n"
        "Ejemplos válidos: https://www.youtube.com/watch?v=... , https://youtu.be/... o https://www.youtube.com/live/..."
    )


def fetch_youtube_metadata(video_id: str, timeout: float = 12.0) -> tuple[str, str, str]:
    """Obtiene (título, canal, fecha_YYYY_MM_DD) vía oEmbed y metadatos ligeros HTML."""
    canonical = f"https://www.youtube.com/watch?v={video_id}"
    title = ""
    channel_name = ""
    publish_date = ""

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "es-ES,es;q=0.9,en;q=0.7",
    }

    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            # 1. oEmbed: título y canal casi instantáneos
            try:
                r_oe = client.get(
                    "https://www.youtube.com/oembed",
                    params={"url": canonical, "format": "json"},
                )
                if r_oe.is_success:
                    data = r_oe.json()
                    title = str(data.get("title", "")).strip()
                    channel_name = str(data.get("author_name", "")).strip()
            except Exception:  # noqa: BLE001
                pass

            # 2. Página watch: extraer fecha de publicación (YYYY-MM-DD)
            try:
                r_page = client.get(canonical)
                if r_page.is_success:
                    body = r_page.text
                    for pat in _PUBLISH_DATE_PATTERNS:
                        m = pat.search(body)
                        if m:
                            publish_date = m.group(1)
                            break
                    if not title:
                        tm = re.search(r"<title>(.*?)</title>", body, re.IGNORECASE | re.DOTALL)
                        if tm:
                            title = html.unescape(tm.group(1)).replace(" - YouTube", "").strip()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass

    return title, channel_name, publish_date


def format_transcript_snippets(snippets: list[str]) -> str:
    """Agrupa líneas de subtítulos en párrafos limpios y legibles para FTS5 y el LLM."""
    cleaned: list[str] = []
    prev = ""
    for raw in snippets:
        txt = html.unescape(str(raw or "")).replace("\n", " ").strip()
        txt = _NOISE_TAG_RE.sub("", txt)
        txt = re.sub(r"\s+", " ", txt).strip()
        if txt and txt != prev:
            cleaned.append(txt)
            prev = txt

    paragraphs: list[str] = []
    buf: list[str] = []
    for piece in cleaned:
        buf.append(piece)
        joined = " ".join(buf)
        if len(joined) >= 420 and (len(buf) >= 7 or piece.endswith((".", "?", "!"))):
            paragraphs.append(joined)
            buf = []
    if buf:
        paragraphs.append(" ".join(buf))
    return "\n\n".join(paragraphs)


def fetch_youtube_transcript(
    url_or_id: str,
    *,
    preferred_languages: tuple[str, ...] = ("es", "es-ES", "es-419", "en"),
) -> YouTubeTranscriptData:
    """Descarga la transcripción textual y metadatos de un vídeo de YouTube sin bajar vídeo."""
    if YouTubeTranscriptApi is None:
        raise YouTubeTranscriptError(
            "Falta la librería 'youtube-transcript-api'. Instálala con:\n"
            "pip install youtube-transcript-api"
        )

    video_id = extract_youtube_video_id(url_or_id)
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"

    try:
        api = YouTubeTranscriptApi()
        transcript_list = api.list(video_id)

        chosen = None
        # 1. Priorizar subtítulos manuales en español / idiomas preferidos
        try:
            chosen = transcript_list.find_manually_created_transcript(list(preferred_languages))
        except Exception:  # noqa: BLE001
            pass

        # 2. Si no hay manual, subtítulos autogenerados en español / idiomas preferidos
        if chosen is None:
            try:
                chosen = transcript_list.find_generated_transcript(list(preferred_languages))
            except Exception:  # noqa: BLE001
                pass

        # 3. Último recurso: el primer subtítulo disponible
        if chosen is None:
            available = list(transcript_list)
            if available:
                chosen = available[0]

        if chosen is None:
            raise YouTubeTranscriptError("Este vídeo no tiene ninguna transcripción disponible.")

        fetched = chosen.fetch()
        language = str(getattr(chosen, "language_code", "") or getattr(chosen, "language", "es"))
        is_generated = bool(getattr(chosen, "is_generated", True))

        snippet_texts: list[str] = []
        for item in fetched:
            if isinstance(item, dict):
                snippet_texts.append(str(item.get("text", "")))
            else:
                snippet_texts.append(str(getattr(item, "text", "")))

    except YouTubeTranscriptError:
        raise
    except Exception as exc:  # noqa: BLE001
        err_name = exc.__class__.__name__
        raise YouTubeTranscriptError(
            f"No se pudo descargar la transcripción de YouTube ({err_name}): {exc}\n\n"
            "Consejo: si el vídeo tiene los subtítulos desactivados o YouTube bloquea temporalmente "
            "tu IP, abre el vídeo en YouTube → 'Mostrar transcripción' y pégala directamente abajo."
        ) from exc

    transcript_text = format_transcript_snippets(snippet_texts)
    if not transcript_text:
        raise YouTubeTranscriptError("La transcripción descargada estaba vacía.")

    title, channel_name, publish_date = fetch_youtube_metadata(video_id)
    return YouTubeTranscriptData(
        video_id=video_id,
        canonical_url=canonical_url,
        title=title or f"Vídeo YouTube ({video_id})",
        channel_name=channel_name,
        publish_date=publish_date,
        language=language,
        is_generated=is_generated,
        transcript_text=transcript_text,
        snippet_count=len(snippet_texts),
    )
