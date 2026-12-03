"""Modelos de previsión de gasto a fin de mes, anomalías y suscripciones (Sección 9).

Combina:
1. Un modelo simple basado en el ritmo diario de gasto del mes en curso,
   suavizado con el histórico para no dispararse el día 2 tras pagar el alquiler.
2. Un modelo de series temporales (suavizado exponencial simple con
   `statsmodels` cuando está instalado y hay >= 3 meses de histórico, con
   respaldo matemático equivalente en `numpy`).
3. Funciones estadísticas puras para detectar anomalías (z-score + IQR) y
   suscripciones recurrentes sobre DataFrames de pandas.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class MonthEndForecast:
    """Previsión del gasto total esperado al cierre del mes actual."""

    spent_to_date: float
    day_of_month: int
    days_in_month: int
    simple_run_rate: float
    blended_forecast: float
    time_series_forecast: float | None
    recommended_forecast: float
    method_used: str


def _exponential_smoothing_next(series: list[float], alpha: float = 0.5) -> float:
    """Predice el siguiente valor de una serie mensual con suavizado exponencial.

    Si `statsmodels` está disponible y hay al menos 3 observaciones, ajusta
    `SimpleExpSmoothing` optimizando el nivel; en caso contrario aplica la
    recurrencia clásica `s_t = alpha * y_t + (1 - alpha) * s_{t-1}`.
    """
    if len(series) >= 3:
        try:
            from statsmodels.tsa.holtwinters import SimpleExpSmoothing

            model = SimpleExpSmoothing(np.asarray(series, dtype=np.float64)).fit(
                smoothing_level=alpha,
                optimized=False,
            )
            return float(model.forecast(1)[0])
        except ImportError:
            pass

    level = float(series[0])
    for value in series[1:]:
        level = alpha * float(value) + (1.0 - alpha) * level
    return level


def forecast_month_end_spend(
    spent_to_date: float,
    day_of_month: int,
    days_in_month: int,
    historical_monthly_totals: list[float] | None = None,
) -> MonthEndForecast:
    """Calcula la previsión de gasto a fin de mes combinando ritmo actual e histórico.

    A principio de mes (cuando apenas han pasado 3 o 4 días), multiplicar el
    gasto acumulado por `30 / día` suele sobreestimar enormemente si ya se ha
    pagado el alquiler. Por eso ponderamos la proyección lineal por la fracción
    del mes transcurrida (`progress`) y el resto por la referencia histórica.
    """
    if days_in_month <= 0:
        raise ValueError("days_in_month debe ser positivo.")

    clamped_day = max(1, min(day_of_month, days_in_month))
    spent = max(0.0, float(spent_to_date))
    progress = clamped_day / days_in_month

    # 1. Modelo simple: proyección lineal a ritmo diario actual
    simple_run_rate = round((spent / clamped_day) * days_in_month, 2)

    history = [float(x) for x in (historical_monthly_totals or []) if float(x) > 0]
    if not history:
        return MonthEndForecast(
            spent_to_date=round(spent, 2),
            day_of_month=clamped_day,
            days_in_month=days_in_month,
            simple_run_rate=simple_run_rate,
            blended_forecast=simple_run_rate,
            time_series_forecast=None,
            recommended_forecast=simple_run_rate,
            method_used="simple_run_rate",
        )

    # 2. Modelo ponderado con la media histórica
    hist_mean = float(np.mean(history))
    blended = max(spent, progress * simple_run_rate + (1.0 - progress) * hist_mean)
    blended = round(blended, 2)

    # 3. Modelo de series temporales (suavizado exponencial) cuando hay >= 2 meses
    ts_forecast: float | None = None
    if len(history) >= 2:
        ts_base = _exponential_smoothing_next(history)
        ts_val = max(spent, progress * simple_run_rate + (1.0 - progress) * ts_base)
        ts_forecast = round(ts_val, 2)
        recommended = ts_forecast
        method = "exponential_smoothing_blended"
    else:
        recommended = blended
        method = "historical_mean_blended"

    return MonthEndForecast(
        spent_to_date=round(spent, 2),
        day_of_month=clamped_day,
        days_in_month=days_in_month,
        simple_run_rate=simple_run_rate,
        blended_forecast=blended,
        time_series_forecast=ts_forecast,
        recommended_forecast=recommended,
        method_used=method,
    )


def detect_anomalies_in_series(
    amounts: list[float],
    z_threshold: float = 2.0,
) -> list[dict[str, float | int | str]]:
    """Detecta importes anómalos en una categoría mediante z-score e IQR.

    Espejo en Python de `dbt/models/marts/mart_anomalies.sql` para pruebas
    unitarias y análisis locales rápidos.
    """
    if len(amounts) < 4:
        return []

    arr = np.asarray(amounts, dtype=np.float64)
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=1))
    q1, q3 = np.percentile(arr, [25, 75])
    iqr_upper = float(q3 + 1.5 * (q3 - q1))

    anomalies: list[dict[str, float | int | str]] = []
    for idx, val in enumerate(arr):
        z = float((val - mean) / std) if std > 0 else 0.0
        is_z = z >= z_threshold
        is_iqr = float(val) > iqr_upper
        if is_z or is_iqr:
            reason = "both" if (is_z and is_iqr) else ("z_score" if is_z else "iqr")
            anomalies.append(
                {
                    "index": idx,
                    "amount": round(float(val), 2),
                    "z_score": round(z, 2),
                    "iqr_upper_fence": round(iqr_upper, 2),
                    "reason": reason,
                }
            )
    return anomalies


def detect_subscriptions_from_df(df: pd.DataFrame) -> pd.DataFrame:
    """Detecta suscripciones mensuales recurrentes a partir de un DataFrame de gastos.

    Espera las columnas `merchant_name`, `transaction_date` y `expense_amount`.
    Aplica exactamente los mismos criterios que `mart_subscriptions.sql`:
    >= 2 cargos, intervalo medio entre 25 y 35 días y desviación relativa <= 10 %.
    """
    if df.empty:
        return pd.DataFrame(
            columns=["merchant_name", "charge_count", "avg_amount", "avg_days_between_charges"]
        )

    working = df.copy()
    working["transaction_date"] = pd.to_datetime(working["transaction_date"])
    working = working.sort_values(["merchant_name", "transaction_date"])

    detected: list[dict[str, float | int | str]] = []
    for merchant, group in working.groupby("merchant_name"):
        if len(group) < 2:
            continue
        diffs = group["transaction_date"].diff().dropna().dt.days
        avg_days = float(diffs.mean())
        amounts = group["expense_amount"].astype(float)
        avg_amount = float(amounts.mean())
        std_amount = float(amounts.std(ddof=0))

        if 25.0 <= avg_days <= 35.0 and avg_amount > 0 and (std_amount / avg_amount) <= 0.10:
            detected.append(
                {
                    "merchant_name": str(merchant),
                    "charge_count": int(len(group)),
                    "avg_amount": round(avg_amount, 2),
                    "avg_days_between_charges": round(avg_days, 1),
                    "estimated_annual_cost": round(avg_amount * 12.0, 2),
                }
            )

    return pd.DataFrame(detected)
