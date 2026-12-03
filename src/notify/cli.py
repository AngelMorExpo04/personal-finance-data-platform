"""CLI rápida para probar los avisos mensuales y el resumen tras carga."""

import argparse
import logging
import sys

from src.config import get_settings
from src.notify.repository import NotificationRepository
from src.notify.service import NotificationService, build_notifiers_from_settings


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )

    parser = argparse.ArgumentParser(
        prog="gastos-notify",
        description="Envía recordatorios mensuales condicionales o resúmenes tras carga.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--check-reminder",
        action="store_true",
        help="Comprueba si faltan datos del mes anterior y avisa solo si faltan.",
    )
    group.add_argument(
        "--send-summary",
        action="store_true",
        help="Envía el resumen del último mes cargado.",
    )
    args = parser.parse_args(argv)

    repo = NotificationRepository.from_url(settings.database_url)
    service = NotificationService(
        repository=repo,
        notifiers=build_notifiers_from_settings(settings),
    )

    if args.check_reminder:
        sent, results = service.check_and_send_monthly_reminder()
        if not sent:
            print("Datos del mes anterior ya cargados: no se envió recordatorio.")
        else:
            print(f"Recordatorio procesado en {len(results)} canal(es): {results}")
    else:
        results = service.send_monthly_summary()
        print(f"Resumen mensual procesado en {len(results)} canal(es): {results}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
