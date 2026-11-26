"""
Tests de regresión para la Fase 2 de la Mega Auditoría (Severidad Media M1–M8).
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


class TestPhase2MediumFixes(unittest.TestCase):
    def test_m1_cloud_sync_dialog_vertical_gamepad_navigation_and_switch_toggle(self):
        """M1: CloudSyncDialog permite navegar verticalmente con Up/Down y alternar switches con A."""
        from ui.dialogs.cloud_sync_dialog import CloudSyncDialog, PROVIDER_LOCAL_FOLDER

        dlg = CloudSyncDialog.__new__(CloudSyncDialog)
        dlg.selected_provider = PROVIDER_LOCAL_FOLDER
        dlg._current_nav_idx = 0
        dlg.entry_folder_path = MagicMock()
        dlg.btn_browse = MagicMock()
        dlg.btn_autodetect = MagicMock()
        dlg.switch_enabled = MagicMock()
        dlg.switch_auto = MagicMock()
        dlg.btn_test_conn = MagicMock()
        dlg.btn_sync_now = MagicMock()
        dlg._update_nav_focus_visuals = MagicMock()

        with patch("ui.dialogs.cloud_sync_dialog.feedback_click"):
            # Bajar 3 veces: entry(0) -> browse(1) -> autodetect(2) -> switch_enabled(3)
            for _ in range(3):
                self.assertTrue(dlg.handle_gamepad_input({"down": True}, {"down": False}))
            self.assertEqual(dlg._current_nav_idx, 3)

            # Pulsar A debe hacer toggle() en switch_enabled
            self.assertTrue(dlg.handle_gamepad_input({"a": True}, {"a": False}))
            dlg.switch_enabled.toggle.assert_called_once()

            # Subir 1 vez debe bajar _current_nav_idx a 2
            self.assertTrue(dlg.handle_gamepad_input({"up": True}, {"up": False}))
            self.assertEqual(dlg._current_nav_idx, 2)

    def test_m2_topmost_modal_skips_withdrawn_and_select_dialog_hides_taskbar(self):
        """M2: App._get_topmost_active_modal ignora modales withdrawn/iconic."""
        import app

        fake_app = app.App.__new__(app.App)
        hidden_modal = MagicMock()
        hidden_modal.winfo_exists.return_value = True
        hidden_modal.state.return_value = "withdrawn"

        visible_modal = MagicMock()
        visible_modal.winfo_exists.return_value = True
        visible_modal.state.return_value = "normal"

        dead_modal = MagicMock()
        dead_modal.winfo_exists.return_value = False

        fake_app._modal_stack = [visible_modal, dead_modal, hidden_modal]
        fake_app.glass_menu = None

        top = app.App._get_topmost_active_modal(fake_app)
        self.assertIs(top, visible_modal)
        self.assertNotIn(dead_modal, fake_app._modal_stack)

        # Verificar que SelectGameToEditDialog invoca hide_from_taskbar al reaparecer
        with open(os.path.join(BASE_DIR, "ui", "dialogs", "select_game_to_edit.py"), "r", encoding="utf-8") as f:
            src = f.read()
        self.assertGreaterEqual(src.count("hide_from_taskbar(self)"), 2)

    def test_m3_big_picture_full_mode_uses_active_monitor_bounds(self):
        """M3: set_full_mode usa MonitorFromWindow/GetMonitorInfo en vez del primario 4K."""
        from ui.window_manager import WindowStateService

        fake_app = MagicMock()
        fake_app.winfo_id.return_value = 999
        fake_app.winfo_screenwidth.return_value = 3840
        fake_app.winfo_screenheight.return_value = 2160
        fake_app.winfo_width.return_value = 1020
        fake_app.winfo_height.return_value = 720
        fake_app.overrideredirect = MagicMock()
        fake_app.configure = MagicMock()
        fake_app.minsize = MagicMock()
        fake_app.attributes = MagicMock()
        fake_app.update_idletasks = MagicMock()
        fake_app.deiconify = MagicMock()
        fake_app.lift = MagicMock()
        fake_app.focus_force = MagicMock()

        stage = MagicMock()
        stage.last_w = 0
        stage.last_h = 0
        stage.base_size = 0
        stage.rendered_size = 0
        stage.rendered_has_refl = None
        stage.bg_cache = None
        stage._use_reflection.return_value = True
        stage._is_vertical_stack_active.return_value = False
        fake_app.cover_stage = stage
        fake_app.top_bar = None
        fake_app.bottom_panel = None

        svc = WindowStateService(fake_app)
        with patch("ui.window_manager.is_windows", return_value=True), \
             patch("ui.window_manager.force_foreground_window"), \
             patch("ui.window_manager.win32api.MonitorFromWindow", return_value=42), \
             patch("ui.window_manager.win32api.GetMonitorInfo", return_value={"Monitor": (3840, 0, 5760, 1080)}):
            svc.set_full_mode(stage)

        self.assertEqual(stage.last_w, 1920)
        self.assertEqual(stage.last_h, 1080)
        stage.configure.assert_called_with(width=1920, height=1080)

    def test_m4_dialog_controls_and_gamepad_consistency(self):
        """M4: BaseGlassDialog WM_DELETE_WINDOW, Collections Y/on_cancel, Achievements Up/Down, CoverPicker % len."""
        from ui.dialogs.collections_dialog import CollectionsFilterDialog
        from ui.dialogs.achievements_dialog import AchievementsSettingsDialog, LinkGameIdDialog
        from ui.dialogs.cover_picker_dialog import CoverPickerDialog

        # CollectionsFilterDialog on_cancel guarda + botón Y borra custom
        cdlg = CollectionsFilterDialog.__new__(CollectionsFilterDialog)
        cdlg._save_and_close = MagicMock()
        cdlg.on_cancel()
        cdlg._save_and_close.assert_called_once()

        cdlg.shelves_data = [{"id": "all", "type": "system"}, {"id": "coop", "type": "custom"}]
        cdlg.selected_row_idx = 1
        cdlg._delete_shelf = MagicMock()
        self.assertTrue(cdlg.handle_gamepad_input({"y": True}, {"y": False}))
        cdlg._delete_shelf.assert_called_once_with(1)

        # AchievementsSettingsDialog & LinkGameIdDialog navegan con up/down y abren OSK con X
        sdlg = AchievementsSettingsDialog.__new__(AchievementsSettingsDialog)
        sdlg._focusable_entries = [MagicMock(), MagicMock(), MagicMock(), MagicMock()]
        sdlg._focus_idx = 0
        sdlg._update_entry_focus = MagicMock()
        sdlg._prompt_keyboard = MagicMock()
        with patch("ui.dialogs.achievements_dialog.feedback_click"):
            self.assertTrue(sdlg.handle_gamepad_input({"down": True}, {"down": False}))
            self.assertEqual(sdlg._focus_idx, 1)
            self.assertTrue(sdlg.handle_gamepad_input({"x": True}, {"x": False}))
            sdlg._prompt_keyboard.assert_called_once()

        ldlg = LinkGameIdDialog.__new__(LinkGameIdDialog)
        ldlg._focusable_entries = [MagicMock(), MagicMock()]
        ldlg._focus_idx = 0
        ldlg._update_entry_focus = MagicMock()
        ldlg._prompt_keyboard = MagicMock()
        with patch("ui.dialogs.achievements_dialog.feedback_click"):
            self.assertTrue(ldlg.handle_gamepad_input({"down": True}, {"down": False}))
            self.assertEqual(ldlg._focus_idx, 1)
            self.assertTrue(ldlg.handle_gamepad_input({"x": True}, {"x": False}))
            ldlg._prompt_keyboard.assert_called_once()

        # CoverPickerDialog Y cicla los 5 presets de wallpaper (incluyendo Sin Fondo idx=4)
        cpd = CoverPickerDialog.__new__(CoverPickerDialog)
        cpd.asset_mode = "wallpaper"
        cpd._wp_presets = [("A", 0.75, 0.0), ("B", 0.5, 0.5), ("C", 0.3, 1.8), ("D", 0.18, 4.5), ("Sin Fondo", -1.0, 0.0)]
        cpd._wp_preset_idx = 3
        cpd._set_fit_preset = MagicMock()
        self.assertTrue(cpd.handle_gamepad_input({"y": True}, {"y": False}))
        cpd._set_fit_preset.assert_called_once_with(4)

        # BaseGlassDialog registra WM_DELETE_WINDOW
        with open(os.path.join(BASE_DIR, "ui", "dialogs", "base_dialog.py"), "r", encoding="utf-8") as f:
            self.assertIn('self.protocol("WM_DELETE_WINDOW", self.on_cancel)', f.read())

    def test_m5_security_path_traversal_xxe_and_log_redaction(self):
        """M5: Rechazo de path traversal, XML DTD/ENTITY/oversize y redacción de secretos en URLs."""
        import core.cloud_sync_service as cs
        from core.achievements_service import _redact_url_secrets

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(cs, "get_game_backup_directory", return_value=tmpdir):
                ok, msg = cs.download_cloud_backup(
                    {"name": "Demo"},
                    {"name": "../../evil.zip", "path": "anything"},
                    {"enabled": True, "provider": cs.PROVIDER_LOCAL_FOLDER, "local_cloud_path": tmpdir},
                )
                self.assertFalse(ok)
                self.assertIn("inválido", msg.lower())

        # XXE / DOCTYPE rechazado en WebDAV PROPFIND
        fake_resp = MagicMock()
        fake_resp.read.return_value = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><d:multistatus/>'
        fake_cm = MagicMock()
        fake_cm.__enter__.return_value = fake_resp
        client = cs.WebDAVClient("https://user:supersecret@dav.example.com/dav", "user", "supersecret")
        with patch("urllib.request.urlopen", return_value=fake_cm):
            self.assertEqual(client.list_files("GameFlow"), [])

        # Redacción de secretos
        redacted_ra = _redact_url_secrets("https://retroachievements.org/API/API_GetGameInfoAndUserProgress.php?z=user&y=SECRETKEY123&g=1440")
        self.assertNotIn("SECRETKEY123", redacted_ra)
        self.assertIn("REDACTED", redacted_ra)

        redacted_dav = cs._sanitize_url_for_log("https://jorge:MiClave99@cloud.example.com/dav?token=ABC")
        self.assertNotIn("MiClave99", redacted_dav)
        self.assertNotIn("ABC", redacted_dav)
        self.assertIn("REDACTED", redacted_dav)

    def test_m6_cloud_config_merge_preserves_concurrent_changes_and_cache_lock(self):
        """M6: upload_backup_to_cloud no pierde cambios concurrentes y CoverPicker expone _THUMB_CACHE_LOCK."""
        import core.cloud_sync_service as cs
        import ui.dialogs.cover_picker_dialog as cp_mod

        self.assertTrue(hasattr(cp_mod, "_THUMB_CACHE_LOCK"))

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_file = os.path.join(tmpdir, "cloud_sync.json")
            cloud_dir = os.path.join(tmpdir, "cloud")
            os.makedirs(cloud_dir, exist_ok=True)
            sample_zip = os.path.join(tmpdir, "Game_Save_1.zip")
            with open(sample_zip, "wb") as f:
                f.write(b"PK\x03\x04dummy")

            initial_cfg = {
                "enabled": True,
                "provider": cs.PROVIDER_LOCAL_FOLDER,
                "local_cloud_path": cloud_dir,
                "subfolder_name": "GameFlow_Saves",
                "auto_sync_on_backup": True,
                "synced_files": {},
            }
            updated_disk_cfg = dict(initial_cfg, auto_sync_on_backup=False)
            with patch.object(cs, "CLOUD_SYNC_CONFIG_FILE", cfg_file):
                cs.save_cloud_config(updated_disk_cfg)
                res = cs.upload_backup_to_cloud({"name": "Celeste"}, sample_zip, initial_cfg)
                self.assertTrue(res.get("success"))
                final_cfg = cs.load_cloud_config()
                self.assertFalse(final_cfg.get("auto_sync_on_backup"))
                self.assertIn("Game_Save_1.zip", final_cfg.get("synced_files", {}))

    def test_m7_emulator_cache_platform_shims_and_watcher_storage(self):
        """M7: scan_folder_for_roms consulta emuladores 1 sola vez/sistema; shims y STORAGE_DIR presentes."""
        import core.emulator_service as emu
        from core.platform_layer import _Win32ConShim, _Win32GuiShim, _WinRegShim

        self.assertEqual(_Win32ConShim.SW_SHOWNORMAL, 1)
        self.assertFalse(_Win32GuiShim.IsWindow(123))
        self.assertEqual(_Win32GuiShim.GetWindowRect(123), (0, 0, 1920, 1080))
        self.assertEqual(_Win32GuiShim.GetClassName(123), "")
        _WinRegShim.CloseKey(None)

        with tempfile.TemporaryDirectory() as tmpdir:
            for i in range(5):
                with open(os.path.join(tmpdir, f"game_{i}.gba"), "wb") as f:
                    f.write(b"ROM")
            with patch("core.emulator_service.get_emulator_for_system", return_value=None) as mock_emu:
                roms = emu.scan_folder_for_roms(tmpdir)
            self.assertEqual(len(roms), 5)
            self.assertEqual(mock_emu.call_count, 1)

        with open(os.path.join(BASE_DIR, "gamepad_watcher.pyw"), "r", encoding="utf-8") as f:
            w_src = f.read()
        self.assertIn("os.path.join(STORAGE_DIR, \"watcher.log\")", w_src)
        self.assertIn("os.path.join(STORAGE_DIR, \".launch_timestamp\")", w_src)

    def test_m8_release_workflow_runs_privacy_and_tests(self):
        """M8: .github/workflows/release.yml ejecuta verify_clean_git.py y run_all_tests.py."""
        with open(os.path.join(BASE_DIR, ".github", "workflows", "release.yml"), "r", encoding="utf-8") as f:
            yml = f.read()
        self.assertIn("scripts/verify_clean_git.py", yml)
        self.assertIn("tests/run_all_tests.py", yml)
        self.assertLess(yml.index("tests/run_all_tests.py"), yml.index("python build.py"))


if __name__ == "__main__":
    unittest.main()
