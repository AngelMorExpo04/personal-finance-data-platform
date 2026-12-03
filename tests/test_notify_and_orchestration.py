"""Tests unitarios para notificaciones (RF9, RF10) y lógica del sensor de Dagster."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from orchestration.logic import scan_inbox_for_new_csvs
from src.notify.channels import BaseNotifier, EmailNotifier
from src.notify.models import (
    CategoryBreakdown,
    MonthlySummaryData,
    NotificationMessage,
    NotificationResult,
)
from src.notify.repository import previous_month
from src.notify.service import NotificationService
from src.notify.templates import render_monthly_reminder, render_monthly_summary


class FakeNotifier(BaseNotifier):
    """Canal falso en memoria que registra todos los mensajes enviados."""

    channel_name = "email"

    def __init__(self, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.sent_messages: list[NotificationMessage] = []

    def send(self, message: NotificationMessage) -> NotificationResult:
        self.sent_messages.append(message)
        if self.should_fail:
            return NotificationResult(
                channel="email",
                recipient="usuario@local",
                status="failed",
                error_message="SMTP timeout simulado",
            )
        return NotificationResult(channel="email", recipient="usuario@local", status="sent")


class FakeNotificationRepo:
    """Repositorio en memoria para probar el aviso condicional y el registro de logs."""

    def __init__(self, loaded_months: set[tuple[int, int]] | None = None) -> None:
        self.loaded_months = loaded_months or set()
        self.logged: list[tuple[str, str, NotificationResult]] = []

    def has_transactions_for_month(self, year: int, month: int) -> bool:
        return (year, month) in self.loaded_months

    def get_latest_loaded_month(self) -> tuple[int, int] | None:
        return max(self.loaded_months) if self.loaded_months else None

    def build_monthly_summary_data(self, year: int, month: int) -> MonthlySummaryData:
        return MonthlySummaryData(
            year=year,
            month=month,
            total_spent=Decimal("620.50"),
            total_income=Decimal("1450.00"),
            previous_month_spent=Decimal("500.00"),
            pending_review_count=3,
            categories=[
                CategoryBreakdown(
                    category_name="Vivienda",
                    total_spent=Decimal("480.00"),
                    transaction_count=1,
                ),
                CategoryBreakdown(
                    category_name="Supermercado",
                    total_spent=Decimal("140.50"),
                    transaction_count=4,
                ),
            ],
            new_subscriptions=["Spotify (10,99 €)"],
        )

    def log_notification(
        self, notification_type: str, subject: str, result: NotificationResult
    ) -> None:
        self.logged.append((notification_type, subject, result))


def test_previous_month_handles_january_rollover() -> None:
    """El mes anterior a enero de 2026 es diciembre de 2025."""
    assert previous_month(date(2026, 1, 1)) == (2025, 12)
    assert previous_month(date(2026, 3, 7)) == (2026, 2)


def test_render_monthly_reminder_adapts_by_day() -> None:
    """El asunto distingue el primer aviso (día 1) de los reintentos (días 3 y 7)."""
    day1 = render_monthly_reminder(2026, 1, day_of_month=1)
    day3 = render_monthly_reminder(2026, 1, day_of_month=3)

    assert "enero de 2026" in day1.subject
    assert "día 3" in day3.subject
    assert "inbox/" in day1.body_text


def test_render_monthly_summary_includes_totals_and_comparison() -> None:
    """El resumen mensual incluye gasto total, balance, comparativa y pendientes."""
    repo = FakeNotificationRepo({(2026, 2)})
    data = repo.build_monthly_summary_data(2026, 2)
    msg = render_monthly_summary(data)

    assert data.net_balance == Decimal("829.50")
    assert data.spent_change_pct == 24.1
    assert "620.50 €" in msg.subject
    assert "+24.1 %" in msg.body_text
    assert "Vivienda: 480.00 €" in msg.body_text
    assert "Cola de revisión pendiente: 3" in msg.body_text


def test_monthly_reminder_is_skipped_when_previous_month_is_already_loaded() -> None:
    """Criterio de aceptación: si ya hay datos del mes anterior, NO se envía aviso."""
    repo = FakeNotificationRepo(loaded_months={(2026, 1)})
    notifier = FakeNotifier()
    service = NotificationService(repository=repo, notifiers=[notifier])

    sent, results = service.check_and_send_monthly_reminder(today=date(2026, 2, 1))

    assert sent is False
    assert results == []
    assert len(notifier.sent_messages) == 0
    assert len(repo.logged) == 0


def test_monthly_reminder_is_sent_and_logged_when_data_is_missing() -> None:
    """Si faltan datos del mes anterior, se envía el recordatorio y se registra en el log."""
    repo = FakeNotificationRepo(loaded_months=set())
    notifier = FakeNotifier()
    service = NotificationService(repository=repo, notifiers=[notifier])

    sent, results = service.check_and_send_monthly_reminder(today=date(2026, 2, 3))

    assert sent is True
    assert len(results) == 1
    assert results[0].status == "sent"
    assert len(repo.logged) == 1
    assert repo.logged[0][0] == "monthly_reminder"


def test_send_monthly_summary_logs_sent_status() -> None:
    """Tras una carga correcta, el resumen se envía y queda registrado."""
    repo = FakeNotificationRepo(loaded_months={(2026, 2)})
    notifier = FakeNotifier()
    service = NotificationService(repository=repo, notifiers=[notifier])

    results = service.send_monthly_summary()

    assert len(results) == 1
    assert results[0].status == "sent"
    assert repo.logged[0][0] == "monthly_summary"


def test_email_notifier_dry_run_and_missing_credentials() -> None:
    """En dry_run simula el envío; sin credenciales en modo real devuelve `failed` sin romper."""
    msg = render_monthly_reminder(2026, 1, day_of_month=1)

    dry = EmailNotifier("", 587, "", "", "angel@ejemplo.com", dry_run=True)
    assert dry.send(msg).status == "sent"

    live_unconfigured = EmailNotifier("", 587, "", "", "", dry_run=False)
    res = live_unconfigured.send(msg)
    assert res.status == "failed"
    assert res.error_message is not None


def test_inbox_sensor_detects_new_and_modified_csvs_without_retriggering(tmp_path: Path) -> None:
    """El sensor de inbox/ detecta nuevos CSV, ignora otros ficheros y no repite sin cambios."""
    (tmp_path / ".gitkeep").write_text("", encoding="utf-8")
    (tmp_path / "notas.txt").write_text("ignorar", encoding="utf-8")

    # 1.ª pasada: carpeta sin CSV
    files_1, cursor_1 = scan_inbox_for_new_csvs(tmp_path, cursor_json=None)
    assert files_1 == []

    # Aparece un CSV nuevo -> debe dispararse
    csv_1 = tmp_path / "enero.csv"
    csv_1.write_text("Fecha;Concepto;Importe\n01/01/2026;MERCADONA;-10,00\n", encoding="utf-8")
    files_2, cursor_2 = scan_inbox_for_new_csvs(tmp_path, cursor_json=cursor_1)
    assert [f.name for f in files_2] == ["enero.csv"]

    # Sin cambios -> no vuelve a dispararse
    files_3, cursor_3 = scan_inbox_for_new_csvs(tmp_path, cursor_json=cursor_2)
    assert files_3 == []

    # Se añade más contenido al CSV -> cambia su tamaño/firma y vuelve a detectarse
    csv_1.write_text(
        "Fecha;Concepto;Importe\n01/01/2026;MERCADONA;-10,00\n02/01/2026;SPOTIFY;-10,99\n",
        encoding="utf-8",
    )
    files_4, _ = scan_inbox_for_new_csvs(tmp_path, cursor_json=cursor_3)
    assert [f.name for f in files_4] == ["enero.csv"]
