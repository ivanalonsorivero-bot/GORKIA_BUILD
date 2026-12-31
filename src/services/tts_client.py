"""Cliente ligero para Voz / TTS: Microsoft Edge Neural gratuito (edge-tts) + ElevenLabs y Fish Audio."""

from __future__ import annotations

import asyncio
import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import httpx

from src.config import AppConfig

DEFAULT_EDGE_VOICE = "es-ES-AlvaroNeural"


class TTSError(RuntimeError):
    """Error controlado en llamadas a la API de voz / TTS."""


@dataclass
class TTSResult:
    audio_bytes: bytes
    provider: str
    voice_id: str
    mime_type: str = "audio/mpeg"


def strip_markdown_for_tts(md_text: str) -> str:
    """Limpia Markdown, tablas y referencias entre corchetes para lectura en voz alta."""
    text = md_text or ""
    # Eliminar líneas de separación de tablas Markdown (|---|---|)
    text = re.sub(r"^\s*\|?[\s:\-]+\|[\s:\-|]*$", "", text, flags=re.MULTILINE)
    # Reemplazar barras de tablas por comas suaves
    text = text.replace("|", ", ")
    # Quitar citas técnicas [Fuente #1 · 2024], [Nota #3] o [Cartera #2]
    text = re.sub(r"\[(?:Fuente|Nota|Manual|Cartera)[^\]]*\]", "", text)
    # Quitar encabezados #, negritas **, cursivas *, backticks `
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"[*_`~>]+", "", text)
    # Colapsar espacios y saltos múltiples
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def _run_coro_sync(coro) -> bytes:
    """Ejecuta una corrutina de forma segura incluso si ya hubiera un bucle asyncio activo."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    box: dict[str, object] = {}

    def _runner() -> None:
        try:
            box["result"] = asyncio.run(coro)
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join()
    if "error" in box:
        raise box["error"]  # type: ignore[misc]
    return box["result"]  # type: ignore[return-value]


class TTSClient:
    """Soporte para voz neural gratuita integrada (edge_tts) + ElevenLabs y Fish Audio vía HTTP."""

    ELEVENLABS_BASE = "https://api.elevenlabs.io/v1"
    FISH_AUDIO_TTS_URL = "https://api.fish.audio/v1/tts"

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def synthesize(self, text: str) -> TTSResult:
        clean = text.strip()
        if not clean:
            raise TTSError("No hay texto para sintetizar a voz.")

        provider = (self.config.tts_provider or "edge_tts").strip()

        if provider == "edge_tts":
            voice = (self.config.edge_tts_voice or DEFAULT_EDGE_VOICE).strip() or DEFAULT_EDGE_VOICE
            return self._call_edge_tts(clean, voice)

        api_key = self.config.tts_api_key.strip()
        voice_id = self.config.tts_voice_id.strip()

        if not api_key:
            raise TTSError("Falta la API Key de Voz / TTS en la pestaña de Configuración.")
        if not voice_id:
            raise TTSError("Falta el campo 'voice_id' en la configuración de Voz / TTS.")

        if provider == "elevenlabs":
            return self._call_elevenlabs(clean, api_key, voice_id)
        if provider == "fish_audio":
            return self._call_fish_audio(clean, api_key, voice_id)
        raise TTSError(f"Proveedor TTS no soportado: {provider}")

    def synthesize_to_file(self, text: str, output_path: Path) -> TTSResult:
        res = self.synthesize(text)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(res.audio_bytes)
        return res

    def test_voice(self, output_path: Path) -> TTSResult:
        sample = (
            "Hola, soy GorkIA. Esta es una prueba de voz gratuita en español para confirmar "
            "que puedes escuchar los análisis del cerebro virtual de Gorka con total claridad."
        )
        return self.synthesize_to_file(sample, output_path)

    def _call_edge_tts(self, text: str, voice: str) -> TTSResult:
        try:
            import edge_tts
        except ImportError as exc:
            raise TTSError(
                "No está instalado el paquete 'edge-tts'. Ejecuta: pip install edge-tts"
            ) from exc

        async def _collect_mp3() -> bytes:
            comm = edge_tts.Communicate(text=text, voice=voice)
            chunks = bytearray()
            async for packet in comm.stream():
                if packet.get("type") == "audio":
                    data = packet.get("data")
                    if data:
                        chunks.extend(data)
            return bytes(chunks)

        try:
            audio_bytes = _run_coro_sync(_collect_mp3())
        except Exception as exc:  # noqa: BLE001
            raise TTSError(f"Error generando voz gratuita con Microsoft Edge Neural: {exc}") from exc

        if not audio_bytes:
            raise TTSError("El servicio gratuito de voz no devolvió audio MP3.")

        return TTSResult(
            audio_bytes=audio_bytes,
            provider="edge_tts",
            voice_id=voice,
        )

    def _call_elevenlabs(self, text: str, api_key: str, voice_id: str) -> TTSResult:
        url = f"{self.ELEVENLABS_BASE}/text-to-speech/{voice_id}"
        headers = {
            "xi-api-key": api_key,
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
        }
        payload = {
            "text": text,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.75,
            },
        }
        try:
            with httpx.Client(timeout=max(60, self.config.llm_timeout_seconds)) as client:
                r = client.post(url, headers=headers, json=payload)
                self._raise_for_http(r, "ElevenLabs")
                return TTSResult(
                    audio_bytes=r.content,
                    provider="elevenlabs",
                    voice_id=voice_id,
                )
        except TTSError:
            raise
        except httpx.HTTPError as exc:
            raise TTSError(f"Error de red con ElevenLabs: {exc}") from exc

    def _call_fish_audio(self, text: str, api_key: str, voice_id: str) -> TTSResult:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "model": "s1",
        }
        payload = {
            "text": text,
            "reference_id": voice_id,
            "format": "mp3",
        }
        try:
            with httpx.Client(timeout=max(60, self.config.llm_timeout_seconds)) as client:
                r = client.post(self.FISH_AUDIO_TTS_URL, headers=headers, json=payload)
                self._raise_for_http(r, "Fish Audio")
                return TTSResult(
                    audio_bytes=r.content,
                    provider="fish_audio",
                    voice_id=voice_id,
                )
        except TTSError:
            raise
        except httpx.HTTPError as exc:
            raise TTSError(f"Error de red con Fish Audio: {exc}") from exc

    @staticmethod
    def _raise_for_http(response: httpx.Response, provider: str) -> None:
        if response.is_success:
            return
        detail = ""
        try:
            data = response.json()
            detail = json.dumps(data, ensure_ascii=False)[:350]
        except Exception:
            detail = response.text[:350]
        raise TTSError(f"Error HTTP {response.status_code} en {provider}: {detail}")
