"""Semáforo automático anti-choque para carpetas compartidas (Google Drive / OneDrive / Dropbox / Red).

Evita que dos personas (ej. macOS + Windows compartiendo carpeta en Google Drive) abran y modifiquen
criterio_y_datos.db simultáneamente, previniendo copias en conflicto. Incluye:
- Latido periódico (heartbeat) cada 45 s para distinguir una sesión viva de un ordenador apagado/suspendido.
- Comprobación real de PID local si se reabre en el mismo equipo tras un cierre forzoso (cero falsas alarmas).
- Detección automática de copias en conflicto de Google Drive (ej. 'criterio_y_datos (1).db').
"""

from __future__ import annotations

import atexit
from dataclasses import asdict, dataclass
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import platform
import socket
import sys
import time
import uuid

from src.paths import get_base_dir

LOCK_FILENAME = "gorkia_en_uso.json"
HEARTBEAT_INTERVAL_MS = 45_000
STALE_THRESHOLD_SECONDS = 180.0


def _friendly_os_name() -> str:
    if sys.platform == "darwin":
        return "macOS"
    if os.name == "nt":
        return "Windows"
    return platform.system() or "Linux"


def _current_machine_name() -> str:
    return (platform.node() or socket.gethostname() or "Equipo").strip()


def _current_user_name() -> str:
    try:
        return getpass.getuser().strip() or "Usuario"
    except Exception:  # noqa: BLE001
        return "Usuario"


def _now_local_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def is_local_pid_alive(pid: int) -> bool:
    """Comprueba si un PID sigue vivo en ESTE mismo sistema operativo (macOS / Windows / Linux)."""
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True

    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
                return bool(ok and exit_code.value == STILL_ACTIVE)
            finally:
                kernel32.CloseHandle(handle)
        except Exception:  # noqa: BLE001
            return False

    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


@dataclass
class SessionLockInfo:
    session_id: str
    user_name: str
    machine_name: str
    os_name: str
    pid: int
    started_at: str
    heartbeat_at: str
    heartbeat_epoch: float

    @classmethod
    def from_dict(cls, raw: dict) -> SessionLockInfo | None:
        try:
            return cls(
                session_id=str(raw.get("session_id") or ""),
                user_name=str(raw.get("user_name") or "Otro usuario"),
                machine_name=str(raw.get("machine_name") or "Otro equipo"),
                os_name=str(raw.get("os_name") or "PC/Mac"),
                pid=int(raw.get("pid") or 0),
                started_at=str(raw.get("started_at") or ""),
                heartbeat_at=str(raw.get("heartbeat_at") or ""),
                heartbeat_epoch=float(raw.get("heartbeat_epoch") or 0.0),
            )
        except (TypeError, ValueError):
            return None


@dataclass
class LockCheckResult:
    status: str  # "free" | "active_same_machine" | "active_other_machine" | "stale_other_machine"
    existing: SessionLockInfo | None = None
    age_seconds: float = 0.0


def find_drive_conflict_databases(base_dir: Path | None = None) -> list[Path]:
    """Detecta copias de conflicto creadas por Google Drive / OneDrive (ej. 'criterio_y_datos (1).db')."""
    root = base_dir or get_base_dir()
    if not root.exists():
        return []
    conflicts: list[Path] = []
    for p in sorted(root.glob("criterio_y_datos*.db")):
        if p.name == "criterio_y_datos.db":
            continue
        low = p.name.lower()
        if "(" in low or "conflict" in low or "copia" in low:
            conflicts.append(p)
    return conflicts


class SessionLockManager:
    """Gestiona el archivo gorkia_en_uso.json en la carpeta compartida o portable."""

    def __init__(
        self,
        base_dir: Path | None = None,
        *,
        stale_threshold_seconds: float = STALE_THRESHOLD_SECONDS,
    ) -> None:
        self.base_dir = base_dir or get_base_dir()
        self.lock_path = self.base_dir / LOCK_FILENAME
        self.stale_threshold_seconds = stale_threshold_seconds
        self.session_id = uuid.uuid4().hex
        self.machine_name = _current_machine_name()
        self.user_name = _current_user_name()
        self.os_name = _friendly_os_name()
        self._acquired = False
        self._started_at = ""

    def read_existing(self) -> SessionLockInfo | None:
        if not self.lock_path.exists():
            return None
        try:
            data = json.loads(self.lock_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return SessionLockInfo.from_dict(data)
        except (OSError, json.JSONDecodeError):
            return None
        return None

    def inspect(self) -> LockCheckResult:
        existing = self.read_existing()
        if existing is None:
            return LockCheckResult(status="free")

        age = max(0.0, time.time() - existing.heartbeat_epoch)

        # Si el candado es de ESTE MISMO ordenador, comprobamos si el proceso sigue realmente vivo
        if existing.machine_name == self.machine_name:
            if existing.pid != os.getpid() and is_local_pid_alive(existing.pid):
                return LockCheckResult(
                    status="active_same_machine",
                    existing=existing,
                    age_seconds=age,
                )
            # Cierre brusco anterior en nuestro propio ordenador -> libre sin molestar al usuario
            return LockCheckResult(status="free", existing=existing, age_seconds=age)

        # Candado de OTRO ordenador (ej. compañero en Windows o tú en Mac vía Google Drive)
        if age <= self.stale_threshold_seconds:
            return LockCheckResult(
                status="active_other_machine",
                existing=existing,
                age_seconds=age,
            )
        return LockCheckResult(
            status="stale_other_machine",
            existing=existing,
            age_seconds=age,
        )

    def acquire(self) -> SessionLockInfo:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        now_str = _now_local_str()
        self._started_at = now_str
        info = SessionLockInfo(
            session_id=self.session_id,
            user_name=self.user_name,
            machine_name=self.machine_name,
            os_name=self.os_name,
            pid=os.getpid(),
            started_at=now_str,
            heartbeat_at=now_str,
            heartbeat_epoch=time.time(),
        )
        self._write_atomic(info)
        if not self._acquired:
            self._acquired = True
            atexit.register(self.release)
        return info

    def heartbeat(self) -> None:
        """Actualiza la marca de vida cada 45 s mientras la ventana siga abierta."""
        if not self._acquired:
            return
        current = self.read_existing()
        # Si otro equipo forzó explícitamente la toma de turno, no le pisamos su candado
        if current is not None and current.session_id and current.session_id != self.session_id:
            return
        now_str = _now_local_str()
        info = SessionLockInfo(
            session_id=self.session_id,
            user_name=self.user_name,
            machine_name=self.machine_name,
            os_name=self.os_name,
            pid=os.getpid(),
            started_at=self._started_at or now_str,
            heartbeat_at=now_str,
            heartbeat_epoch=time.time(),
        )
        try:
            self._write_atomic(info)
        except OSError:
            pass

    def release(self) -> None:
        """Elimina gorkia_en_uso.json al cerrar GorkIA para dejar vía libre inmediata en Google Drive."""
        if not self._acquired:
            return
        self._acquired = False
        try:
            current = self.read_existing()
            if current is None or current.session_id == self.session_id:
                self.lock_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _write_atomic(self, info: SessionLockInfo) -> None:
        tmp = self.lock_path.with_suffix(f".{self.session_id[:8]}.tmp")
        payload = json.dumps(asdict(info), ensure_ascii=False, indent=2) + "\n"
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, self.lock_path)

