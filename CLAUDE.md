# Profus v2 — Context Pack para Claude Code

## Reglas de flujo de trabajo
- **NUNCA usar worktrees ni crear branches.** Trabajar siempre directamente en `main` en la carpeta local del proyecto.
- **NUNCA crear PRs.** Commitear y pushear directo a `main`.
- No usar `EnterWorktree`. Editar archivos en `C:\Users\Alexis\OneDrive\Desktop\ProfusV2` directamente.

## Proyecto
Bot de automatización para Dofus Retro 1.29 (mono-account, visión + sniffer TCP pasivo).
NO hace launcher, NO inyecta código, NO MITM de conexión.

## Stack Python (bot core)
- Python 3.11+
- asyncio (loop principal)
- opencv-python >= 4.8.0 (visión)
- pyautogui >= 0.9.54 (mouse/teclado)
- mss >= 9.0.1 (screen capture)
- Pillow >= 10.0.0
- pynput >= 1.7.6
- numpy >= 1.24.0
- pyyaml >= 6.0
- scapy >= 2.5.0 (sniffer TCP — requiere Npcap + admin en Windows)
- websockets >= 12.0 (IPC server)

## Stack C# (Control Center)
- .NET 8, WPF, MVVM
- CommunityToolkit.Mvvm
- System.Net.WebSockets.ClientWebSocket
- System.Text.Json

## Archivos de referencia OBLIGATORIOS
- `CONTRACTS.md`: tipos de eventos, comandos y snapshots. SIEMPRE referenciar.
- `PROFUS_V2_MASTER.md`: documento maestro de arquitectura y diseño.

## Estructura de directorios
```
profus/                  ← código v2 (aquí trabajamos)
  domain/
    state.py             ← RuntimeState, BotMode, FighterState, etc.
    events.py            ← Todos los BotEvent tipados
  core/
    event_bus.py         ← EventBus asyncio fan-out
  projection/
    projector.py         ← apply(state, event) → new_state (puro)
    grid_projector.py    ← IsoGridDetector encapsulado
    map_entity_tracker.py← Mobs y recursos via sniffer GM
  ingestion/
    sniffer_adapter.py   ← Envuelve DofusSniffer de v1
    vision_adapter.py    ← Detección de UI templates
  coordinators/
    combat.py            ← CombatCoordinator
    farming.py           ← FarmingCoordinator
    navigation.py        ← NavigationCoordinator
    banking.py           ← BankingCoordinator
    safety.py            ← SafetyCoordinator (guardian)
  combat/
    base.py              ← CombatProfileV2 base class + CombatContextV2
    sadida_v2.py         ← Perfil Sadida (perfil de referencia)
  executor/
    action_executor.py   ← Convierte ActionIntent → pyautogui
  ipc/
    ws_server.py         ← WebSocket IPC server
  config/
    loader.py            ← ConfigLoader con hot-reload
  stats/
    tracker.py           ← StatsTracker métricas de sesión
  telemetry/
    uploader.py          ← TelemetryUploader Railway
  compat/
    legacy_bridge.py     ← LegacyBridge para modo compat con v1
src/                     ← código v1 (SOLO LECTURA durante migración)
legacy/                  ← archivos archivados de v1 tras corte
tests/                   ← tests de v2
routes/                  ← rutas JSON
config/                  ← config modular YAML
control_center/          ← proyecto C#
```

## Reglas estrictas
1. NUNCA mutar RuntimeState directamente. Solo via `EventProjector.apply()`.
2. NUNCA llamar `pyautogui`, `cv2` o `time.sleep()` en coordinadores.
3. NUNCA llamar `pyautogui` en coordinadores — solo en `ActionExecutor`.
4. Si falta información → TODO explícito con descripción. No inventar.
5. Cada módulo nuevo requiere tests antes de considerarse listo.
6. Tests que requieren Scapy o pantalla → usar `FakeSnifferAdapter` / mocks.
7. NUNCA escribir archivos desde coordinadores (solo ConfigLoader o GridProjector).
8. Al calibrar, siempre respetar prioridad: RANSAC > fingerprint > map_id > fallback.

## Protocolos clave de Dofus Retro 1.x
- Puerto 443, TCP, sin TLS, delimitador `\x00` o `\n`
- GJK split por `|` (no `;`) — bug conocido de v1 ya corregido
- GTM: hp = parts[7] si existe, sino parts[2]. PA = parts[3]. PM = parts[4]. cell_id = parts[5]
- Muerte: hp < 0 (no hp <= 0)
- GA(129): pa_update con PA y PM actualizados
- PM~: hint del actor propio (actor_id del personaje)

## Issues de v1 ya resueltos en v2
- Issue #1: FueraAlcance → VisionAdapter emite `vision.spell_failed`
- Issue #2: Sacrogito self-target → resuelto por eliminación (deprecado)
- Issue #3: RANSAC < 2 aros → `GridCalibrationFailedEvent` + GUI alerta
- Issue #4: my_cell=None al reingresar → `EventProjector._apply_actor_stats`

## Convenciones de código
- Dataclasses `frozen=True, slots=True` para toda entidad de dominio
- `apply()` en projector es puro: mismo input → mismo output
- Coordinadores retornan `list[ActionIntent]`, NO ejecutan I/O
- ActionIntents tienen `priority` (1=crítico, 10=bajo) y `label` para debug

---

## REGLA DE MEMORIA AUTOMÁTICA

**OBLIGATORIO al final de cada sesión de trabajo, o cuando se complete/descubra algo relevante:**

Actualizar `memory/project_status.md` con:
1. Todo lo que se implementó o modificó en esta sesión
2. Cualquier bug encontrado y su fix aplicado
3. Cualquier corrección a diseño o arquitectura
4. Los gaps/TODOs pendientes actualizados (añadir nuevos, tachar resueltos)

No esperar instrucción del usuario. Si se escribió código, se actualiza la memoria.
El archivo debe reflejar en todo momento el estado real del proyecto para que
una sesión nueva en cualquier PC pueda continuar sin búsqueda extensiva.

---

## Estado actual del proyecto

### Completado ✓
- [x] M1: domain/state.py, domain/events.py, core/event_bus.py, projection/projector.py
- [x] M2: ingestion/sniffer_adapter.py, ingestion/vision_adapter.py, projection/grid_projector.py, projection/map_entity_tracker.py
- [x] M3-A: combat/base.py, combat/sadida_v2.py, combat/__init__.py
- [x] M3-B: coordinators/combat.py, coordinators/farming.py, coordinators/navigation.py, coordinators/safety.py, coordinators/banking.py
- [x] M3-C: executor/intents.py, executor/action_executor.py
- [x] M4-A: ipc/ws_server.py, stats/tracker.py, config/loader.py
- [x] M4-B: main.py (loop principal asyncio completo)
- [x] Config: config/bot.yaml, config/calibration.yaml, config/farming.yaml, config/ipc.yaml
- [x] Routes: routes/trool_farming.json, routes/gobball_leveling.json
- [x] Tests: test_state, test_events, test_event_bus, test_projector, test_sniffer_adapter, test_grid_projector, test_map_entity_tracker, test_coordinators, conftest
- [x] Control Center C#: ControlCenter.csproj, App, Models (5), Services (2), ViewModels (7), Views (6 pestañas), Converters, Theme.xaml

### Gaps conocidos — pendientes ✗

**Python:**
- [ ] `profus/telemetry/uploader.py` — solo existe `__init__.py`. Implementar TelemetryUploader (POST Railway + SSE). Ver master doc §16.
- [ ] `profus/compat/legacy_bridge.py` — solo existe `__init__.py`. LegacyBridge para compat con v1.
- [ ] `config/leveling.yaml` — ConfigLoader lo busca pero no existe. Crear al implementar leveling detallado.
- [ ] `profus/coordinators/teleport.py` — TeleportCoordinator (master doc §8.5), nunca implementado.

**Control Center C#:**
- [ ] `LiveMapViewModel.cs` ~línea 142: `myActorId = null` — `IsPlayer` nunca se marca en luchadores. Fix: recibir `actor_id` del RuntimeSnapshot en MainViewModel y pasarlo al LiveMapViewModel.
- [ ] `CombatViewModel` — no suscrito a `BotWebSocketService.SnapshotReceived`. `CurrentPa`, `CurrentPm`, `TurnNumber` y cooldowns nunca se actualizan en tiempo real.
- [ ] `MainWindow.xaml` Ellipse `BotStateColor` — `string` bindeado a `Color=` en SolidColorBrush, no convierte automáticamente en WPF. Fix: cambiar tipo a `System.Windows.Media.Color` o agregar `StringToColorConverter`.
- [ ] `ws_server.py` `VALID_COMMANDS` — verificar que incluye: `set_combat_config`, `set_route`, `set_config`, `force_end_turn`, `save_calibration`.

**Testing:**
- [ ] Tests del Control Center (`control_center/tests/`) — vacío. Falta al menos ViewModelTests.
- [ ] Test de integración bot+WS — no hay test que levante ws_server y conecte cliente fake.

### Comandos para ejecutar
```powershell
# Tests Python
py -m pytest tests/ -v --asyncio-mode=auto

# Control Center
cd control_center && dotnet build && dotnet run
```
> Nota: `python` en bash redirige a Windows Store. Usar `py` o PowerShell.
