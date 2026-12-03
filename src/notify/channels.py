"""Canales de envío de notificaciones: correo SMTP y push con ntfy (Sección 10.3).

Todas las credenciales se leen únicamente de variables de entorno. Además,
ambos canales soportan `dry_run=True` para simular envíos durante pruebas o
desarrollo local sin disparar correos ni peticiones externas reales.
"""

import logging
import smtplib
from abc import ABC, abstractmethod
from email.message import EmailMessage
from urllib import request

from src.notify.models import NotificationMessage, NotificationResult

logger = logging.getLogger(__name__)


class BaseNotifier(ABC):
    """Contrato común para cualquier canal de aviso (correo, ntfy, etc.)."""

    channel_name: str = "email"

    @abstractmethod
    def send(self, message: NotificationMessage) -> NotificationResult:
        """Envía el mensaje y devuelve un `NotificationResult` con el estado."""


class EmailNotifier(BaseNotifier):
    """Canal principal: correo electrónico por SMTP con contraseña de aplicación."""

    channel_name = "email"

    def __init__(
        self,
        smtp_host: str,
        smtp_port: int,
        smtp_user: str,
        smtp_password: str,
        recipient: str,
        use_tls: bool = True,
        dry_run: bool = False,
    ) -> None:
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.smtp_user = smtp_user
        self.smtp_password = smtp_password
        self.recipient = recipient
        self.use_tls = use_tls
        self.dry_run = dry_run

    def send(self, message: NotificationMessage) -> NotificationResult:
        target = self.recipient or self.smtp_user or "dry-run@local"

        if self.dry_run:
            logger.info("[DRY-RUN EMAIL] Para=%s | Asunto=%s", target, message.subject)
            return NotificationResult(channel="email", recipient=target, status="sent")

        if not (self.smtp_host and self.smtp_user and self.smtp_password and self.recipient):
            return NotificationResult(
                channel="email",
                recipient=target,
                status="failed",
                error_message="Faltan variables SMTP (SMTP_HOST, SMTP_USER, SMTP_PASSWORD o NOTIFY_EMAIL_TO).",
            )

        email_msg = EmailMessage()
        email_msg["Subject"] = message.subject
        email_msg["From"] = self.smtp_user
        email_msg["To"] = self.recipient
        email_msg.set_content(message.body_text)
        if message.body_html:
            email_msg.add_alternative(message.body_html, subtype="html")

        try:
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=20) as server:
                if self.use_tls:
                    server.starttls()
                server.login(self.smtp_user, self.smtp_password)
                server.send_message(email_msg)
            return NotificationResult(channel="email", recipient=self.recipient, status="sent")
        except Exception as exc:
            logger.exception("Error enviando correo SMTP a %s", self.recipient)
            return NotificationResult(
                channel="email",
                recipient=self.recipient,
                status="failed",
                error_message=str(exc),
            )


class NtfyNotifier(BaseNotifier):
    """Canal opcional: notificaciones push mediante un servidor ntfy autoalojado."""

    channel_name = "ntfy"

    def __init__(self, base_url: str, topic: str, dry_run: bool = False) -> None:
        self.base_url = base_url.rstrip("/")
        self.topic = topic.strip("/")
        self.dry_run = dry_run

    def send(self, message: NotificationMessage) -> NotificationResult:
        endpoint = f"{self.base_url}/{self.topic}"

        if self.dry_run:
            logger.info("[DRY-RUN NTFY] Endpoint=%s | Título=%s", endpoint, message.subject)
            return NotificationResult(channel="ntfy", recipient=endpoint, status="sent")

        req = request.Request(
            endpoint,
            data=message.body_text.encode("utf-8"),
            headers={"Title": message.subject.encode("utf-8")},
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    return NotificationResult(channel="ntfy", recipient=endpoint, status="sent")
                return NotificationResult(
                    channel="ntfy",
                    recipient=endpoint,
                    status="failed",
                    error_message=f"HTTP {resp.status}",
                )
        except Exception as exc:
            logger.exception("Error enviando notificación ntfy a %s", endpoint)
            return NotificationResult(
                channel="ntfy",
                recipient=endpoint,
                status="failed",
                error_message=str(exc),
            )
