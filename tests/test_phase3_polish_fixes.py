"""
Tests de regresión para la Fase 3 de la Mega Auditoría (Pulido y Deuda Técnica B1–B4).
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from PIL import Image

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


class TestPhase3PolishFixes(unittest.TestCase):
    def test_b1_gameflow_spec_optimized(self):
        """B1: gameflow.spec sin cffi, sin assets duplicado, overlay_hiddenimports y kiosk_service en sentinel."""
        with open(os.path.join(BASE_DIR, "gameflow.spec"), "r", encoding="utf-8") as f:
            spec = f.read()
        compile(spec, "gameflow.spec", "exec")
        self.assertNotIn("'cffi'", spec)
        self.assertNotIn("('assets', 'assets')", spec)
        self.assertIn("overlay_hiddenimports", spec)
        self.assertIn("hiddenimports=overlay_hiddenimports", spec)
        self.assertIn("'core.kiosk_service'", spec)

    def test_b2_selective_jewel_cache_invalidation(self):
        """B2: invalidate_jewel_case_cache(cover_path) borra solo esa carátula conservando las demás."""
        import core.coverflow_engine as eng

        with tempfile.TemporaryDirectory() as tmpdir:
            cov_a = os.path.join(tmpdir, "cover_a.png")
            cov_b = os.path.join(tmpdir, "cover_b.png")
            Image.new("RGBA", (120, 120), (200, 40, 40, 255)).save(cov_a)
            Image.new("RGBA", (120, 120), (40, 200, 40, 255)).save(cov_b)

            j_dir = os.path.join(tmpdir, "jewels")
            with patch.object(eng, "JEWELS_CACHE_DIR", j_dir):
                eng.get_cached_jewel_case(cov_a, "Game A", size=128)
                eng.get_cached_jewel_case(cov_b, "Game B", size=128)
                self.assertEqual(len(os.listdir(j_dir)), 2)

                eng.invalidate_jewel_case_cache(cov_a)
                remaining = os.listdir(j_dir)
                self.assertEqual(len(remaining), 1)
                self.assertTrue(remaining[0].startswith(eng._cover_path_cache_tag(cov_b)))

    def test_b2_steamgriddb_hero_banner_filtered_when_1080p_available(self):
        """B2: Los banners 1920x620 de SteamGridDB se filtran si hay wallpaper 1920x1080 real."""
        import html
        import json
        import core.cover_downloader as cd

        cd._CANDIDATES_CACHE.clear()
        hd_meta = html.escape(json.dumps({
            "murl": "https://example.com/elden_1080.jpg",
            "turl": "https://example.com/elden_t.jpg",
            "t": "Elden Ring 1080p Wallpaper",
            "desc": "wallpaper",
        }), quote=True)
        fake_bing = f'<a class="iusc" m="{hd_meta}" href="/images/search?expw=1920&exph=1080"></a>'.encode("utf-8")

        def _fake_urlopen(req, timeout=2.0):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if "bing.com/images/search" in url:
                resp = MagicMock()
                resp.status = 200
                resp.read.return_value = fake_bing
                resp.__enter__ = lambda s: s
                resp.__exit__ = lambda s, *a: False
                return resp
            raise OSError("offline")

        sgdb_hero = {
            "game_id": 77,
            "matched_name": "Elden Ring",
            "grid_url": None,
            "hero_url": "https://cdn.steamgriddb.com/hero_banner.png",
            "hero_size": (1920, 620),
        }

        with patch("urllib.request.urlopen", side_effect=_fake_urlopen), \
             patch("core.steamgriddb_client.fetch_steamgriddb_best_assets", return_value=sgdb_hero):
            res = cd.search_wallpaper_candidates("Elden Ring", max_results=12)

        urls = [r["poster_url"] for r in res]
        self.assertIn("https://example.com/elden_1080.jpg", urls)
        self.assertNotIn("https://cdn.steamgriddb.com/hero_banner.png", urls)

    def test_b2_hud_blur_cache_checks_object_identity(self):
        """B2: _paste_hud_with_backdrop_blur evita falsos hits si se recicla id(hud_img)."""
        from ui.coverflow_canvas import CoverFlowCanvas

        canvas = CoverFlowCanvas.__new__(CoverFlowCanvas)
        canvas._hud_blur_cache = {}
        canvas._hud_glass_mask_cache = {}

        bg1 = Image.new("RGBA", (200, 100), (30, 40, 50, 255))
        hud_a = Image.new("RGBA", (80, 30), (255, 0, 0, 180))
        CoverFlowCanvas._paste_hud_with_backdrop_blur(canvas, bg1, hud_a, 10, 10, blur_radius=4, cache_sig=("k",))
        self.assertTrue(any(v[0] is hud_a for v in canvas._hud_blur_cache.values()))
        self.assertEqual(canvas._hud_glass_mask_cache[id(hud_a)][0], hud_a)

    def test_b3_sentinel_kiosk_relaunch(self):
        """B3: _maybe_relaunch_launcher_for_kiosk relanza si Kiosco está activo y no hay instancia viva."""
        import core.sentinel_process as sp

        with patch("core.kiosk_service.is_kiosk_shell_active", return_value=True), \
             patch("gamepad_manager.load_gamepad_config", return_value={"close_on_game_launch": True}), \
             patch.object(sp.psutil, "process_iter", return_value=[]), \
             patch("subprocess.Popen") as mock_popen:
            relaunched = sp._maybe_relaunch_launcher_for_kiosk()
            self.assertTrue(relaunched)
            mock_popen.assert_called_once()

        with patch("core.kiosk_service.is_kiosk_shell_active", return_value=False), \
             patch("subprocess.Popen") as mock_popen:
            self.assertFalse(sp._maybe_relaunch_launcher_for_kiosk())
            mock_popen.assert_not_called()

    def test_b4_dead_code_removed_and_texts_updated(self):
        """B4: Funciones muertas eliminadas y textos obsoletos actualizados."""
        import core.coverflow_engine as eng
        import core.launcher as lnch
        from core.library_service import GameLibraryService

        self.assertFalse(hasattr(eng, "render_cover_flow_element"))
        self.assertFalse(hasattr(lnch, "run_game_sentinel"))
        self.assertFalse(hasattr(GameLibraryService, "resolve_missing_covers_async"))

        with open(os.path.join(BASE_DIR, "ui", "dialogs", "gamepad_config_dialog.py"), "r", encoding="utf-8") as f:
            gp_src = f.read()
        self.assertNotIn("Saltar 5 carátulas", gp_src)
        self.assertIn("Cambiar de estantería", gp_src)

        with open(os.path.join(BASE_DIR, "WALKTHROUGH.md"), "r", encoding="utf-8") as f:
            wt = f.read()
        self.assertNotIn("active_game.json", wt)
        self.assertNotIn("game_stats.json", wt)


if __name__ == "__main__":
    unittest.main()
