"""Cliente HTTP ligero (httpx) para Gemini, Claude, OpenRouter y OpenAI-compatible con respaldo de 2 API Keys."""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from src.config import AppConfig
from src.logger import log_event

# Códigos HTTP que disparan el salto automático a la API Key 2 de respaldo
FAILOVER_STATUS_CODES = {401, 402, 403, 429}
# Códigos HTTP transitorios que merecen reintento automático con espera corta
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
# Modelos gratuitos alternativos en OpenRouter si el modelo :free elegido está saturado (429 upstream)
OPENROUTER_FREE_FALLBACKS = [
    "z-ai/glm-5.3:free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "google/gemma-4-31b-it:free",
    "openrouter/free",
]


class LLMError(RuntimeError):
    """Error controlado en llamadas a la API de IA."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    usage: dict[str, Any]
    key_slot: int = 1


def extract_json_payload(raw_text: str) -> Any:
    """Extrae y parsea JSON de la respuesta de un LLM incluso si viene envuelto en ```json."""
    text = raw_text.strip()
    if not text:
        raise LLMError("El modelo devolvió una respuesta vacía cuando se esperaba JSON.")

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if fence_match:
        candidate = fence_match.group(1).strip()
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

    first_obj = text.find("{")
    first_arr = text.find("[")
    starts = [i for i in (first_obj, first_arr) if i != -1]
    if starts:
        start = min(starts)
        end_char = "}" if text[start] == "{" else "]"
        end = text.rfind(end_char)
        if end > start:
            candidate = text[start : end + 1]
            try:
                return json.loads(candidate)
            except json.JSONDecodeError as exc:
                raise LLMError(
                    f"No se pudo interpretar el JSON devuelto por el modelo: {exc}\n"
                    f"Fragmento recibido: {text[:400]}"
                ) from exc

    raise LLMError(
        "El modelo no devolvió un JSON válido.\n"
        f"Inicio de la respuesta: {text[:400]}"
    )


class LLMClient:
    """Cliente sin SDKs pesados usando exclusivamente httpx + failover automático a API Key 2."""

    GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
    ANTHROPIC_API_BASE = "https://api.anthropic.com/v1"
    ANTHROPIC_VERSION = "2023-06-01"
    OPENROUTER_API_BASE = "https://openrouter.ai/api/v1"

    def __init__(
        self,
        config: AppConfig,
        *,
        cancel_event: threading.Event | None = None,
        status_cb: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.cancel_event = cancel_event
        self.status_cb = status_cb

    def _check_cancelled(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise LLMError("Proceso cancelado por el usuario.")

    def _effective_timeout(self, provider: str, model: str) -> float:
        base = float(self.config.llm_timeout_seconds)
        if provider == "openrouter" and (model == "openrouter/free" or model.endswith(":free")):
            # Evitar quedarnos 150s colgados en un backend gratuito saturado
            return min(base, 65.0)
        return base

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        role: str = "reasoning",
        temperature: float | None = None,
        expect_json: bool = False,
        max_output_tokens: int | None = None,
    ) -> LLMResponse:
        self._check_cancelled()
        provider = self.config.active_provider(role=role)
        model = self.config.active_model(role=role)
        temp = self.config.llm_temperature if temperature is None else temperature

        if not model:
            raise LLMError(f"No hay ningún modelo configurado para '{provider}' en Ajustes.")

        keys = self.config.provider_api_keys(provider)
        if provider != "openai_compatible" and not keys:
            raise LLMError(f"Falta al menos una API Key para '{provider}' en Configuración.")

        is_free = provider == "openrouter" and (model == "openrouter/free" or model.endswith(":free"))
        key_candidates = keys if keys else [""]
        last_error: LLMError | None = None

        # Si usa modelo gratuito de OpenRouter, preparar rotación automática ante 429 de proveedor saturado
        model_candidates = [model]
        if is_free:
            for fb in OPENROUTER_FREE_FALLBACKS:
                if fb not in model_candidates:
                    model_candidates.append(fb)

        for idx, api_key in enumerate(key_candidates, start=1):
            has_next_key = idx < len(key_candidates)
            for m_idx, candidate_model in enumerate(model_candidates):
                max_attempts = 1 if (is_free and len(model_candidates) > 1) else 3
                for attempt in range(1, max_attempts + 1):
                    self._check_cancelled()
                    t0 = time.monotonic()
                    log_event(
                        f"LLM -> {provider} | modelo={candidate_model} | rol={role} | clave=#{idx} | intento={attempt}/{max_attempts} | prompt={len(user_prompt)} chars"
                    )
                    try:
                        resp = self._dispatch_once(
                            provider=provider,
                            api_key=api_key,
                            model=candidate_model,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            temperature=temp,
                            expect_json=expect_json,
                            max_output_tokens=max_output_tokens,
                        )
                        resp.key_slot = idx
                        dt = time.monotonic() - t0
                        log_event(
                            f"LLM <- OK en {dt:.1f}s | modelo_real={resp.model} | respuesta={len(resp.text)} chars"
                        )
                        return resp
                    except LLMError as exc:
                        dt = time.monotonic() - t0
                        last_error = exc
                        log_event(f"LLM !! Error en {dt:.1f}s ({candidate_model}): {exc}")
                        self._check_cancelled()

                        # Error de permisos/auth (401/402/403): probar clave 2 si existe, no rotar modelos con la misma clave inválida
                        if exc.status_code in {401, 402, 403}:
                            if has_next_key:
                                break
                            raise

                        # Si es modelo gratuito en OpenRouter y está saturado (429/vacío/5xx), probar siguiente modelo :free
                        if is_free and exc.retryable and (m_idx + 1) < len(model_candidates):
                            next_m = model_candidates[m_idx + 1]
                            msg = f"Modelo {candidate_model} saturado; probando respaldo gratuito {next_m}..."
                            log_event(msg)
                            if self.status_cb:
                                self.status_cb(msg)
                            time.sleep(1.2)
                            break

                        if has_next_key and exc.status_code in FAILOVER_STATUS_CODES:
                            msg = f"Clave #{idx} limitada ({exc.status_code}); saltando a API Key #{idx + 1}..."
                            log_event(msg)
                            if self.status_cb:
                                self.status_cb(msg)
                            break

                        if exc.retryable and attempt < max_attempts:
                            wait_s = 2.0 * attempt
                            msg = f"Reintentando llamada IA ({attempt + 1}/{max_attempts}) tras: {str(exc)[:90]}"
                            if self.status_cb:
                                self.status_cb(msg)
                            time.sleep(wait_s)
                            continue
                        if has_next_key and exc.retryable:
                            break
                        raise
                else:
                    continue
                # Si rompimos por clave inválida/limitada y no quedan modelos que probar para esta clave
                if last_error and last_error.status_code in {401, 402, 403} and has_next_key:
                    break

        assert last_error is not None
        raise last_error

    def _dispatch_once(
        self,
        *,
        provider: str,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        expect_json: bool,
        max_output_tokens: int | None,
    ) -> LLMResponse:
        if provider == "gemini":
            return self._call_gemini(
                api_key=api_key,
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                expect_json=expect_json,
                max_output_tokens=max_output_tokens,
            )
        if provider == "anthropic":
            return self._call_anthropic(
                api_key=api_key,
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                expect_json=expect_json,
                max_output_tokens=max_output_tokens,
            )
        if provider == "openrouter":
            return self._call_openai_style(
                base_url=self.OPENROUTER_API_BASE,
                api_key=api_key,
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                expect_json=expect_json,
                max_output_tokens=max_output_tokens,
                provider_label="openrouter",
                extra_headers={
                    "HTTP-Referer": "https://github.com/gorkia-local",
                    "X-Title": "GorkIA - Pensamiento Virtual de Gorka",
                },
            )
        if provider == "openai_compatible":
            base_url = self.config.custom_base_url.strip().rstrip("/")
            if not base_url:
                raise LLMError("Falta la URL base del servidor OpenAI-compatible.")
            return self._call_openai_style(
                base_url=base_url,
                api_key=api_key,
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                expect_json=expect_json,
                max_output_tokens=max_output_tokens,
                provider_label="openai_compatible",
                extra_headers={},
            )
        raise LLMError(f"Proveedor de IA no soportado: {provider}")

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        role: str = "reasoning",
        temperature: float = 0.1,
        max_output_tokens: int | None = None,
    ) -> tuple[Any, LLMResponse]:
        last_err: LLMError | None = None
        for attempt in range(2):
            resp = self.complete(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                role=role,
                temperature=temperature,
                expect_json=True,
                max_output_tokens=max_output_tokens,
            )
            try:
                return extract_json_payload(resp.text), resp
            except LLMError as exc:
                last_err = exc
                if attempt == 0:
                    time.sleep(1.5)
                    continue
                raise
        assert last_err is not None
        raise last_err

    def test_connection(self) -> str:
        resp = self.complete(
            system_prompt="Responde únicamente con 'OK' seguido de una confirmación breve en español.",
            user_prompt="Confirma conexión para GorkIA.",
            role="reasoning",
            temperature=0.0,
            max_output_tokens=64,
        )
        snippet = resp.text.strip().replace("\n", " ")[:120]
        key_count = len(self.config.provider_api_keys(resp.provider))
        backup_txt = (
            f" · API Key #{resp.key_slot} activa ({key_count} claves configuradas)"
            if key_count >= 2
            else ""
        )
        ext_txt = ""
        if self.config.extraction_provider != "same":
            ext_prov = self.config.active_provider("extraction")
            ext_mod = self.config.active_model("extraction")
            ext_txt = f"\nExtracción independiente: {ext_prov} ({ext_mod})"
        return f"Conexión correcta ({resp.provider} · {resp.model}{backup_txt}): {snippet}{ext_txt}"

    def list_available_models(self, provider_override: str | None = None) -> list[str]:
        """Consulta dinámicamente los modelos disponibles en la API del proveedor."""
        timeout = min(30, max(10, self.config.llm_timeout_seconds))
        provider = provider_override or self.config.llm_provider
        keys = self.config.provider_api_keys(provider)
        api_key = keys[0] if keys else ""

        try:
            with httpx.Client(timeout=timeout) as client:
                if provider == "gemini":
                    if not api_key:
                        raise LLMError("Introduce tu API Key de Google Gemini antes de listar modelos.")
                    url = f"{self.GEMINI_API_BASE}/models"
                    r = client.get(url, params={"key": api_key, "pageSize": 100})
                    self._raise_for_http(r, "Google Gemini")
                    data = r.json()
                    models: list[str] = []
                    for m in data.get("models", []):
                        methods = m.get("supportedGenerationMethods", [])
                        if "generateContent" not in methods:
                            continue
                        name = str(m.get("name", ""))
                        if name.startswith("models/"):
                            name = name[len("models/") :]
                        if name and "embedding" not in name.lower():
                            models.append(name)
                    return sorted(set(models), reverse=True)

                if provider == "anthropic":
                    if not api_key:
                        raise LLMError("Introduce tu API Key de Anthropic Claude antes de listar modelos.")
                    r = client.get(
                        f"{self.ANTHROPIC_API_BASE}/models",
                        headers={
                            "x-api-key": api_key,
                            "anthropic-version": self.ANTHROPIC_VERSION,
                        },
                        params={"limit": 100},
                    )
                    self._raise_for_http(r, "Anthropic Claude")
                    data = r.json()
                    models = [str(m["id"]) for m in data.get("data", []) if m.get("id")]
                    return sorted(set(models), reverse=True)

                if provider == "openrouter":
                    headers = {}
                    if api_key:
                        headers["Authorization"] = f"Bearer {api_key}"
                    r = client.get(f"{self.OPENROUTER_API_BASE}/models", headers=headers)
                    self._raise_for_http(r, "OpenRouter")
                    data = r.json()
                    models = [str(m["id"]) for m in data.get("data", []) if m.get("id")]
                    return sorted(set(models))

                if provider == "openai_compatible":
                    base_url = self.config.custom_base_url.strip().rstrip("/")
                    headers = {}
                    if api_key:
                        headers["Authorization"] = f"Bearer {api_key}"
                    r = client.get(f"{base_url}/models", headers=headers)
                    self._raise_for_http(r, "OpenAI-compatible")
                    data = r.json()
                    models = [str(m["id"]) for m in data.get("data", []) if m.get("id")]
                    return sorted(set(models))
        except LLMError:
            raise
        except httpx.HTTPError as exc:
            raise LLMError(f"Error de red al listar modelos: {exc}") from exc

        return []

    # ------------------------------------------------------------------
    # Implementaciones HTTP concretas
    # ------------------------------------------------------------------
    def _call_gemini(
        self,
        *,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        expect_json: bool,
        max_output_tokens: int | None,
    ) -> LLMResponse:
        if not api_key:
            raise LLMError("Falta la API Key de Google Gemini en Configuración.")

        clean_model = model[len("models/") :] if model.startswith("models/") else model
        url = f"{self.GEMINI_API_BASE}/models/{clean_model}:generateContent"

        generation_config: dict[str, Any] = {"temperature": temperature}
        if expect_json:
            generation_config["responseMimeType"] = "application/json"
        if max_output_tokens:
            generation_config["maxOutputTokens"] = max_output_tokens

        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": generation_config,
        }

        try:
            with httpx.Client(timeout=self.config.llm_timeout_seconds) as client:
                r = client.post(url, params={"key": api_key}, json=payload)
                self._raise_for_http(r, "Google Gemini")
                data = r.json()
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError(
                f"Tiempo de espera agotado ({self.config.llm_timeout_seconds}s) llamando a Gemini."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Error de conexión con Google Gemini: {exc}") from exc

        candidates = data.get("candidates") or []
        if not candidates:
            feedback = data.get("promptFeedback", {})
            raise LLMError(f"Gemini no devolvió respuesta. Detalle: {feedback}")

        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(str(p.get("text", "")) for p in parts if not p.get("thought"))
        if not text.strip():
            text = "".join(str(p.get("text", "")) for p in parts)

        if not text.strip():
            finish = candidates[0].get("finishReason", "UNKNOWN")
            raise LLMError(f"Gemini devolvió texto vacío (finishReason={finish}).")

        return LLMResponse(
            text=text.strip(),
            provider="gemini",
            model=clean_model,
            usage=data.get("usageMetadata", {}),
        )

    def _call_anthropic(
        self,
        *,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        expect_json: bool,
        max_output_tokens: int | None,
    ) -> LLMResponse:
        if not api_key:
            raise LLMError("Falta la API Key de Anthropic Claude en Configuración.")

        sys_text = system_prompt
        if expect_json:
            sys_text = (
                system_prompt
                + "\n\nIMPORTANTE: Responde EXCLUSIVAMENTE con un objeto JSON válido, sin texto ni comentarios fuera del JSON."
            )

        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": max_output_tokens or 8192,
            "temperature": temperature,
            "system": sys_text,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        headers = {
            "x-api-key": api_key,
            "anthropic-version": self.ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

        try:
            with httpx.Client(timeout=self.config.llm_timeout_seconds) as client:
                r = client.post(
                    f"{self.ANTHROPIC_API_BASE}/messages",
                    headers=headers,
                    json=payload,
                )
                self._raise_for_http(r, "Anthropic Claude")
                data = r.json()
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError(
                f"Tiempo de espera agotado ({self.config.llm_timeout_seconds}s) llamando a Claude."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Error de conexión con Anthropic Claude: {exc}") from exc

        blocks = data.get("content") or []
        text = "".join(
            str(b.get("text", ""))
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text"
        )
        if not text.strip():
            raise LLMError("Anthropic Claude devolvió una respuesta vacía.")

        return LLMResponse(
            text=text.strip(),
            provider="anthropic",
            model=model,
            usage=data.get("usage", {}),
        )

    def _call_openai_style(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        expect_json: bool,
        max_output_tokens: int | None,
        provider_label: str,
        extra_headers: dict[str, str],
    ) -> LLMResponse:
        if provider_label == "openrouter" and not api_key:
            raise LLMError("Falta la API Key de OpenRouter en Configuración.")

        headers = {"Content-Type": "application/json", **extra_headers}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        is_free_openrouter = provider_label == "openrouter" and (
            model == "openrouter/free" or model.endswith(":free")
        )

        sys_text = system_prompt
        if expect_json:
            sys_text = (
                system_prompt
                + "\n\nIMPORTANTE: Responde EXCLUSIVAMENTE con un objeto JSON válido, sin explicaciones fuera del JSON."
            )

        payload: dict[str, Any] = {
            "model": model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": sys_text},
                {"role": "user", "content": user_prompt},
            ],
        }
        if max_output_tokens:
            payload["max_tokens"] = max_output_tokens
        # Evitar response_format=json_object en modelos gratuitos/auto-router de OpenRouter,
        # ya que muchos backends gratuitos o de razonamiento devuelven content vacío con ese flag.
        if expect_json and provider_label == "openrouter" and not is_free_openrouter:
            payload["response_format"] = {"type": "json_object"}

        url = f"{base_url}/chat/completions"
        eff_timeout = self._effective_timeout(provider_label, model)
        try:
            with httpx.Client(timeout=eff_timeout) as client:
                r = client.post(url, headers=headers, json=payload)
                if r.status_code == 400 and "response_format" in payload:
                    payload.pop("response_format", None)
                    r = client.post(url, headers=headers, json=payload)
                self._raise_for_http(r, provider_label)
                data = r.json()
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError(
                f"Tiempo de espera agotado ({int(eff_timeout)}s) en {provider_label} ({model}).",
                status_code=408,
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(
                f"Error de conexión con {provider_label}: {exc}",
                retryable=True,
            ) from exc

        # OpenRouter a veces devuelve HTTP 200 con un bloque {"error": {...}} en el cuerpo
        if isinstance(data, dict) and data.get("error"):
            err_obj = data["error"]
            err_code = err_obj.get("code") if isinstance(err_obj, dict) else None
            err_msg = (
                err_obj.get("message")
                if isinstance(err_obj, dict) and err_obj.get("message")
                else str(err_obj)
            )
            code_int = int(err_code) if isinstance(err_code, int) else None
            raise LLMError(
                f"Error en {provider_label}: {err_msg}",
                status_code=code_int,
                retryable=(code_int in RETRYABLE_STATUS_CODES or code_int is None),
            )

        choices = data.get("choices") or []
        if not choices:
            raise LLMError(
                f"{provider_label} no devolvió resultados: {str(data)[:300]}",
                retryable=True,
            )

        choice0 = choices[0]
        msg = choice0.get("message") or {}
        finish_reason = choice0.get("finish_reason") or "unknown"
        routed_model = str(data.get("model") or model)

        content = msg.get("content", "")
        if isinstance(content, list):
            text = "".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            )
        else:
            text = str(content or "")

        # Rescate para modelos de razonamiento que dejan el JSON o respuesta dentro de reasoning/reasoning_content
        if not text.strip():
            reasoning_fallback = str(msg.get("reasoning") or msg.get("reasoning_content") or "").strip()
            if reasoning_fallback and expect_json:
                try:
                    extract_json_payload(reasoning_fallback)
                    text = reasoning_fallback
                except LLMError:
                    pass

        if not text.strip():
            raise LLMError(
                f"{provider_label} devolvió una respuesta vacía "
                f"(modelo: {routed_model}, motivo: {finish_reason}).",
                retryable=True,
            )

        return LLMResponse(
            text=text.strip(),
            provider=provider_label,
            model=routed_model,
            usage=data.get("usage", {}),
        )

    @staticmethod
    def _raise_for_http(response: httpx.Response, provider: str) -> None:
        if response.is_success:
            return
        detail = ""
        try:
            err_json = response.json()
            if isinstance(err_json, dict):
                err_obj = err_json.get("error", err_json)
                if isinstance(err_obj, dict):
                    base_msg = err_obj.get("message") or ""
                    meta = err_obj.get("metadata")
                    raw_meta = meta.get("raw") if isinstance(meta, dict) else ""
                    prov_name = meta.get("provider_name") if isinstance(meta, dict) else ""
                    extra = f" [{prov_name}: {str(raw_meta)[:220]}]" if raw_meta else ""
                    detail = (base_msg + extra).strip() or json.dumps(err_obj, ensure_ascii=False)
                else:
                    detail = str(err_obj)
        except Exception:
            detail = response.text[:400]
        raise LLMError(
            f"Error HTTP {response.status_code} en {provider}: {detail}",
            status_code=response.status_code,
            retryable=(response.status_code in RETRYABLE_STATUS_CODES),
        )
