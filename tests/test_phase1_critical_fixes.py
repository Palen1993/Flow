"""
Tests de regresión para la Fase 1 de la Mega Auditoría (Puntos Críticos C1–C9).
"""

import ast
import inspect
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


class TestPhase1CriticalFixes(unittest.TestCase):
    def test_c1_overlay_import_and_frozen_launch(self):
        """C1: overlay importa setup_customtkinter_theme sin ImportError y soporta sys.frozen."""
        import overlay
        from ui.theme import setup_customtkinter_theme

        self.assertTrue(callable(setup_customtkinter_theme))
        self.assertTrue(callable(overlay.launch_main_launcher))

        with tempfile.TemporaryDirectory() as tmpdir:
            fake_exe = os.path.join(tmpdir, "GameFlow Launcher.exe")
            with open(fake_exe, "wb") as f:
                f.write(b"MZ")

            with patch.object(sys, "frozen", True, create=True), \
                 patch.object(overlay, "BASE_DIR", tmpdir), \
                 patch.dict(sys.modules, {"gamepad_watcher": None}), \
                 patch("subprocess.Popen") as mock_popen:
                overlay.launch_main_launcher()
                mock_popen.assert_called_once()
                args, kwargs = mock_popen.call_args
                self.assertEqual(args[0], [fake_exe])
                self.assertEqual(kwargs.get("cwd"), tmpdir)

    def test_c2_collections_prompt_new_collection_signature(self):
        """C2: _prompt_new_collection no pasa kwargs inválidos (placeholder) a prompt_on_screen_keyboard."""
        from ui.dialogs.collections_dialog import CollectionsFilterDialog
        from ui.dialogs.on_screen_keyboard import prompt_on_screen_keyboard

        sig = inspect.signature(prompt_on_screen_keyboard)
        self.assertNotIn("placeholder", sig.parameters)

        dlg = CollectionsFilterDialog.__new__(CollectionsFilterDialog)
        dlg.parent = None
        dlg.winfo_exists = lambda: False

        captured = {}

        def _fake_prompt(parent, **kwargs):
            sig.bind(parent, **kwargs)
            captured["parent"] = parent
            captured["kwargs"] = kwargs
            return MagicMock()

        with patch("ui.dialogs.collections_dialog.feedback_click"), \
             patch("ui.dialogs.collections_dialog.prompt_on_screen_keyboard", side_effect=_fake_prompt):
            dlg._prompt_new_collection()

        self.assertIs(captured["parent"], dlg)
        self.assertEqual(captured["kwargs"].get("title"), "Nueva Lista Personalizada")
        self.assertTrue(callable(captured["kwargs"].get("on_confirm")))

    def test_c3_sentinel_and_record_game_session_wait_for_backup_and_cloud_sync(self):
        """C3: sentinel_process espera al auto-backup + cloud sync antes de finalizar."""
        import core.sentinel_process as sentinel_mod
        import core.config as config_mod
        import core.save_backup_service as backup_mod
        import core.cloud_sync_service as cloud_mod

        with patch.object(sentinel_mod, "record_game_session", return_value=True) as mock_rec:
            sentinel_mod._record_session_playtime("game.exe", 120.0, game_path="C:\\Games\\game.exe")
            mock_rec.assert_called_once_with(
                "C:\\Games\\game.exe",
                120.0,
                exe_base="game.exe",
                increment_play_count=False,
                wait_for_backup=True,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            saves_dir = os.path.join(tmpdir, "saves")
            backups_dir = os.path.join(tmpdir, "backups")
            cloud_dir = os.path.join(tmpdir, "cloud")
            os.makedirs(saves_dir, exist_ok=True)
            os.makedirs(backups_dir, exist_ok=True)
            os.makedirs(cloud_dir, exist_ok=True)
            with open(os.path.join(saves_dir, "slot0.sav"), "wb") as f:
                f.write(b"save_payload_v1")

            cfg_file = os.path.join(tmpdir, "games.json")
            cloud_cfg_file = os.path.join(tmpdir, "cloud_sync.json")
            exe_path = os.path.join(tmpdir, "hero.exe")

            with patch.object(config_mod, "CONFIG_FILE", cfg_file), \
                 patch.object(backup_mod, "BACKUPS_DIR", backups_dir), \
                 patch.object(cloud_mod, "CLOUD_SYNC_CONFIG_FILE", cloud_cfg_file), \
                 patch.object(backup_mod.time, "sleep"):
                cloud_mod.save_cloud_config({
                    "enabled": True,
                    "provider": cloud_mod.PROVIDER_LOCAL_FOLDER,
                    "local_cloud_path": cloud_dir,
                    "subfolder_name": "GameFlow_Saves",
                    "auto_sync_on_backup": True,
                    "synced_files": {},
                })
                config_mod.save_games_data([{
                    "name": "HeroQuest",
                    "path": exe_path,
                    "save_path": saves_dir,
                    "playtime_minutes": 0,
                }], merge_existing_playtime=False)

                ok = config_mod.record_game_session(
                    exe_path,
                    120.0,
                    exe_base="hero.exe",
                    increment_play_count=False,
                    wait_for_backup=True,
                )
                self.assertTrue(ok)

            zips_local = [f for f in os.listdir(os.path.join(backups_dir, "HeroQuest")) if f.endswith(".zip")]
            zips_cloud = [f for f in os.listdir(os.path.join(cloud_dir, "GameFlow_Saves", "HeroQuest")) if f.endswith(".zip")]
            self.assertEqual(len(zips_local), 1)
            self.assertEqual(len(zips_cloud), 1)

    def test_c4_git_privacy_blocks_backups_and_emulators(self):
        """C4: .gitignore y verify_clean_git.py bloquean backups/ y emulators_config.json."""
        import scripts.verify_clean_git as vcg

        with open(os.path.join(BASE_DIR, ".gitignore"), "r", encoding="utf-8") as f:
            gi_lines = {line.strip() for line in f}
        self.assertIn("backups/", gi_lines)
        self.assertIn("emulators_config.json", gi_lines)

        fake_proc = MagicMock(stdout="backups/HollowKnight/Save_1.zip\nemulators_config.json\n")
        with patch.object(vcg.subprocess, "run", return_value=fake_proc):
            with self.assertRaises(SystemExit) as ctx:
                vcg.main()
            self.assertEqual(ctx.exception.code, 1)

    def test_c5_build_default_gamepad_config_uses_universal_any(self):
        """C5: build.py usa 'selected_controller_id': 'any' coherente con DEFAULT_GAMEPAD_CONFIG."""
        from gamepad_manager import DEFAULT_GAMEPAD_CONFIG

        with open(os.path.join(BASE_DIR, "build.py"), "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn('"selected_controller_id": "any"', src)
        self.assertNotIn('"selected_controller_id": "xinput_all"', src)
        self.assertEqual(DEFAULT_GAMEPAD_CONFIG["selected_controller_id"], "any")

    def test_c7_no_tk_calls_inside_dialog_worker_threads(self):
        """C7: Ningún _worker/_progress en diálogos llama directamente a self.after o self.winfo_exists."""
        target_files = [
            os.path.join(BASE_DIR, "ui", "dialogs", "add_edit_game.py"),
            os.path.join(BASE_DIR, "ui", "dialogs", "achievements_dialog.py"),
            os.path.join(BASE_DIR, "ui", "dialogs", "cloud_sync_dialog.py"),
        ]
        for path in target_files:
            with open(path, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)

            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in ("_worker", "_progress"):
                    # Verificar solo llamadas directas dentro del propio cuerpo de _worker/_progress
                    # (excluyendo funciones anidadas _on_done/_update_ui/_done que sí corren en hilo principal)
                    stack = list(node.body)
                    while stack:
                        cur = stack.pop()
                        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                            continue
                        if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute):
                            if cur.func.attr in ("after", "winfo_exists") and isinstance(cur.func.value, ast.Name) and cur.func.value.id == "self":
                                self.fail(f"{os.path.basename(path)}:{cur.lineno} llama self.{cur.func.attr} dentro de {node.name}")
                        stack.extend(ast.iter_child_nodes(cur))

    def test_c8_mega_audit_exits_nonzero_on_errors(self):
        """C8: mega_audit_test_suite.py llama a sys.exit(1) cuando hay errores."""
        with open(os.path.join(BASE_DIR, "tests", "mega_audit_test_suite.py"), "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn("if errors:", src)
        self.assertIn("sys.exit(1)", src)


if __name__ == "__main__":
    unittest.main()
