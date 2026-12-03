"""Subpaquete de estadísticas y previsión (Fase 4): forecasting, anomalías y marts."""

from src.stats.forecast import (
    MonthEndForecast,
    detect_anomalies_in_series,
    detect_subscriptions_from_df,
    forecast_month_end_spend,
)

__all__ = [
    "MonthEndForecast",
    "detect_anomalies_in_series",
    "detect_subscriptions_from_df",
    "forecast_month_end_spend",
]
