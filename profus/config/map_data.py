"""
profus/config/map_data.py — Parser de mapas XML de Dofus Retro 1.29.

Lee los XML de config/mapas/<map_id>.xml para obtener:
  - Dimensiones del mapa (ANCHURA, ALTURA)
  - Número total de celdas
  - Celdas caminables (walkable)

Los archivos XML tienen el formato:
  <ANCHURA>15</ANCHURA>
  <ALTURA>17</ALTURA>
  <MAPA_DATA>...10 chars per cell...</MAPA_DATA>
"""

from __future__ import annotations

import logging
import os
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

# Charset Dofus Retro para decodificar MAPA_DATA
_CHARSET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
_CHAR_VALUE = {c: i for i, c in enumerate(_CHARSET)}

# Tipos de movimiento walkable en Dofus Retro
# 0=no-cell, 1=walkable, 2=non-walkable, 3=non-walkable(decor), 4=trigger, 5=farm...
_WALKABLE_MOVEMENT_TYPES = {1, 4, 5, 6, 7}

# Carpeta de mapas relativa al proyecto
_MAPAS_DIR: Path | None = None


def init(project_root: str | Path) -> None:
    """Inicializa la carpeta de mapas desde la raíz del proyecto."""
    global _MAPAS_DIR
    _MAPAS_DIR = Path(project_root) / "config" / "mapas"


def _find_mapas_dir() -> Path | None:
    """Busca la carpeta mapas subiendo hasta 4 niveles desde este archivo."""
    start = Path(__file__).parent
    for _ in range(5):
        candidate = start / "config" / "mapas"
        if candidate.exists():
            return candidate
        candidate2 = start / "mapas"
        if candidate2.exists():
            return candidate2
        start = start.parent
    return None


@lru_cache(maxsize=512)
def get_map_info(map_id: int) -> dict | None:
    """
    Retorna info del mapa: anchura, altura, cell_count, walkable_cells.
    Retorna None si no se encuentra el XML.
    """
    mapas_dir = _MAPAS_DIR or _find_mapas_dir()
    if mapas_dir is None:
        return None

    xml_path = mapas_dir / f"{map_id}.xml"
    if not xml_path.exists():
        return None

    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()

        anchura = int(root.findtext("ANCHURA") or 15)
        altura  = int(root.findtext("ALTURA")  or 17)
        mapa_data = root.findtext("MAPA_DATA") or ""

        # Número de celdas = ANCHURA * ALTURA + (ANCHURA-1) * (ALTURA-1)
        # Fórmula para el grid isométrico escalonado de Dofus Retro
        cell_count = anchura * altura + (anchura - 1) * (altura - 1)

        # Decodificar walkable cells
        walkable = set()
        cells_per_entry = 10
        for i in range(cell_count):
            offset = i * cells_per_entry
            if offset + cells_per_entry > len(mapa_data):
                break
            cell_chars = mapa_data[offset:offset + cells_per_entry]
            # Los primeros 2 chars codifican los primeros 12 bits
            v0 = _CHAR_VALUE.get(cell_chars[0], 0)
            v1 = _CHAR_VALUE.get(cell_chars[1], 0)
            first_12 = (v0 << 6) | v1
            # Bits 0-2 = movement type
            movement = first_12 & 0x7
            if movement in _WALKABLE_MOVEMENT_TYPES:
                walkable.add(i)

        return {
            "anchura":    anchura,
            "altura":     altura,
            "cell_count": cell_count,
            "walkable":   walkable,
        }

    except Exception as e:
        logger.debug("map_data: error leyendo mapa %d: %s", map_id, e)
        return None


def get_cell_count(map_id: int) -> int:
    """Retorna el número de celdas del mapa, o 560 como fallback."""
    info = get_map_info(map_id)
    return info["cell_count"] if info else 560


def get_walkable_cells(map_id: int) -> set[int]:
    """Retorna el set de cell_ids caminables del mapa."""
    info = get_map_info(map_id)
    return info["walkable"] if info else set()
