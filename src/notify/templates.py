"""Plantillas en español natural para los avisos mensuales y resúmenes (RF9 y RF10).

Generamos tanto una versión en texto plano (ideal para `ntfy` y clientes
ligeros) como una versión HTML limpia y legible para correo electrónico.
"""

from src.notify.models import MonthlySummaryData, NotificationMessage

SPANISH_MONTHS: tuple[str, ...] = (
    "",
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


def month_label(year: int, month: int) -> str:
    """Devuelve una etiqueta legible como 'enero de 2026'."""
    name = SPANISH_MONTHS[month] if 1 <= month <= 12 else str(month)
    return f"{name} de {year}"


def render_monthly_reminder(year: int, month: int, day_of_month: int = 1) -> NotificationMessage:
    """Redacta el aviso mensual cuando todavía no se ha cargado el CSV del mes anterior.

    Adapta el tono según sea el primer aviso (día 1) o un recordatorio de
    seguimiento (días 3 y 7).
    """
    period = month_label(year, month)
    if day_of_month <= 1:
        subject = f"Recordatorio mensual: sube los movimientos de {period}"
        intro = (
            f"Hoy empieza un nuevo mes y todavía no constan movimientos cargados "
            f"correspondientes a {period}."
        )
    else:
        subject = f"Recordatorio (día {day_of_month}): aún faltan los movimientos de {period}"
        intro = (
            f"Seguimos sin detectar movimientos de {period} en la base de datos. "
            f"Este es un recordatorio automático del día {day_of_month}."
        )

    body_text = (
        f"Hola,\n\n"
        f"{intro}\n\n"
        f"Pasos rápidos:\n"
        f"1. Descarga el extracto CSV de tu banco de {period}.\n"
        f"2. Suelta el fichero en la carpeta local inbox/.\n"
        f"3. El sensor de Dagster lanzará automáticamente la ingesta, categorización y resumen.\n\n"
        f"— Tu gestor local de gastos con IA\n"
    )

    body_html = (
        f"<html><body style='font-family: sans-serif; color: #1a202c;'>"
        f"<h2 style='color: #1b365d;'>Recordatorio de carga mensual</h2>"
        f"<p>{intro}</p>"
        f"<ol>"
        f"<li>Descarga el extracto CSV de tu banco de <strong>{period}</strong>.</li>"
        f"<li>Copia el fichero en tu carpeta local <code>inbox/</code>.</li>"
        f"<li>Dagster detectará el archivo y ejecutará el pipeline automáticamente.</li>"
        f"</ol>"
        f"<p style='color: #718096; font-size: 0.9em;'>Plataforma local de finanzas personales</p>"
        f"</body></html>"
    )

    return NotificationMessage(
        notification_type="monthly_reminder",
        subject=subject,
        body_text=body_text,
        body_html=body_html,
    )


def render_monthly_summary(summary: MonthlySummaryData) -> NotificationMessage:
    """Redacta el resumen mensual tras una carga correcta del pipeline (RF10)."""
    period = month_label(summary.year, summary.month)
    subject = f"Resumen de gastos de {period}: {summary.total_spent:.2f} €"

    change_pct = summary.spent_change_pct
    if change_pct is None:
        comparison_line = "Comparativa mes anterior: sin datos previos suficientes."
    elif change_pct > 0:
        comparison_line = (
            f"Comparativa mes anterior: +{change_pct:.1f} % "
            f"(mes anterior: {summary.previous_month_spent:.2f} €)."
        )
    else:
        comparison_line = (
            f"Comparativa mes anterior: {change_pct:.1f} % "
            f"(mes anterior: {summary.previous_month_spent:.2f} €)."
        )

    cat_lines = [
        f"  - {c.category_name}: {c.total_spent:.2f} € ({c.transaction_count} mov.)"
        for c in summary.categories
    ]
    cat_block = "\n".join(cat_lines) if cat_lines else "  - Sin gastos categorizados aún."

    subs_block = (
        "\n".join(f"  - {sub}" for sub in summary.new_subscriptions)
        if summary.new_subscriptions
        else "  - No se detectaron nuevas suscripciones este mes."
    )

    body_text = (
        f"Resumen financiero de {period}\n"
        f"====================================\n"
        f"Gasto total   : {summary.total_spent:.2f} €\n"
        f"Ingresos      : {summary.total_income:.2f} €\n"
        f"Balance neto  : {summary.net_balance:.2f} €\n"
        f"{comparison_line}\n\n"
        f"Desglose por categorías:\n{cat_block}\n\n"
        f"Cola de revisión pendiente: {summary.pending_review_count} gasto(s).\n\n"
        f"Posibles suscripciones nuevas:\n{subs_block}\n"
    )

    cat_rows_html = "".join(
        f"<tr><td style='padding:4px 8px;'>{c.category_name}</td>"
        f"<td style='padding:4px 8px; text-align:right;'>{c.total_spent:.2f} €</td>"
        f"<td style='padding:4px 8px; text-align:right;'>{c.transaction_count}</td></tr>"
        for c in summary.categories
    )

    body_html = (
        f"<html><body style='font-family: sans-serif; color: #1a202c;'>"
        f"<h2 style='color: #1b365d;'>Resumen de gastos: {period}</h2>"
        f"<p><strong>Gasto total:</strong> {summary.total_spent:.2f} € &nbsp;|&nbsp; "
        f"<strong>Ingresos:</strong> {summary.total_income:.2f} € &nbsp;|&nbsp; "
        f"<strong>Balance neto:</strong> {summary.net_balance:.2f} €</p>"
        f"<p>{comparison_line}</p>"
        f"<h3>Desglose por categorías</h3>"
        f"<table border='1' cellspacing='0' style='border-collapse:collapse; border-color:#cbd5e0;'>"
        f"<tr><th style='padding:4px 8px;'>Categoría</th>"
        f"<th style='padding:4px 8px;'>Gasto</th>"
        f"<th style='padding:4px 8px;'>Movimientos</th></tr>"
        f"{cat_rows_html}"
        f"</table>"
        f"<p><strong>Pendientes de revisión:</strong> {summary.pending_review_count}</p>"
        f"</body></html>"
    )

    return NotificationMessage(
        notification_type="monthly_summary",
        subject=subject,
        body_text=body_text,
        body_html=body_html,
    )
