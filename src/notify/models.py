"""Modelos de datos para las notificaciones mensuales y resúmenes (Fase 3)."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class CategoryBreakdown(BaseModel):
    """Gasto acumulado de una categoría durante un mes concreto."""

    category_name: str
    total_spent: Decimal
    transaction_count: int = Field(ge=0)


class MonthlySummaryData(BaseModel):
    """Datos agregados que alimentan el correo/aviso de resumen mensual (RF10)."""

    year: int
    month: int
    total_spent: Decimal = Decimal("0.00")
    total_income: Decimal = Decimal("0.00")
    previous_month_spent: Decimal | None = None
    pending_review_count: int = 0
    categories: list[CategoryBreakdown] = Field(default_factory=list)
    new_subscriptions: list[str] = Field(default_factory=list)

    @property
    def net_balance(self) -> Decimal:
        """Balance neto del mes (ingresos menos gastos)."""
        return (self.total_income - self.total_spent).quantize(Decimal("0.01"))

    @property
    def spent_change_pct(self) -> float | None:
        """Variación porcentual del gasto respecto al mes anterior."""
        if self.previous_month_spent is None or self.previous_month_spent == Decimal("0"):
            return None
        delta = self.total_spent - self.previous_month_spent
        return round(float(delta / self.previous_month_spent) * 100.0, 1)


class NotificationMessage(BaseModel):
    """Mensaje ya renderizado listo para enviarse por correo o ntfy."""

    notification_type: Literal["monthly_reminder", "monthly_summary", "budget_alert"]
    subject: str
    body_text: str
    body_html: str | None = None


class NotificationResult(BaseModel):
    """Resultado de intentar enviar una notificación por un canal concreto."""

    channel: Literal["email", "ntfy"]
    recipient: str
    status: Literal["sent", "failed"]
    error_message: str | None = None
