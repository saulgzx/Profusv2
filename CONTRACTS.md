# CONTRACTS.md — Profus v2

> Contratos reales de eventos, comandos y snapshots.
> Toda implementación se adhiere a este archivo.
> Claude Code debe referenciarlo en cada sesión.

---

## 1. Eventos del SnifferAdapter (fuente: sniffer.py real)

Protocolo: Dofus Retro 1.x · TCP puerto 443 · Sin TLS · Delimitador `\x00` o `\n`

### Paquetes → Eventos

| Paquete Retro | Evento emitido | Campos clave |
|---|---|---|
| `GTS` | `TurnStartEvent` | `actor_id` |
| `GTF` | `TurnEndEvent` | `actor_id` |
| `GE` | `FightEndEvent` | `raw` |
| `Gp` | `PlacementEvent` | `raw` |
| `GJK` | `JoinFighterEvent` | split por `\|` (no `;`), `fighter_id`, `team_id`, `cell_id` |
| `GM` | `MapActorEvent` / `FighterMovedEvent` | `actor_id`, `cell_id`, `entity_kind` |
| `GTM` | `ActorStatsEvent` | `hp=parts[7]\|\|parts[2]`, `pa=parts[3]`, `pm=parts[4]`, `cell=parts[5]` |
| `GA 129` | `PaUpdateEvent` | `actor_id`, `pa`, `pm` |
| `GA *` | `GameActionEvent` | `actor_id`, `action_id`, `params` |
| `SC` | `SpellCooldownEvent` | `spell_id`, `turns_remaining` |
| `GIC` | `ArenaStateEvent` | `fighters: tuple`, `fingerprint: sorted_cells.join(',')` |
| `GDM` | `MapLoadedEvent` | `map_id`, `coords` |
| `GDK` | `MapReadyEvent` | — |
| `Ow` | `PodsUpdateEvent` | `current`, `max` |
| `PM~` | `PlayerProfileEvent` | `actor_id`, `name` |
| `Im` | `InfoMsgEvent` | `msg_id`, `args` |

### Reglas de parseo críticas
- **GJK**: split por `|`, NO por `;` (bug conocido en v1)
- **GTM hp**: `parts[7]` si len > 7, sino `parts[2]`
- **Muerte**: `hp < 0` (Dofus Retro usa negativo para muertos, no cero)
- **GA 129**: PA update, actualiza `pa` y `pm` del actor

---

## 2. Eventos del VisionAdapter

El VisionAdapter en v2 es **minimalista**: solo detecta UI templates.

| Template UI | Evento emitido | Uso |
|---|---|---|
| `Atacar.png` | `UIElementEvent(element="Atacar")` | Click para iniciar combate |
| `Unirse.png` | `UIElementEvent(element="Unirse")` | Click para unirse a combate |
| `Segar.png` | `UIElementEvent(element="Segar")` | Click para cosechar |
| `OK.png` | `UIElementEvent(element="OK")` | Dismiss popup level-up |
| `Cerrar.png` | `UIElementEvent(element="Cerrar")` | Cierre tras combate |
| `Listo.png` | `UIElementEvent(element="Listo")` | Colocación en combate |
| `Utilizar.png` | `UIElementEvent(element="Utilizar")` | Interactuar con zaap |

**Lo que VisionAdapter NO hace en v2:**
- ❌ `find_all_mob_sprites()` → reemplazado por sniffer `GM → mob_group`
- ❌ `find_all_resources()` → reemplazado por posiciones de config + sniffer
- ❌ `find_template(PJ.png)` → reemplazado por `GridProjector.cell_to_screen(my_cell)`
- ❌ `find_template(MiTurno.png)` → reemplazado por `TurnStartEvent` del sniffer

---

## 3. Eventos del GridProjector

```python
GridCalibratedEvent:
    origin: tuple        # (ox, oy)
    score: int           # RANSAC score (>= 2 = válido)
    spread: float        # RANSAC spread en px (<= 300 = válido)
    fingerprint: str
    map_id: int

GridCalibrationFailedEvent:
    reason: str          # "insufficient_rings" | "ransac_failed"
    rings_detected: int
    map_id: int
    fingerprint: str

LiveMapSnapshotEvent:
    map_id: int
    origin: tuple
    slopes: dict         # {col_x, col_y, row_x, row_y}
    fighters: tuple      # tuple de FighterInfo
    resources: tuple     # tuple de ResourceInfo
```

**Prioridad de origen en GridProjector:**
1. `detected_origin` — RANSAC con score >= 2 y spread <= 300px
2. `fingerprint_origin` — origen persistido por fingerprint de GIC
3. `map_id_origin` — origen asociado al map_id de GDM
4. `fallback_origin` — primer origen de map_origins (map_idx=0)

---

## 4. Eventos del MapEntityTracker

```python
MapActorEvent:
    actor_id: str
    entity_kind: str     # "mob_group" | "fight_marker" | "removed" | "other"
    cell_id: int
    template_ids: tuple
    mob_signature: str   # template_ids joined por ","
    total_monsters: int
    total_level: int
    operation: str       # "+" | "-" | "~"

MobGroupDetectedEvent:
    actor_id: str, cell_id: int, screen_xy: tuple
    mob_signature: str, total_monsters: int, total_level: int

MobGroupRemovedEvent:
    actor_id: str

FightMarkerEvent:
    actor_id: str, cell_id: int
```

---

## 5. ActionIntents (Coordinadores → ActionExecutor)

```python
class IntentType(str, Enum):
    CLICK           = "click"
    QUICK_CLICK     = "quick_click"
    PRESS_KEY       = "press_key"
    QUICK_PRESS_KEY = "quick_press_key"
    DOUBLE_CLICK    = "double_click"
    TYPE_TEXT       = "type_text"
    PARK_MOUSE      = "park_mouse"
    WAIT            = "wait"
    SET_STATE       = "set_state"
    EMIT_EVENT      = "emit_event"
    NO_OP           = "no_op"

@dataclass(frozen=True)
class ActionIntent:
    type: IntentType
    pos: tuple | None = None
    key: str = ""
    text: str = ""
    new_state: str = ""
    event: BotEvent | None = None
    delay_ms: float = 0.0
    priority: int = 5            # 1=crítico, 10=bajo
    label: str = ""
```

---

## 6. Comandos WebSocket (GUI → Bot)

```json
{ "type": "command", "command": "bot.start",          "params": { "script_name": "trool_farming" }, "request_id": "abc" }
{ "type": "command", "command": "bot.stop",            "params": {}, "request_id": "abc" }
{ "type": "command", "command": "bot.pause",           "params": {}, "request_id": "abc" }
{ "type": "command", "command": "bot.resume",          "params": {}, "request_id": "abc" }
{ "type": "command", "command": "bot.reload_config",   "params": {}, "request_id": "abc" }
{ "type": "command", "command": "bot.change_mode",     "params": { "mode": "resource" }, "request_id": "abc" }
{ "type": "command", "command": "nav.set_route",       "params": { "route_name": "trool" }, "request_id": "abc" }
{ "type": "command", "command": "combat.set_profile",  "params": { "profile_name": "Sadida" }, "request_id": "abc" }
{ "type": "command", "command": "grid.calibrate",      "params": { "map_id": 673, "origin": [100, 200] }, "request_id": "abc" }
{ "type": "command", "command": "stats.reset",         "params": {}, "request_id": "abc" }
```

---

## 7. RuntimeSnapshot (Bot → GUI via WebSocket)

```json
{
  "schema_version": 1,
  "timestamp": 1712345678.123,
  "bot": {
    "mode": "FARMING",
    "state": "scan",
    "actor_id": "12345",
    "paused": false,
    "error": ""
  },
  "char": {
    "hp": 450, "hp_max": 500,
    "pa": 6, "pm": 3,
    "pods_current": 1800, "pods_max": 3000, "pods_pct": 60.0,
    "my_cell": 185
  },
  "map": {
    "map_id": 673,
    "coords": "5,-17",
    "area": "Bonta Bosque",
    "fingerprint": "185,301,302,326",
    "origin": [100, 200]
  },
  "combat": {
    "in_combat": false,
    "is_my_turn": false,
    "my_cell": null,
    "fighters": {},
    "turn_number": 0,
    "spell_cooldowns": {},
    "buff_flags": {},
    "placement_phase": false
  },
  "session": {
    "fights_total": 42,
    "fights_per_hour": 12.3,
    "gather_total": 318,
    "gather_per_hour": 89.4,
    "kamas_delta": 18500,
    "xp_delta": 2300000,
    "uptime_seconds": 12314.0
  },
  "flags": {}
}
```

---

## 8. Spell IDs Sadida (confirmados via sniffer)

| Hechizo | ID | PA | Target | Cooldown |
|---|---|---|---|---|
| Temblor | 181 | 2 | self (AoE r9) | — |
| Viento Envenenado | 196 | 3 | self (AoE r9) | — |
| Potencia Silvestre | 197 | 3 | self | 6 turnos |
| La Sacrificada | 189 | 3 | celda adyacente | 3 turnos |
| Zarza | 183 | 4 | enemigo LoS ≤8 | max 2/turno |

---

## 9. Estados del Bot (bot.state)

```
FARMING:    scan, click_resource, wait_first_segar, wait_harvest_confirm, harvesting_wait
LEVELING:   scan_mobs, click_mob
COMBAT:     in_combat
NAVIGATION: change_map
TELEPORT:   teleport_start, teleport_click_use, teleport_select_dest, teleport_confirm, teleport_wait_map
BANKING:    unloading_start, unloading_wait_map, unloading_navigate, unloading_interact_banker,
            unloading_click_hablar, unloading_open_bank, unloading_transfer_1/2/3,
            unloading_finish, unloading_wait_return
MISC:       follow_player_wait, full_pods
```

---

## 10. Configuración de calibración (calibration.yaml)

```yaml
cell_calibration:
  slopes:
    col_x: -357.43
    col_y: 18.0
    row_x: -321.0
    row_y: 54.0
  ransac:
    min_score: 2
    max_spread_px: 300
  map_origins: []
  map_origins_by_fingerprint: {}
  map_origins_by_map_id: {}
```
