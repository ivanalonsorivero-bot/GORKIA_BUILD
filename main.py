"""Punto de entrada principal de GorkIA — Pensamiento Virtual de Gorka."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from src import APP_NAME
from src.core.session_lock import SessionLockManager
from src.ui.main_window import MainWindow


def _format_age(seconds: float) -> str:
    sec = int(max(0, round(seconds)))
    if sec < 60:
        return f"hace {sec} seg"
    mins = sec // 60
    if mins < 60:
        return f"hace {mins} min"
    hrs = mins // 60
    rem_m = mins % 60
    return f"hace {hrs} h {rem_m} min"


def _check_and_acquire_session_lock() -> SessionLockManager | None:
    """Comprueba el semáforo anti-choque antes de abrir SQLite y pide confirmación si está ocupado."""
    manager = SessionLockManager()
    check = manager.inspect()

    if check.status == "active_other_machine" and check.existing is not None:
        ex = check.existing
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Aviso Anti-Choque — GorkIA está abierto en otro ordenador")
        box.setText(
            f"<b>GorkIA está siendo utilizado ahora mismo en otro equipo:</b><br><br>"
            f"• <b>Usuario:</b> {ex.user_name}<br>"
            f"• <b>Sistema / Equipo:</b> {ex.os_name} (<code>{ex.machine_name}</code>)<br>"
            f"• <b>Abierto desde:</b> {ex.started_at}<br>"
            f"• <b>Última señal activa:</b> {_format_age(check.age_seconds)} ({ex.heartbeat_at})<br><br>"
            f"Si trabajáis los dos a la vez sobre la misma carpeta de Google Drive, "
            f"se duplicará la base de datos (<code>criterio_y_datos (1).db</code>).<br><br>"
            f"<b>Recomendación:</b> pulsa <i>Salir</i> y espera a que la otra persona cierre GorkIA."
        )
        btn_exit = box.addButton("Salir sin abrir (Recomendado)", QMessageBox.ButtonRole.RejectRole)
        btn_force = box.addButton(
            "Ya lo cerró — Entrar de todos modos", QMessageBox.ButtonRole.AcceptRole
        )
        box.setDefaultButton(btn_exit)
        box.exec()
        if box.clickedButton() != btn_force:
            return None

    elif check.status == "active_same_machine" and check.existing is not None:
        ex = check.existing
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("GorkIA ya está abierto en este ordenador")
        box.setText(
            f"Ya hay otra ventana de GorkIA abierta en este mismo equipo (PID {ex.pid}, iniciada a las {ex.started_at}).\n\n"
            "Usa la ventana que ya tienes abierta para evitar bloqueos en la base de datos."
        )
        btn_exit = box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        btn_force = box.addButton("Abrir igualmente", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(btn_exit)
        box.exec()
        if box.clickedButton() != btn_force:
            return None

    elif check.status == "stale_other_machine" and check.existing is not None:
        ex = check.existing
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Sesión anterior sin cerrar detectada")
        box.setText(
            f"Se encontró una sesión anterior de <b>{ex.user_name}</b> en <b>{ex.os_name}</b> "
            f"(<code>{ex.machine_name}</code>), pero no reporta actividad desde {_format_age(check.age_seconds)} "
            f"({ex.heartbeat_at}).<br><br>"
            f"Es probable que el otro ordenador entrara en suspensión o se apagara sin conexión.<br>"
            f"¿Confirmas que la otra persona no está usando GorkIA ahora mismo y quieres tomar el turno?"
        )
        btn_take = box.addButton("Sí, tomar el turno y abrir", QMessageBox.ButtonRole.AcceptRole)
        btn_cancel = box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_take)
        box.exec()
        if box.clickedButton() != btn_take:
            return None

    manager.acquire()
    return manager


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("GorkIA")

    lock_manager = _check_and_acquire_session_lock()
    if lock_manager is None:
        return 0

    try:
        window = MainWindow(session_lock=lock_manager)
        window.show()
        return app.exec()
    finally:
        lock_manager.release()


if __name__ == "__main__":
    raise SystemExit(main())
