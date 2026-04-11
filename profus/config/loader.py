"""
profus/config/loader.py — ConfigLoader con hot-reload.

Carga y combina todos los archivos de config YAML.
Hot-reload: si cualquier archivo cambia en disco → emit(config.reloaded).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Awaitable, Callable

from profus.domain.events import BotEvent, ConfigReloadedEvent

logger = logging.getLogger(__name__)

# Archivos de config esperados (en orden de carga)
CONFIG_FILES = [
    "bot.yaml",
    "calibration.yaml",
    "farming.yaml",
    "leveling.yaml",
    "ipc.yaml",
]


class ConfigLoader:
    """
    Carga y combina todos los archivos YAML en config/.

    Hot-reload: watchdog monitorea cambios y emite ConfigReloadedEvent
    sin reiniciar el bot.
    """

    def __init__(
        self,
        config_dir: Path | str,
        emit: Callable[[BotEvent], Awaitable[None]] | None = None,
    ) -> None:
        self._dir = Path(config_dir)
        self._emit = emit
        self._config: dict = {}
        self._watcher = None
        self._file_mtimes: dict[str, float] = {}

    def load_all(self) -> dict:
        """Carga y mergea todos los YAMLs en un dict unificado."""
        try:
            import yaml
        except ImportError:
            logger.error("ConfigLoader: pyyaml no instalado. Ejecuta: pip install pyyaml")
            return {}

        result: dict = {}
        for filename in CONFIG_FILES:
            path = self._dir / filename
            if not path.exists():
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
                result = _deep_merge(result, data)
                self._file_mtimes[filename] = path.stat().st_mtime
                logger.debug("ConfigLoader: cargado %s", filename)
            except Exception as e:
                logger.error("ConfigLoader: error al cargar %s: %s", filename, e)

        self._config = result
        return result

    def get(self, key: str, default=None):
        """Acceso por clave con dot-notation: get('bot.actor_id')."""
        parts = key.split(".")
        current = self._config
        for part in parts:
            if not isinstance(current, dict):
                return default
            current = current.get(part, default)
        return current

    def save_calibration(self, fingerprint: str, origin: tuple) -> None:
        """Persiste un nuevo origen de calibración en calibration.yaml."""
        try:
            import yaml
            path = self._dir / "calibration.yaml"
            if path.exists():
                with open(path, encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
            else:
                data = {}

            calib = data.setdefault("cell_calibration", {})
            by_fp = calib.setdefault("map_origins_by_fingerprint", {})
            by_fp[fingerprint] = list(origin)

            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(data, f, allow_unicode=True, default_flow_style=False)

            logger.info("ConfigLoader: calibración guardada para fingerprint %s → %s", fingerprint, origin)
        except Exception as e:
            logger.error("ConfigLoader: error al guardar calibración: %s", e)

    def save_default_origin(self, origin: tuple) -> None:
        """Establece el origen como fallback para todos los mapas (map_origins[0])."""
        try:
            import yaml
            path = self._dir / "calibration.yaml"
            if path.exists():
                with open(path, encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
            else:
                data = {}

            calib = data.setdefault("cell_calibration", {})
            origins = calib.setdefault("map_origins", [])
            if origins:
                origins[0] = list(origin)
            else:
                origins.append(list(origin))

            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

            logger.info("ConfigLoader: origen predeterminado actualizado → %s", origin)
        except Exception as e:
            logger.error("ConfigLoader: error al guardar origen predeterminado: %s", e)

    def save_map_origin(self, map_id: int, origin: tuple) -> None:
        """Persiste un origen manual asociado a un map_id concreto."""
        try:
            import yaml
            path = self._dir / "calibration.yaml"
            if path.exists():
                with open(path, encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
            else:
                data = {}

            calib = data.setdefault("cell_calibration", {})
            by_map_id = calib.setdefault("map_origins_by_map_id", {})
            by_map_id[str(map_id)] = list(origin)

            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

            logger.info("ConfigLoader: origen manual guardado para map_id %s → %s", map_id, origin)
        except Exception as e:
            logger.error("ConfigLoader: error al guardar origen por map_id: %s", e)

    def save_screen_warp_sample(self, map_id: int, sample: dict) -> None:
        """Persiste una muestra manual de calibración de pantalla para un mapa."""
        try:
            import yaml
            path = self._dir / "calibration.yaml"
            if path.exists():
                with open(path, encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
            else:
                data = {}

            calib = data.setdefault("cell_calibration", {})
            by_map = calib.setdefault("screen_warp_samples_by_map_id", {})
            key = str(map_id)
            samples = list(by_map.get(key, []) or [])

            cell_id = int(sample.get("cell_id", -1))
            filtered = []
            for item in samples:
                try:
                    if int(item.get("cell_id", -1)) == cell_id:
                        continue
                except Exception:
                    pass
                filtered.append(item)
            filtered.append(dict(sample))
            by_map[key] = filtered

            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

            logger.info("ConfigLoader: muestra de calibración guardada map_id=%s cell=%s", map_id, cell_id)
        except Exception as e:
            logger.error("ConfigLoader: error al guardar muestra de calibración: %s", e)

    def save_default_warp_samples(self, samples: list) -> None:
        """Persiste muestras de calibración bajo la clave '_default' (fallback global)."""
        try:
            import yaml
            path = self._dir / "calibration.yaml"
            if path.exists():
                with open(path, encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
            else:
                data = {}

            calib = data.setdefault("cell_calibration", {})
            by_map = calib.setdefault("screen_warp_samples_by_map_id", {})
            by_map["_default"] = [dict(s) for s in samples]

            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

            logger.info("ConfigLoader: muestras predeterminadas guardadas (%d muestras)", len(samples))
        except Exception as e:
            logger.error("ConfigLoader: error al guardar muestras predeterminadas: %s", e)

    def clear_screen_warp_samples(self, map_id: int) -> None:
        """Elimina todas las muestras manuales de un mapa."""
        try:
            import yaml
            path = self._dir / "calibration.yaml"
            if path.exists():
                with open(path, encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
            else:
                data = {}

            calib = data.setdefault("cell_calibration", {})
            by_map = calib.setdefault("screen_warp_samples_by_map_id", {})
            by_map.pop(str(map_id), None)

            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

            logger.info("ConfigLoader: muestras de calibración eliminadas para map_id=%s", map_id)
        except Exception as e:
            logger.error("ConfigLoader: error al limpiar muestras de calibración: %s", e)

    def start_watch(self) -> None:
        """Inicia watchdog de archivos."""
        try:
            from watchdog.observers import Observer
            from watchdog.events import FileSystemEventHandler

            loader = self

            class Handler(FileSystemEventHandler):
                def on_modified(self, event):
                    if event.is_directory:
                        return
                    filename = Path(event.src_path).name
                    if filename in CONFIG_FILES:
                        logger.info("ConfigLoader: cambio detectado en %s", filename)
                        loader.load_all()
                        if loader._emit:
                            import asyncio
                            try:
                                loop = asyncio.get_event_loop()
                                loop.create_task(loader._emit(ConfigReloadedEvent(
                                    changed_files=(filename,)
                                )))
                            except RuntimeError:
                                pass

            self._watcher = Observer()
            self._watcher.schedule(Handler(), str(self._dir), recursive=False)
            self._watcher.start()
            logger.info("ConfigLoader: watchdog iniciado en %s", self._dir)
        except ImportError:
            logger.warning("ConfigLoader: watchdog no instalado, hot-reload desactivado")

    def stop_watch(self) -> None:
        if self._watcher:
            self._watcher.stop()
            self._watcher.join()

    @property
    def config(self) -> dict:
        return self._config


def _deep_merge(base: dict, override: dict) -> dict:
    """Merge profundo de dos dicts. override gana en conflicto."""
    result = dict(base)
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result
