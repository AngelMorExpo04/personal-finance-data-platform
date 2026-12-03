"""Servicio orquestador de recordatorios mensuales y resúmenes (RF9 y RF10)."""

import logging
from datetime import date

from src.config import Settings
from src.notify.channels import BaseNotifier, EmailNotifier, NtfyNotifier
from src.notify.models import NotificationResult
from src.notify.repository import NotificationRepository, previous_month
from src.notify.templates import render_monthly_reminder, render_monthly_summary

logger = logging.getLogger(__name__)


def build_notifiers_from_settings(settings: Settings) -> list[BaseNotifier]:
    """Construye la lista de canales activos (correo SMTP y opcionalmente ntfy)."""
    notifiers: list[BaseNotifier] = [
        EmailNotifier(
            smtp_host=settings.smtp_host,
            smtp_port=settings.smtp_port,
            smtp_user=settings.smtp_user,
            smtp_password=settings.smtp_password,
            recipient=settings.notify_email_to,
            use_tls=settings.smtp_use_tls,
            dry_run=settings.notify_dry_run,
        )
    ]
    if settings.ntfy_url.strip():
        notifiers.append(
            NtfyNotifier(
                base_url=settings.ntfy_url,
                topic=settings.ntfy_topic,
                dry_run=settings.notify_dry_run,
            )
        )
    return notifiers


class NotificationService:
    """Coordina la lógica de envío condicional y el registro en `app.notifications_log`."""

    def __init__(
        self,
        repository: NotificationRepository,
        notifiers: list[BaseNotifier],
    ) -> None:
        self.repository = repository
        self.notifiers = notifiers

    def check_and_send_monthly_reminder(
        self,
        today: date | None = None,
    ) -> tuple[bool, list[NotificationResult]]:
        """Envía el recordatorio mensual SOLO si faltan movimientos del mes anterior.

        Cumple el criterio de aceptación: antes de enviar nada, consulta en
        `raw.transactions` si ya existen datos del mes anterior. Si ya están
        cargados, no envía ningún aviso.

        Returns:
            Tupla `(reminder_sent, results)`.
        """
        ref_date = today or date.today()
        target_year, target_month = previous_month(ref_date)

        if self.repository.has_transactions_for_month(target_year, target_month):
            logger.info(
                "Ya existen movimientos cargados para %04d-%02d. No se envía recordatorio.",
                target_year,
                target_month,
            )
            return False, []

        message = render_monthly_reminder(
            year=target_year,
            month=target_month,
            day_of_month=ref_date.day,
        )
        results: list[NotificationResult] = []
        for notifier in self.notifiers:
            result = notifier.send(message)
            self.repository.log_notification(
                notification_type=message.notification_type,
                subject=message.subject,
                result=result,
            )
            results.append(result)

        return True, results

    def send_monthly_summary(
        self,
        year: int | None = None,
        month: int | None = None,
    ) -> list[NotificationResult]:
        """Genera y envía el resumen financiero del mes indicado (o el último cargado)."""
        if year is None or month is None:
            latest = self.repository.get_latest_loaded_month()
            if latest is None:
                logger.warning("No hay movimientos en raw.transactions para generar resumen.")
                return []
            year, month = latest

        summary_data = self.repository.build_monthly_summary_data(year=year, month=month)
        message = render_monthly_summary(summary_data)

        results: list[NotificationResult] = []
        for notifier in self.notifiers:
            result = notifier.send(message)
            self.repository.log_notification(
                notification_type=message.notification_type,
                subject=message.subject,
                result=result,
            )
            results.append(result)

        return results
