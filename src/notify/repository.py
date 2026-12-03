"""Consultas PostgreSQL y registro de avisos en `app.notifications_log` (Fase 3)."""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from src.notify.models import CategoryBreakdown, MonthlySummaryData, NotificationResult


def previous_month(reference: date) -> tuple[int, int]:
    """Devuelve `(año, mes)` correspondiente al mes inmediatamente anterior."""
    if reference.month == 1:
        return reference.year - 1, 12
    return reference.year, reference.month - 1


class NotificationRepository:
    """Acceso a datos para comprobar cargas mensuales, generar resúmenes y loguear envíos."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @classmethod
    def from_url(cls, database_url: str) -> "NotificationRepository":
        return cls(create_engine(database_url, pool_pre_ping=True))

    def has_transactions_for_month(self, year: int, month: int) -> bool:
        """Comprueba si ya existen movimientos cargados en `raw.transactions` para ese mes."""
        sql = text(
            """
            SELECT EXISTS (
                SELECT 1
                FROM raw.transactions
                WHERE EXTRACT(YEAR FROM transaction_date) = :year
                  AND EXTRACT(MONTH FROM transaction_date) = :month
            )
            """
        )
        with self.engine.connect() as conn:
            return bool(conn.execute(sql, {"year": year, "month": month}).scalar_one())

    def get_latest_loaded_month(self) -> tuple[int, int] | None:
        """Devuelve `(año, mes)` del movimiento más reciente en `raw.transactions`."""
        sql = text("SELECT MAX(transaction_date) FROM raw.transactions")
        with self.engine.connect() as conn:
            max_date = conn.execute(sql).scalar_one_or_none()
        if max_date is None:
            return None
        return int(max_date.year), int(max_date.month)

    def build_monthly_summary_data(self, year: int, month: int) -> MonthlySummaryData:
        """Recopila gasto total, ingresos, comparativa, categorías y pendientes del mes."""
        totals_sql = text(
            """
            SELECT
                COALESCE(SUM(ABS(amount)) FILTER (WHERE amount < 0), 0) AS total_spent,
                COALESCE(SUM(amount) FILTER (WHERE amount > 0), 0) AS total_income
            FROM raw.transactions
            WHERE EXTRACT(YEAR FROM transaction_date) = :year
              AND EXTRACT(MONTH FROM transaction_date) = :month
            """
        )
        prev_year, prev_month = previous_month(date(year, month, 1))
        prev_sql = text(
            """
            SELECT SUM(ABS(amount)) AS prev_spent
            FROM raw.transactions
            WHERE amount < 0
              AND EXTRACT(YEAR FROM transaction_date) = :year
              AND EXTRACT(MONTH FROM transaction_date) = :month
            """
        )
        cat_sql = text(
            """
            SELECT
                COALESCE(c.name, 'Sin categorizar') AS category_name,
                SUM(ABS(t.amount)) AS total_spent,
                COUNT(*) AS tx_count
            FROM app.transactions t
            LEFT JOIN app.categories c ON c.id = t.category_id
            WHERE t.amount < 0
              AND EXTRACT(YEAR FROM t.transaction_date) = :year
              AND EXTRACT(MONTH FROM t.transaction_date) = :month
            GROUP BY COALESCE(c.name, 'Sin categorizar')
            ORDER BY total_spent DESC
            """
        )
        pending_sql = text(
            """
            SELECT COUNT(*)
            FROM app.review_queue
            WHERE user_decision = 'pending'
            """
        )

        with self.engine.connect() as conn:
            totals = conn.execute(totals_sql, {"year": year, "month": month}).mappings().one()
            prev_val = conn.execute(
                prev_sql, {"year": prev_year, "month": prev_month}
            ).scalar_one_or_none()
            cat_rows = conn.execute(cat_sql, {"year": year, "month": month}).mappings().all()
            pending_count = int(conn.execute(pending_sql).scalar_one())

        categories = [
            CategoryBreakdown(
                category_name=str(r["category_name"]),
                total_spent=Decimal(str(r["total_spent"])).quantize(Decimal("0.01")),
                transaction_count=int(r["tx_count"]),
            )
            for r in cat_rows
        ]

        return MonthlySummaryData(
            year=year,
            month=month,
            total_spent=Decimal(str(totals["total_spent"])).quantize(Decimal("0.01")),
            total_income=Decimal(str(totals["total_income"])).quantize(Decimal("0.01")),
            previous_month_spent=(
                Decimal(str(prev_val)).quantize(Decimal("0.01")) if prev_val is not None else None
            ),
            pending_review_count=pending_count,
            categories=categories,
        )

    def log_notification(
        self,
        notification_type: str,
        subject: str,
        result: NotificationResult,
    ) -> None:
        """Deja constancia de cada intento de envío en `app.notifications_log`."""
        sql = text(
            """
            INSERT INTO app.notifications_log (
                notification_type,
                channel,
                recipient,
                subject,
                status,
                error_message,
                sent_at
            )
            VALUES (
                :notification_type,
                :channel,
                :recipient,
                :subject,
                :status,
                :error_message,
                :sent_at
            )
            """
        )
        with self.engine.begin() as conn:
            conn.execute(
                sql,
                {
                    "notification_type": notification_type,
                    "channel": result.channel,
                    "recipient": result.recipient,
                    "subject": subject,
                    "status": result.status,
                    "error_message": result.error_message,
                    "sent_at": datetime.now(UTC),
                },
            )
