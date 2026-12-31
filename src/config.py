"""Gestión de configuración portable en config.json (con 2 API Keys por proveedor y proveedor dual)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from src import PRIMARY_CHANNEL_URL, SUBJECT_NAME
from src.paths import get_config_path

GEMINI_SUGGESTED_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemma-4-31b-it",
]

ANTHROPIC_SUGGESTED_MODELS = [
    "claude-sonnet-4-20250514",
    "claude-opus-4-20250514",
    "claude-3-7-sonnet-latest",
    "claude-3-5-haiku-latest",
]

OPENROUTER_SUGGESTED_MODELS = [
    "openrouter/free",
    "anthropic/claude-sonnet-4",
    "google/gemini-2.5-pro",
    "google/gemini-2.5-flash",
    "deepseek/deepseek-chat-v3-0324",
    "openai/gpt-4.1",
]

EDGE_TTS_SPANISH_VOICES: list[tuple[str, str]] = [
    ("es-ES-AlvaroNeural", "Álvaro — Español (España · Masculina serena, recomendada)"),
    ("es-ES-ElviraNeural", "Elvira — Español (España · Femenina)"),
    ("es-MX-JorgeNeural", "Jorge — Español (México · Masculina)"),
    ("es-CO-GonzaloNeural", "Gonzalo — Español (Colombia · Masculina)"),
    ("es-AR-TomasNeural", "Tomás — Español (Argentina · Masculina)"),
]


@dataclass
class AppConfig:
    # Referencia fija del sujeto único
    subject_name: str = SUBJECT_NAME
    primary_channel_url: str = PRIMARY_CHANNEL_URL

    # Proveedor principal ("Cerebro": consolidación del Manual, evaluador y estilo)
    llm_provider: str = "gemini"  # "gemini" | "anthropic" | "openrouter" | "openai_compatible"
    # Opcional: usar un proveedor distinto para extracción masiva de vídeos ("same" = mismo proveedor)
    extraction_provider: str = "same"  # "same" | "gemini" | "anthropic" | "openrouter" | "openai_compatible"

    # Google Gemini (API Key 1 + API Key 2 de respaldo automático ante cuota/429)
    gemini_api_key: str = ""
    gemini_api_key_backup: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_extraction_model: str = "gemini-3.5-flash-lite"

    # Anthropic Claude (API Key 1 + API Key 2 de respaldo)
    anthropic_api_key: str = ""
    anthropic_api_key_backup: str = ""
    anthropic_model: str = "claude-sonnet-4-20250514"
    anthropic_extraction_model: str = "claude-3-5-haiku-latest"

    # OpenRouter (API Key 1 + API Key 2 de respaldo — muy útil en cuentas gratuitas)
    openrouter_api_key: str = ""
    openrouter_api_key_backup: str = ""
    openrouter_model: str = "anthropic/claude-sonnet-4"
    openrouter_extraction_model: str = "google/gemini-2.5-flash"

    # Opcional: endpoint OpenAI-compatible (Ollama / LM Studio / Proxy)
    custom_base_url: str = "http://localhost:11434/v1"
    custom_api_key: str = ""
    custom_api_key_backup: str = ""
    custom_model: str = ""
    custom_extraction_model: str = ""

    llm_temperature: float = 0.2
    llm_timeout_seconds: int = 150

    # Capa de automatización de contexto
    automation_mode: str = "auto_with_quarantine"  # "auto_with_quarantine" | "assisted"
    auto_assimilate_on_import: bool = False

    # Recuperación FTS5
    fts_top_k_chunks: int = 10
    fts_top_k_notes: int = 12

    # Interfaz
    theme: str = "dark"  # "dark" | "light"

    # Voz / TTS (edge_tts gratuito por defecto + ElevenLabs / Fish Audio opcionales)
    tts_provider: str = "edge_tts"  # "edge_tts" | "elevenlabs" | "fish_audio"
    edge_tts_voice: str = "es-ES-AlvaroNeural"
    tts_api_key: str = ""
    tts_voice_id: str = ""
    tts_use_spoken_summary: bool = True

    def is_tts_ready(self) -> bool:
        """Indica si el proveedor de voz actual está listo para usarse."""
        if self.tts_provider == "edge_tts":
            return True
        return bool(self.tts_api_key.strip() and self.tts_voice_id.strip())

    def active_provider(self, role: str = "reasoning") -> str:
        """Devuelve el proveedor activo para 'reasoning' (cerebro) o 'extraction' (vídeos)."""
        if role == "extraction" and self.extraction_provider and self.extraction_provider != "same":
            return self.extraction_provider
        return self.llm_provider

    def provider_api_keys(self, provider: str | None = None) -> list[str]:
        """Devuelve la lista ordenada de API keys no vacías [principal, respaldo] del proveedor."""
        prov = provider or self.llm_provider
        if prov == "anthropic":
            raw = [self.anthropic_api_key, self.anthropic_api_key_backup]
        elif prov == "openrouter":
            raw = [self.openrouter_api_key, self.openrouter_api_key_backup]
        elif prov == "openai_compatible":
            raw = [self.custom_api_key, self.custom_api_key_backup]
        else:
            raw = [self.gemini_api_key, self.gemini_api_key_backup]

        keys: list[str] = []
        for entry in raw:
            # Soportar también por conveniencia si el usuario pega 2 claves separadas por coma o salto de línea
            for part in str(entry or "").replace("\n", ",").split(","):
                k = part.strip()
                if k and k not in keys:
                    keys.append(k)
        return keys

    def active_api_key(self, role: str = "reasoning") -> str:
        keys = self.provider_api_keys(self.active_provider(role))
        return keys[0] if keys else ""

    def active_model(self, role: str = "reasoning") -> str:
        """Devuelve el modelo para 'reasoning' (cerebro) o 'extraction' (ingesta)."""
        prov = self.active_provider(role)
        if prov == "anthropic":
            primary = self.anthropic_model.strip() or "claude-sonnet-4-20250514"
            fast = self.anthropic_extraction_model.strip()
        elif prov == "openrouter":
            primary = self.openrouter_model.strip() or "anthropic/claude-sonnet-4"
            fast = self.openrouter_extraction_model.strip()
        elif prov == "openai_compatible":
            primary = self.custom_model.strip()
            fast = self.custom_extraction_model.strip()
        else:
            primary = self.gemini_model.strip() or "gemini-3.5-flash-lite"
            fast = self.gemini_extraction_model.strip()

        if role == "extraction" and fast:
            return fast
        return primary

    def is_llm_configured(self, role: str = "reasoning") -> bool:
        prov = self.active_provider(role)
        if prov == "openai_compatible":
            return bool(self.custom_base_url.strip() and self.active_model(role))
        return bool(self.provider_api_keys(prov) and self.active_model(role))


def load_config(config_path: Path | None = None) -> AppConfig:
    """Carga config.json desde la carpeta portable; si no existe, crea defaults."""
    path = config_path or get_config_path()
    if not path.exists():
        cfg = AppConfig()
        save_config(cfg, path)
        return cfg

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppConfig()
    except (OSError, json.JSONDecodeError):
        return AppConfig()

    valid_keys = {f.name for f in fields(AppConfig)}
    filtered = {k: v for k, v in raw.items() if k in valid_keys}
    cfg = AppConfig(**filtered)
    # Migración suave: si venía el antiguo default 'elevenlabs' sin API key configurada,
    # activar automáticamente la voz neural gratuita integrada ('edge_tts').
    if cfg.tts_provider == "elevenlabs" and not cfg.tts_api_key.strip() and not cfg.tts_voice_id.strip():
        cfg.tts_provider = "edge_tts"
    return cfg


def save_config(config: AppConfig, config_path: Path | None = None) -> Path:
    """Guarda config.json de forma atómica (seguro para pendrives exFAT)."""
    path = config_path or get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    payload = json.dumps(asdict(config), ensure_ascii=False, indent=2)
    tmp_path.write_text(payload + "\n", encoding="utf-8")
    os.replace(tmp_path, path)
    return path
