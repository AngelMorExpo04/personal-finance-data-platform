"""Generador reproducible del conjunto etiquetado de evaluación (150 gastos).

Crea `data/sample/labeled_transactions.csv` con 150 movimientos realistas
etiquetados a mano con su categoría verdadera (`true_category`). Incluye:
- Comercios repetidos con distinto ruido bancario (evalúa reglas exactas y
  normalización).
- Variantes de comercios dentro de una misma categoría (evalúa la búsqueda de
  vecinos por similitud coseno).
- Comercios poco frecuentes o novedosos (evalúa que el sistema los derive a la
  cola de revisión en lugar de inventar una categoría errónea).
"""

import csv
from pathlib import Path

# Conjunto curado de movimientos etiquetados (sin ningún dato bancario real).
# Cada tupla es: (raw_description, amount, true_category).
LABELED_EXAMPLES: list[tuple[str, str, str]] = [
    # --- Supermercado (18) ---
    ("COMPRA TARJ. 4548****1234 MERCADONA S.A. 02/01/2026 GRANADA", "-54,20", "Supermercado"),
    ("PAGO CON TARJETA MERCADONA GRANADA REF 112233", "-38,15", "Supermercado"),
    ("COMPRA TARJ. APPLE PAY MERCADONA S.A. ESP", "-62,40", "Supermercado"),
    ("COMPRA TARJ. 4548****1234 LIDL SUPERMERCADOS 05/01/2026 GRANADA", "-29,80", "Supermercado"),
    ("PAGO MOVIL LIDL SUPERMERCADOS S.A.U. ES", "-41,10", "Supermercado"),
    ("COMPRA TARJ. CARREFOUR EXPRESS 08/01/2026 MADRID", "-18,50", "Supermercado"),
    ("PAGO CON TARJETA CARREFOUR EXPRESS AUT:998811", "-22,30", "Supermercado"),
    ("COMPRA TARJ. DIA SUPERMERCADOS 12/01/2026 GRANADA", "-19,90", "Supermercado"),
    ("COMPRA TARJ. ALCAMPO SUPERMERCADO GRANADA", "-47,60", "Supermercado"),
    ("COMPRA TARJ. MERCADONA S.A. 15/01/2026 GRANADA", "-51,00", "Supermercado"),
    ("PAGO CON TARJETA LIDL SUPERMERCADOS GRANADA", "-33,45", "Supermercado"),
    ("COMPRA TARJ. CARREFOUR MARKET GRANADA", "-27,10", "Supermercado"),
    ("COMPRA TARJ. SUPERMERCADO COVIRAN 18/01/2026 GRANADA", "-14,25", "Supermercado"),
    ("PAGO MOVIL SUPERMERCADO COVIRAN GRANADA", "-16,80", "Supermercado"),
    ("COMPRA TARJ. MERCADONA 22/01/2026 GRANADA", "-64,30", "Supermercado"),
    ("COMPRA TARJ. LIDL SUPERMERCADOS 25/01/2026", "-28,90", "Supermercado"),
    ("PAGO CON TARJETA EROSKI SUPERMERCADO BILBAO", "-35,20", "Supermercado"),
    ("COMPRA TARJ. FRUTERIA HUERTA FRESCA GRANADA", "-11,40", "Supermercado"),
    # --- Restauración (18) ---
    ("COMPRA TARJ. CAFETERIA LA ESQUINA 03/01/2026 GRANADA", "-3,40", "Restauración"),
    ("PAGO MOVIL CAFETERIA LA ESQUINA", "-2,80", "Restauración"),
    ("COMPRA TARJ. CAFETERIA EL SOL GRANADA", "-4,20", "Restauración"),
    ("COMPRA TARJ. 4548****1234 BAR TAPAS EL RINCON GRANADA", "-18,50", "Restauración"),
    ("PAGO CON TARJETA BAR TAPAS EL RINCON 11/01/2026", "-21,00", "Restauración"),
    ("PAGO CON TARJETA RESTAURANTE LA BOTICA 14/01/2026 GRANADA", "-34,00", "Restauración"),
    ("COMPRA TARJ. RESTAURANTE EL MIRADOR GRANADA", "-42,50", "Restauración"),
    ("COMPRA TARJ. PAYPAL *UBER EATS 554433 AMSTERDAM", "-19,90", "Restauración"),
    ("PAGO MOVIL GLOVO BARCELONA REF 776655", "-16,40", "Restauración"),
    ("COMPRA TARJ. CAFETERIA LA ESQUINA 19/01/2026", "-3,10", "Restauración"),
    ("COMPRA TARJ. CAFETERIA CENTRAL GRANADA", "-3,60", "Restauración"),
    ("COMPRA TARJ. BAR TAPAS LA PLAZA GRANADA", "-15,20", "Restauración"),
    ("PAGO CON TARJETA RESTAURANTE LA BOTICA GRANADA", "-29,50", "Restauración"),
    ("COMPRA TARJ. PAYPAL *UBER EATS 991122 AMSTERDAM", "-23,10", "Restauración"),
    ("COMPRA TARJ. PIZZERIA NAPOLI GRANADA", "-24,00", "Restauración"),
    ("PAGO MOVIL GLOVO BARCELONA REF 334455", "-18,75", "Restauración"),
    ("COMPRA TARJ. HAMBURGUESERIA GOIKO GRANADA", "-26,50", "Restauración"),
    ("COMPRA TARJ. CAFETERIA DEL CAMPUS GRANADA", "-2,50", "Restauración"),
    # --- Transporte (16) ---
    ("COMPRA TARJ. METRO GRANADA RECARGA 04/01/2026", "-10,00", "Transporte"),
    ("COMPRA TARJ. METRO GRANADA RECARGA 18/01/2026", "-10,00", "Transporte"),
    ("PAGO CON TARJETA BONOBUS GRANADA", "-15,00", "Transporte"),
    ("COMPRA TARJ. 4548****1234 E.S. REPSOL 09/01/2026 GRANADA", "-48,00", "Transporte"),
    ("COMPRA TARJ. E.S. REPSOL 24/01/2026 GRANADA", "-52,30", "Transporte"),
    ("PAGO CON TARJETA CEPSA ESTACION SERVICIO REF 882211", "-45,00", "Transporte"),
    ("COMPRA TARJ. RENFE VIAJEROS MADRID", "-36,80", "Transporte"),
    ("COMPRA TARJ. ALSA AUTOBUSES MADRID", "-19,50", "Transporte"),
    ("COMPRA TARJ. METRO GRANADA RECARGA 02/02/2026", "-10,00", "Transporte"),
    ("PAGO CON TARJETA BONOBUS GRANADA 10/02/2026", "-15,00", "Transporte"),
    ("COMPRA TARJ. E.S. REPSOL GRANADA", "-49,90", "Transporte"),
    ("COMPRA TARJ. CEPSA ESTACION SERVICIO GRANADA", "-41,20", "Transporte"),
    ("COMPRA TARJ. UBER TRIP AMSTERDAM", "-12,40", "Transporte"),
    ("COMPRA TARJ. CABIFY MADRID", "-11,80", "Transporte"),
    ("COMPRA TARJ. PARKING CENTRO GRANADA", "-6,50", "Transporte"),
    ("COMPRA TARJ. RENFE VIAJEROS 20/02/2026", "-38,10", "Transporte"),
    # --- Suscripciones (14) ---
    ("COMPRA TARJ. 4548****1234 SPOTIFY P884122 DUBLIN", "-10,99", "Suscripciones"),
    ("COMPRA TARJ. 4548****1234 SPOTIFY P991233 DUBLIN", "-10,99", "Suscripciones"),
    ("COMPRA TARJ. NETFLIX.COM AMSTERDAM", "-12,99", "Suscripciones"),
    ("COMPRA TARJ. NETFLIX.COM 12/02/2026 AMSTERDAM", "-12,99", "Suscripciones"),
    ("COMPRA TARJ. 4548****1234 GIMNASIO SYNERGYM GRANADA", "-29,90", "Suscripciones"),
    ("COMPRA TARJ. GIMNASIO SYNERGYM 22/02/2026 GRANADA", "-29,90", "Suscripciones"),
    ("PAGO CON TARJETA AMAZON PRIME LUXEMBOURG", "-4,99", "Suscripciones"),
    ("COMPRA TARJ. SPOTIFY DUBLIN", "-10,99", "Suscripciones"),
    ("COMPRA TARJ. NETFLIX.COM AMSTERDAM REF 443322", "-12,99", "Suscripciones"),
    ("COMPRA TARJ. GIMNASIO SYNERGYM GRANADA", "-29,90", "Suscripciones"),
    ("PAGO CON TARJETA AMAZON PRIME 15/02/2026 LUXEMBOURG", "-4,99", "Suscripciones"),
    ("COMPRA TARJ. APPLE.COM/BILL ICLOUD IRELAND", "-2,99", "Suscripciones"),
    ("COMPRA TARJ. GITHUB COPILOT SUBSCRIPTION", "-9,50", "Suscripciones"),
    ("COMPRA TARJ. GOOGLE ONE STORAGE DUBLIN", "-1,99", "Suscripciones"),
    # --- Vivienda (14) ---
    ("ADEUDO SEPA ALQUILER VIVIENDA GRANADA", "-480,00", "Vivienda"),
    ("ADEUDO SEPA ALQUILER VIVIENDA 02/02/2026 GRANADA", "-480,00", "Vivienda"),
    ("ADEUDO SEPA ALQUILER VIVIENDA 02/03/2026 GRANADA", "-480,00", "Vivienda"),
    ("RECIBO ENDESA ENERGIA S.A.U.", "-52,40", "Vivienda"),
    ("RECIBO ENDESA ENERGIA S.A.U. 18/02/2026", "-48,90", "Vivienda"),
    ("RECIBO ENDESA ENERGIA S.A.U. 18/03/2026", "-44,10", "Vivienda"),
    ("RECIBO DIGI SPAIN TELECOM S.L.", "-20,00", "Vivienda"),
    ("RECIBO DIGI SPAIN TELECOM S.L. 05/02/2026", "-20,00", "Vivienda"),
    ("RECIBO DIGI SPAIN TELECOM S.L. 05/03/2026", "-20,00", "Vivienda"),
    ("RECIBO EMASAGRA AGUA GRANADA", "-24,50", "Vivienda"),
    ("RECIBO EMASAGRA AGUA GRANADA 15/02/2026", "-23,80", "Vivienda"),
    ("RECIBO COMUNIDAD PROPIETARIOS GRANADA", "-35,00", "Vivienda"),
    ("COMPRA TARJ. FERRETERIA EL MARTILLO GRANADA", "-14,90", "Vivienda"),
    ("COMPRA TARJ. IKEA ESPANA MALAGA", "-49,00", "Vivienda"),
    # --- Salud (12) ---
    ("COMPRA TARJ. FARMACIA SAN JOSE 06/01/2026 GRANADA", "-12,40", "Salud"),
    ("PAGO MOVIL FARMACIA CENTRAL GRANADA", "-8,90", "Salud"),
    ("COMPRA TARJ. FARMACIA SAN JOSE GRANADA", "-15,20", "Salud"),
    ("COMPRA TARJ. FARMACIA CENTRAL 19/01/2026 GRANADA", "-9,50", "Salud"),
    ("COMPRA TARJ. FARMACIA LA CALETA GRANADA", "-11,30", "Salud"),
    ("COMPRA TARJ. CLINICA DENTAL SONRISA GRANADA", "-60,00", "Salud"),
    ("COMPRA TARJ. FARMACIA SAN JOSE 04/02/2026", "-7,80", "Salud"),
    ("PAGO MOVIL FARMACIA CENTRAL GRANADA 18/02/2026", "-14,10", "Salud"),
    ("COMPRA TARJ. FARMACIA NUEVA GRANADA", "-6,40", "Salud"),
    ("COMPRA TARJ. FISIOTERAPIA ACTIVA GRANADA", "-35,00", "Salud"),
    ("COMPRA TARJ. OPTICA UNIVERSITARIA GRANADA", "-28,00", "Salud"),
    ("COMPRA TARJ. FARMACIA SAN JOSE 03/03/2026 GRANADA", "-10,20", "Salud"),
    # --- Ocio (12) ---
    ("COMPRA TARJ. CINES KINEPOLIS GRANADA 07/01/2026", "-16,80", "Ocio"),
    ("PAGO CON TARJETA STEAM GAMES 112233 LUXEMBOURG", "-19,99", "Ocio"),
    ("COMPRA TARJ. CINES KINEPOLIS GRANADA", "-14,50", "Ocio"),
    ("PAGO CON TARJETA STEAM GAMES 445566 LUXEMBOURG", "-24,99", "Ocio"),
    ("COMPRA TARJ. CINES MEGARAMA GRANADA", "-12,00", "Ocio"),
    ("COMPRA TARJ. ENTRADAS CONCIERTO SALA TREN GRANADA", "-22,00", "Ocio"),
    ("COMPRA TARJ. CINES KINEPOLIS 14/02/2026 GRANADA", "-18,00", "Ocio"),
    ("PAGO CON TARJETA STEAM GAMES 778899 LUXEMBOURG", "-14,99", "Ocio"),
    ("COMPRA TARJ. BOLERA ILUSIONA GRANADA", "-15,50", "Ocio"),
    ("COMPRA TARJ. TEATRO ISABEL LA CATOLICA GRANADA", "-20,00", "Ocio"),
    ("COMPRA TARJ. CINES KINEPOLIS GRANADA 01/03/2026", "-16,80", "Ocio"),
    ("COMPRA TARJ. LIBRERIA PICASSO GRANADA", "-18,90", "Ocio"),
    # --- Compras (14) ---
    ("COMPRA TARJ. ZARA ESPANA S.A. 10/01/2026 MADRID", "-45,95", "Compras"),
    ("COMPRA TARJ. 4548****1234 DECATHLON ESPANA GRANADA", "-34,99", "Compras"),
    ("COMPRA TARJ. AMZN MKTP ES*887766 LUXEMBOURG", "-29,90", "Compras"),
    ("COMPRA TARJ. ZARA ESPANA S.A. GRANADA", "-39,95", "Compras"),
    ("COMPRA TARJ. DECATHLON ESPANA 22/01/2026 GRANADA", "-24,99", "Compras"),
    ("COMPRA TARJ. AMZN MKTP ES*332211 LUXEMBOURG", "-18,50", "Compras"),
    ("COMPRA TARJ. PULL AND BEAR ESPANA GRANADA", "-29,99", "Compras"),
    ("COMPRA TARJ. PC COMPONENTES MURCIA", "-69,90", "Compras"),
    ("COMPRA TARJ. ZARA ESPANA S.A. 12/02/2026", "-55,00", "Compras"),
    ("COMPRA TARJ. DECATHLON ESPANA GRANADA", "-19,99", "Compras"),
    ("COMPRA TARJ. AMZN MKTP ES*990011 LUXEMBOURG", "-42,00", "Compras"),
    ("COMPRA TARJ. MEDIAMARKT GRANADA", "-39,00", "Compras"),
    ("COMPRA TARJ. PRIMARK GRANADA", "-23,50", "Compras"),
    ("COMPRA TARJ. ZARA HOME ESPANA MADRID", "-31,00", "Compras"),
    # --- Educación (10) ---
    ("COMPRA TARJ. PAPELERIA UNIVERSITARIA GRANADA", "-12,30", "Educación"),
    ("COMPRA TARJ. COPISTERIA CAMPUS FUENTENUEVA GRANADA", "-6,40", "Educación"),
    ("COMPRA TARJ. UDEMY ONLINE COURSE", "-14,99", "Educación"),
    ("COMPRA TARJ. PAPELERIA UNIVERSITARIA 15/01/2026", "-9,80", "Educación"),
    ("COMPRA TARJ. COPISTERIA CAMPUS GRANADA", "-4,50", "Educación"),
    ("COMPRA TARJ. UDEMY ONLINE COURSE 08/02/2026", "-12,99", "Educación"),
    ("COMPRA TARJ. COURSERA SUBSCRIPTION", "-39,00", "Educación"),
    ("COMPRA TARJ. PAPELERIA UNIVERSITARIA GRANADA", "-15,10", "Educación"),
    ("COMPRA TARJ. ACADEMIA IDIOMAS GRANADA", "-65,00", "Educación"),
    ("COMPRA TARJ. COPISTERIA CAMPUS FUENTENUEVA", "-7,20", "Educación"),
    # --- Ingresos (10) ---
    ("TRANSFERENCIA A FAVOR DE NOMINA PROYECTO TECH S.L.", "1450,00", "Ingresos"),
    ("TRANSFERENCIA A FAVOR DE NOMINA PROYECTO TECH S.L. 01/02/2026", "1450,00", "Ingresos"),
    ("TRANSFERENCIA A FAVOR DE NOMINA PROYECTO TECH S.L. 01/03/2026", "1450,00", "Ingresos"),
    ("TRANSFERENCIA DE BECA MINISTERIO EDUCACION", "400,00", "Ingresos"),
    ("TRANSFERENCIA A FAVOR DE NOMINA PROYECTO TECH", "1450,00", "Ingresos"),
    ("DEVOLUCION COMPRA AMZN MKTP ES LUXEMBOURG", "18,50", "Ingresos"),
    ("TRANSFERENCIA DE BECA UNIVERSIDAD GRANADA", "250,00", "Ingresos"),
    ("TRANSFERENCIA A FAVOR DE NOMINA PROYECTO TECH S.L.", "1450,00", "Ingresos"),
    ("ABONO INTERESES CUENTA REMUNERADA", "8,45", "Ingresos"),
    ("DEVOLUCION COMPRA ZARA ESPANA", "29,95", "Ingresos"),
    # --- Transferencias (12) ---
    ("BIZUM ENVIADO A CARLOS CENA", "-15,00", "Transferencias"),
    ("BIZUM ENVIADO A LAURA ENTRADAS", "-12,00", "Transferencias"),
    ("BIZUM ENVIADO A CARLOS CENA 14/01/2026", "-18,50", "Transferencias"),
    ("BIZUM ENVIADO A LAURA ENTRADAS 20/01/2026", "-14,00", "Transferencias"),
    ("BIZUM ENVIADO A DAVID REGALO", "-20,00", "Transferencias"),
    ("BIZUM ENVIADO A MARTA VIAJE", "-25,00", "Transferencias"),
    ("BIZUM ENVIADO A CARLOS CENA 05/02/2026", "-16,00", "Transferencias"),
    ("BIZUM ENVIADO A LAURA ENTRADAS 12/02/2026", "-11,50", "Transferencias"),
    ("BIZUM ENVIADO A PABLO PISTA PADEL", "-8,00", "Transferencias"),
    ("BIZUM ENVIADO A CARLOS CENA 22/02/2026", "-19,00", "Transferencias"),
    ("BIZUM ENVIADO A LAURA ENTRADAS 01/03/2026", "-13,00", "Transferencias"),
    ("TRANSFERENCIA A CUENTA AHORRO PROPIA", "-200,00", "Transferencias"),
]


def write_labeled_dataset(output_path: Path = Path("data/sample/labeled_transactions.csv")) -> int:
    """Escribe el conjunto etiquetado en formato CSV separado por punto y coma."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(["raw_description", "amount", "true_category"])
        for raw_desc, amount, category in LABELED_EXAMPLES:
            writer.writerow([raw_desc, amount, category])
    return len(LABELED_EXAMPLES)


if __name__ == "__main__":
    count = write_labeled_dataset()
    print(
        f"Generado conjunto etiquetado con {count} movimientos en data/sample/labeled_transactions.csv"
    )
