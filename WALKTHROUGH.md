# GameFlow Launcher — Walkthrough Técnico y Guía de Contexto para IA

> **Nota para futuras sesiones de IA / desarrolladores:**  
> Este documento es el mapa maestro de **GameFlow Launcher**. Léelo antes de explorar el código para ahorrar tokens y evitar regresiones.  
> **Regla obligatoria de entrega e iteración:** Tras cualquier cambio verificado con tests, **empaqueta y sincroniza la app local** (`.\venv\Scripts\python.exe scripts\sync_to_player.py`) para que el usuario pueda probarlo, y **NO hagas `git commit` ni `git push` automáticamente** — pregunta primero al usuario si aprueba el cambio y desea subirlo al repositorio (ver [Invariante #7](#-5-invariantes-técnicas-y-reglas-de-desarrollo-gotchas)).  
> **Regla de mantenimiento:** Cada vez que añadas una funcionalidad, refactorices arquitectura o corrijas un bug relevante, **actualiza la sección afectada y añade una entrada al [Historial de Cambios y Arreglos](#-8-historial-de-cambios-y-arreglos-changelog-vivo)**.

---

## 1. Visión General y Stack

- **Propósito:** Lanzador de videojuegos portable para Windows 10/11 con vista **3D Cover Flow**, modo **Big Picture / Kiosco** y **Mini Dock transparente**, operable **100% con mando** (Xbox XInput, PlayStation DualSense/DS4 HID y genéricos DirectInput/WinMM) sin ratón ni teclado.
- **Stack principal:** Python 3.11+ (`CustomTkinter` + `Tkinter Canvas` + `Pillow` + `psutil` + `ctypes` / `pywin32` en Windows).
- **Soporte Multiplataforma / CI:** La aplicación está enfocada en Windows, pero toda llamada Win32/WMI/COM/XInput debe estar encapsulada o protegida mediante `core/platform_layer.py` (o `getattr(ctypes, "windll", None)`) para ejecutarse y testearse en Linux headless (`xvfb-run`).
- **Directorio raíz:** `app.py`, `lanzador.py`, `overlay.py`, `gamepad_watcher.pyw`, `gamepad_manager.py`, `core/`, `ui/`, `tests/`, `scripts/`, `assets/`.

---

## 2. Arquitectura y Mapa de Módulos

```mermaid
flowchart TD
    L["lanzador.py (Mutex único, DPI, timeBeginPeriod)"] --> APP["app.py (App CTk + _action_queue)"]
    APP --> WM["ui/window_manager.py (Big Picture / Fullscreen / Mini Dock)"]
    APP --> GP["ui/gamepad_service.py (Loop 40Hz + ModalStack)"]
    APP --> LIB["core/library_service.py + core/collections_service.py"]
    APP --> CF["ui/coverflow_canvas.py + core/coverflow_engine.py"]
    APP --> EX["core/execution_service.py -> core/launcher.py"]
    EX --> SEN["core/sentinel_process.py (Tiempo, Backups, Nube, Track)"]
    SEN --> TRK["core/active_game_tracker.py"]
    GW["gamepad_watcher.pyw (Botón Guía / Panic Kill)"] -->|Lanza/Enfoca| APP
    GW -->|Botón Guía en partida| OV["overlay.py -> ui/dialogs/in_game_overlay.py"]
    APP -->|Tecla O / F1| OV
```

### Puntos de Entrada (Processes & Entrypoints)
| Archivo | Responsabilidad | Detalles Clave |
| :--- | :--- | :--- |
| `lanzador.py` | Arranque principal de la app | Adquiere mutex `Local\GameFlowLauncherAppMutex`, habilita `timeBeginPeriod(1)`, solicita UAC si aplica (`ensure_admin()`) y lanza `App`. |
| `app.py` | Orquestador de interfaz (`App(ctk.CTk)`) | Posee `self.library`, `self.window_manager`, `self.execution_service`, `self.gamepad_service`, `self._modal_stack` y `self._action_queue`. |
| `overlay.py` | Punto de entrada standalone del Overlay | Crea una raíz `CTk` oculta y abre `InGameOverlayDialog` sobre el juego en ejecución. |
| `gamepad_watcher.pyw` | Demonio silencioso en segundo plano | Mutex `Local\GameFlowSteamOSWatcherMutex`. Detecta botón Guía/PS para invocar/enfocar `lanzador.py` o `overlay.py`, y combo de pánico para matar juegos colgados. |
| `core/sentinel_process.py` | Centinela por partida lanzada | Monitorea el proceso del juego/emulador, suma tiempo de juego con merge atómico en `games.json`, espera auto-backups + cloud sync, restaura perfil energético y relanza el lanzador si Modo Kiosco está activo. |

### Capa `core/` (Lógica de Negocio y Servicios)
| Categoría | Módulos | Responsabilidad |
| :--- | :--- | :--- |
| **Persistencia y Config** | `core/config.py`, `core/logger.py`, `core/library_service.py` | Rutas portables vs `%APPDATA%` (`STORAGE_DIR`), `save_json_atomic()`, lock mutex `Local\GameFlowConfigMutex`, `RotatingFileHandler` (`gameflow.log`), carga/fusión de `games.json`. |
| **Estanterías y Colecciones** | `core/collections_service.py` | Configura canales/estanterías (`collections_config.json`), listas personalizadas, filtros por plataforma/estado y **taxonomía canónica de 10 géneros** (`CANONICAL_GENRES`). |
| **Render 3D y Arte** | `core/coverflow_engine.py`, `core/cover_resolver.py`, `core/cover_downloader.py`, `core/steamgriddb_client.py` | Jewel Case 3D, proyección en perspectiva, composición wallpaper 16:9, extracción de `.ico`/`.exe` Win32, scraper Bing/Steam/GOG/SteamGridDB (filtro estricto `>=1920x1080`). |
| **Ejecución y Emuladores** | `core/execution_service.py`, `core/launcher.py`, `core/emulator_service.py`, `core/external_launchers.py`, `core/scanner.py` | Lanzamiento en hilo con afinidad/prioridad y monitor destino; catálogo de **16 sistemas retro**, limpieza de nombres ROM y construcción de comandos (RetroArch, Dolphin, PCSX2, DuckStation, etc.); importadores Steam/Epic/GOG/carpetas. |
| **Partidas, Nube y Logros** | `core/save_backup_service.py`, `core/cloud_sync_service.py`, `core/stats_service.py`, `core/achievements_service.py`, `core/active_game_tracker.py` | Autodetección de saves y `.zip` en `backups/` con retención (10 backups) + copia pre-restauración; OneDrive/GDrive/Dropbox/WebDAV; métricas 7d/30d, metas y notas integradas en `games.json`; detección de juego activo por `psutil` en vivo; Steam Web/XML + RetroAchievements + caché (`achievements_cache.json`). |
| **Sistema y Hardware** | `core/platform_layer.py`, `core/system.py`, `core/power_service.py`, `core/audio_service.py`, `core/feedback.py`, `core/kiosk_service.py`, `core/gamepad_hid.py`, `gamepad_manager.py` | Abstracción Windows/CI, caché WMI de monitores, planes `powercfg` (Eco/Equilibrado/Turbo) + telemetría batería portátil, volumen maestro COM/Win32, audio WAV + vibración XInput, Modo Kiosco (`HKCU\...\Winlogon\Shell` + `Run` + failsafe `explorer.exe`), decodificación HID DualSense/DS4. |

### Capa `ui/` y `ui/dialogs/` (Interfaz Liquid Glass)
| Módulo | Responsabilidad |
| :--- | :--- |
| `ui/theme.py` | Paleta *Liquid Glass*, fuentes adaptativas y helpers Win32 (`bring_to_front_absolute`, `apply_rounded_window_region`, `scroll_to_widget`). |
| `ui/display_scale.py` | Cálculo de escala DPI / resolución (720p handhelds hasta 4K TVs al 200%). |
| `ui/coverflow_canvas.py` | Lienzo `CoverFlowCanvas`: física con inercia horizontal (`1 - exp(-k*dt)`), animación vertical de cambio de estantería a 60fps (`shelf_offset_y`), HUD Big Picture/Mini, carga asíncrona de texturas e hitboxes. |
| `ui/window_manager.py` | Transiciones entre ventana estándar, Pantalla Completa Big Picture y Mini Dock transparente sin bordes (`COLOR_TRANS_KEY`). |
| `ui/gamepad_service.py` | Bucle de sondeo a **40 Hz**, auto-repetición direccional y despacho prioritario al modal en la cima de la pila. |
| `ui/modal_manager.py` & `ui/dialogs/base_dialog.py` | Gestión centralizada de la pila modal (`register_modal_stack`, `unregister_modal_stack`) y clase base `BaseGlassDialog`. |
| `ui/controller_hud.py` & `ui/dropdowns.py` | Píldoras HUD vectoriales (Xbox/PlayStation dinámicos), cápsula de filtro/estantería y menús flotantes (`FloatingGlassMenu`, `FloatingGlassDropdown`). |
| `ui/dialogs/*` | `AddEditGameDialog`, `SelectGameToEditDialog`, `CoverPickerDialog` (+ `cover_crop_engine.py`), `BatchSteamGridDBDialog`, `ExternalImportDialog`, `ScanResultsDialog`, `CollectionsFilterDialog`, `AchievementsDialog`, `GameStatsDialog`, `SaveBackupDialog`, `CloudSyncDialog`, `PerformanceProfileDialog`, `KioskDialog`, `GamepadConfigDialog`, `ControllerInfoDialog`, `InGameOverlayDialog`, `GlassFolderBrowserDialog`, `GlassMessageBox`, `OnScreenKeyboardDialog`, `ConfirmExitDialog`. |

---

## 3. Flujos Internos Clave

### A. Arranque, Bucle 40 Hz y Cola UI
1. `lanzador.py` asegura instancia única y arranca `App` en `app.py`.
2. `App.__init__` carga `library.load()`, inicializa `refresh_shelves()`, lanza `_start_gamepad_loop()` (cada 25 ms → `GamepadNavigationService.tick()`) y `_poll_action_queue()` (cada 50 ms).
3. Si `gamepad_config["start_in_mini_mode"]` está activo y hay mando conectado, tras 80 ms pasa a Mini Dock (`set_mini_mode()`).
4. Cada 4 s, `_poll_battery_status()` actualiza en segundo plano el estado de batería del mando (XInput + HID DualSense/DS4) y refresca el HUD.

### B. Carruseles Multi-Estantería 2D (`↑ / ↓` y `← / →`)
1. `core/collections_service.get_active_shelves(library.games)` devuelve las estanterías habilitadas en el orden definido en `collections_config.json` (Todos, Favoritos, Recientes, Por Jugar, Plataformas, Géneros canónicos y Listas personalizadas).
2. `App.cycle_shelf(direction)` guarda el índice actual en `_shelf_selected_indices[cur_shelf_id]`, cambia `current_shelf_idx` (solo si `len(active_shelves) > 1`), restaura la posición recordada del canal destino y llama a `cover_stage.set_games(..., transition_direction=direction)`.
3. `CoverFlowCanvas` captura la capa saliente (`_outgoing_covers_layer`) y anima `shelf_offset_y` verticalmente a ~60 fps mientras mantiene el fondo ambiental.
4. En `AddEditGameDialog`, cada juego puede asignarse a listas personalizadas (`game["collections"]`) y su género se normaliza mediante `CANONICAL_GENRES` evitando etiquetas duplicadas.

### C. Lanzamiento de Juego / ROM y Ciclo Post-Partida
1. `ExecutionService.launch(game)` verifica `_is_launching` para evitar dobles arranques, aplica perfil energético por juego (`power_service`), y lanza `core/launcher.launch_game_thread(...)`.
2. Si `game["is_rom"]` es `True`, `core/emulator_service.build_rom_launch_command(...)` resuelve el emulador/core de RetroArch y argumentos.
3. El lanzador delega en `core/sentinel_process.py` (proceso desacoplado):
   - Mientras el juego corre, `active_game_tracker.py` detecta en vivo por `psutil` qué juego de `games.json` está activo para que el Overlay muestre su título/batería/perfil.
   - Al cerrarse el juego, calcula la duración exacta, fusiona horas jugadas e historial diario en `games.json` (`merge_existing_playtime=True`), espera el backup automático `.zip` (`save_backup_service`) + Cloud Sync si está habilitado (`cloud_sync_service`), restaura el plan de energía previo y relanza `GameFlow Launcher.exe` si el Modo Kiosco está activo.

### D. Descarga de Arte y Wallpapers 16:9
1. `core/cover_resolver.py` resuelve portadas locales (`.ico` / `.png` / extracción PE / fallback procedural) en `COVERS_DIR`.
2. `core/cover_downloader.py` + `core/steamgriddb_client.py` consultan en paralelo Steam Store, GOG Catalog, SteamGridDB y Bing Images.
   - **Regla estricta de wallpapers:** `search_google_web_wallpapers` y `search_wallpaper_candidates` descartan miniaturas y exigen `>= 1920x1080` (aspecto 16:9).
   - **Descarga en lote y 1-clic:** Disponible individualmente en `AddEditGameDialog` (`⚡ Fondo 16:9 Auto`) y masivamente en `BatchSteamGridDBDialog`.

---

## 4. Persistencia, Datos Personales y Seguridad Git

Según `core/config.is_portable_mode()`, si existe el archivo marcador `.portable` o `games.json` junto al ejecutable/script, `STORAGE_DIR` es la carpeta del proyecto; si no, `%APPDATA%/GameFlowLauncher` (o `~/.local/share/GameFlowLauncher` en Linux).

- **Archivos de usuario ignorados por `.gitignore` y bloqueados por `scripts/verify_clean_git.py`:**
  - `games.json`, `games.json.bak` (biblioteca del usuario)
  - `gamepad_config.json`, `collections_config.json`, `emulators_config.json`
  - `achievements_config.json`, `achievements_cache.json`, `cloud_sync.json`
  - `covers/*` (excepto `.gitkeep`), `wallpapers/*` (excepto `.gitkeep`), `backups/`, `save_backups/`, `.cache/`, `*.log`, `*.bak`, `*.tmp`, `*.lnk`, `.portable`
- **Plantilla versionada:** `games.example.json`.

---

## 5. Invariantes Técnicas y Reglas de Desarrollo ("Gotchas")

1. **Seguridad de hilos en Tkinter (`winfo_exists` + `_action_queue`):**
   - CustomTkinter/Tkinter NO es thread-safe. Cualquier trabajo de red, disco o PIL va en `threading.Thread(..., daemon=True)` y actualiza la UI vía `self._action_queue.put(...)` o `widget.after(0, ...)` protegiendo siempre con `if not widget.winfo_exists(): return`.
2. **Descriptores PIL:**
   - Abrir siempre imágenes con `with Image.open(path) as im:` y `.copy()` / `.convert(...)` dentro del bloque `with` para no bloquear archivos en Windows ni filtrar handles.
3. **Contrato de Mando en Todos los Modales:**
   - Todo diálogo nuevo o menú flotante debe implementar `handle_gamepad_input(self, inputs, prev) -> bool`, registrarse en `register_modal_stack(self)` / `BaseGlassDialog` y añadirse al check de `tests/mega_audit_test_suite.py`.
   - En `GamepadNavigationService.tick()`, `_prev_buttons` se actualiza **antes** de despachar al modal activo para evitar rebotes si el modal abre un subdiálogo síncrono (`wait_window()`).
4. **Compatibilidad Windows / Linux / CI:**
   - Nunca llamar `ctypes.windll.*` en tiempo de importación sin verificar `is_windows()` o `getattr(ctypes, "windll", None)`. En pruebas unitarias sobre Linux, usar `@unittest.skipUnless(os.name == "nt", ...)`.
5. **Empaquetado PyInstaller (`gameflow.spec`):**
   - Al crear un módulo nuevo en `core/`, `ui/` o `ui/dialogs/`, **obligatorio** añadirlo en `launcher_hiddenimports` (y en `watcher_hiddenimports` o `sentinel_hiddenimports` si lo usan) en `gameflow.spec`, además de listarlo en `files_to_check` dentro de `tests/mega_audit_test_suite.py`.
6. **Pruebas Herméticas y Aislamiento Tcl/Tk:**
   - Ejecutar múltiples raíces `CTk()`/`Tk()` dentro de un solo proceso provoca `Tcl_AsyncDelete` en Linux/headless. Por eso `tests/run_all_tests.py` corre cada `tests/test_*.py` en su propio subproceso.
   - Los tests que creen portadas, cachés o configs deben redirigir `COVERS_DIR`, `CONFIG_FILE`, `CLOUD_SYNC_CONFIG_FILE`, etc., hacia `tempfile.mkdtemp()` y limpiar en `tearDown` / `tearDownClass`.
7. **Flujo de Trabajo Iterativo (Empaquetado Local Obligatorio + Confirmación antes de Git):**
   - Tras aplicar cualquier cambio de código o UI y comprobar que `.\venv\Scripts\python.exe tests\run_all_tests.py` pasa con 0 fallos, es **obligatorio** compilar y sincronizar la aplicación particular ejecutando `.\venv\Scripts\python.exe scripts\sync_to_player.py` (invoca `build.py` con PyInstaller y actualiza `C:\Users\jorge\Documents\Programas\GameFlow\GameFlow Launcher.exe` sin sobrescribir `games.json`, `covers/`, `wallpapers/` ni configs del usuario) para que el usuario pueda probarlo directamente en el `.exe` e iterar.
   - **NUNCA ejecutar `git commit`, `git push` ni `scripts/auto_update.py` automáticamente tras un cambio.** Primero entrega la build local empaquetada al usuario y **pregunta siempre explícitamente** si el cambio está bien y si desea actualizar los repositorios (`.\venv\Scripts\python.exe scripts\verify_clean_git.py` → `git commit` → `git push origin main`). Solo cuando el usuario lo confirme se cierra la tarea en Git.

---

## 6. Comandos Esenciales de Desarrollo y Verificación

- **Ejecutar toda la suite de pruebas + Mega Auditoría:**
  - Windows: `.\venv\Scripts\python.exe tests\run_all_tests.py`
  - Linux / CI headless: `xvfb-run -a /home/antigravity/.venv/bin/python tests/run_all_tests.py`
- **Compilar y sincronizar la app local para pruebas (OBLIGATORIO tras cada cambio en Windows):**
  - `.\venv\Scripts\python.exe scripts\sync_to_player.py` (compila `dist/GameFlow Launcher/` vía `build.py` y actualiza `C:\Users\jorge\Documents\Programas\GameFlow` preservando los datos personales).
- **Compilar solo ejecutable portable (Windows):**
  - `.\venv\Scripts\python.exe build.py` (o `build.bat`) → genera `dist/GameFlow Launcher/` y `dist/GameFlow_Launcher_Portable.zip`.
- **Verificar seguridad Git y subir a remoto (SOLO tras aprobación explícita del usuario):**
  - `.\venv\Scripts\python.exe scripts\verify_clean_git.py` (obligatorio antes de cada `git commit`).
  - `git commit` + `git push origin main` (o `scripts\auto_update.py` únicamente cuando se solicite sincronizar/subir explícitamente).

---

## 7. Estructura de Pruebas (`tests/`)

- `tests/run_all_tests.py`: Ejecutor principal en subprocesos aislados (**37 suites `test_*.py` + `mega_audit_test_suite.py`**).
- `tests/mega_audit_test_suite.py`: Valida compilación sintáctica de todos los módulos de producción, contratos de mando en modales/menús, Cover Flow 3D, wallpapers 16:9, logger y hardware.
- `tests/test_*.py`: Cobertura modular de servicios (`achievements`, `auto_update`, `cloud_sync`, `collections_and_filters`, `decoupled_services`, `dualsense_battery*`, `external_launchers`, `kiosk_and_emulators`, `logger_rotation`, `platform_layer`, `playtime_sync`, `portability`, `power_service`, `save_backup`, `stats_service`, `unit_mocked_core`) y UI/regresiones (`1080p_wallpapers`, `batch_steamgriddb`, `carousel_transition_animation`, `coverflow_cache_perf`, `dual_gamepad`, `edit_current_game_menu`, `edit_dialog_usability`, `glass_modals`, `in_game_overlay`, `live_bugfixes_3`, `live_bugfixes_4`, `massive_library_optimization`, `mega_audit_deep_check`, `modal_stack_perf`, `mode_transition_and_60hz_coverflow`, `multi_shelf_navigation`, `on_screen_keyboard`, `resolution_scaling`, `taskbar_modal_fix`, `zorder_and_mini_rules`).

---

## 8. Historial de Cambios y Arreglos (Changelog Vivo)

> Mantén esta sección actualizada en orden cronológico inverso al completar cada tarea.

- **2026-11-26 (Mega Auditoría Integral — Fases 1, 2 y 3: Críticos, Medios y Pulido):**
  - **Fase 1 (`C1–C9`):** corregido `ImportError`/`sys.frozen` en [`overlay.py`](overlay.py) y [`ui/theme.py`](ui/theme.py) (`setup_customtkinter_theme()`); corregido `TypeError` de OSK en [`ui/dialogs/collections_dialog.py`](ui/dialogs/collections_dialog.py); garantizado auto-backup + Cloud Sync síncronos al salir en [`core/sentinel_process.py`](core/sentinel_process.py), [`core/config.py`](core/config.py), [`core/save_backup_service.py`](core/save_backup_service.py) y [`core/cloud_sync_service.py`](core/cloud_sync_service.py); bloqueados `backups/` y `emulators_config.json` en [`.gitignore`](.gitignore) y [`scripts/verify_clean_git.py`](scripts/verify_clean_git.py); alineado `"selected_controller_id": "any"` en [`build.py`](build.py); evitada resurrección de `goals=[]`/`notes=""` y protegida frescura de `last_backup` en `save_games_data()`; migrados workers en segundo plano de [`ui/dialogs/add_edit_game.py`](ui/dialogs/add_edit_game.py), [`ui/dialogs/achievements_dialog.py`](ui/dialogs/achievements_dialog.py) y [`ui/dialogs/cloud_sync_dialog.py`](ui/dialogs/cloud_sync_dialog.py) a cola `queue.Queue` centralizada en [`ui/dialogs/base_dialog.py`](ui/dialogs/base_dialog.py); añadido `sys.exit(1)` en [`tests/mega_audit_test_suite.py`](tests/mega_audit_test_suite.py) y aislados [`tests/test_in_game_overlay.py`](tests/test_in_game_overlay.py) / [`tests/test_power_service.py`](tests/test_power_service.py) del volumen/plan energético real del host.
  - **Fase 2 (`M1–M8`):** navegación completa con mando + botón cierre en [`ui/dialogs/cloud_sync_dialog.py`](ui/dialogs/cloud_sync_dialog.py); filtrado de modales `withdrawn`/`iconic` en `App._get_topmost_active_modal()` y `hide_from_taskbar()` tras `deiconify()` en [`ui/dialogs/select_game_to_edit.py`](ui/dialogs/select_game_to_edit.py); geometría multi-monitor exacta en [`ui/window_manager.py`](ui/window_manager.py) (`MonitorFromWindow`); `WM_DELETE_WINDOW` en `BaseGlassDialog`, OSK/D-pad en `AchievementsSettingsDialog`/`LinkGameIdDialog`, `on_cancel`+`(Y)` en `CollectionsFilterDialog`, `Start`/presets en `CoverPickerDialog` y `scroll_to_widget` en `GameStatsDialog`; protección XXE/tamaño PROPFIND + traversal + redacción de secretos URL en `cloud_sync_service.py` y `achievements_service.py`; limpieza de timers `after()` en `App`/`CoverPickerDialog`, `_THUMB_CACHE_LOCK` + tope 48 entradas y `.tmp_{pid}_{tid}` únicos; rutas `STORAGE_DIR` en `gamepad_watcher.pyw`, liberación/re-adquisición COM en `audio_service.py`, caché TTL de emuladores + escaneo ROMs/backups asíncronos, shims Linux completos en `core/platform_layer.py`, cobertura ampliada de modales y CI de release con tests en [`.github/workflows/release.yml`](.github/workflows/release.yml).
  - **Fase 3 (`B1–B4`):** optimizado [`gameflow.spec`](gameflow.spec) (sin `'cffi'`, sin `assets/` duplicado en `_internal/`, `overlay_hiddenimports` dedicado y `'core.kiosk_service'` en `sentinel_hiddenimports`); invalidación real por prefijo en `invalidate_jewel_case_cache(cover_path)`, filtrado `orig_size` de `hero_size` SteamGridDB, anti-colisión `id(hud_img)` en `_hud_blur_cache`/`_hud_glass_mask_cache` y escalado DPI de lienzos `tk.Canvas`; relanzamiento automático de `GameFlow Launcher.exe` tras cerrar juegos en Modo Kiosco (`_maybe_relaunch_launcher_for_kiosk`); limpieza de funciones muertas y actualización de `gamepad_config_dialog.py` + `WALKTHROUGH.md`. ([`tests/test_phase1_critical_fixes.py`](tests/test_phase1_critical_fixes.py), [`tests/test_phase2_medium_fixes.py`](tests/test_phase2_medium_fixes.py), [`tests/test_phase3_polish_fixes.py`](tests/test_phase3_polish_fixes.py)).
- **2026-11-16 (Optimización del Carrusel 3D Vertical 1.0x HD Paralelo + Estabilidad Big Picture):**
  - [`core/coverflow_engine.py`](core/coverflow_engine.py): añadidas `_get_rgba_point_lut()`, `fast_alpha=True`, `_compute_vertical_tilt_geom()`, `prepare_vertical_tilt_bands()` y `render_vertical_shelf_tilt_band()` para proyectar carruseles verticales con `BILINEAR` a resolución `1.0x HD` en bandas horizontales paralelas (`4/2/1`) aprovechando liberación del GIL en Pillow C; optimizadas `prevent_transparency_color_collision()` (LUT RGBA de una pasada), `prepare_flat_cover()` (`BILINEAR` cercano 1:1) y `render_cover_flow_from_flat()`.
  - [`ui/coverflow_canvas.py`](ui/coverflow_canvas.py): eliminado el downscaling (`0.58x`/`0.62x`) y `NEAREST` en movimiento (`STRIP_SCALE = 1.0` + `BILINEAR` siempre) con ejecución paralela vía `_warp_executor`; omitidos `os.stat` y decodificaciones sincrónicas de wallpapers en cambios rápidos (`transition_direction != 0`), caché de blur HUD (`_hud_blur_cache`), solapamiento de copia de fondo mientras trabajan los núcleos, deduplicación `_bg_gen_inflight` + `_cache_lock` en wallpapers, cancelación temprana de precarga de estanterías, recuperación en `_anim_tick` ante excepciones y mínimo `delay = max(4, ...)` ms para no saturar Tk en 1080p.
  - [`app.py`](app.py) y [`ui/window_manager.py`](ui/window_manager.py): coalescencia de callbacks `redraw` duplicados en `_poll_action_queue()` y omisión de reconstrucción doble en `set_full_mode()` cuando `<Configure>` ya sincronizó dimensiones.
- **2026-11-16 (Auditoría UI del Sistema — Consolidación de Modales, Menús Apple Glass y Limpieza de Código Muerto):**
  - [`app.py`](app.py): reorganizado `toggle_top_menu()` en 3 bloques (*Juego Actual*, *Biblioteca* con `＋ Añadir Juego Manualmente...` y *Sistema y Consola*), unificados 16 lanzadores de diálogos mediante `_open_or_focus_dialog()`, corregido `_on_global_click()` para contemplar `"filter_menu"`, añadidos atajos `<t>`/`<T>` a logros y eliminados widgets/métodos huérfanos (`top_bar`, `bottom_panel`, `btn_battery`, `scan_folder_for_games`, etc.).
  - [`ui/dropdowns.py`](ui/dropdowns.py), [`ui/coverflow_canvas.py`](ui/coverflow_canvas.py), [`ui/controller_hud.py`](ui/controller_hud.py), [`ui/theme.py`](ui/theme.py), [`ui/dialogs/base_dialog.py`](ui/dialogs/base_dialog.py) y 18 diálogos en `ui/dialogs/`: separadores agrupados en `FloatingGlassMenu`, restauración Big Picture al clicar el centro de la cápsula de filtro en Modo Mini (`_mini_filter_center_box`), helper centralizado `clean_pillow_text()`, `_center_window` en `BaseGlassDialog`, radios/bordes unificados (`corner_radius=16`, `border_width=1`) y foco de mando Apple Glass (`#ffffff`, `border_width=2`, actualizado [`tests/test_edit_dialog_usability.py`](tests/test_edit_dialog_usability.py)).
- **2026-11-16 (`AGENTS.md` + Regla de Flujo Iterativo en `WALKTHROUGH.md`):**
  - Creado [`AGENTS.md`](AGENTS.md) en la raíz del proyecto y añadida la **Invariante #7** en [`WALKTHROUGH.md`](WALKTHROUGH.md): obliga a ejecutar los tests y empaquetar/sincronizar la app local (`scripts/sync_to_player.py`) tras cada cambio para permitir pruebas e iteraciones del usuario en el `.exe`, prohibiendo hacer `git commit`/`git push` automáticamente sin preguntar y recibir confirmación explícita previa del usuario.
- **2026-11-14 (`d4efdd0`, `8f63587` — Rediseño Visual Apple Dark Glassmorphism + Desplegable de Filtro Activo):**
  - [`ui/theme.py`](ui/theme.py), [`ui/controller_hud.py`](ui/controller_hud.py) y [`ui/coverflow_canvas.py`](ui/coverflow_canvas.py): píldoras HUD translúcidas con gradiente ahumado, borde `1px`, reflejo especular superior, estado `hover` por píldora/segmento (`_hovered_hud_action`), desenfoque de fondo en tiempo real (`_paste_hud_with_backdrop_blur`) en modo Big Picture y botón `▶ INICIAR JUEGO` azul eléctrico con halo en hover.
  - [`app.py`](app.py) y [`ui/dropdowns.py`](ui/dropdowns.py): al pulsar la píldora de filtro (`filter_menu`) se despliega `open_filter_dropdown_menu()` alineado bajo el filtro (`FloatingGlassMenu(..., anchor_hud_action="filter_menu")`) con todas las estanterías activas y acceso directo a `Organizar estanterías y filtros...`.
  - [`ui/dialogs/base_dialog.py`](ui/dialogs/base_dialog.py) y diálogos principales: radios `16px`, cabeceras con botón `✕`, icono de aviso `⚠` en confirmación de salida y translucidez (`-alpha 0.96`) aplicada antes de `hide_from_taskbar()` para preservar `WS_EX_TOOLWINDOW`.
- **2026-11-14 (Mini Mode Filter Pill & Big Picture "Editar Juego" First Menu Item):**
  - **Indicador de filtro activo en Modo Mini Transparente:** En [`ui/controller_hud.py`](ui/controller_hud.py) se añadió `transparent_key_safe: bool = False` a [`render_filter_capsule()`](ui/controller_hud.py) (relleno opaco `(20, 23, 34, 255)`, umbral binario de alfa `p >= 135` y `prevent_transparency_color_collision()`) y en [`ui/coverflow_canvas.py`](ui/coverflow_canvas.py) (`_draw_overlays`) se renderiza centrada arriba del carrusel activo cuando `is_transparent_mode=True`, exponiendo únicamente `shelf_prev`/`shelf_next` para alternar estanterías con clic sin mostrar ningún HUD de Big Picture.
  - **"Editar Juego" como primera opción en Opciones (Big Picture):** En [`app.py`](app.py) se añadió [`open_edit_current_game_dialog()`](app.py) y se colocó `("✏️", f"Editar Juego ({short_name})...", self.open_edit_current_game_dialog)` como primer elemento de `toggle_top_menu()` para abrir [`AddEditGameDialog`](ui/dialogs/add_edit_game.py) directamente sobre el juego seleccionado en el carrusel activo (mapeado vía `_get_library_index_for_game()` con comprobación por identidad `lg is game` primero). En [`ui/dropdowns.py`](ui/dropdowns.py) (`FloatingGlassMenu`) se añadió ajuste/clamp de altura vertical para evitar recortes en resoluciones 720p/768p.
  - **Pruebas:** Actualizado [`tests/test_mode_transition_and_60hz_coverflow.py`](tests/test_mode_transition_and_60hz_coverflow.py), ampliado [`tests/test_collections_and_filters.py`](tests/test_collections_and_filters.py) y añadida la suite [`tests/test_edit_current_game_menu.py`](tests/test_edit_current_game_menu.py).
- **2026-11-13 (Pila 3D Vertical — Pila 3D Vertical Persistente y Renderizado de Máxima Fluidez):**
  - Implementado el diseño de **carrusel vertical en pila 3D continua** (estilo túnel con carruseles superiores `-2, -1` e inferiores `+1, +2` siempre visibles detrás del carrusel activo `s=0` en primer plano), manteniendo máxima fluidez en desplazamiento horizontal y transiciones verticales (`↑ / ↓`).
  - [`core/coverflow_engine.py`](core/coverflow_engine.py): añadido parámetro `out_scale`, `brightness_scale`, LUT RGB en C (`point()`), caché `_V_ALPHA_1PX_CACHE` (`_get_vertical_alpha_bytes()`) y proyección perspectiva de una sola pasada sin `resize()` previo en [`render_vertical_shelf_tilt()`](core/coverflow_engine.py).
  - [`ui/coverflow_canvas.py`](ui/coverflow_canvas.py): añadidos `set_shelves_context()`, `_is_vertical_stack_active()`, `_use_reflection()`, `_get_bg_shelf_strip(allow_disk=False)`, `_prewarm_neighbor_shelves_async()`, `_eval_stack_slot_params()`, `_draw_stack_shelf_slot()` (caché `_bg_slot_warp_cache` en reposo con `BILINEAR` y warp rápido `NEAREST` en movimiento) y `_draw_vertical_stack_frame()` con Orden de Pintor (`abs(s)` descendente) y desvanecimiento limpio para `N = 2, 3, 4, 5+` sin duplicados ni popping.
  - [`app.py`](app.py) y [`ui/window_manager.py`](ui/window_manager.py): sincronización automática de `_shelf_stack` y `_shelf_selected_indices` en `refresh_shelves()`, `cycle_shelf()`, `on_cover_selected()` y `set_full_mode()`.
  - [`tests/test_carousel_transition_animation.py`](tests/test_carousel_transition_animation.py): añadida suite `TestPersistentVerticalStack` (vecinos sin duplicados, visibilidad superior/inferior + hit de `_bg_slot_warp_cache`, cero I/O bloqueante en `redraw()`, y orden de pintor para `N=2/3/5`).
  - **Invariante importante:** En modo pila 3D activa (`_is_vertical_stack_active()`), `_use_reflection()` devuelve `False` y el suelo usa ratio `0.42` (`target_floor = h * 0.62`), reservando el reflejo en suelo al modo fila única y manteniendo oculta la pila en Mini Dock transparente (`is_transparent_mode=True`).
- **2026-11-13 (`e0feb7e` + CI Fix) — Invalidación de cachés `CTkImage` entre raíces Tcl y desbloqueo de `open_select_game_dialog` en CI limpia:**
  - En suites Windows donde `unittest` crea y destruye múltiples instancias sucesivas de `app.App()` (`test_mega_audit_deep_check.py`, `test_taskbar_modal_fix.py`, `test_zorder_and_mini_rules.py`), `_ICON_CTK_CACHE` en [`ui/controller_hud.py`](ui/controller_hud.py) devolvía un `CTkImage` ligado al intérprete Tcl ya destruido (`_tkinter.TclError: image "pyimageN" doesn't exist`).
  - Se vincularon `_ICON_CTK_CACHE` (`_ICON_CTK_TK_APP` en [`get_button_icon_ctk()`](ui/controller_hud.py)) y `_GLOBAL_THUMB_CACHE` (`_THUMB_CACHE_TK_APP` en [`get_game_thumbnail_ctk()`](ui/dialogs/select_game_to_edit.py)) a `tk._default_root.tk`, limpiando automáticamente la caché `CTkImage` cuando cambia o desaparece la raíz Tk activa (sin invalidar `_ICON_PIL_CACHE`).
  - En [`tests/test_mega_audit_deep_check.py`](tests/test_mega_audit_deep_check.py) (`test_02_single_instance_guards_in_app`), si `library.games` está vacía en CI limpia, se inyecta un juego dummy en memoria para evitar que `open_select_game_dialog()` bloquee indefinidamente en `show_info().wait_window()`.
  - Añadido test de regresión `TestTkImageCacheAcrossRoots` en `tests/test_unit_mocked_core.py`.
- **2026-11-13 (`2832ae8`, `a2dc195` / CI Fix) — Corrección de bloqueos e intolerancia de red/plataforma en CI (`windows-latest`):**
  - `gamepad_manager.ensure_watcher_running()`: añadido `stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True` para evitar herencia de pipes abiertos con `subprocess.run(..., capture_output=True)` y soporte de la variable de entorno `GAMEFLOW_DISABLE_WATCHER=1` para tests.
  - `core/system._read_wmi_friendly_names_powershell()`: añadido `-NoProfile -NonInteractive`, `stdin=subprocess.DEVNULL` y `timeout=3`.
  - `tests/run_all_tests.py`: configurado `PYTHONIOENCODING=utf-8`, `GAMEFLOW_DISABLE_WATCHER=1`, `unittest -v` y manejo explícito de `subprocess.TimeoutExpired` para reportar logs previos si una suite excede el límite.
  - `tests/test_platform_layer.py`: adaptado para validar tanto los shims `_Win32*Shim` como las exportaciones nativas en `windows-latest` y Linux/macOS.
  - `tests/test_live_bugfixes_3.py`: detenida limpiamente la animación `_gamepad_tick` en `DummyApp` y sustituidas las consultas HTTP reales a Bing en `test_3` por respuestas HTML/JSON mockeadas manteniendo intacta la validación de parsing, relevancia (`_is_candidate_relevant`) y etiquetas HD 1080p.
  - `tests/test_mega_audit_deep_check.py`, `tests/test_taskbar_modal_fix.py`, `tests/test_zorder_and_mini_rules.py`: desactivados `ensure_watcher_running`, `ensure_gamebar_nexus_disabled`, `force_foreground_window` de arranque, `get_monitors`, `_start_gamepad_loop`, `_poll_battery_status` e hilos de escaneo/búsqueda en `setUp`/`tearDown` durante pruebas de UI en Windows.
- **2026-11-13 (`c984c7e`) — Rotación 3D vertical entre estanterías y crossfade de fondo:**
  - Añadidas [`render_vertical_shelf_tilt()`](core/coverflow_engine.py) y [`scale_alpha_mask()`](core/coverflow_engine.py) en `core/coverflow_engine.py` con perspectiva en eje X convergente al centro visual (`center_x_in_crop`), sombreado de profundidad, LUT en C (`mask.point(lut)`) y protección de color clave transparente.
  - Refactorizado `ui/coverflow_canvas.py` (`_compose_shelf_layer`, `_extract_shelf_crops`, `_draw_outgoing_shelf_3d`, `_get_incoming_shelf_crops`, `_blend_transition_bg`, `_present_frame`) para rotar en 3D tanto el carrusel saliente como el entrante con física `k=6.8` y crossfade suave entre fondos/wallpapers.
  - Ampliada la cobertura en `tests/test_carousel_transition_animation.py` (`TestVertical3DRotation`: passthrough plano, tilt arriba/abajo, recorte asimétrico, estantería vacía, modo mini transparente y ritmo de crossfade).
- **2026-11-12 (`b6d5164` / `a7b2536`) — Reorganización de pruebas, limpieza de deuda técnica y Walkthrough IA:**
  - Se creó `WALKTHROUGH.md` (este documento) y se enlazó en `README.md`.
  - Se migraron las 35 suites vigentes y `mega_audit_test_suite.py` de `scratch/` a `tests/`, añadiendo `tests/run_all_tests.py` (subprocesos aislados) y eliminando 8 scripts obsoletos/locales.
  - Se protegió `ctypes.windll` en `gamepad_manager.force_foreground_window()` para compatibilidad multiplataforma.
  - Se repararon tests desfasados (`test_1080p_wallpapers.py`, `test_dualsense_battery.py`, `test_edit_dialog_usability.py`, `test_external_launchers.py`, `test_on_screen_keyboard.py`, `test_mode_transition_and_60hz_coverflow.py`, `test_dual_gamepad.py`, `test_glass_modals.py`) y se aislaron `COVERS_DIR`/`CLOUD_SYNC_CONFIG_FILE` en tests para no ensuciar el workspace.
  - Se actualizaron `.github/workflows/test.yml`, `scripts/verify_clean_git.py`, `tests/mega_audit_test_suite.py` (`files_to_check`) y `README.md`.
- **Reciente (`a6ff3b1`) — Animación vertical de transición entre carruseles:**
  - `CoverFlowCanvas` (`set_games(..., transition_direction=...)`) ahora anima el desplazamiento vertical a 60 fps (`shelf_offset_y`, `_outgoing_covers_layer`) al cambiar de estantería en `App.cycle_shelf()`.
- **Reciente (`0300289`) — Blindaje de descriptores PIL y callbacks Tk:**
  - Uso sistemático de `with Image.open(...)` y guardas `winfo_exists()` en callbacks asíncronos.
- **Reciente (`6cae04b`) — Modo Kiosco, Emuladores/ROMs y Fondos 16:9 Auto:**
  - Añadidos `core/kiosk_service.py`, `ui/dialogs/kiosk_dialog.py`, `core/emulator_service.py` (16 sistemas retro + RetroArch/emuladores standalone) y descarga automática 1-clic de wallpapers 16:9 SteamGridDB.
- **Reciente (`8e47d48`) — Auditoría de integridad y writer atómico:**
  - Resolución de imports/nombres faltantes, actualización de `hiddenimports` en `gameflow.spec` y centralización de `save_json_atomic()`.
- **Reciente (`6e45465`) — Estanterías 2D multi-carrusel y taxonomía canónica:**
  - Implementados `core/collections_service.py` y `ui/dialogs/collections_dialog.py` con navegación `↑ / ↓`, memoria de índice por canal, orden/habilitación personalizada y `CANONICAL_GENRES`.
- **Reciente (`8420be6`, `fc06096`, `20d9a76`, `9f735da`, `0fabf7d`, `f0bc99e`) — Suite completa de consola:**
  - Integración de Logros (`achievements_service.py`), Cloud Save Sync (`cloud_sync_service.py`), Perfiles de Rendimiento Handheld (`power_service.py`), Backups de Partidas (`save_backup_service.py`), Estadísticas y Metas (`stats_service.py`) e In-Game Overlay (`overlay.py`, `in_game_overlay.py`, `active_game_tracker.py`, `audio_service.py`).

### Plantilla para futuras actualizaciones
```markdown
- **YYYY-MM-DD (`<commit>` o WIP) — <Título corto del cambio>:**
  - Qué se añadió/arregló y por qué.
  - Archivos principales modificados (`core/...`, `ui/...`, `tests/...`).
  - Nuevas invariantes, flags o notas de compatibilidad/PyInstaller a tener en cuenta.
```
