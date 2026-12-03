"""Generador reproducible de movimientos bancarios sintéticos en formato español.

Permite poblar el repositorio, los tests y el entorno Docker con datos
realistas (ruido bancario, suscripciones mensuales, compras cotidianas,
ingresos y algún gasto puntual) sin exponer nunca ningún dato bancario real.

Ejemplo de uso:
    python -m src.ingest.synthetic --output data/sample/movimientos_sinteticos_2026_01.csv --months 3 --seed 42
"""

import argparse
import csv
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True)
class MerchantTemplate:
    """Plantilla para simular cargos realistas de un comercio concreto."""

    raw_patterns: tuple[str, ...]
    min_amount: float
    max_amount: float
    category_hint: str


# Catálogo de comercios cotidianos con prefijos y ruido propios de bancos españoles
DAILY_MERCHANTS: tuple[MerchantTemplate, ...] = (
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. 4548****1234 MERCADONA S.A. {date_short} GRANADA",
            "PAGO CON TARJETA MERCADONA GRANADA REF {ref}",
            "COMPRA TARJ. APPLE PAY MERCADONA S.A. ESP",
        ),
        min_amount=-85.0,
        max_amount=-18.0,
        category_hint="Supermercado",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. 4548****1234 LIDL SUPERMERCADOS {date_short} GRANADA",
            "PAGO MOVIL LIDL SUPERMERCADOS S.A.U. ES",
        ),
        min_amount=-55.0,
        max_amount=-12.0,
        category_hint="Supermercado",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. CARREFOUR EXPRESS {date_short} MADRID",
            "PAGO CON TARJETA CARREFOUR EXPRESS AUT:{ref}",
        ),
        min_amount=-32.0,
        max_amount=-6.5,
        category_hint="Supermercado",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. CAFETERIA LA ESQUINA {date_short} GRANADA",
            "PAGO MOVIL CAFETERIA LA ESQUINA",
        ),
        min_amount=-7.5,
        max_amount=-1.8,
        category_hint="Restauración",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. 4548****1234 BAR TAPAS EL RINCON GRANADA",
            "PAGO CON TARJETA RESTAURANTE LA BOTICA {date_short} GRANADA",
        ),
        min_amount=-42.0,
        max_amount=-12.5,
        category_hint="Restauración",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. PAYPAL *UBER EATS {ref} AMSTERDAM",
            "PAGO MOVIL GLOVO BARCELONA REF {ref}",
        ),
        min_amount=-28.0,
        max_amount=-13.0,
        category_hint="Restauración",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. METRO GRANADA RECARGA {date_short}",
            "PAGO CON TARJETA BONOBUS GRANADA",
        ),
        min_amount=-20.0,
        max_amount=-5.0,
        category_hint="Transporte",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. 4548****1234 E.S. REPSOL {date_short} GRANADA",
            "PAGO CON TARJETA CEPSA ESTACION SERVICIO REF {ref}",
        ),
        min_amount=-62.0,
        max_amount=-25.0,
        category_hint="Transporte",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. FARMACIA SAN JOSE {date_short} GRANADA",
            "PAGO MOVIL FARMACIA CENTRAL GRANADA",
        ),
        min_amount=-34.0,
        max_amount=-4.5,
        category_hint="Salud",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. ZARA ESPANA S.A. {date_short} MADRID",
            "COMPRA TARJ. 4548****1234 DECATHLON ESPANA GRANADA",
            "COMPRA TARJ. AMZN MKTP ES*{ref} LUXEMBOURG",
        ),
        min_amount=-75.0,
        max_amount=-14.0,
        category_hint="Compras",
    ),
    MerchantTemplate(
        raw_patterns=(
            "COMPRA TARJ. CINES KINEPOLIS GRANADA {date_short}",
            "PAGO CON TARJETA STEAM GAMES {ref} LUXEMBOURG",
        ),
        min_amount=-35.0,
        max_amount=-8.5,
        category_hint="Ocio",
    ),
    MerchantTemplate(
        raw_patterns=(
            "BIZUM ENVIADO A CARLOS CENA",
            "BIZUM ENVIADO A LAURA ENTRADAS",
        ),
        min_amount=-30.0,
        max_amount=-8.0,
        category_hint="Transferencias",
    ),
)

# Pagos recurrentes mensuales (útiles para detectar suscripciones en Fase 4)
MONTHLY_RECURRING: tuple[tuple[int, str, Decimal], ...] = (
    (1, "TRANSFERENCIA A FAVOR DE NOMINA PROYECTO TECH S.L.", Decimal("1450.00")),
    (2, "ADEUDO SEPA ALQUILER VIVIENDA GRANADA", Decimal("-480.00")),
    (5, "RECIBO DIGI SPAIN TELECOM S.L.", Decimal("-20.00")),
    (8, "COMPRA TARJ. 4548****1234 SPOTIFY P884122 DUBLIN", Decimal("-10.99")),
    (12, "COMPRA TARJ. NETFLIX.COM AMSTERDAM", Decimal("-12.99")),
    (18, "RECIBO ENDESA ENERGIA S.A.U.", Decimal("-48.50")),
    (22, "COMPRA TARJ. 4548****1234 GIMNASIO SYNERGYM GRANADA", Decimal("-29.90")),
)


def _format_spanish_number(value: Decimal) -> str:
    """Formatea un Decimal al estilo bancario español (ej. `-1.234,56`)."""
    sign = "-" if value < 0 else ""
    abs_val = abs(value).quantize(Decimal("0.01"))
    integer_part, decimal_part = f"{abs_val:.2f}".split(".")
    # Añadimos separador de miles con punto
    groups: list[str] = []
    while len(integer_part) > 3:
        groups.append(integer_part[-3:])
        integer_part = integer_part[:-3]
    groups.append(integer_part)
    formatted_int = ".".join(reversed(groups))
    return f"{sign}{formatted_int},{decimal_part}"


def generate_synthetic_csv(
    output_path: Path,
    start_year: int = 2026,
    start_month: int = 1,
    months: int = 3,
    seed: int = 42,
    initial_balance: Decimal = Decimal("2350.00"),
) -> int:
    """Genera un fichero CSV sintético de movimientos bancarios españoles.

    Returns:
        Número total de movimientos escritos en el fichero.
    """
    rng = random.Random(seed)
    events: list[tuple[date, str, Decimal]] = []

    for offset in range(months):
        year = start_year + (start_month - 1 + offset) // 12
        month = (start_month - 1 + offset) % 12 + 1

        # 1. Añadimos los movimientos recurrentes fijos del mes
        for day, description, base_amount in MONTHLY_RECURRING:
            tx_date = date(year, month, day)
            # La factura de luz varía ligeramente cada mes para mayor realismo
            if "ENDESA" in description:
                delta = Decimal(str(round(rng.uniform(-9.0, 12.0), 2)))
                amount = (base_amount + delta).quantize(Decimal("0.01"))
            else:
                amount = base_amount
            events.append((tx_date, description, amount))

        # 2. Añadimos entre 28 y 38 compras cotidianas repartidas a lo largo del mes
        first_day = date(year, month, 1)
        next_month = date(year + (month // 12), (month % 12) + 1, 1)
        days_in_month = (next_month - first_day).days

        for _ in range(rng.randint(28, 38)):
            day_num = rng.randint(1, days_in_month)
            tx_date = first_day + timedelta(days=day_num - 1)
            merchant = rng.choice(DAILY_MERCHANTS)
            pattern = rng.choice(merchant.raw_patterns)
            raw_desc = pattern.format(
                date_short=tx_date.strftime("%d/%m/%Y"),
                ref=rng.randint(100000, 999999),
            )
            amount = Decimal(str(round(rng.uniform(merchant.min_amount, merchant.max_amount), 2)))
            events.append((tx_date, raw_desc, amount))

    # Ordenamos cronológicamente para calcular el saldo acumulado de forma coherente
    events.sort(key=lambda item: item[0])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    running_balance = initial_balance

    with output_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(["Fecha operación", "Concepto", "Importe", "Saldo"])
        for tx_date, raw_desc, amount in events:
            running_balance = (running_balance + amount).quantize(Decimal("0.01"))
            writer.writerow(
                [
                    tx_date.strftime("%d/%m/%Y"),
                    raw_desc,
                    _format_spanish_number(amount),
                    _format_spanish_number(running_balance),
                ]
            )

    return len(events)


def main() -> None:
    """CLI rápida para regenerar el dataset sintético de ejemplo."""
    parser = argparse.ArgumentParser(
        description="Genera un extracto bancario CSV sintético para pruebas y demo."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/sample/movimientos_sinteticos_2026_01.csv"),
        help="Ruta del CSV de salida.",
    )
    parser.add_argument("--year", type=int, default=2026, help="Año inicial.")
    parser.add_argument("--month", type=int, default=1, help="Mes inicial (1-12).")
    parser.add_argument("--months", type=int, default=3, help="Número de meses a generar.")
    parser.add_argument("--seed", type=int, default=42, help="Semilla aleatoria.")
    args = parser.parse_args()

    total = generate_synthetic_csv(
        output_path=args.output,
        start_year=args.year,
        start_month=args.month,
        months=args.months,
        seed=args.seed,
    )
    print(f"Generado '{args.output}' con {total} movimientos sintéticos.")


if __name__ == "__main__":
    main()
