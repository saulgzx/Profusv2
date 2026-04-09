"""
profus/combat/base.py — CombatProfileV2 base class + CombatContextV2.

Contrato:
  - decide(ctx) recibe CombatContextV2 inmutable
  - decide(ctx) retorna list[ActionIntent]
  - SIN I/O, SIN sleeps, SIN pyautogui
  - Estado cross-turn en atributos del perfil (no en RuntimeState)
  - Confirmación de hechizos via ctx.spell_cooldowns (derivado de SC del sniffer)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from profus.domain.state import FighterState
    from profus.executor.intents import ActionIntent
    from profus.projection.grid_projector import GridProjector


@dataclass
class CombatContextV2:
    """Contexto inmutable pasado al perfil en cada decisión de turno."""
    my_cell: int | None
    self_screen: tuple | None           # (x, y) proyectado por GridProjector
    current_pa: int
    current_mp: int
    hp: int
    hp_max: int
    turn_number: int
    spell_cooldowns: dict               # {spell_id_str: int → turns_remaining} desde SC
    buff_flags: dict                    # {buff_name: bool} estado cross-turn del perfil
    enemies: list                       # list[FighterState], team=1, alive=True
    allies: list                        # list[FighterState], team=0, alive=True
    grid: "GridProjector"               # para proyectar celdas → pantalla

    def enemy_screen(self, enemy: "FighterState") -> tuple | None:
        """Proyecta la posición de un enemigo a screen_xy."""
        if enemy.screen_xy:
            return enemy.screen_xy
        return self.grid.cell_to_screen(enemy.cell_id)

    def has_los_to(self, target_cell: int) -> bool:
        """Verifica LoS desde my_cell al target_cell."""
        if self.my_cell is None:
            return False
        return self.grid.has_line_of_sight(self.my_cell, target_cell)

    def distance_to(self, target_cell: int) -> int | None:
        """Distancia en celdas desde my_cell al target."""
        if self.my_cell is None:
            return None
        return self.grid.cell_distance(self.my_cell, target_cell)

    def cooldown(self, spell_id: int) -> int:
        """Turnos de cooldown restantes para un hechizo (0 = disponible)."""
        return self.spell_cooldowns.get(str(spell_id), 0)

    def is_buff_active(self, buff_name: str) -> bool:
        return self.buff_flags.get(buff_name, False)


class CombatProfileV2:
    """
    Base class para todos los perfiles v2.

    Subclases implementan decide() con la lógica de combate específica.
    El estado cross-turn se guarda en atributos del perfil (NO en RuntimeState).
    """
    name: str = "Base"

    def decide(self, ctx: CombatContextV2) -> list["ActionIntent"]:
        """
        Retorna la secuencia completa de ActionIntents para el turno actual.
        Siempre terminar con QUICK_PRESS_KEY("space") al final.
        """
        raise NotImplementedError(f"{self.__class__.__name__}.decide() no implementado")

    def on_turn_start(self) -> None:
        """Llamado al inicio de cada turno. Resetear contadores por turno."""
        pass

    def on_turn_end(self) -> None:
        """Llamado al terminar el turno."""
        pass

    def on_fight_end(self) -> None:
        """Llamado al terminar el combate. Limpiar TODO estado cross-turn."""
        pass

    def placement_score(
        self,
        cell_id: int,
        self_distance: int,
        enemy_distances: list[int],
    ) -> tuple:
        """
        Score para selección de celda de colocación.
        Menor es mejor (se usa con min()).
        Override en subclases para lógica específica.
        """
        return (self_distance, cell_id)
