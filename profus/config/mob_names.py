"""profus/config/mob_names.py — Resolución de template_id → nombre de monstruo."""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

_MOB_NAMES: dict[int, str] = {}
_loaded = False


def load(config_root: str | Path | None = None) -> None:
    """Carga mob_names.yaml desde config_root (o intenta rutas relativas al CWD)."""
    global _MOB_NAMES, _loaded
    candidates = []
    if config_root:
        candidates.append(Path(config_root) / "mob_names.yaml")
    candidates += [
        Path("config/mob_names.yaml"),
        Path(__file__).parent.parent.parent / "config" / "mob_names.yaml",
    ]
    for path in candidates:
        if path.exists():
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                raw = data.get("mob_names", {})
                _MOB_NAMES = {int(k): str(v) for k, v in raw.items()}
                _loaded = True
                logger.debug("mob_names: cargados %d nombres desde %s", len(_MOB_NAMES), path)
                return
            except Exception as e:
                logger.warning("mob_names: error cargando %s: %s", path, e)
    logger.debug("mob_names: archivo no encontrado, usando vacío")
    _loaded = True


def get_mob_name(template_id: int) -> str:
    """Retorna el nombre del monstruo para el template_id, o 'T{id}' si desconocido."""
    if not _loaded:
        load()
    return _MOB_NAMES.get(template_id, f"T{template_id}")


def resolve_mob_names(template_ids: list[int] | tuple) -> str:
    """
    Retorna lista de nombres únicos de los monstruos en el grupo, separados por coma.
    Deduplicados pero preservando orden.
    """
    if not _loaded:
        load()
    seen: set[str] = set()
    names: list[str] = []
    for tid in template_ids:
        name = get_mob_name(int(tid))
        if name not in seen:
            seen.add(name)
            names.append(name)
    return ", ".join(names)
