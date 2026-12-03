"""Tests unitarios para estadísticas, previsión a fin de mes y proyecto dbt (Fase 4)."""

from pathlib import Path

import pandas as pd
import yaml
from src.stats.forecast import (
    detect_anomalies_in_series,
    detect_subscriptions_from_df,
    forecast_month_end_spend,
)


def test_forecast_month_end_spend_blends_early_month_spikes_with_history() -> None:
    """Al principio de mes (ej. día 3 tras pagar alquiler), el suavizado con histórico
    evita la sobreestimación extrema del ritmo lineal simple.
    """
    res = forecast_month_end_spend(
        spent_to_date=500.0,
        day_of_month=3,
        days_in_month=30,
        historical_monthly_totals=[950.0, 1020.0, 990.0],
    )
    assert res.simple_run_rate == 5000.0
    assert res.time_series_forecast is not None
    assert res.recommended_forecast < 2000.0
    assert res.recommended_forecast >= 500.0
    assert res.method_used == "exponential_smoothing_blended"


def test_forecast_month_end_spend_without_history_falls_back_to_run_rate() -> None:
    """Sin histórico previo utiliza la proyección lineal simple."""
    res = forecast_month_end_spend(
        spent_to_date=450.0,
        day_of_month=15,
        days_in_month=30,
        historical_monthly_totals=[],
    )
    assert res.recommended_forecast == 900.0
    assert res.time_series_forecast is None
    assert res.method_used == "simple_run_rate"


def test_detect_anomalies_in_series_flags_outlier_by_zscore_and_iqr() -> None:
    """Un gasto muy por encima de la distribución habitual de su categoría se marca anómalo."""
    amounts = [22.0, 25.0, 24.5, 27.0, 23.0, 26.0, 24.0, 210.0]
    anomalies = detect_anomalies_in_series(amounts, z_threshold=2.0)

    assert len(anomalies) == 1
    assert anomalies[0]["amount"] == 210.0
    assert anomalies[0]["reason"] == "both"


def test_detect_subscriptions_identifies_monthly_stable_charges() -> None:
    """Detecta cargos mensuales de importe estable (Spotify/Netflix) y descarta compras irregulares."""
    df = pd.DataFrame(
        [
            {"merchant_name": "spotify", "transaction_date": "2026-01-08", "expense_amount": 10.99},
            {"merchant_name": "spotify", "transaction_date": "2026-02-08", "expense_amount": 10.99},
            {"merchant_name": "spotify", "transaction_date": "2026-03-08", "expense_amount": 10.99},
            {
                "merchant_name": "mercadona",
                "transaction_date": "2026-01-03",
                "expense_amount": 45.20,
            },
            {
                "merchant_name": "mercadona",
                "transaction_date": "2026-01-07",
                "expense_amount": 18.40,
            },
            {
                "merchant_name": "mercadona",
                "transaction_date": "2026-01-14",
                "expense_amount": 72.10,
            },
        ]
    )
    subs = detect_subscriptions_from_df(df)

    assert len(subs) == 1
    assert subs.iloc[0]["merchant_name"] == "spotify"
    assert subs.iloc[0]["charge_count"] == 3
    assert subs.iloc[0]["estimated_annual_cost"] == 131.88


def test_dbt_project_files_and_yaml_schemas_are_valid() -> None:
    """Verifica que el proyecto dbt tiene todos sus modelos, configuración y tests YAML válidos."""
    dbt_root = Path("dbt")
    required_files = [
        dbt_root / "dbt_project.yml",
        dbt_root / "profiles.yml",
        dbt_root / "macros" / "generate_schema_name.sql",
        dbt_root / "models" / "staging" / "sources.yml",
        dbt_root / "models" / "staging" / "stg_transactions.sql",
        dbt_root / "models" / "staging" / "schema.yml",
        dbt_root / "models" / "marts" / "mart_monthly_category_spend.sql",
        dbt_root / "models" / "marts" / "mart_subscriptions.sql",
        dbt_root / "models" / "marts" / "mart_anomalies.sql",
        dbt_root / "models" / "marts" / "mart_budget_status.sql",
        dbt_root / "models" / "marts" / "mart_spending_patterns.sql",
        dbt_root / "models" / "marts" / "schema.yml",
    ]
    for path in required_files:
        assert path.exists(), f"Falta el archivo dbt obligatorio: {path}"

    # Comprobamos que todos los YAML parsean sin errores de sintaxis
    for yaml_path in (
        dbt_root / "dbt_project.yml",
        dbt_root / "profiles.yml",
        dbt_root / "models" / "staging" / "sources.yml",
        dbt_root / "models" / "staging" / "schema.yml",
        dbt_root / "models" / "marts" / "schema.yml",
    ):
        parsed = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)
