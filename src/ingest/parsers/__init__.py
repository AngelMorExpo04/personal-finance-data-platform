"""Registro de parsers disponibles por entidad bancaria."""

from src.ingest.parsers.base import BaseBankParser
from src.ingest.parsers.generic_es import GenericSpanishBankParser

# Para añadir un nuevo banco en el futuro (p. ej. "bbva" o "santander"),
# basta con crear su clase heredando de BaseBankParser y registrarla aquí.
PARSER_REGISTRY: dict[str, type[BaseBankParser]] = {
    GenericSpanishBankParser.name: GenericSpanishBankParser,
}


def get_parser(name: str) -> BaseBankParser:
    """Devuelve una instancia del parser solicitado por nombre."""
    key = name.strip().lower()
    if key not in PARSER_REGISTRY:
        available = ", ".join(sorted(PARSER_REGISTRY.keys()))
        raise ValueError(f"Parser desconocido: '{name}'. Parsers disponibles: {available}")
    return PARSER_REGISTRY[key]()
