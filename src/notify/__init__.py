"""Subpaquete de notificaciones (Fase 3): correo SMTP, ntfy y plantillas."""

from src.notify.service import NotificationService, build_notifiers_from_settings
from src.notify.templates import render_monthly_reminder, render_monthly_summary

__all__ = [
    "NotificationService",
    "build_notifiers_from_settings",
    "render_monthly_reminder",
    "render_monthly_summary",
]
