"""Normalización de descripciones de comercios bancarios.

Los extractos bancarios suelen ensuciar el nombre real del comercio con
prefijos operativos ("COMPRA TARJ."), números de tarjeta parcialmente ocultos,
fechas, códigos de autorización o el nombre de la ciudad. Si dejamos ese ruido,
el mismo supermercado parecería un comercio distinto cada día.

Este módulo limpia esas descripciones para obtener un nombre de comercio
estable, en minúsculas y sin acentos (por ejemplo:
    "COMPRA TARJ. 4548****1234 MERCADONA S.A. 14/01/2026 GRANADA"
    -> "mercadona"
).
"""

import re
import unicodedata

# Prefijos habituales en extractos bancarios españoles que no aportan información
# sobre el comercio en sí. Se aplican al principio de la cadena.
BANK_PREFIX_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:compra\s+tarj(?:eta)?\.?|pago\s+(?:con\s+)?tarj(?:eta)?\.?|"
        r"pago\s+movil|compra\s+en|compra\s+comercio|"
        r"adeudo\s+(?:sepa|recibo|directo)?|recibo\s+(?:de\s+)?|"
        r"domiciliacion\s+|cargo\s+(?:en\s+cuenta\s+)?|"
        r"transferencia\s+(?:a\s+favor\s+de|a|de)?|"
        r"transf\.?\s+(?:a|de)?|"
        r"bizum\s+(?:enviado\s+a|recibido\s+de|a|de)?|"
        r"retirada\s+cajero|reintegro\s+cajero|"
        r"apple\s+pay|google\s+pay|paypal\s*\*)\s*",
        re.IGNORECASE,
    ),
)

# Patrones de ruido interno: tarjetas enmascaradas, fechas, referencias y
# sufijos societarios que varían de un TPV a otro.
NOISE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Números de tarjeta completos o enmascarados: 4548****1234, ****1234, XXXX 5678
    re.compile(r"\b(?:\d{4}[\s*-]?)?(?:\*{2,}|x{2,})[\s*-]?\d{4}\b", re.IGNORECASE),
    re.compile(r"\btarj(?:eta)?\.?\s*\d{4}\b", re.IGNORECASE),
    # Fechas embebidas: 14/01/2026, 14-01-26, 2026-01-14, 14/01
    re.compile(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b"),
    re.compile(r"\b\d{1,2}[-/]\d{1,2}(?:[-/]\d{2,4})?\b"),
    # Referencias bancarias explícitas: REF 12345, AUT:987654, OP. 4455
    re.compile(r"\b(?:ref|aut|op|num|nº|id|cod|tpv|fac)[\s.:#-]*[a-z0-9-]{3,}\b", re.IGNORECASE),
    # Secuencias numéricas largas (códigos de establecimiento, códigos postales, etc.)
    re.compile(r"\b\d{4,}\b"),
    # Formas jurídicas habituales que añaden ruido innecesario
    re.compile(r"\b(?:s\.?l\.?u?\.?|s\.?a\.?u?\.?|ltd\.?|inc\.?|gmbh|b\.?v\.?)\b", re.IGNORECASE),
)

# Ciudades y códigos de país que los TPV suelen añadir al final del concepto.
# Se eliminan solo cuando aparecen como palabras independientes al final o
# rodeadas de espacios, para no amputar nombres reales.
LOCATION_TOKENS: frozenset[str] = frozenset(
    {
        "madrid",
        "barcelona",
        "valencia",
        "sevilla",
        "zaragoza",
        "malaga",
        "murcia",
        "palma",
        "bilbao",
        "alicante",
        "cordoba",
        "valladolid",
        "vigo",
        "gijon",
        "granada",
        "oviedo",
        "santander",
        "pamplona",
        "almeria",
        "jaen",
        "cadiz",
        "huelva",
        "toledo",
        "salamanca",
        "espana",
        "spain",
        "esp",
        "es",
        "dublin",
        "ireland",
        "luxembourg",
        "luxemburgo",
        "amsterdam",
        "london",
        "londres",
    }
)


def strip_accents(text: str) -> str:
    """Elimina acentos y diacríticos manteniendo los caracteres base ASCII."""
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def normalize_description(raw_description: str) -> str:
    """Devuelve el nombre normalizado de un comercio a partir del texto del banco.

    Pasos que aplica en orden:
    1. Pasa a minúsculas y elimina acentos.
    2. Elimina prefijos bancarios repetidos (ej. "COMPRA TARJ. APPLE PAY ...").
    3. Borra números de tarjeta, fechas, referencias numéricas y sufijos legales.
    4. Limpia signos de puntuación sobrantes.
    5. Retira ciudades o códigos de país al final del concepto.
    6. Si por algún motivo extremo quedase vacío, devuelve el texto original
       limpio de espacios y acentos para no perder el movimiento.
    """
    if not raw_description or not raw_description.strip():
        return ""

    text = strip_accents(raw_description).lower().strip()

    # Aplicamos la eliminación de prefijos en bucle por si el banco encadena dos
    # (por ejemplo: "COMPRA TARJ. APPLE PAY MERCADONA").
    previous = None
    while text != previous:
        previous = text
        for pattern in BANK_PREFIX_PATTERNS:
            text = pattern.sub("", text).strip()

    # Eliminamos ruido interno (tarjetas, fechas, referencias, números largos)
    for pattern in NOISE_PATTERNS:
        text = pattern.sub(" ", text)

    # Sustituimos signos de puntuación por espacios (conservamos letras y dígitos)
    text = re.sub(r"[^a-z0-9\s]+", " ", text)
    tokens = text.split()

    # Retiramos tokens de ubicación (ciudad/país) que suelen aparecer al final,
    # siempre evitando vaciar el resultado por completo.
    while len(tokens) > 1 and tokens[-1] in LOCATION_TOKENS:
        tokens.pop()

    # También quitamos conectores sueltos que hayan podido quedar colgando al final
    while len(tokens) > 1 and tokens[-1] in {"de", "en", "el", "la", "del", "a"}:
        tokens.pop()

    result = " ".join(tokens).strip()

    # Salvaguarda: si todo eran números o ubicaciones, devolvemos una versión
    # básica del texto original para no generar una descripción vacía.
    if not result:
        fallback = re.sub(r"[^a-z0-9\s]+", " ", strip_accents(raw_description).lower())
        result = " ".join(fallback.split()).strip()

    return result
