"""Repositorio de lectura de marts analíticos de dbt y gestión de presupuestos.

Lee directamente de las tablas construidas por dbt en el esquema `marts`
(`mart_monthly_category_spend`, `mart_subscriptions`, `mart_anomalies`,
`mart_budget_status`, `mart_spending_patterns`). Si las tablas de marts aún no
se han materializado, devuelve DataFrames vacíos sin romper el dashboard.
"""

from datetime import UTC, datetime
from decimal import Decimal

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError


class AnalyticsRepository:
    """Acceso de lectura a `marts.*` y CRUD de presupuestos en `app.budgets`."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @classmethod
    def from_url(cls, database_url: str) -> "AnalyticsRepository":
        return cls(create_engine(database_url, pool_pre_ping=True))

    def _safe_query_df(self, sql: str) -> pd.DataFrame:
        """Ejecuta una consulta sobre `marts` devolviendo DataFrame vacío si aún no existe."""
        try:
            with self.engine.connect() as conn:
                return pd.read_sql(text(sql), conn)
        except (SQLAlchemyError, pd.errors.DatabaseError):
            return pd.DataFrame()

    def fetch_monthly_category_spend(self) -> pd.DataFrame:
        """Devuelve el gasto mensual por categoría en tiempo real desde app/raw.

        Usamos la vista viva para que cualquier categorización recién hecha en
        Streamlit se refleje al instante en los gráficos sin esperar a dbt.
        """
        live_df = self._safe_query_df(
            """
            WITH monthly AS (
                SELECT
                    DATE_TRUNC('month', r.transaction_date)::date AS month_start,
                    COALESCE(c.name, 'Sin categorizar') AS category_name,
                    SUM(ABS(r.amount))::numeric(12, 2) AS total_spent,
                    COUNT(*)::int AS transaction_count,
                    AVG(ABS(r.amount))::numeric(12, 2) AS avg_ticket
                FROM raw.transactions r
                LEFT JOIN app.transactions t ON t.raw_transaction_id = r.id
                LEFT JOIN app.categories c ON c.id = t.category_id
                WHERE r.amount < 0
                GROUP BY 1, 2
            )
            SELECT
                month_start,
                category_name,
                total_spent,
                transaction_count,
                avg_ticket,
                LAG(total_spent) OVER (
                    PARTITION BY category_name ORDER BY month_start
                ) AS prev_month_spent,
                AVG(total_spent) OVER (
                    PARTITION BY category_name
                )::numeric(12, 2) AS historical_avg_spent
            FROM monthly
            ORDER BY month_start DESC, total_spent DESC
            """
        )
        if not live_df.empty:
            return live_df
        return self._safe_query_df(
            """
            SELECT month_start, category_name, total_spent, transaction_count,
                   avg_ticket, prev_month_spent, mom_change_pct,
                   historical_avg_spent, vs_avg_pct
            FROM marts.mart_monthly_category_spend
            ORDER BY month_start DESC, total_spent DESC
            """
        )

    def fetch_monthly_cashflow(self) -> pd.DataFrame:
        """Devuelve ingresos, gastos, ahorro neto mensual, tasa (%) y acumulado."""
        df = self._safe_query_df(
            """
            SELECT month_start, total_income, total_spent, net_savings,
                   savings_rate_pct, cumulative_savings, transaction_count
            FROM marts.mart_monthly_cashflow
            ORDER BY month_start DESC
            """
        )
        if not df.empty:
            return df
        # Respaldo directo sobre raw.transactions si aún no se ha ejecutado dbt build
        return self._safe_query_df(
            """
            WITH monthly AS (
                SELECT
                    DATE_TRUNC('month', transaction_date)::date AS month_start,
                    COALESCE(SUM(amount) FILTER (WHERE amount > 0), 0)::numeric(12, 2) AS total_income,
                    COALESCE(SUM(ABS(amount)) FILTER (WHERE amount < 0), 0)::numeric(12, 2) AS total_spent,
                    COUNT(*)::int AS transaction_count
                FROM raw.transactions
                GROUP BY 1
            )
            SELECT
                month_start,
                total_income,
                total_spent,
                (total_income - total_spent)::numeric(12, 2) AS net_savings,
                CASE
                    WHEN total_income > 0
                    THEN ROUND(((total_income - total_spent) / total_income) * 100.0, 1)
                    ELSE NULL
                END AS savings_rate_pct,
                SUM(total_income - total_spent) OVER (
                    ORDER BY month_start
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                )::numeric(12, 2) AS cumulative_savings,
                transaction_count
            FROM monthly
            ORDER BY month_start DESC
            """
        )

    def fetch_subscriptions(self) -> pd.DataFrame:
        return self._safe_query_df(
            """
            SELECT merchant_name, category_name, charge_count, avg_amount,
                   avg_days_between_charges, last_charge_date,
                   estimated_next_charge_date, estimated_annual_cost
            FROM marts.mart_subscriptions
            ORDER BY estimated_annual_cost DESC
            """
        )

    def fetch_anomalies(self) -> pd.DataFrame:
        return self._safe_query_df(
            """
            SELECT transaction_date, merchant_name, category_name,
                   expense_amount, category_mean, z_score,
                   iqr_upper_fence, anomaly_reason
            FROM marts.mart_anomalies
            ORDER BY transaction_date DESC, z_score DESC
            """
        )

    def fetch_budget_status(self) -> pd.DataFrame:
        return self._safe_query_df(
            """
            SELECT month_start, category_name, monthly_limit, alert_threshold,
                   spent_amount, remaining_amount, pct_used, alert_status
            FROM marts.mart_budget_status
            ORDER BY month_start DESC, pct_used DESC
            """
        )

    def fetch_spending_patterns(self) -> pd.DataFrame:
        return self._safe_query_df(
            """
            SELECT academic_period, day_of_week_num, day_of_week_name,
                   transaction_count, total_spent, avg_ticket
            FROM marts.mart_spending_patterns
            ORDER BY academic_period, day_of_week_num
            """
        )

    def upsert_budget(
        self,
        category_id: int,
        monthly_limit: Decimal,
        alert_threshold: Decimal = Decimal("0.80"),
    ) -> None:
        """Crea o actualiza el presupuesto mensual de una categoría en `app.budgets`."""
        sql = text(
            """
            INSERT INTO app.budgets (category_id, monthly_limit, alert_threshold, active, updated_at)
            VALUES (:category_id, :monthly_limit, :alert_threshold, TRUE, :now)
            ON CONFLICT (category_id) DO UPDATE
            SET monthly_limit = EXCLUDED.monthly_limit,
                alert_threshold = EXCLUDED.alert_threshold,
                active = TRUE,
                updated_at = EXCLUDED.updated_at
            """
        )
        with self.engine.begin() as conn:
            conn.execute(
                sql,
                {
                    "category_id": category_id,
                    "monthly_limit": monthly_limit,
                    "alert_threshold": alert_threshold,
                    "now": datetime.now(UTC),
                },
            )
