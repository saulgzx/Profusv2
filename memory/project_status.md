# Project Status

## 2026-04-10

### Implementado en esta sesión
- Migración base del sniffer legacy a `profus/ingestion/dofus_sniffer.py`.
- `SnifferAdapter` ahora conserva métricas, actor detectado y eventos recientes para diagnóstico.
- `ws_server.py` ahora publica snapshots planos, logs y `livemap` al Control Center.
- `main.py` expone diagnóstico del sniffer al snapshot IPC.
- Se agregó la pestaña `Sniffer` al Control Center con:
  - estado del sniffer
  - resumen de mapa/actor
  - tabla de entidades GM
  - eventos recientes
- LiveMap ahora clasifica y pinta actores del mapa por tipo del sniffer:
  - `npc` en amarillo
  - `mob_group` en rojo
  - `player` en azul
- La pestaña `Base de Datos` ahora permite alimentar manualmente:
  - `template_id -> nombre de mob`
  - `actor_id -> nombre/enabled de player`
  - y persiste esos catálogos en `%AppData%\\Profus\\settings.json`

### Correcciones aplicadas
- Se eliminó el auto-lanzamiento del bot desde `control_center/App.xaml.cs` para respetar `CLAUDE.md`.
- Se restauró `DashboardViewModel` y `DashboardView.xaml` a un estado estable, quitando cambios colaterales no relacionados al sniffer.
- El cliente WS del Control Center ahora se suscribe a `snapshots` en plural.
- Los comandos del shell principal ahora usan `bot.pause`, `bot.resume` y `bot.stop`.
- `BotCommand` ahora serializa `params` en vez de `payload`, alineado con `ws_server.py`.
- `profus/ingestion/dofus_sniffer.py` ahora parsea paquetes `GA` con y sin `;` tras el prefijo (`GA;1...` y `GA1...`), igual que el legacy.
- Ese fix corrige una pérdida potencial de movimientos de entidades: si el servidor enviaba `GA1` / `GA0` sin separador extra, v2 ignoraba el paquete completo y no actualizaba celdas en `LiveMap`, `Sniffer` ni `Entidades GM`.
- Validación funcional del usuario: el problema de actualización de celdas quedó resuelto tras el fix de parsing `GA` y reinicio del backend.
- Se republicó `dist_new/ControlCenter.exe` después del fix, para mantener el flujo de pruebas del usuario basado en el `.exe` aunque el cambio haya sido principalmente backend Python.
- Nueva calibración manual integrada en `LiveMap`:
  - selección de celdas desde el canvas
  - captura manual del punto real del juego tras countdown
  - persistencia inmediata en `config/calibration.yaml`
  - limpieza de muestras por `map_id`
- `GridProjector` ahora soporta muestras `screen_warp_samples_by_map_id` y proyección por mapa con dos modos:
  - `affine` con 3+ muestras
  - `quadratic` con 6+ muestras si la base geométrica lo permite
- La proyección manual tiene prioridad sobre el modelo lineal `origin + slopes`, para que futuras acciones de click usen la calibración más precisa disponible.
- `LiveMapSnapshot` ahora expone metadata de calibración: método, cantidad de muestras, RMS, error máximo y lista de celdas muestreadas.
- `ws_server.py` ahora acepta comandos reales de calibración:
  - `grid.capture_sample`
  - `grid.clear_samples`
  - `save_calibration` persistiendo `map_origins_by_map_id`
- `VisionAdapter` ahora expone la región actual del juego para guardar muestras relativas a la ventana y no absolutas a escritorio.

### Bugs/gaps detectados
- El backend sigue haciendo `ack` de comandos WS pero no ejecuta acciones reales; hoy solo publica `FlagsUpdateEvent(key="ws_command", ...)`.
- No fue posible validar ni publicar una build nueva en esta pasada porque la instalación local de `.NET SDK 8.0.419` volvió a quedar inconsistente: `dotnet` no detecta SDKs y falta `C:\Program Files\dotnet\sdk\8.0.419\dotnet.deps.json`.
- Persisten textos con mojibake en varios archivos existentes; no se corrigieron globalmente en esta sesión.

### Validación
- `py -m pytest tests -q` => `278 passed`
- `dotnet publish control_center/ControlCenter.csproj -c Release -r win-x64 --self-contained false -o dist_new` => OK
- `py -m pytest tests/test_dofus_sniffer.py tests/test_grid_projector.py tests/test_map_entity_tracker.py -q` => `43 passed`
- `py -m pytest tests/test_dofus_sniffer.py tests/test_grid_projector.py tests/test_map_entity_tracker.py -q` => `51 passed`
- `py -m pytest tests/test_grid_projector.py tests/test_dofus_sniffer.py tests/test_map_entity_tracker.py -q` => `55 passed`
- `dotnet build` / `dotnet test` => bloqueado por SDK no detectable en el entorno actual

### Reparaciones de entorno
- Se reparó la instalación local de `.NET SDK 8.0.419`.
- El archivo `C:\Program Files\dotnet\sdk\8.0.419\dotnet.deps.json` estaba corrupto con bytes nulos.
- Se forzó una reinstalación silenciosa del SDK desde el instalador cacheado local y luego `dotnet publish` volvió a funcionar.
- Se instaló además `.NET SDK 9.0.312` para poder ejecutar el proyecto de tests C# que apunta a `net9.0`.

### Estado más reciente
- `C:\Program Files\dotnet\dotnet.exe --list-sdks` ahora devuelve:
  - `8.0.419`
  - `9.0.312`
- `dotnet publish control_center/ControlCenter.csproj -c Release -r win-x64 --self-contained false -o dist_new` => OK
- Ejecutable actualizado generado en `dist_new/ControlCenter.exe`
- Backend Python relanzado manualmente con el código actual en `C:\Users\Alexis\OneDrive\Desktop\ProfusV2`:
  - PID `39000`
  - `C:\Python314\python.exe -m profus.main`
  - escuchando en `127.0.0.1:8765` y `::1:8765`
- Convención operativa acordada con el usuario: cuando un cambio afecte el comportamiento validado desde la app, también se debe regenerar/publicar el `.exe`.
- `dotnet test control_center/tests/ControlCenter.Tests.csproj -c Release` sigue fallando, pero por un problema de código/tests no relacionado al SDK:
  - `ViewModelTests.cs` intenta insertar `RouteMapNode` donde `RoutesViewModel.Nodes` ahora espera `RouteNodeVm`

### Próximos pasos recomendados
- Implementar un consumidor real para `ws_command` en el backend o enrutar comandos a intents/coordinators.
- Reparar otra vez el SDK .NET y publicar una build nueva del Control Center para verificar `LiveMap` y `Base de Datos`.
