"""Lógica pura de detección de ficheros nuevos en `inbox/` para el sensor de Dagster.

Separar esta función del SDK de Dagster nos permite probar con total precisión
el comportamiento del sensor (detección de nuevos CSV, ignorar `.gitkeep` o
ficheros no CSV, evitar re-disparos duplicados y detectar ficheros modificados)
en tests unitarios rápidos.
"""

import json
from pathlib import Path


def scan_inbox_for_new_csvs(
    inbox_dir: Path,
    cursor_json: str | None = None,
) -> tuple[list[Path], str]:
    """Escanea `inbox_dir` en busca de ficheros `.csv` nuevos o modificados.

    Cada fichero se identifica por una firma `(mtime_ns, size)` guardada en el
    cursor JSON de Dagster. De este modo:
    - Si aparece un CSV nuevo -> se devuelve para lanzar el pipeline.
    - Si un CSV ya procesado no ha cambiado -> no vuelve a disparar el pipeline.
    - Si el usuario sobrescribe un CSV con más filas -> cambia su firma y se
      vuelve a procesar (de forma segura gracias a la idempotencia del hash).

    Returns:
        Tupla `(new_or_changed_files, updated_cursor_json)`.
    """
    previous_state: dict[str, list[int]] = {}
    if cursor_json:
        try:
            parsed = json.loads(cursor_json)
            if isinstance(parsed, dict):
                previous_state = parsed
        except json.JSONDecodeError:
            previous_state = {}

    if not inbox_dir.exists() or not inbox_dir.is_dir():
        return [], json.dumps(previous_state, sort_keys=True)

    current_state: dict[str, list[int]] = {}
    changed_files: list[Path] = []

    for csv_path in sorted(inbox_dir.glob("*.csv")):
        if not csv_path.is_file():
            continue
        stat = csv_path.stat()
        signature = [stat.st_mtime_ns, stat.st_size]
        current_state[csv_path.name] = signature

        if previous_state.get(csv_path.name) != signature:
            changed_files.append(csv_path)

    return changed_files, json.dumps(current_state, sort_keys=True)
