import os
import time
import math
import threading
import concurrent.futures
from typing import List, Dict, Tuple, Optional, Any
import tkinter as tk
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

from core.coverflow_engine import (
    create_procedural_album, create_jewel_case, prepare_flat_cover,
    render_cover_flow_from_flat, prevent_transparency_color_collision,
    compose_big_picture_wallpaper_bg, get_cached_jewel_case, invalidate_jewel_case_cache,
    render_vertical_shelf_tilt, prepare_vertical_tilt_bands, render_vertical_shelf_tilt_band,
    scale_alpha_mask, create_empty_shelf_card, finalize_transparent_key_frame
)
from core.cover_resolver import resolve_game_cover
from ui.theme import COLOR_BG_CANVAS, COLOR_TRANS_KEY
from ui.controller_hud import (
    render_controller_hud_strip,
    render_big_picture_top_hud,
    render_launch_button_pill,
    render_filter_capsule,
    clean_pillow_text
)

_GLASS_BLUR_MASK_LUT = [255 if a >= 110 else (int((a - 65) * 5.6) if a > 65 else 0) for a in range(256)]


class CoverFlowCanvas(tk.Canvas):
    """Componente Canvas interactivo para visualización 3D Cover Flow estilo iPod."""
    def __init__(self, parent, on_selection_changed=None, on_launch_requested=None, on_hud_action=None, on_shelf_step=None, **kwargs):
        super().__init__(parent, highlightthickness=0, bg=COLOR_BG_CANVAS, **kwargs)
        self.on_selection_changed = on_selection_changed
        self.on_launch_requested = on_launch_requested
        self.on_hud_action = on_hud_action
        self.on_shelf_step = on_shelf_step
        self.controller_family = "xbox"
        self.hud_hitboxes: List[Tuple[int, int, int, int, str]] = []
        
        self.games: List[Dict[str, Any]] = []
        self.raw_jewels: Dict[str, Image.Image] = {}
        self.raw_wallpapers: Dict[str, Image.Image] = {}
        self.wallpaper_bg_cache: Dict[Tuple[str, int, int, float, float], Image.Image] = {}
        self.flat_covers: Dict[str, Tuple[Image.Image, int, int]] = {}
        self.rendered_cache: Dict[str, Dict[float, Tuple[Image.Image, int]]] = {}
        self._cover_sigs: Dict[str, Tuple[Any, ...]] = {}
        self._wp_sigs: Dict[str, Tuple[Any, ...]] = {}
        self._cache_generation = 0
        self._library_load_id = 0
        self._cache_lock = threading.RLock()
        self._bg_gen_inflight: set = set()

        # Estado del HUD superpuesto sin barras grises en modo Big Picture
        self.ui_title = ""
        self.ui_status = ""
        self.ui_status_color = (148, 163, 184)
        self.ui_battery_text = "🎮 Mando"
        self.ui_battery_color = (100, 116, 139)
        self.ui_launch_disabled = False
        self.ui_filter_label = "Todos"
        self.ui_filter_count = 0
        self._launch_hovered = False
        self._hovered_hud_action: Optional[str] = None
        self._mini_filter_center_box: Optional[Tuple[int, int, int, int]] = None
        self._bottom_overlay_cache: Dict[Tuple[Any, ...], Image.Image] = {}
        self.display_scale = 1.0
        self._current_font_scale = 1.0

        try:
            self._font_title_bp = ImageFont.truetype("segoeuib.ttf", 26)
            self._font_sub_bp = ImageFont.truetype("segoeuib.ttf", 13)
        except Exception:
            self._font_title_bp = ImageFont.load_default()
            self._font_sub_bp = ImageFont.load_default()
        
        self.base_size = 240
        self.rendered_size = 0
        self.rendered_has_refl: Optional[bool] = None
        self.last_w = 0
        self.last_h = 0
        self.bg_cache: Optional[Image.Image] = None
        
        # Animación física suave e independiente de FPS
        self.current_pos = 0.0
        self.target_pos = 0.0
        self.is_animating = False
        self.anim_timer = None
        self._last_anim_time = 0.0

        # Animación vertical de cambio de estantería (carousel transition + stack 3D persistente)
        self.shelf_offset_y = 0.0
        self.shelf_transition_dir = 0
        self.shelf_distance = 300
        self.is_shelf_animating = False
        self._outgoing_covers_layer: Optional[Image.Image] = None
        self._outgoing_alpha_mask: Optional[Image.Image] = None
        self._outgoing_body_crop: Optional[Image.Image] = None
        self._outgoing_body_crop_mid: Optional[Tuple[Image.Image, int, float]] = None
        self._outgoing_body_x: int = 0
        self._outgoing_refl_crop: Optional[Image.Image] = None
        self._outgoing_refl_mask: Optional[Image.Image] = None
        self._outgoing_size: int = 0
        self._outgoing_bg: Optional[Image.Image] = None
        self._incoming_shelf_cache: Optional[Tuple[Tuple[Any, ...], Image.Image, int, Optional[Image.Image], Optional[Image.Image]]] = None
        self._incoming_shelf_mid_override: Optional[Tuple[Image.Image, int, float]] = None
        self._shelf_stack: List[Dict[str, Any]] = []
        self._shelf_stack_idx: int = 0
        self._shelf_selected_indices: Dict[str, int] = {}
        self._last_shelf_dir: int = 1
        self._shelf_strip_cache: Dict[Tuple[Any, ...], Tuple[Image.Image, float, float]] = {}
        self._bg_slot_warp_cache: Dict[Tuple[Any, ...], Tuple[Image.Image, Image.Image, int, int]] = {}
        self._empty_card_cache: Dict[Tuple[str, int, bool], Tuple[Image.Image, int, int]] = {}
        self._static_backdrop_cache: Optional[Tuple[Any, Image.Image]] = None
        self._hud_blur_cache: Dict[Tuple[Any, ...], Tuple[Image.Image, Image.Image]] = {}
        self._hud_glass_mask_cache: Dict[int, Image.Image] = {}
        self._cached_shelf_hitboxes: List[Tuple[int, int, int, int, int]] = []
        self._defer_redraw: bool = False
        self._stack_prewarm_gen: int = 0
        self._outgoing_shelf_id: Optional[str] = None
        self._outgoing_from_sign: int = 0
        self._current_games_shelf_id: Optional[str] = None
        self._warp_executor: Optional[concurrent.futures.ThreadPoolExecutor] = None
        
        # Interacción arrastre (swipe horizontal y vertical)
        self.drag_start_x = 0
        self.drag_start_y = 0
        self.drag_start_pos = 0.0
        self.is_dragging = False
        self.has_dragged = False
        self._drag_axis: Optional[str] = None
        self._v_drag_s: float = 0.0
        self._v_drag_steps_committed: int = 0
        self._suppress_shelf_anim_start: bool = False
        
        # Zonas de clic para detección
        self.hitboxes: List[Tuple[int, int, int, int, int]] = []  # (x1, y1, x2, y2, index)
        self.shelf_hitboxes: List[Tuple[int, int, int, int, int]] = []  # (x1, y1, x2, y2, rel)
        self._empty_card_hitbox: Optional[Tuple[int, int, int, int]] = None
        self.photo_ref = None
        self._photo_w = 0
        self._photo_h = 0
        self.is_transparent_mode = False
        
        self.bind("<Configure>", self._on_resize)
        self.bind("<Button-1>", self._on_mouse_down)
        self.bind("<B1-Motion>", self._on_mouse_drag)
        self.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.bind("<Button-3>", self._on_right_mouse_down)
        self.bind("<B3-Motion>", self._on_right_mouse_drag)
        self.bind("<Shift-MouseWheel>", self._on_shift_mouse_wheel)
        self.bind("<MouseWheel>", self._on_mouse_wheel)
        self.bind("<Double-Button-1>", self._on_double_click)
        self.bind("<Motion>", self._on_mouse_hover)
        self.bind("<Leave>", self._on_mouse_leave)

    def _get_warp_executor(self) -> concurrent.futures.ThreadPoolExecutor:
        if self._warp_executor is None:
            workers = min(10, max(4, os.cpu_count() or 4))
            self._warp_executor = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
        return self._warp_executor

    def destroy(self):
        self._stack_prewarm_gen = getattr(self, "_stack_prewarm_gen", 0) + 1
        ex = getattr(self, "_warp_executor", None)
        if ex is not None:
            self._warp_executor = None
            try:
                ex.shutdown(wait=False)
            except Exception:
                pass
        super().destroy()
        
    def _on_right_mouse_down(self, event):
        top = self.winfo_toplevel()
        self._rdrag_x = event.x_root - top.winfo_x()
        self._rdrag_y = event.y_root - top.winfo_y()

    def _on_right_mouse_drag(self, event):
        top = self.winfo_toplevel()
        if getattr(top, "is_mini_mode", False):
            nx = event.x_root - getattr(self, "_rdrag_x", 0)
            ny = event.y_root - getattr(self, "_rdrag_y", 0)
            top.geometry(f"+{nx}+{ny}")
        
    def _get_key(self, g: Dict[str, Any]) -> str:
        """Genera un identificador único para el juego evitando colisiones de nombres iguales."""
        return g.get("path") or g.get("name", "game")

    def _get_cover_sig(self, g: Dict[str, Any]) -> Tuple[Any, ...]:
        """Calcula una firma única del archivo y metadatos de carátula para detectar cambios en caliente."""
        cover_path = resolve_game_cover(g)
        mtime = 0.0
        fsize = 0
        if cover_path and os.path.isfile(cover_path):
            try:
                st = os.stat(cover_path)
                mtime = st.st_mtime
                fsize = st.st_size
            except Exception:
                pass
        return (cover_path, mtime, fsize, g.get("name", ""))

    def _get_wallpaper_sig(self, g: Dict[str, Any]) -> Tuple[Any, ...]:
        """Calcula una firma única del archivo y parámetros del wallpaper para detectar cambios en caliente."""
        wp_path = g.get("wallpaper") or ""
        mtime = 0.0
        fsize = 0
        if wp_path and os.path.isfile(wp_path):
            try:
                st = os.stat(wp_path)
                mtime = st.st_mtime
                fsize = st.st_size
            except Exception:
                pass
        opacity = g.get("wallpaper_opacity", 0.25)
        blur = g.get("wallpaper_blur", 1.5)
        return (wp_path, mtime, fsize, opacity, blur)

    def _load_wallpaper_for_game(self, g: Dict[str, Any]):
        """Carga en memoria el wallpaper apaisado de un juego (si está configurado y existe)."""
        key = self._get_key(g)
        wp_path = g.get("wallpaper")
        if wp_path and os.path.isfile(wp_path):
            try:
                with Image.open(wp_path) as raw_wp:
                    wp_rgb = raw_wp.convert("RGB")
                    # Mantener resolución nativa Full HD / 2K para máxima nitidez (limitar solo si excede 2560px)
                    if wp_rgb.width > 2560:
                        ratio = 2560.0 / float(wp_rgb.width)
                        wp_rgb = wp_rgb.resize((2560, max(1, int(wp_rgb.height * ratio))), Image.Resampling.BILINEAR)
                    self.raw_wallpapers[key] = wp_rgb
            except Exception:
                self.raw_wallpapers.pop(key, None)
        else:
            self.raw_wallpapers.pop(key, None)

    def _get_or_create_jewel_case(self, g: Dict[str, Any]) -> Image.Image:
        """Obtiene el jewel case desde la caché persistente en disco (.cache/jewels)."""
        cover_path = resolve_game_cover(g)
        return get_cached_jewel_case(cover_path, name=g.get("name", ""), size=512)

    def update_game_wallpaper(self, g: Dict[str, Any]):
        """Actualiza en caliente el wallpaper de un juego y refresca el escenario Big Picture."""
        if not g:
            return
        key = self._get_key(g)
        self.raw_wallpapers.pop(key, None)
        self._load_wallpaper_for_game(g)
        self._wp_sigs[key] = self._get_wallpaper_sig(g)
        # Invalidar caché de fondos para este juego
        to_remove = [k for k in self.wallpaper_bg_cache.keys() if k[0] == key]
        for k in to_remove:
            self.wallpaper_bg_cache.pop(k, None)
        self.redraw()

    def update_game_cover(self, g: Dict[str, Any]):
        """Actualiza la carátula de un único juego sin reconstruir toda la biblioteca (0 ms lag)."""
        if not g:
            return
        key = self._get_key(g)
        cov_path = g.get("cover")
        if cov_path:
            invalidate_jewel_case_cache(cov_path)
        with self._cache_lock:
            self.raw_jewels.pop(key, None)
            self.flat_covers.pop(key, None)
            self.rendered_cache.pop(key, None)
            self._cover_sigs[key] = self._get_cover_sig(g)

            jewel = self._get_or_create_jewel_case(g)
            self.raw_jewels[key] = jewel

            has_refl = self._use_reflection()
            size = self.base_size
            flat_cover, sz, tot_h = prepare_flat_cover(jewel, size, has_reflection=has_refl)
            self.flat_covers[key] = (flat_cover, sz, tot_h)

            w_left, w_lw, _ = render_cover_flow_from_flat(flat_cover, size, -1.0, has_reflection=has_refl)
            w_right, w_rw, _ = render_cover_flow_from_flat(flat_cover, size, 1.0, has_reflection=has_refl)
            self.rendered_cache[key] = {
                -1.0: (w_left, w_lw),
                0.0: (flat_cover, sz),
                1.0: (w_right, w_rw)
            }
            self._incoming_shelf_cache = None
            self._incoming_shelf_mid_override = None
            self._shelf_strip_cache.clear()
            self._bg_slot_warp_cache.clear()
            self._static_backdrop_cache = None
        self.redraw()

    def _clear_outgoing_shelf(self):
        """Libera las capas temporales de transición vertical entre estanterías."""
        self._outgoing_covers_layer = None
        self._outgoing_alpha_mask = None
        self._outgoing_body_crop = None
        self._outgoing_body_crop_mid = None
        self._outgoing_body_x = 0
        self._outgoing_refl_crop = None
        self._outgoing_refl_mask = None
        self._outgoing_size = 0
        self._outgoing_bg = None
        self._outgoing_shelf_id = None
        self._outgoing_from_sign = 0
        self._incoming_shelf_cache = None
        self._incoming_shelf_mid_override = None

    def _is_vertical_stack_active(self) -> bool:
        """Indica si hay múltiples carruseles visibles en pila 3D vertical (Big Picture y Modo Mini)."""
        return len(getattr(self, "_shelf_stack", [])) >= 2

    def _use_reflection(self) -> bool:
        """Usa reflejo en suelo solo en modo single-shelf (en pila 3D los carruseles inferiores van debajo)."""
        return (
            not getattr(self, "is_transparent_mode", False)
            and not self._is_vertical_stack_active()
        )

    def _get_empty_shelf_flat_card(self, shelf_label: str, size: int, has_reflection: bool = False) -> Tuple[Image.Image, int, int]:
        """Obtiene y cachea la carátula placeholder para un carrusel vacío."""
        lbl = (shelf_label or "Todos").strip()
        sz = max(64, int(size))
        has_refl = bool(has_reflection)
        key = (lbl, sz, has_refl)
        cached = self._empty_card_cache.get(key)
        if cached is not None:
            return cached
        card = create_empty_shelf_card(shelf_label=lbl, size=sz)
        entry = prepare_flat_cover(card, sz, has_reflection=has_refl)
        if len(self._empty_card_cache) >= 32:
            self._empty_card_cache.clear()
        self._empty_card_cache[key] = entry
        return entry

    def set_shelves_context(
        self,
        shelves: List[Dict[str, Any]],
        current_idx: int,
        selected_indices: Optional[Dict[str, int]] = None,
    ):
        """Registra la lista completa de estanterías activas y sus índices recordados para el carrusel 3D vertical."""
        prev_active = self._is_vertical_stack_active()
        self._shelf_stack = list(shelves or [])
        n_shelves = len(self._shelf_stack)
        if n_shelves > 0:
            self._shelf_stack_idx = max(0, min(n_shelves - 1, int(current_idx)))
        else:
            self._shelf_stack_idx = 0
        self._shelf_selected_indices = dict(selected_indices or {})
        self._static_backdrop_cache = None

        now_active = self._is_vertical_stack_active()
        if prev_active != now_active:
            self._shelf_strip_cache.clear()
            w = self.winfo_width()
            h = self.winfo_height()
            if w >= 60 and h >= 60:
                if getattr(self, "is_transparent_mode", False):
                    h_ratio = 0.54 if now_active else 0.72
                    w_ratio = 0.38 if now_active else 0.42
                    min_sz = 160 if now_active else 180
                    self.base_size = max(min_sz, min(int(h * h_ratio), int(w * w_ratio)))
                else:
                    max_by_w = int(w * 0.36)
                    h_ratio = 0.42 if now_active else 0.44
                    self.base_size = max(180, min(int(h * h_ratio), max_by_w))

        self._prewarm_neighbor_shelves_async()

    def _get_visible_neighbor_offsets(self) -> List[int]:
        """Devuelve los desplazamientos relativos visibles (sin duplicar la misma estantería arriba y abajo)."""
        n_shelves = len(getattr(self, "_shelf_stack", []))
        if n_shelves <= 1:
            return []
        if n_shelves == 2:
            return [-1] if self._shelf_stack_idx == 1 else [1]
        if n_shelves in (3, 4):
            return [-1, 1]
        return [-2, -1, 1, 2]

    def _get_shelf_center_idx(self, shelf: Dict[str, Any]) -> int:
        games = shelf.get("games") or []
        if not games:
            return 0
        sid = shelf.get("id", "")
        idx = int(self._shelf_selected_indices.get(sid, 0) or 0)
        return max(0, min(len(games) - 1, idx))

    def _get_shelf_strip_sig(
        self,
        shelf_id: str,
        shelf_games: List[Dict[str, Any]],
        target_idx: int,
        w: int,
        full_size: int,
        shelf_name: str = "",
    ) -> Tuple[Any, ...]:
        n = len(shelf_games)
        if n == 0:
            return (shelf_id, shelf_name, "EMPTY", w, full_size)
        center_idx = max(0, min(n - 1, target_idx))
        start_i = max(0, center_idx - 4)
        end_i = min(n, center_idx + 5)
        cov_keys = tuple(
            (self._get_key(shelf_games[i]), shelf_games[i].get("cover", ""))
            for i in range(start_i, end_i)
        )
        return (shelf_id, center_idx, w, full_size, cov_keys)

    def _get_bg_shelf_strip(
        self,
        shelf: Dict[str, Any],
        target_idx: int,
        w: int,
        full_size: int,
        allow_disk: bool = False,
        cancel_check: Any = None,
    ) -> Optional[Tuple[Image.Image, float, float]]:
        """
        Compone y cachea una tira horizontal a resolución completa (1.0x HD) para evitar saltos de definición.
        Si allow_disk=False (hilo UI), jamás bloquea leyendo disco; devuelve None hasta que el hilo de precarga termine.
        """
        shelf_games = shelf.get("games") or []
        n = len(shelf_games)
        if w < 50 or full_size < 40:
            return None

        shelf_id = str(shelf.get("id", ""))
        shelf_name = str(shelf.get("name", "") or "Todos")
        center_idx = max(0, min(n - 1, int(target_idx))) if n > 0 else 0
        strip_sig = self._get_shelf_strip_sig(shelf_id, shelf_games, center_idx, w, full_size, shelf_name=shelf_name)
        cached = self._shelf_strip_cache.get(strip_sig)
        if cached is not None:
            return cached

        STRIP_SCALE = 1.0
        strip_sz = max(64, int(full_size))
        if n == 0:
            card_img, _, _ = self._get_empty_shelf_flat_card(shelf_name, strip_sz, has_reflection=False)
            entry = (card_img, strip_sz / 2.0, STRIP_SCALE)
            with self._cache_lock:
                if len(self._shelf_strip_cache) >= 28:
                    for old_k in list(self._shelf_strip_cache.keys())[:8]:
                        self._shelf_strip_cache.pop(old_k, None)
                self._shelf_strip_cache[strip_sig] = entry
            return entry

        strip_w = max(80, int(w))
        cx = strip_w // 2
        center_spacing = int(strip_sz * 0.82)
        stack_spacing = int(strip_sz * 0.22)

        start_left = max(0, center_idx - 4)
        end_right = min(n - 1, center_idx + 4)

        ordered_indices: List[int] = []
        for i in range(start_left, center_idx):
            ordered_indices.append(i)
        for i in range(end_right, center_idx, -1):
            ordered_indices.append(i)
        ordered_indices.append(center_idx)

        can_reuse_flat = (
            getattr(self, "rendered_size", 0) == strip_sz
            and not getattr(self, "rendered_has_refl", False)
        )
        jewels_by_idx: Dict[int, Image.Image] = {}
        reused_covers: Dict[int, Tuple[Image.Image, int]] = {}
        for i in ordered_indices:
            if cancel_check is not None and cancel_check():
                return None
            g = shelf_games[i]
            key = self._get_key(g)
            d = float(i - center_idx)
            af = 0.0 if abs(d) < 0.02 else max(-1.0, min(1.0, d))
            if can_reuse_flat:
                with self._cache_lock:
                    gc = self.rendered_cache.get(key)
                    cached_cov = gc.get(af) if gc else None
                if cached_cov is not None:
                    reused_covers[i] = cached_cov
                    continue

            jewel = self.raw_jewels.get(key)
            if jewel is None:
                if not allow_disk:
                    return None
                jewel = self._get_or_create_jewel_case(g)
                if jewel is not None:
                    with self._cache_lock:
                        self.raw_jewels[key] = jewel
                        self._cover_sigs[key] = self._get_cover_sig(g)
            if jewel is not None:
                jewels_by_idx[i] = jewel

        if center_idx not in jewels_by_idx and center_idx not in reused_covers:
            return None

        layer = Image.new("RGBA", (strip_w, strip_sz), (0, 0, 0, 0))
        for i in ordered_indices:
            if cancel_check is not None and cancel_check():
                return None
            d = float(i - center_idx)
            cached_cov = reused_covers.get(i)
            if cached_cov is not None:
                w_img, w_w = cached_cov
            else:
                jewel = jewels_by_idx.get(i)
                if jewel is None:
                    continue
                g = shelf_games[i]
                key = self._get_key(g)
                flat_img = None
                if can_reuse_flat:
                    with self._cache_lock:
                        fd = self.flat_covers.get(key)
                        if fd is not None and fd[1] == strip_sz:
                            flat_img = fd[0]
                if flat_img is None:
                    flat_img, _, _ = prepare_flat_cover(jewel, strip_sz, has_reflection=False)
                    if can_reuse_flat and len(self.flat_covers) < 40:
                        with self._cache_lock:
                            if key not in self.flat_covers:
                                self.flat_covers[key] = (flat_img, strip_sz, strip_sz)
                if abs(d) < 0.02:
                    w_img = flat_img
                    w_w = strip_sz
                    if can_reuse_flat and len(self.rendered_cache) < 36:
                        with self._cache_lock:
                            gc = self.rendered_cache.setdefault(key, {})
                            if 0.0 not in gc:
                                gc[0.0] = (flat_img, strip_sz)
                else:
                    af = max(-1.0, min(1.0, d))
                    w_img, w_w, _ = render_cover_flow_from_flat(flat_img, strip_sz, af, has_reflection=False)
                    if can_reuse_flat and len(self.rendered_cache) < 36:
                        with self._cache_lock:
                            gc = self.rendered_cache.setdefault(key, {})
                            if af not in gc:
                                gc[af] = (w_img, w_w)

            if abs(d) < 0.02:
                pos_x = int(cx - w_w // 2)
            elif d <= -1.0:
                pos_x = int(cx - center_spacing + (d + 1.0) * stack_spacing - w_w // 2)
            else:
                pos_x = int(cx + center_spacing + (d - 1.0) * stack_spacing - w_w // 2)
            if pos_x + w_w < -20 or pos_x > strip_w + 20:
                continue
            layer.paste(w_img, (pos_x, 0), w_img)

        bbox = layer.getbbox()
        if not bbox:
            return None
        bx1, _, bx2, _ = bbox
        body_crop = layer.crop((bx1, 0, bx2, strip_sz))
        cx_in_strip = (strip_w / 2.0) - float(bx1)
        entry = (body_crop, cx_in_strip, STRIP_SCALE)

        with self._cache_lock:
            if len(self._shelf_strip_cache) >= 28:
                for old_k in list(self._shelf_strip_cache.keys())[:8]:
                    self._shelf_strip_cache.pop(old_k, None)
            self._shelf_strip_cache[strip_sig] = entry
        return entry

    def _wait_if_animating(self, check_fn=None) -> bool:
        """Cede CPU/GIL en silencio mientras la UI anima para mantener máxima fluidez sin tirones."""
        waited = 0
        while (getattr(self, "is_animating", False) or getattr(self, "is_shelf_animating", False)) and waited < 30:
            if check_fn is not None and not check_fn():
                return False
            time.sleep(0.04)
            waited += 1
        return check_fn() if check_fn is not None else True

    def _prewarm_neighbor_shelves_async(self):
        """Precarga en segundo plano las estanterías adyacentes (-3..+3) sin bloquear el hilo UI."""
        if not self._is_vertical_stack_active():
            return
        self._stack_prewarm_gen = getattr(self, "_stack_prewarm_gen", 0) + 1
        gen = self._stack_prewarm_gen
        shelves = list(self._shelf_stack)
        cur_idx = self._shelf_stack_idx
        n_shelves = len(shelves)
        if n_shelves <= 1:
            return

        w = self.winfo_width()
        if w < 60:
            w = getattr(self, "last_w", 0) or 1280
        full_size = max(120, self.base_size)

        seen_idxs = {cur_idx}
        targets: List[Tuple[Dict[str, Any], int]] = []
        for rel in (-1, 1, -2, 2, -3, 3):
            s_idx = (cur_idx + rel) % n_shelves
            if s_idx in seen_idxs:
                continue
            seen_idxs.add(s_idx)
            sh = shelves[s_idx]
            targets.append((sh, self._get_shelf_center_idx(sh)))

        if not targets:
            return

        def _worker():
            time.sleep(0.05)
            if self._stack_prewarm_gen != gen:
                return
            built_any = False
            for idx_t, (sh, t_idx) in enumerate(targets):
                if idx_t >= 2:
                    if not self._wait_if_animating(lambda: self._stack_prewarm_gen == gen):
                        return
                elif self._stack_prewarm_gen != gen:
                    return
                sh_games = sh.get("games") or []
                sig = self._get_shelf_strip_sig(
                    str(sh.get("id", "")),
                    sh_games,
                    t_idx,
                    w,
                    full_size,
                    shelf_name=str(sh.get("name", "") or "Todos"),
                )
                if sig in self._shelf_strip_cache:
                    continue
                res = self._get_bg_shelf_strip(
                    sh,
                    t_idx,
                    w,
                    full_size,
                    allow_disk=True,
                    cancel_check=lambda: self._stack_prewarm_gen != gen,
                )
                if res is not None:
                    built_any = True
            if built_any and self._stack_prewarm_gen == gen and not getattr(self, "is_animating", False):
                self._static_backdrop_cache = None
                q = getattr(self.master, "_action_queue", None)
                if q is not None:
                    q.put(("callable", self.redraw))

        threading.Thread(target=_worker, daemon=True).start()

    @staticmethod
    def _composite_rgba(
        dst: Image.Image,
        src: Image.Image,
        x: int,
        y: int,
        mask: Optional[Image.Image] = None,
    ):
        """Pega src sobre dst usando alpha_composite recortado cuando dst es RGBA, evitando halos en Modo Mini."""
        if dst.mode != "RGBA":
            dst.paste(src, (x, y), mask if mask is not None else src)
            return
        dx0 = max(0, x)
        dy0 = max(0, y)
        dx1 = min(dst.width, x + src.width)
        dy1 = min(dst.height, y + src.height)
        if dx1 <= dx0 or dy1 <= dy0:
            return
        sx0 = dx0 - x
        sy0 = dy0 - y
        sx1 = sx0 + (dx1 - dx0)
        sy1 = sy0 + (dy1 - dy0)
        is_full = (sx0 == 0 and sy0 == 0 and sx1 == src.width and sy1 == src.height)
        patch = src if is_full else src.crop((sx0, sy0, sx1, sy1))
        if mask is not None:
            m_patch = mask if is_full else mask.crop((sx0, sy0, sx1, sy1))
            if patch is src:
                patch = src.copy()
            elif patch.mode != "RGBA":
                patch = patch.convert("RGBA")
            patch.putalpha(m_patch)
        elif patch.mode != "RGBA":
            patch = patch.convert("RGBA")
        dst.alpha_composite(patch, (dx0, dy0))

    def _eval_stack_slot_params(self, s: float, full_size: int, max_s: float = 2.85) -> Tuple[float, float, int, float, float, float]:
        """
        Calcula parámetros 3D continuos para una estantería en la posición relativa s:
          s = 0.0 -> primer plano nítido y plano
          s < 0   -> carruseles superiores retrocediendo por detrás
          s > 0   -> carruseles inferiores retrocediendo por detrás
        Retorna: (scale_d, tilt, tilt_dir, alpha, bright, peek_px).
        """
        abs_s = abs(float(s))
        tilt_dir = -1 if s < 0.0 else 1

        if abs_s <= 0.012:
            return 1.0, 0.0, tilt_dir, 1.0, 1.0, 0.0

        scale_d = max(0.48, 1.0 - 0.16 * abs_s + 0.01 * (abs_s * abs_s))
        tilt = min(0.92, 0.50 * (abs_s ** 0.58))
        bright = max(0.36, 1.0 - 0.20 * abs_s + 0.015 * (abs_s * abs_s))

        # Curva cúbica C¹ progresiva hasta max_s para que los carruseles se desvanezcan suavemente sin cortes
        span = max(0.5, float(max_s) - 0.15)
        t_fade = max(0.0, min(1.0, (abs_s - 0.15) / span))
        smooth_t = t_fade * t_fade * (3.0 - 2.0 * t_fade)
        alpha = max(0.0, 1.0 - smooth_t)

        abs_pos = min(2.8, abs_s)
        if getattr(self, "is_transparent_mode", False):
            peek_px = float(full_size) * (0.31 * abs_pos - 0.055 * (abs_pos * abs_pos))
        else:
            peek_px = float(full_size) * (0.345 * abs_pos - 0.055 * (abs_pos * abs_pos))
        return scale_d, tilt, tilt_dir, alpha, bright, peek_px

    def _draw_stack_shelf_slot(
        self,
        bg: Image.Image,
        shelf: Dict[str, Any],
        target_idx: int,
        s: float,
        w: int,
        h: int,
        floor_y: int,
        full_size: int,
        full_body_override: Optional[Tuple[Image.Image, int]] = None,
        full_body_mid_override: Optional[Tuple[Image.Image, int, float]] = None,
        is_resting: bool = False,
        extra_alpha: float = 1.0,
        max_s: float = 2.85,
        precomputed_warp: Optional[Tuple[Any, int, int, float, int]] = None,
    ) -> Optional[Tuple[int, int, int, int]]:
        """Renderiza una estantería en el slot continuo s de la pila 3D vertical manteniendo resolución HD (BILINEAR)."""
        scale_d, tilt, tilt_dir, alpha, bright, peek_px = self._eval_stack_slot_params(s, full_size, max_s=max_s)
        alpha *= max(0.0, min(1.0, float(extra_alpha)))
        min_alpha = 0.05 if is_resting else 0.12
        if alpha <= min_alpha:
            return None

        use_fast_alpha = not is_resting
        if precomputed_warp is not None:
            bands_list, out_w, th, cx_in_strip, src_w = precomputed_warp
            cx_out = cx_in_strip * (float(out_w) / float(max(1, src_w)))
            x_draw = int(round((w / 2.0) - cx_out))
            if tilt_dir < 0:
                y_draw = (floor_y - full_size) - int(round(peek_px))
            else:
                y_bot = floor_y + int(round(peek_px))
                y_draw = y_bot - th
            for y0_band, warped_band in bands_list:
                self._composite_rgba(bg, warped_band, x_draw, y_draw + y0_band, None)
            return (x_draw, y_draw, out_w, th)

        shelf_id = str(shelf.get("id", ""))
        shelf_name = str(shelf.get("name", "") or "Todos")
        is_trans = bool(getattr(self, "is_transparent_mode", False))
        abs_s = abs(s)
        warp_key = None
        if is_resting and abs_s >= 0.02 and full_body_override is None:
            shelf_games = shelf.get("games") or []
            strip_sig = self._get_shelf_strip_sig(shelf_id, shelf_games, target_idx, w, full_size, shelf_name=shelf_name)
            warp_key = (strip_sig, round(s, 3), w, h, full_size, is_trans, round(max_s, 2))
            cached_warp = self._bg_slot_warp_cache.get(warp_key)
            if cached_warp is not None:
                warped, mask, x_draw, y_draw = cached_warp
                self._composite_rgba(bg, warped, x_draw, y_draw, mask)
                return (x_draw, y_draw, warped.width, warped.height)

        if full_body_override is not None:
            src_strip, bx1_full = full_body_override
            if src_strip is None:
                return None
            cx_in_strip = (w / 2.0) - float(bx1_full)
            strip_scale = 1.0
        elif full_body_mid_override is not None:
            src_strip, bx1_full, strip_scale = full_body_mid_override
            cx_in_strip = ((w / 2.0) - float(bx1_full)) * strip_scale
        else:
            strip_res = self._get_bg_shelf_strip(shelf, target_idx, w, full_size, allow_disk=False)
            if strip_res is None:
                return None
            src_strip, cx_in_strip, strip_scale = strip_res

        rel_scale = scale_d / max(0.1, strip_scale)

        warped, mask, th = render_vertical_shelf_tilt(
            src_strip,
            tilt=tilt,
            tilt_dir=tilt_dir,
            center_x_in_crop=cx_in_strip,
            alpha_scale=alpha,
            brightness_scale=bright,
            max_angle_rad=1.15,
            resample=Image.Resampling.BILINEAR,
            transparent_key_safe=is_trans,
            out_scale=rel_scale,
            fast_alpha=use_fast_alpha,
        )

        cx_out = cx_in_strip * (float(warped.width) / float(max(1, src_strip.width)))
        x_draw = int(round((w / 2.0) - cx_out))
        if tilt_dir < 0:
            y_draw = (floor_y - full_size) - int(round(peek_px))
        else:
            y_bot = floor_y + int(round(peek_px))
            y_draw = y_bot - th

        if warp_key is not None:
            if len(self._bg_slot_warp_cache) >= 64:
                for old_wk in list(self._bg_slot_warp_cache.keys())[:16]:
                    self._bg_slot_warp_cache.pop(old_wk, None)
            self._bg_slot_warp_cache[warp_key] = (warped, mask, x_draw, y_draw)

        self._composite_rgba(bg, warped, x_draw, y_draw, None if use_fast_alpha else mask)
        return (x_draw, y_draw, warped.width, th)

    def _iter_visible_cover_slots(self, w: int, size: int):
        """Genera (idx, pos_x, w_img, w_w) de las carátulas visibles en orden de pintado (izq, der, centro)."""
        n = len(self.games)
        if n == 0:
            return
        p = self.current_pos
        cx = w // 2
        center_int = int(round(p))
        center_spacing = int(size * 0.82)
        stack_spacing = int(size * 0.22)

        # 1. Pila Izquierda (culling a las 4 más cercanas visibles)
        start_left = max(0, center_int - 4)
        for i in range(start_left, center_int):
            if i >= n:
                continue
            d = i - p
            w_img, w_w = self.get_rendered_cover(self._get_key(self.games[i]), max(-1.0, d))
            if not w_img:
                continue
            if d <= -1.0:
                pos_x = int(cx - center_spacing + (d + 1.0) * stack_spacing - w_w // 2)
            else:
                pos_x = int(cx + d * center_spacing - w_w // 2)
            if pos_x + w_w < -20 or pos_x > w + 20:
                continue
            yield (i, pos_x, w_img, w_w)

        # 2. Pila Derecha (culling a las 4 más cercanas visibles)
        end_right = min(n - 1, center_int + 4)
        for i in range(end_right, center_int, -1):
            if i < 0:
                continue
            d = i - p
            w_img, w_w = self.get_rendered_cover(self._get_key(self.games[i]), min(1.0, d))
            if not w_img:
                continue
            if d >= 1.0:
                pos_x = int(cx + center_spacing + (d - 1.0) * stack_spacing - w_w // 2)
            else:
                pos_x = int(cx + d * center_spacing - w_w // 2)
            if pos_x + w_w < -20 or pos_x > w + 20:
                continue
            yield (i, pos_x, w_img, w_w)

        # 3. Carátula Central
        if 0 <= center_int < n:
            d = center_int - p
            c_img, cw = self.get_rendered_cover(self._get_key(self.games[center_int]), d)
            if c_img:
                pos_x = int(cx + d * center_spacing - cw // 2)
                yield (center_int, pos_x, c_img, cw)

    def _compose_shelf_layer(self, w: int, tot_h: int) -> Image.Image:
        """Compone las carátulas visibles del carrusel actual en una capa RGBA única (o placeholder si está vacía)."""
        layer = Image.new("RGBA", (w, tot_h), (0, 0, 0, 0))
        size = self.base_size
        if not self.games:
            has_refl = tot_h > size + 6
            lbl = getattr(self, "ui_filter_label", "Todos")
            card, _, _ = self._get_empty_shelf_flat_card(lbl, size, has_reflection=has_refl)
            px = (w - card.width) // 2
            layer.paste(card, (px, 0), card)
            return layer
        for _, pos_x, w_img, _ in self._iter_visible_cover_slots(w, size):
            layer.paste(w_img, (pos_x, 0), w_img)
        return layer

    def _extract_shelf_crops(self, layer: Image.Image, w: int, size: int) -> Tuple[Optional[Image.Image], int, Optional[Image.Image], Optional[Image.Image]]:
        """Separa y recorta al bounding box el cuerpo de carátulas (0..size) y su reflejo inferior."""
        if not layer or layer.width <= 0 or layer.height <= 0:
            return None, 0, None, None
        body_h = min(size, layer.height)
        body_strip = layer.crop((0, 0, w, body_h))
        bbox = body_strip.getbbox()
        if not bbox:
            return None, 0, None, None
        bx1, _, bx2, _ = bbox
        body_crop = body_strip.crop((bx1, 0, bx2, body_h))

        refl_crop = None
        refl_mask = None
        if layer.height > body_h and not getattr(self, "is_transparent_mode", False):
            refl_strip = layer.crop((bx1, body_h, bx2, layer.height))
            rbbox = refl_strip.getbbox()
            if rbbox and rbbox[3] > 0:
                refl_crop = refl_strip.crop((0, 0, bx2 - bx1, rbbox[3]))
                refl_mask = refl_crop.getchannel("A")
        return body_crop, bx1, refl_crop, refl_mask

    def _extract_body_crop_fast(self, w: int, size: int) -> Tuple[Optional[Image.Image], int]:
        """Construye la tira RGBA del carrusel recortada directamente a sus carátulas visibles (sin getbbox)."""
        if not self.games:
            lbl = getattr(self, "ui_filter_label", "Todos")
            card, _, _ = self._get_empty_shelf_flat_card(lbl, size, has_reflection=False)
            return card, (w - card.width) // 2
        slots = list(self._iter_visible_cover_slots(w, size))
        if not slots:
            return None, 0
        bx1 = max(0, min(px for _, px, _, _ in slots))
        bx2 = min(w, max(px + ww for _, px, _, ww in slots))
        if bx2 <= bx1:
            return None, 0
        crop = Image.new("RGBA", (bx2 - bx1, size), (0, 0, 0, 0))
        for _, px, w_img, _ in slots:
            crop.paste(w_img, (px - bx1, 0), w_img)
        return crop, bx1

    @staticmethod
    def _build_mid_strip_override(body_crop: Optional[Image.Image], bx1: int, mid_scale: float = 0.62) -> Optional[Tuple[Image.Image, int, float]]:
        """Pre-escala una tira de carrusel a resolución intermedia (~62%) para acelerar la transición 3D vertical."""
        if body_crop is None or body_crop.width < 16 or body_crop.height < 16:
            return None
        mw = max(8, int(round(body_crop.width * mid_scale)))
        mh = max(8, int(round(body_crop.height * mid_scale)))
        return (body_crop.resize((mw, mh), Image.Resampling.BILINEAR), bx1, mid_scale)

    def _lookup_cached_shelf_mid_override(
        self,
        shelf_id: str,
        shelf_games: List[Dict[str, Any]],
        target_idx: int,
        w: int,
        full_size: int,
        shelf_name: str = "Todos",
    ) -> Optional[Tuple[Image.Image, int, float]]:
        """Reutiliza una tira ya generada en _shelf_strip_cache sin recomponer ni redimensionar."""
        strip_sig = self._get_shelf_strip_sig(
            shelf_id, shelf_games, target_idx, w, full_size, shelf_name=shelf_name
        )
        cached = self._shelf_strip_cache.get(strip_sig)
        if cached is None:
            return None
        strip_img, cx_in_strip, strip_scale = cached
        bx1_eq = int(round((w / 2.0) - (cx_in_strip / max(0.05, float(strip_scale)))))
        return (strip_img, bx1_eq, float(strip_scale))

    def _cache_hd_strip_from_crop(
        self,
        shelf_id: str,
        shelf_games: List[Dict[str, Any]],
        target_idx: int,
        w: int,
        size: int,
        body_crop: Optional[Image.Image],
        bx1: int,
        shelf_name: str = "Todos",
    ):
        """Almacena en _shelf_strip_cache una tira 1.0x HD recién compuesta para reutilizarla al vuelo."""
        if body_crop is None or not shelf_games or w < 50 or size < 40:
            return
        strip_sig = self._get_shelf_strip_sig(
            shelf_id, shelf_games, target_idx, w, size, shelf_name=shelf_name
        )
        cx_in_strip = (float(w) / 2.0) - float(bx1)
        entry = (body_crop, cx_in_strip, 1.0)
        with self._cache_lock:
            if strip_sig not in self._shelf_strip_cache:
                if len(self._shelf_strip_cache) >= 28:
                    for old_k in list(self._shelf_strip_cache.keys())[:8]:
                        self._shelf_strip_cache.pop(old_k, None)
                self._shelf_strip_cache[strip_sig] = entry

    def _capture_outgoing_shelf(self):
        """Captura las carátulas de la estantería saliente en una capa RGBA para transición 3D fluida."""
        if not self.games and not getattr(self, "_has_rendered_shelf_once", False):
            self._clear_outgoing_shelf()
            return
        self._outgoing_shelf_id = getattr(self, "_current_games_shelf_id", None)

        w = self.winfo_width()
        if w < 50:
            w = getattr(self, "last_w", 0)
        if w < 50:
            w = 1280

        h = self.winfo_height()
        if h < 50:
            h = getattr(self, "last_h", 0)
        if h < 50:
            h = 720

        size = self.base_size
        has_refl = self._use_reflection()
        if not has_refl and self._is_vertical_stack_active():
            cached_mid = None
            out_sid = str(getattr(self, "_outgoing_shelf_id", "") or "")
            out_sh = next(
                (sh for sh in self._shelf_stack if str(sh.get("id", "")) == out_sid),
                None,
            )
            out_name = str(out_sh.get("name", "") or "Todos") if out_sh is not None else "Todos"
            aligned_int = abs(self.current_pos - round(self.current_pos)) <= 0.01
            if aligned_int and out_sh is not None:
                cached_mid = self._lookup_cached_shelf_mid_override(
                    out_sid,
                    self.games,
                    int(round(self.current_pos)),
                    w,
                    size,
                    shelf_name=out_name,
                )
            self._outgoing_covers_layer = None
            self._outgoing_alpha_mask = None
            self._outgoing_refl_crop = None
            self._outgoing_refl_mask = None
            self._outgoing_size = size
            self._outgoing_body_crop_mid = None
            if cached_mid is not None:
                self._outgoing_body_crop = cached_mid[0]
                self._outgoing_body_x = cached_mid[1]
            else:
                body_crop, bx1 = self._extract_body_crop_fast(w, size)
                self._outgoing_body_crop = body_crop
                self._outgoing_body_x = bx1
                if aligned_int and out_sh is not None:
                    self._cache_hd_strip_from_crop(
                        out_sid, self.games, int(round(self.current_pos)), w, size, body_crop, bx1, shelf_name=out_name
                    )
        else:
            tot_h = (int(size * 1.6) + 20) if has_refl else (size + 4)
            layer = self._compose_shelf_layer(w, tot_h)
            self._outgoing_covers_layer = layer
            try:
                self._outgoing_alpha_mask = layer.split()[3]
            except Exception:
                self._outgoing_alpha_mask = None

            body_crop, bx1, refl_crop, refl_mask = self._extract_shelf_crops(layer, w, size)
            self._outgoing_body_crop = body_crop
            self._outgoing_body_crop_mid = None
            self._outgoing_body_x = bx1
            self._outgoing_refl_crop = refl_crop
            self._outgoing_refl_mask = refl_mask
            self._outgoing_size = size

        if not getattr(self, "is_transparent_mode", False):
            try:
                p = self.current_pos
                n = len(self.games)
                center_int = max(0, min(n - 1, int(round(p))))
                center_game = self.games[center_int]
                floor_y = self._compute_floor_y(h, size)
                prev_bg = self.get_background_for_game(center_game, w, h, floor_y) or self.bg_cache
                self._outgoing_bg_id = id(prev_bg) if prev_bg is not None else 0
                self._outgoing_bg = prev_bg
            except Exception:
                self._outgoing_bg_id = 0
                self._outgoing_bg = None
        else:
            self._outgoing_bg_id = 0
            self._outgoing_bg = None

    def set_games(self, games: List[Dict[str, Any]], target_index: int = 0, transition_direction: int = 0):
        # Si se solicita animación vertical de cambio de estantería y hay juegos previos (o pila 3D activa):
        is_v_dragging_now = bool(self.is_dragging and getattr(self, "_drag_axis", None) == "v")
        suppress_anim = is_v_dragging_now or getattr(self, "_suppress_shelf_anim_start", False)
        norm_dir = 1 if transition_direction > 0 else (-1 if transition_direction < 0 else 0)
        if norm_dir != 0 and (self.games or self._is_vertical_stack_active()):
            self._capture_outgoing_shelf()
            size = self.base_size
            h = self.winfo_height()
            if h < 50:
                h = getattr(self, "last_h", 0)
            if h < 50:
                h = 720
            self.shelf_distance = int(round(max(size * 1.15, h * 0.35)))
            self.shelf_transition_dir = norm_dir
            self._last_shelf_dir = norm_dir
            self._outgoing_from_sign = norm_dir
            self._incoming_shelf_cache = None
            self._incoming_shelf_mid_override = None
            if suppress_anim:
                self.shelf_offset_y = 0.0
                self.is_shelf_animating = False
            else:
                self.shelf_offset_y = float(norm_dir * self.shelf_distance)
                self.is_shelf_animating = True
        else:
            self.shelf_offset_y = 0.0
            self.shelf_transition_dir = 0
            self.is_shelf_animating = False
            self._clear_outgoing_shelf()

        self._static_backdrop_cache = None
        self.games = games
        if self._shelf_stack and 0 <= self._shelf_stack_idx < len(self._shelf_stack):
            self._current_games_shelf_id = str(self._shelf_stack[self._shelf_stack_idx].get("id", ""))
        else:
            self._current_games_shelf_id = None
        self._library_load_id = getattr(self, "_library_load_id", 0) + 1
        current_load_id = self._library_load_id

        # Conservar en memoria las imágenes raw de la estantería activa y las estanterías vecinas visibles
        valid_games_by_key: Dict[str, Dict[str, Any]] = {self._get_key(g): g for g in self.games}
        if self._shelf_stack:
            n_sh = len(self._shelf_stack)
            for rel in (-3, -2, -1, 1, 2, 3):
                sh = self._shelf_stack[(self._shelf_stack_idx + rel) % n_sh]
                sh_games = sh.get("games") or []
                if not sh_games:
                    continue
                c_idx = self._get_shelf_center_idx(sh)
                for j in range(max(0, c_idx - 3), min(len(sh_games), c_idx + 4)):
                    ng = sh_games[j]
                    nk = self._get_key(ng)
                    if nk not in valid_games_by_key:
                        valid_games_by_key[nk] = ng

        valid_keys = set(valid_games_by_key.keys())
        if norm_dir == 0 or len(self.raw_jewels) > 64:
            for k in list(self.raw_jewels.keys()):
                if k not in valid_keys:
                    self.raw_jewels.pop(k, None)
                    self._cover_sigs.pop(k, None)
        if norm_dir == 0 or len(self.raw_wallpapers) > 16:
            for k in list(self.raw_wallpapers.keys()):
                if k not in valid_keys:
                    self.raw_wallpapers.pop(k, None)
                    self._wp_sigs.pop(k, None)

        # Optimización masiva (+500 juegos): solo comprobar cambios en disco cuando no es un cambio rápido de carrusel
        if norm_dir == 0:
            for key in list(self.raw_jewels.keys()):
                g = valid_games_by_key.get(key)
                if not g:
                    self.raw_jewels.pop(key, None)
                    self.flat_covers.pop(key, None)
                    self.rendered_cache.pop(key, None)
                    self._cover_sigs.pop(key, None)
                    continue
                new_cov_sig = self._get_cover_sig(g)
                if self._cover_sigs.get(key) != new_cov_sig:
                    self.raw_jewels.pop(key, None)
                    self.flat_covers.pop(key, None)
                    self.rendered_cache.pop(key, None)
                    self._cover_sigs[key] = new_cov_sig
                    self._shelf_strip_cache.clear()
                    self._bg_slot_warp_cache.clear()

            for key in list(self.raw_wallpapers.keys()):
                g = valid_games_by_key.get(key)
                if not g:
                    self.raw_wallpapers.pop(key, None)
                    self._wp_sigs.pop(key, None)
                    continue
                new_wp_sig = self._get_wallpaper_sig(g)
                if self._wp_sigs.get(key) != new_wp_sig:
                    self.raw_wallpapers.pop(key, None)
                    to_remove = [k for k in self.wallpaper_bg_cache.keys() if k[0] == key]
                    for k in to_remove:
                        self.wallpaper_bg_cache.pop(k, None)
                    self._wp_sigs[key] = new_wp_sig

        has_refl_now = self._use_reflection()
        can_reuse_cache = (
            getattr(self, "rendered_size", 0) == self.base_size
            and getattr(self, "rendered_has_refl", None) == has_refl_now
        )
        if not can_reuse_cache:
            self.wallpaper_bg_cache.clear()
            self.flat_covers.clear()
            self.rendered_cache.clear()

        n = len(self.games)
        if n > 0:
            self.target_pos = float(max(0, min(n - 1, target_index)))
            self.current_pos = self.target_pos
        else:
            self.target_pos = 0.0
            self.current_pos = 0.0

        target_int = int(round(self.target_pos))
        # Fase 1: Carga inmediata del viewport visible prioritario (target +/- 4)
        visible_indices = set(range(max(0, target_int - 4), min(n, target_int + 5)))
        for idx in visible_indices:
            g = self.games[idx]
            key = self._get_key(g)
            if key not in self.raw_jewels:
                self.raw_jewels[key] = self._get_or_create_jewel_case(g)
                self._cover_sigs[key] = self._get_cover_sig(g)
            if norm_dir == 0 and key not in self.raw_wallpapers:
                self._load_wallpaper_for_game(g)
                self._wp_sigs[key] = self._get_wallpaper_sig(g)

        self._rebuild_rendered_cache(preserve_existing=can_reuse_cache)
        cw = max(60, self.winfo_width())
        ch = max(60, self.winfo_height())
        self._precache_wallpapers_async(cw, ch, getattr(self, "floor_y", 0))
        if self.on_selection_changed and n > 0:
            self._defer_redraw = True
            try:
                self.on_selection_changed(target_int)
            finally:
                self._defer_redraw = False
        if getattr(self, "_suppress_shelf_anim_start", False):
            pass
        elif self.is_shelf_animating:
            self._start_animation()
        else:
            self.redraw()

        # Fase 2: Carga diferida en segundo plano para el búfer deslizante (evita cargar 500+ carátulas en RAM)
        buffer_indices = [
            i for i in range(max(0, target_int - 10), min(n, target_int + 11))
            if i not in visible_indices
        ]
        if buffer_indices:
            init_w = max(60, self.winfo_width())
            init_h = max(60, self.winfo_height())

            def _bg_loader():
                if not self._wait_if_animating(lambda: self._library_load_id == current_load_id):
                    return
                for i in buffer_indices:
                    if not self._wait_if_animating(lambda: self._library_load_id == current_load_id and i < len(self.games)):
                        return
                    g = self.games[i]
                    key = self._get_key(g)
                    if key not in self.raw_jewels:
                        j_new = self._get_or_create_jewel_case(g)
                        sig_new = self._get_cover_sig(g)
                        with self._cache_lock:
                            self.raw_jewels[key] = j_new
                            self._cover_sigs[key] = sig_new

                    jewel = self.raw_jewels.get(key)
                    if jewel and key not in self.flat_covers:
                        has_refl = self._use_reflection()
                        flat_cover, sz, tot_h = prepare_flat_cover(jewel, self.base_size, has_reflection=has_refl)
                        w_left, w_lw, _ = render_cover_flow_from_flat(flat_cover, sz, -1.0, has_reflection=has_refl)
                        w_right, w_rw, _ = render_cover_flow_from_flat(flat_cover, sz, 1.0, has_reflection=has_refl)
                        with self._cache_lock:
                            self.flat_covers[key] = (flat_cover, sz, tot_h)
                            if key not in self.rendered_cache:
                                self.rendered_cache[key] = {
                                    -1.0: (w_left, w_lw),
                                    0.0: (flat_cover, sz),
                                    1.0: (w_right, w_rw)
                                }
                if self._library_load_id != current_load_id:
                    return
                self._prune_memory_caches(target_int)
                cur_w, cur_h = getattr(self, "_last_canvas_dims", (init_w, init_h))
                self._precache_wallpapers_async(cur_w, cur_h, getattr(self, "floor_y", 0))
                if not getattr(self, "is_animating", False):
                    q = getattr(self.master, "_action_queue", None)
                    if q is not None:
                        q.put(("callable", self.redraw))
            threading.Thread(target=_bg_loader, daemon=True).start()

    def _rebuild_rendered_cache(self, preserve_existing: bool = False):
        """Genera o reutiliza los ángulos estáticos del viewport y precomputa en segundo plano los de transición."""
        self._cache_generation += 1
        current_gen = self._cache_generation
        has_refl = self._use_reflection()
        size = self.base_size
        if not preserve_existing or getattr(self, "rendered_size", 0) != size or getattr(self, "rendered_has_refl", None) != has_refl:
            self.flat_covers.clear()
            self.rendered_cache.clear()
        self.rendered_has_refl = has_refl
        self.rendered_size = size

        center_idx = int(round(getattr(self, "target_pos", 0.0)))
        n = len(self.games)
        active_indices = [
            i for i in range(max(0, center_idx - 7), min(n, center_idx + 8))
        ]
        active_Indices_sorted = sorted(active_indices, key=lambda idx: abs(idx - center_idx))
        defer_viewport = bool(preserve_existing and getattr(self, "is_shelf_animating", False))
        sync_radius = 0 if defer_viewport else 4
        sync_indices = [i for i in active_Indices_sorted if abs(i - center_idx) <= sync_radius]
        defer_vp_indices = (
            [i for i in active_Indices_sorted if sync_radius < abs(i - center_idx) <= 4]
            if defer_viewport
            else []
        )

        # 1. Fase síncrona instantánea: solo genera carátulas planas y ángulos base faltantes en el viewport prioritario
        for idx in sync_indices:
            g = self.games[idx]
            key = self._get_key(g)
            flat_data = self.flat_covers.get(key)
            if not flat_data:
                jewel = self.raw_jewels.get(key)
                if not jewel:
                    jewel = self._get_or_create_jewel_case(g)
                    with self._cache_lock:
                        self.raw_jewels[key] = jewel
                if not jewel:
                    continue
                flat_cover, sz, tot_h = prepare_flat_cover(jewel, size, has_reflection=has_refl)
                with self._cache_lock:
                    self.flat_covers[key] = (flat_cover, sz, tot_h)
            else:
                flat_cover, sz, _ = flat_data

            g_cache = self.rendered_cache.get(key)
            if defer_viewport:
                if g_cache is None or 0.0 not in g_cache:
                    with self._cache_lock:
                        g_cache = self.rendered_cache.setdefault(key, {})
                        g_cache[0.0] = (flat_cover, sz)
                if idx not in defer_vp_indices and (-1.0 not in g_cache or 1.0 not in g_cache):
                    defer_vp_indices.insert(0, idx)
            elif g_cache is None or (-1.0 not in g_cache) or (0.0 not in g_cache) or (1.0 not in g_cache):
                w_left, w_lw, _ = render_cover_flow_from_flat(flat_cover, size, -1.0, has_reflection=has_refl)
                w_right, w_rw, _ = render_cover_flow_from_flat(flat_cover, size, 1.0, has_reflection=has_refl)
                with self._cache_lock:
                    if key not in self.rendered_cache:
                        self.rendered_cache[key] = {}
                    g_cache = self.rendered_cache[key]
                    g_cache[-1.0] = (w_left, w_lw)
                    g_cache[0.0] = (flat_cover, sz)
                    g_cache[1.0] = (w_right, w_rw)

        # 2. Fase asíncrona: completa el resto del viewport (±2..±4) durante la transición vertical y ángulos intermedios en reposo
        def _bg_precompute():
            for idx in defer_vp_indices:
                if self._cache_generation != current_gen or idx >= len(self.games):
                    return
                g = self.games[idx]
                key = self._get_key(g)
                with self._cache_lock:
                    flat_data = self.flat_covers.get(key)
                    jewel = self.raw_jewels.get(key) if not flat_data else None
                if not flat_data:
                    if not jewel:
                        jewel = self._get_or_create_jewel_case(g)
                        if jewel:
                            with self._cache_lock:
                                self.raw_jewels[key] = jewel
                    if not jewel:
                        continue
                    flat_cover, sz, tot_h = prepare_flat_cover(jewel, size, has_reflection=has_refl)
                    with self._cache_lock:
                        self.flat_covers[key] = (flat_cover, sz, tot_h)
                else:
                    flat_cover, sz, _ = flat_data
                with self._cache_lock:
                    g_cache = self.rendered_cache.get(key)
                    need_l = g_cache is None or -1.0 not in g_cache
                    need_r = g_cache is None or 1.0 not in g_cache
                w_left = render_cover_flow_from_flat(flat_cover, sz, -1.0, has_reflection=has_refl) if need_l else None
                w_right = render_cover_flow_from_flat(flat_cover, sz, 1.0, has_reflection=has_refl) if need_r else None
                with self._cache_lock:
                    g_cache = self.rendered_cache.setdefault(key, {})
                    if 0.0 not in g_cache:
                        g_cache[0.0] = (flat_cover, sz)
                    if w_left is not None:
                        g_cache[-1.0] = (w_left[0], w_left[1])
                    if w_right is not None:
                        g_cache[1.0] = (w_right[0], w_right[1])

            if not self._wait_if_animating(lambda: self._cache_generation == current_gen):
                return
            intermediate_angles = [
                -0.875, -0.75, -0.625, -0.5, -0.375, -0.25, -0.125,
                0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875
            ]
            # Primero procesar el vecindario activo
            for idx in active_Indices_sorted:
                if not self._wait_if_animating(lambda: self._cache_generation == current_gen and idx < len(self.games)):
                    return
                g = self.games[idx]
                key = self._get_key(g)
                flat_data = self.flat_covers.get(key)
                if not flat_data:
                    jewel = self.raw_jewels.get(key)
                    if not jewel:
                        jewel = self._get_or_create_jewel_case(g)
                        with self._cache_lock:
                            self.raw_jewels[key] = jewel
                    if not jewel:
                        continue
                    flat_cover, sz, tot_h = prepare_flat_cover(jewel, size, has_reflection=has_refl)
                    with self._cache_lock:
                        self.flat_covers[key] = (flat_cover, sz, tot_h)
                else:
                    flat_cover, sz, _ = flat_data
                with self._cache_lock:
                    g_cache = self.rendered_cache.setdefault(key, {})
                    if 0.0 not in g_cache:
                        g_cache[0.0] = (flat_cover, sz)
                if -1.0 not in g_cache:
                    w_left, w_lw, _ = render_cover_flow_from_flat(flat_cover, sz, -1.0, has_reflection=has_refl)
                    with self._cache_lock:
                        g_cache[-1.0] = (w_left, w_lw)
                if 1.0 not in g_cache:
                    w_right, w_rw, _ = render_cover_flow_from_flat(flat_cover, sz, 1.0, has_reflection=has_refl)
                    with self._cache_lock:
                        g_cache[1.0] = (w_right, w_rw)
                for af in intermediate_angles:
                    if not self._wait_if_animating(lambda: self._cache_generation == current_gen):
                        return
                    if af not in g_cache:
                        w_img, tw, _ = render_cover_flow_from_flat(flat_cover, sz, af, has_reflection=has_refl)
                        with self._cache_lock:
                            g_cache[af] = (w_img, tw)

            # En bibliotecas masivas (+500 juegos), precalcular ángulos intermedios únicamente para el búfer cercano (+/- 12)
            buffer_indices = [
                i for i in range(max(0, center_idx - 12), min(n, center_idx + 13))
                if i not in active_indices
            ]
            for idx in buffer_indices:
                if not self._wait_if_animating(lambda: self._cache_generation == current_gen and idx < len(self.games)):
                    return
                g = self.games[idx]
                key = self._get_key(g)
                jewel = self.raw_jewels.get(key)
                if not jewel:
                    jewel = self._get_or_create_jewel_case(g)
                    with self._cache_lock:
                        self.raw_jewels[key] = jewel
                if not jewel:
                    continue
                if key not in self.flat_covers:
                    flat_cover, sz, tot_h = prepare_flat_cover(jewel, size, has_reflection=has_refl)
                    with self._cache_lock:
                        self.flat_covers[key] = (flat_cover, sz, tot_h)
                else:
                    flat_cover, sz, _ = self.flat_covers[key]

                if key not in self.rendered_cache:
                    w_left, w_lw, _ = render_cover_flow_from_flat(flat_cover, sz, -1.0, has_reflection=has_refl)
                    w_right, w_rw, _ = render_cover_flow_from_flat(flat_cover, sz, 1.0, has_reflection=has_refl)
                    with self._cache_lock:
                        self.rendered_cache[key] = {
                            -1.0: (w_left, w_lw),
                            0.0: (flat_cover, sz),
                            1.0: (w_right, w_rw)
                        }
                g_cache = self.rendered_cache[key]
                for af in intermediate_angles:
                    if not self._wait_if_animating(lambda: self._cache_generation == current_gen):
                        return
                    if af not in g_cache:
                        w_img, tw, _ = render_cover_flow_from_flat(flat_cover, sz, af, has_reflection=has_refl)
                        with self._cache_lock:
                            g_cache[af] = (w_img, tw)

            if self._cache_generation == current_gen:
                self._prune_memory_caches(center_idx)
                if not getattr(self, "is_animating", False):
                    q = getattr(self.master, "_action_queue", None)
                    if q is not None:
                        q.put(("callable", self.redraw))

        threading.Thread(target=_bg_precompute, daemon=True).start()

    def _prune_memory_caches(self, center_idx: Optional[int] = None):
        """
        Garantiza consumo de memoria RAM estrictamente acotado (<150 MB) incluso con más de 1000 juegos.
        Aplica política LRU y distancia al viewport para evacuar imágenes 3D, estuches y fondos lejanos.
        """
        if not self.games:
            return
        if center_idx is None:
            center_idx = int(round(getattr(self, "current_pos", 0.0)))
        key_to_idx = {self._get_key(g): i for i, g in enumerate(self.games)}

        shelf_stack = getattr(self, "_shelf_stack", None) or []
        neighbor_keys = set()
        if shelf_stack:
            n_sh = len(shelf_stack)
            cur_s_idx = getattr(self, "_shelf_stack_idx", 0)
            for rel in (-2, -1, 1, 2):
                sh = shelf_stack[(cur_s_idx + rel) % n_sh]
                sh_games = sh.get("games") or []
                if not sh_games:
                    continue
                c_i = self._get_shelf_center_idx(sh)
                for j in range(max(0, c_i - 3), min(len(sh_games), c_i + 4)):
                    neighbor_keys.add(self._get_key(sh_games[j]))

        # 1. Acotar rendered_cache y flat_covers (máx 36 juegos)
        MAX_RENDERED = 36
        with self._cache_lock:
            if len(self.rendered_cache) > MAX_RENDERED:
                sorted_rendered = sorted(
                    self.rendered_cache.keys(),
                    key=lambda k: abs(key_to_idx.get(k, 9999) - center_idx),
                    reverse=True
                )
                to_remove = sorted_rendered[:len(self.rendered_cache) - MAX_RENDERED]
                for k in to_remove:
                    self.rendered_cache.pop(k, None)
                    self.flat_covers.pop(k, None)

        # 2. Acotar raw_jewels (máx 64 en modo fila única, 80 con pila 3D multi-estantería; prioriza vecinos)
        MAX_JEWELS = 80 if len(shelf_stack) >= 2 else 64
        with self._cache_lock:
            if len(self.raw_jewels) > MAX_JEWELS:
                sorted_jewels = sorted(
                    self.raw_jewels.keys(),
                    key=lambda k: 0 if k in neighbor_keys else abs(key_to_idx.get(k, 9999) - center_idx),
                    reverse=True
                )
                for k in sorted_jewels[:len(self.raw_jewels) - MAX_JEWELS]:
                    self.raw_jewels.pop(k, None)

        # 3. Acotar raw_wallpapers y wallpaper_bg_cache (máx 12 fondos crudos, 6 compuestos)
        MAX_WP = 12
        with self._cache_lock:
            if len(self.raw_wallpapers) > MAX_WP:
                sorted_wp = sorted(
                    self.raw_wallpapers.keys(),
                    key=lambda k: abs(key_to_idx.get(k, 9999) - center_idx),
                    reverse=True
                )
                for k in sorted_wp[:len(self.raw_wallpapers) - MAX_WP]:
                    self.raw_wallpapers.pop(k, None)

        MAX_BG_COMPOSED = 6
        with self._cache_lock:
            if len(self.wallpaper_bg_cache) > MAX_BG_COMPOSED:
                sorted_bg = sorted(
                    self.wallpaper_bg_cache.keys(),
                    key=lambda item: abs(key_to_idx.get(item[0], 9999) - center_idx),
                    reverse=True
                )
                for bg_k in sorted_bg[:len(self.wallpaper_bg_cache) - MAX_BG_COMPOSED]:
                    self.wallpaper_bg_cache.pop(bg_k, None)

    def get_rendered_cover(self, game_key: str, af: float) -> Tuple[Optional[Image.Image], int]:
        """Obtiene la carátula proyectada en 3D del caché o la calcula bajo demanda con política LRU acotada."""
        key = max(-1.0, min(1.0, round(af * 8.0) / 8.0))
        with self._cache_lock:
            game_cache = self.rendered_cache.get(game_key)
            if game_cache is not None:
                cached = game_cache.get(key)
                if cached is not None:
                    return cached
            flat_data = self.flat_covers.get(game_key)
            jewel = self.raw_jewels.get(game_key) if not flat_data else None

        if not flat_data:
            if not jewel:
                g = next((gm for gm in self.games if self._get_key(gm) == game_key), None)
                if g:
                    jewel = self._get_or_create_jewel_case(g)
                    with self._cache_lock:
                        self.raw_jewels[game_key] = jewel
            if not jewel:
                if not hasattr(self, "_fallback_jewel") or self._fallback_jewel is None:
                    self._fallback_jewel = create_procedural_album("GameFlow", size=380)
                jewel = self._fallback_jewel

            has_refl = self._use_reflection()
            size = self.base_size
            flat_data = prepare_flat_cover(jewel, size, has_reflection=has_refl)
            with self._cache_lock:
                self.flat_covers[game_key] = flat_data

        flat_cover, sz, _ = flat_data
        has_refl = self._use_reflection()
        w_img, tw, _ = render_cover_flow_from_flat(flat_cover, sz, key, has_reflection=has_refl)
        entry = (w_img, tw)
        with self._cache_lock:
            game_cache = self.rendered_cache.get(game_key)
            if game_cache is None:
                if not getattr(self, "is_animating", False) and len(self.rendered_cache) >= 48:
                    self._prune_memory_caches()
                game_cache = {}
                self.rendered_cache[game_key] = game_cache
            game_cache[key] = entry
        return entry

    def _rebuild_background(self, w: int, h: int):
        """Pre-renderiza el escenario estático y foco de luz como RGB ultra optimizado (sin líneas grises)."""
        if getattr(self, "is_transparent_mode", False):
            # Fondo 100% transparente en modo pequeño (color clave RGB: 0, 0, 1)
            self.bg_cache = Image.new('RGB', (w, h), (0, 0, 1))
            return

        bg = Image.new('RGB', (w, h), (15, 18, 24))
        
        # Spotlight ambiental ultra suave estilo Liquid Glass proporcional al lienzo
        spot_w = max(400, min(w, int(w * 0.60)))
        spot_h = max(240, min(h, int(h * 0.46)))
        spot_small = Image.new('RGBA', (200, 100), (0, 0, 0, 0))
        s_draw = ImageDraw.Draw(spot_small)
        s_draw.ellipse([10, 10, 190, 90], fill=(0, 122, 255, 30))
        spot_small = spot_small.filter(ImageFilter.GaussianBlur(16))
        spot_big = spot_small.resize((spot_w, spot_h), Image.Resampling.BILINEAR)
        
        cx = w // 2
        cy = int(h * 0.40)
        bg.paste(spot_big, (cx - spot_w // 2, cy - spot_h // 2), spot_big)
            
        self.bg_cache = bg
        self.wallpaper_bg_cache.clear()
        self._bottom_overlay_cache.clear()
        self._static_backdrop_cache = None
        self._hud_blur_cache.clear()

    def _precache_wallpapers_async(self, w: int, h: int, floor_y: int):
        """Pre-compone en segundo plano únicamente los wallpapers adyacentes (+/- 2) al juego seleccionado."""
        if getattr(self, "is_transparent_mode", False) or not self.games:
            return
        center_int = int(round(getattr(self, "target_pos", 0.0)))
        n = len(self.games)
        near_indices = [i for i in range(max(0, center_int - 2), min(n, center_int + 3))]
        near_games = [self.games[i] for i in near_indices]

        lib_id = getattr(self, "_library_load_id", 0)

        def _worker():
            if not self._wait_if_animating(lambda: getattr(self, "_library_load_id", 0) == lib_id):
                return
            for g in near_games:
                if not self._wait_if_animating(lambda: getattr(self, "_library_load_id", 0) == lib_id):
                    return
                key = self._get_key(g)
                wp_img = self.raw_wallpapers.get(key)
                if not wp_img:
                    self._load_wallpaper_for_game(g)
                    wp_img = self.raw_wallpapers.get(key)
                if not wp_img:
                    continue
                opacity = round(float(g.get("wallpaper_opacity", 0.30)), 2)
                blur_rad = round(float(g.get("wallpaper_blur", 1.8)), 2)
                cache_key = (key, w, h, opacity, blur_rad)
                inflight = getattr(self, "_bg_gen_inflight", None)
                with self._cache_lock:
                    already = (cache_key in self.wallpaper_bg_cache) or (inflight is not None and cache_key in inflight)
                    if not already and inflight is not None:
                        inflight.add(cache_key)
                if not already:
                    try:
                        composed = compose_big_picture_wallpaper_bg(
                            wp_img, w=w, h=h, floor_y=floor_y, opacity=opacity, blur_radius=blur_rad
                        )
                        with self._cache_lock:
                            self.wallpaper_bg_cache[cache_key] = composed
                    finally:
                        if inflight is not None:
                            with self._cache_lock:
                                inflight.discard(cache_key)
            self._prune_memory_caches(center_int)

        threading.Thread(target=_worker, daemon=True).start()

    def _prewarm_cover_angles_async(self):
        """Pre-renderiza en segundo plano ángulos intermedios de carátulas adyacentes (+/- 2) para giro lateral sin tirones."""
        if not self.games:
            return
        center_int = int(round(getattr(self, "target_pos", 0.0)))
        n = len(self.games)
        near_keys = [self._get_key(self.games[i]) for i in range(max(0, center_int - 2), min(n, center_int + 3))]
        lib_id = getattr(self, "_library_load_id", 0)
        c_gen = getattr(self, "_cache_generation", 0)
        p_gen = getattr(self, "_stack_prewarm_gen", 0)

        def _worker():
            def _alive():
                return (
                    getattr(self, "_library_load_id", 0) == lib_id
                    and getattr(self, "_cache_generation", 0) == c_gen
                    and getattr(self, "_stack_prewarm_gen", 0) == p_gen
                )
            if not self._wait_if_animating(_alive):
                return
            angles = (-0.5, 0.5, -0.25, 0.25, -0.75, 0.75, -0.125, 0.125, -0.375, 0.375, -0.625, 0.625, -0.875, 0.875)
            for gk in near_keys:
                for af in angles:
                    if not self._wait_if_animating(_alive):
                        return
                    gc = self.rendered_cache.get(gk)
                    if gc is not None and af in gc:
                        continue
                    self.get_rendered_cover(gk, af)

        threading.Thread(target=_worker, daemon=True).start()

    def get_background_for_game(self, g: Optional[Dict[str, Any]], w: int, h: int, floor_y: int) -> Image.Image:
        """
        Retorna el fondo RGB para el juego seleccionado en modo Big Picture.
        Utiliza la caché en RAM instantánea (0 ms); si aún no se ha generado, devuelve de inmediato
        el fondo ambiental oscuro para no provocar caídas de frames en la animación y lanza la carga en segundo plano.
        """
        if getattr(self, "is_transparent_mode", False) or not g:
            return self.bg_cache

        key = self._get_key(g)
        wp_img = self.raw_wallpapers.get(key)
        is_moving_now = (
            getattr(self, "is_animating", False)
            or getattr(self, "is_shelf_animating", False)
            or getattr(self, "is_dragging", False)
        )
        if not wp_img and not is_moving_now:
            self._load_wallpaper_for_game(g)
            wp_img = self.raw_wallpapers.get(key)
        if not wp_img:
            return self.bg_cache

        opacity = round(float(g.get("wallpaper_opacity", 0.30)), 2)
        blur_rad = round(float(g.get("wallpaper_blur", 1.8)), 2)
        cache_key = (key, w, h, opacity, blur_rad)
        with self._cache_lock:
            cached = self.wallpaper_bg_cache.get(cache_key)
        if cached is not None:
            return cached

        inflight = getattr(self, "_bg_gen_inflight", None)
        if inflight is None:
            inflight = set()
            self._bg_gen_inflight = inflight
        with self._cache_lock:
            if cache_key in inflight:
                return self.bg_cache
            inflight.add(cache_key)

        # Si estamos en plena animación física o arrastre, devolver el fondo base para mantener FPS fijos
        # y generar el wallpaper en un único hilo deduplicado en segundo plano
        def _bg_generate():
            try:
                with self._cache_lock:
                    if cache_key in self.wallpaper_bg_cache:
                        return
                composed = compose_big_picture_wallpaper_bg(
                    wp_img, w=w, h=h, floor_y=floor_y, opacity=opacity, blur_radius=blur_rad
                )
                with self._cache_lock:
                    self.wallpaper_bg_cache[cache_key] = composed
                # Si el usuario sigue posicionado en este juego, actualizar suavemente vía cola segura
                if not self.is_animating and not self.is_dragging:
                    center_int = int(round(self.current_pos))
                    if 0 <= center_int < len(self.games) and self._get_key(self.games[center_int]) == key:
                        q = getattr(self.master, "_action_queue", None)
                        if q is not None:
                            q.put(("callable", self.redraw))
            finally:
                with self._cache_lock:
                    inflight.discard(cache_key)

        threading.Thread(target=_bg_generate, daemon=True).start()
        return self.bg_cache

    def _on_resize(self, event):
        w = event.width
        h = event.height
        if w < 60 or h < 60:
            return
        self._last_canvas_dims = (w, h)
        is_trans = getattr(self, "is_transparent_mode", False)
        mode_changed = (getattr(self, "_last_mode_was_trans", None) != is_trans)
        if not mode_changed and abs(w - self.last_w) < 4 and abs(h - self.last_h) < 4:
            return
            
        self._last_mode_was_trans = is_trans
        self.last_w = w
        self.last_h = h
        
        # Factor de escala relativo a 1080p (720p=~0.8, 1080p=1.0, 1440p=~1.33, 4K=~2.0)
        self.display_scale = max(0.75, min(2.5, h / 1080.0))
        
        # Actualizar fuentes vectoriales del HUD si la resolución cambió significativamente
        if abs(self.display_scale - getattr(self, "_current_font_scale", 1.0)) > 0.05:
            self._current_font_scale = self.display_scale
            title_pt = max(16, int(round(26 * self.display_scale)))
            sub_pt = max(10, int(round(13 * self.display_scale)))
            try:
                self._font_title_bp = ImageFont.truetype("segoeuib.ttf", title_pt)
                self._font_sub_bp = ImageFont.truetype("segoeuib.ttf", sub_pt)
            except Exception:
                self._font_title_bp = ImageFont.load_default()
                self._font_sub_bp = ImageFont.load_default()
            self._bottom_overlay_cache.clear()

        has_refl = self._use_reflection()
        is_stack = self._is_vertical_stack_active()
        # Sizing óptimo: adaptable dinámicamente según la resolución y modo de visualización
        if getattr(self, "is_transparent_mode", False):
            h_ratio = 0.54 if is_stack else 0.72
            w_ratio = 0.38 if is_stack else 0.42
            min_sz = 160 if is_stack else 180
            new_base_size = max(min_sz, min(int(h * h_ratio), int(w * w_ratio)))
        else:
            max_by_w = int(w * 0.36)
            h_ratio = 0.42 if is_stack else 0.44
            # En Big Picture la carátula escala con la altura sin límite rígido de 420px (en 4K llega a ~900px)
            new_base_size = max(180, min(int(h * h_ratio), max_by_w))
        
        size_changed = (new_base_size != self.base_size)
        refl_changed = (getattr(self, "rendered_has_refl", None) != has_refl)
        self.base_size = new_base_size
        
        self._shelf_strip_cache.clear()
        self._bg_slot_warp_cache.clear()
        self._rebuild_background(w, h)
        self._precache_wallpapers_async(w, h, getattr(self, "floor_y", 0))
        if size_changed or refl_changed or not self.rendered_cache:
            self._rebuild_rendered_cache()
        if self._is_vertical_stack_active():
            self._prewarm_neighbor_shelves_async()
            
        self.redraw()

    def select_index(self, index: int):
        n = len(self.games)
        if n == 0:
            return
        idx = max(0, min(n - 1, index))
        if self._shelf_stack and 0 <= self._shelf_stack_idx < len(self._shelf_stack):
            cur_sid = self._shelf_stack[self._shelf_stack_idx].get("id")
            if cur_sid is not None:
                self._shelf_selected_indices[cur_sid] = idx
        if idx != self.target_pos or not self.is_animating:
            old_idx = int(round(self.target_pos))
            self.target_pos = float(idx)
            if self.on_selection_changed:
                self._defer_redraw = True
                try:
                    self.on_selection_changed(idx)
                finally:
                    self._defer_redraw = False
            self._start_animation()
            if idx != old_idx:
                try:
                    from core.feedback import feedback_click
                    feedback_click()
                except Exception:
                    pass

    def next_cover(self):
        n = len(self.games)
        if n == 0:
            return
        new_target = min(n - 1, int(round(self.target_pos)) + 1)
        self.select_index(new_target)

    def prev_cover(self):
        n = len(self.games)
        if n == 0:
            return
        new_target = max(0, int(round(self.target_pos)) - 1)
        self.select_index(new_target)

    def _start_animation(self):
        self._last_anim_time = time.perf_counter()
        if not self.is_animating:
            self.is_animating = True
            self._anim_tick()

    def _anim_tick(self):
        try:
            now = time.perf_counter()
            dt = min(0.05, max(0.001, now - getattr(self, "_last_anim_time", now)))
            self._last_anim_time = now

            diff_h = self.target_pos - self.current_pos
            diff_v = 0.0 - getattr(self, "shelf_offset_y", 0.0)

            need_anim_h = abs(diff_h) > 0.002
            was_shelf_anim = getattr(self, "is_shelf_animating", False)
            need_anim_v = abs(diff_v) > 0.6 and was_shelf_anim

            if need_anim_h or need_anim_v:
                # Física adaptativa independiente de FPS:
                # horizontal ultra-ágil (k=24) para carátulas, vertical pausado y sedoso (k=6.8) para apreciar la rotación 3D
                if need_anim_h:
                    factor_h = 1.0 - math.exp(-24.0 * dt)
                    self.current_pos += diff_h * factor_h
                else:
                    self.current_pos = self.target_pos

                if need_anim_v:
                    factor_v = 1.0 - math.exp(-6.8 * dt)
                    self.shelf_offset_y += diff_v * factor_v
                else:
                    self.shelf_offset_y = 0.0
                    self.is_shelf_animating = False
                    self._clear_outgoing_shelf()
                    if was_shelf_anim and self._is_vertical_stack_active():
                        self._prewarm_neighbor_shelves_async()

                t0 = time.perf_counter()
                self.redraw()
                draw_ms = (time.perf_counter() - t0) * 1000.0
                # Mínimo 4 ms de respiro para evitar saturar la cola de mensajes Tk/Windows en 1080p
                delay = max(4, int(round(16.0 - draw_ms)))
                self.anim_timer = self.after(delay, self._anim_tick)
            else:
                self.current_pos = self.target_pos
                self.shelf_offset_y = 0.0
                self.is_shelf_animating = False
                self._clear_outgoing_shelf()
                self.is_animating = False
                self.anim_timer = None
                self._prune_memory_caches(int(round(self.target_pos)))
                self._precache_wallpapers_async(self.winfo_width(), self.winfo_height(), getattr(self, "floor_y", 0))
                self._prewarm_cover_angles_async()
                if was_shelf_anim and self._is_vertical_stack_active():
                    self._prewarm_neighbor_shelves_async()
                self.redraw()
        except Exception:
            self.current_pos = getattr(self, "target_pos", 0.0)
            self.shelf_offset_y = 0.0
            self.is_shelf_animating = False
            self.is_animating = False
            self.anim_timer = None
            try:
                self._clear_outgoing_shelf()
            except Exception:
                pass

    def _trigger_shelf_step(self, step: int):
        """Solicita cambiar de carrusel verticalmente `step` posiciones (<0 arriba, >0 abajo)."""
        step = int(step or 0)
        if step == 0 or not self._is_vertical_stack_active():
            return
        if self.on_shelf_step:
            self.on_shelf_step(step)
            return
        if self.on_hud_action:
            act = "shelf_next" if step > 0 else "shelf_prev"
            for _ in range(abs(step)):
                self.on_hud_action(act)
            return
        # Fallback autónomo cuando CoverFlowCanvas se utiliza aislado sin App
        n_shelves = len(self._shelf_stack)
        old_sh = self._shelf_stack[self._shelf_stack_idx]
        old_id = old_sh.get("id")
        if old_id is not None:
            self._shelf_selected_indices[old_id] = int(round(self.target_pos))
        new_idx = (self._shelf_stack_idx + step) % n_shelves
        self._shelf_stack_idx = new_idx
        new_sh = self._shelf_stack[new_idx]
        new_id = new_sh.get("id")
        new_games = new_sh.get("games") or []
        target_idx = int(self._shelf_selected_indices.get(new_id, 0) or 0)
        target_idx = max(0, min(len(new_games) - 1, target_idx)) if new_games else 0
        self.ui_shelf_index = new_idx
        self.ui_total_shelves = n_shelves
        self.ui_filter_label = new_sh.get("name", "Todos")
        self.ui_filter_count = len(new_games)
        self._static_backdrop_cache = None
        self.set_games(new_games, target_index=target_idx, transition_direction=(1 if step > 0 else -1))

    def _ensure_shelf_distance(self) -> int:
        if getattr(self, "shelf_distance", 0) <= 0:
            size = self.base_size
            h = self.winfo_height()
            if h < 50:
                h = getattr(self, "last_h", 0) or 720
            self.shelf_distance = int(round(max(size * 1.15, h * 0.35)))
        return self.shelf_distance

    def _on_mouse_down(self, event):
        self.drag_start_x = event.x
        self.drag_start_y = event.y if isinstance(getattr(event, "y", None), (int, float)) else 0
        self.drag_start_pos = self.current_pos
        self.is_dragging = True
        self.has_dragged = False
        self._drag_axis = None
        self._v_drag_s = 0.0
        self._v_drag_steps_committed = 0
        self._last_drag_int = int(round(self.current_pos))
        if getattr(self, "anim_timer", None):
            try:
                self.after_cancel(self.anim_timer)
            except Exception:
                pass
            self.anim_timer = None
            self.is_animating = False
        if getattr(self, "is_shelf_animating", False):
            self.shelf_offset_y = 0.0
            self.is_shelf_animating = False
            self._clear_outgoing_shelf()

    def _on_mouse_drag(self, event):
        if not self.is_dragging:
            return
        ev_x = event.x
        ev_y = event.y if isinstance(getattr(event, "y", None), (int, float)) else self.drag_start_y
        dx = ev_x - self.drag_start_x
        dy = ev_y - self.drag_start_y

        if self._drag_axis is None and (abs(dx) > 6 or abs(dy) > 6):
            self.has_dragged = True
            if abs(dy) > abs(dx) and self._is_vertical_stack_active():
                self._drag_axis = "v"
                self._ensure_shelf_distance()
            else:
                self._drag_axis = "h"

        if self._drag_axis == "v":
            step_px = max(90.0, float(self.base_size) * 0.65)
            v_delta = -float(dy) / step_px
            stepped = False
            guard = 0
            while v_delta >= 0.5 and guard < 6:
                self.drag_start_y -= step_px
                v_delta -= 1.0
                self._v_drag_s = v_delta
                self._v_drag_steps_committed += 1
                self._trigger_shelf_step(1)
                stepped = True
                guard += 1
            while v_delta <= -0.5 and guard < 6:
                self.drag_start_y += step_px
                v_delta += 1.0
                self._v_drag_s = v_delta
                self._v_drag_steps_committed -= 1
                self._trigger_shelf_step(-1)
                stepped = True
                guard += 1
            self._v_drag_s = max(-0.95, min(0.95, v_delta))
            if not stepped:
                self.redraw()
            return

        if len(self.games) == 0:
            return
        if abs(dx) > 6:
            self.has_dragged = True

        delta_index = -(dx / max(140.0, self.base_size * 0.75))
        n = len(self.games)
        new_pos = self.drag_start_pos + delta_index
        self.current_pos = max(-0.3, min(n - 0.7, new_pos))

        if self.has_dragged:
            cur_int = int(round(max(0, min(n - 1, self.current_pos))))
            if cur_int != getattr(self, "_last_drag_int", -1):
                self._last_drag_int = cur_int
                try:
                    from core.feedback import feedback_click
                    feedback_click()
                except Exception:
                    pass

        self.redraw()

    def _on_mouse_up(self, event):
        if not self.is_dragging:
            return
        self.is_dragging = False
        drag_axis = self._drag_axis
        v_drag_s = getattr(self, "_v_drag_s", 0.0)
        committed = getattr(self, "_v_drag_steps_committed", 0)
        self._drag_axis = None
        self._v_drag_s = 0.0
        self._v_drag_steps_committed = 0

        if drag_axis == "v" and self.has_dragged:
            shelf_dist = self._ensure_shelf_distance()
            if committed == 0 and abs(v_drag_s) >= 0.16:
                step = 1 if v_drag_s > 0.0 else -1
                rem_s = v_drag_s - float(step)
                self._suppress_shelf_anim_start = True
                try:
                    self._trigger_shelf_step(step)
                finally:
                    self._suppress_shelf_anim_start = False
                self.shelf_transition_dir = step
                self.shelf_offset_y = -rem_s * float(shelf_dist)
                self.is_shelf_animating = True
                self._start_animation()
            elif abs(v_drag_s) > 0.008:
                self.shelf_transition_dir = -1 if v_drag_s > 0.0 else 1
                self.shelf_offset_y = -v_drag_s * float(shelf_dist)
                self.is_shelf_animating = True
                self._start_animation()
            else:
                self.shelf_offset_y = 0.0
                self.is_shelf_animating = False
                self.redraw()
            return

        if not self.has_dragged:
            hud_act = self._get_hud_action_at(event.x, event.y)
            if hud_act and self.on_hud_action:
                self.on_hud_action(hud_act)
                return

            if self._is_in_mini_filter_center(event.x, event.y) and self.on_hud_action:
                self.on_hud_action("start")
                return

            clicked_idx = self._get_index_at(event.x, event.y)
            if clicked_idx is not None:
                self.select_index(clicked_idx)
                return

            ev_y = event.y if isinstance(getattr(event, "y", None), (int, float)) else 0
            clicked_rel = self._get_shelf_rel_at(event.x, ev_y)
            if clicked_rel is not None and clicked_rel != 0:
                self._trigger_shelf_step(clicked_rel)
                return
            return

        n = len(self.games)
        if n == 0:
            return
        best_idx = int(round(max(0, min(n - 1, self.current_pos))))
        self.select_index(best_idx)

    def _on_double_click(self, event):
        if self._get_hud_action_at(event.x, event.y):
            return
        clicked_idx = self._get_index_at(event.x, event.y)
        if clicked_idx is not None and clicked_idx == int(round(self.target_pos)):
            if self.on_launch_requested:
                self.on_launch_requested()

    def _on_shift_mouse_wheel(self, event):
        if not self._is_vertical_stack_active():
            return "break"
        delta = getattr(event, "delta", 0)
        if delta > 0:
            self._trigger_shelf_step(-1)
        elif delta < 0:
            self._trigger_shelf_step(1)
        return "break"

    def _on_mouse_wheel(self, event):
        if (getattr(event, "state", 0) & 0x0001) and self._is_vertical_stack_active():
            return self._on_shift_mouse_wheel(event)
        ev_x = getattr(event, "x", None)
        ev_y = getattr(event, "y", None)
        if isinstance(ev_x, (int, float)) and isinstance(ev_y, (int, float)):
            hud_act = self._get_hud_action_at(int(ev_x), int(ev_y))
            if hud_act in ("filter_menu", "shelf_prev", "shelf_next") and self._is_vertical_stack_active():
                return self._on_shift_mouse_wheel(event)
        if len(self.games) == 0:
            return
        if event.delta > 0:
            self.prev_cover()
        elif event.delta < 0:
            self.next_cover()

    def _on_mouse_leave(self, event=None):
        changed = (getattr(self, "_hovered_hud_action", None) is not None) or getattr(self, "_launch_hovered", False)
        self._hovered_hud_action = None
        self._launch_hovered = False
        self.config(cursor="")
        if changed:
            self.redraw()

    def _is_in_mini_filter_center(self, x: int, y: int) -> bool:
        if not getattr(self, "is_transparent_mode", False):
            return False
        box = getattr(self, "_mini_filter_center_box", None)
        if not box:
            return False
        bx1, by1, bx2, by2 = box
        return bx1 <= x <= bx2 and by1 <= y <= by2

    def _on_mouse_hover(self, event):
        hud_act = self._get_hud_action_at(event.x, event.y)
        prev_hud = getattr(self, "_hovered_hud_action", None)
        is_launch_hov = (hud_act == "launch")
        prev_launch = getattr(self, "_launch_hovered", False)
        if hud_act != prev_hud or is_launch_hov != prev_launch:
            self._hovered_hud_action = hud_act
            self._launch_hovered = is_launch_hov
            self.redraw()

        if (
            hud_act is not None
            or self._is_in_mini_filter_center(event.x, event.y)
            or self._get_index_at(event.x, event.y) is not None
            or self._get_shelf_rel_at(event.x, event.y) is not None
        ):
            self.config(cursor="hand2")
        else:
            self.config(cursor="")

    def _get_hud_action_at(self, x: int, y: int) -> Optional[str]:
        for (x1, y1, x2, y2, act) in self.hud_hitboxes:
            if x1 <= x <= x2 and y1 <= y <= y2:
                return act
        return None

    def _get_index_at(self, x: int, y: int) -> Optional[int]:
        for (x1, y1, x2, y2, idx) in reversed(self.hitboxes):
            if x1 <= x <= x2 and y1 <= y <= y2:
                return idx
        return None

    def _get_shelf_rel_at(self, x: int, y: int) -> Optional[int]:
        if not self._is_vertical_stack_active():
            return None
        if not self.games and getattr(self, "_empty_card_hitbox", None):
            ex1, ey1, ex2, ey2 = self._empty_card_hitbox
            if ex1 <= x <= ex2 and ey1 <= y <= ey2:
                return None
        for (x1, y1, x2, y2, rel) in reversed(getattr(self, "shelf_hitboxes", [])):
            if x1 <= x <= x2 and y1 <= y <= y2:
                return rel
        return None

    def _paste_hud_with_backdrop_blur(
        self,
        bg: Image.Image,
        hud_img: Image.Image,
        x: int,
        y: int,
        blur_radius: int = 12,
        cache_sig: Any = None,
        fast_motion: bool = False,
    ):
        """Compone una píldora HUD translúcida difuminando en tiempo real el fondo detrás de ella."""
        try:
            w, h = bg.size
            hw, hh = hud_img.size
            rx0 = max(0, x)
            ry0 = max(0, y)
            rx1 = min(w, x + hw)
            ry1 = min(h, y + hh)
            if rx1 <= rx0 or ry1 <= ry0:
                return

            if cache_sig is not None:
                c_key = (cache_sig, id(hud_img), rx0, ry0, rx1, ry1, blur_radius)
                cached = self._hud_blur_cache.get(c_key)
                if cached is not None and cached[0] is hud_img:
                    _, comp_patch, g_mask = cached
                    bg.paste(comp_patch, (rx0, ry0), g_mask)
                    return

            pad = blur_radius * 2
            sx0 = max(0, rx0 - pad)
            sy0 = max(0, ry0 - pad)
            sx1 = min(w, rx1 + pad)
            sy1 = min(h, ry1 + pad)

            reg = bg.crop((sx0, sy0, sx1, sy1))
            if fast_motion and reg.width >= 96 and reg.height >= 48:
                blurred_region = reg.resize(
                    (max(16, reg.width // 2), max(16, reg.height // 2)),
                    Image.Resampling.BILINEAR,
                ).filter(ImageFilter.GaussianBlur(radius=max(2.0, blur_radius * 0.5))).resize(
                    reg.size, Image.Resampling.BILINEAR
                )
            else:
                blurred_region = reg.filter(ImageFilter.GaussianBlur(radius=blur_radius))
            blurred_crop = blurred_region.crop((rx0 - sx0, ry0 - sy0, rx1 - sx0, ry1 - sy0))

            hc = hud_img.crop((rx0 - x, ry0 - y, rx1 - x, ry1 - y))
            is_full_hc = (rx0 == x and ry0 == y and rx1 == x + hw and ry1 == y + hh)
            if is_full_hc:
                cached_m = self._hud_glass_mask_cache.get(id(hud_img))
                if cached_m is not None and cached_m[0] is hud_img and cached_m[1].size == hud_img.size:
                    glass_mask = cached_m[1]
                else:
                    glass_mask = hud_img.getchannel("A").point(_GLASS_BLUR_MASK_LUT)
                    if len(self._hud_glass_mask_cache) >= 32:
                        self._hud_glass_mask_cache.clear()
                    self._hud_glass_mask_cache[id(hud_img)] = (hud_img, glass_mask)
            else:
                glass_mask = hc.getchannel("A").point(_GLASS_BLUR_MASK_LUT)

            if cache_sig is not None:
                comp_patch = blurred_crop.copy()
                comp_patch.paste(hc, (0, 0), hc)
                if len(self._hud_blur_cache) >= 24:
                    self._hud_blur_cache.clear()
                self._hud_blur_cache[c_key] = (hud_img, comp_patch, glass_mask)
                bg.paste(comp_patch, (rx0, ry0), glass_mask)
                return

            bg.paste(blurred_crop, (rx0, ry0), glass_mask)
            bg.paste(hc, (rx0, ry0), hc)
        except Exception:
            bg.paste(hud_img, (x, y), hud_img)

    def _draw_overlays(
        self,
        bg: Image.Image,
        w: int,
        h: int,
        static_backdrop_sig: Any = None,
        fast_motion: bool = False,
    ):
        """
        Superpone con transparencia RGBA real:
          - En modo Transparente: la cápsula superior derecha [Vista | Ocultar | Salir].
          - En modo Big Picture:
              1. Arriba a la derecha: [ ⚙ (X) ]  [ 🔋 -- ]  [ Vista | Ocultar | Salir ] (sin barra gris superior).
              2. Abajo centrado: Título del juego, Monitor/Tiempo jugado y botón '▶ INICIAR JUEGO (A)' (sin barra gris inferior).
        """
        self.hud_hitboxes = []
        self._mini_filter_center_box = None
        fam = getattr(self, "controller_family", "xbox")
        scale = getattr(self, "display_scale", 1.0)
        hov_act = getattr(self, "_hovered_hud_action", None)

        if getattr(self, "is_transparent_mode", False):
            # En modo mini transparente: ocultar todo el HUD de Big Picture, pero mostrar la píldora del filtro/carrusel activo
            try:
                filt_lbl = getattr(self, "ui_filter_label", "Todos")
                filt_cnt = getattr(self, "ui_filter_count", len(self.games))
                s_idx = getattr(self, "ui_shelf_index", 0)
                s_tot = getattr(self, "ui_total_shelves", 1)
                mini_h = max(24, int(round(30 * scale)))
                filt_img, filt_boxes = render_filter_capsule(
                    filter_label=filt_lbl,
                    count=filt_cnt,
                    family=fam,
                    height=mini_h,
                    shelf_index=s_idx,
                    total_shelves=s_tot,
                    transparent_key_safe=True,
                )
                filt_x = max(0, (w - filt_img.width) // 2)
                filt_y = max(6, int(round(8 * scale)))
                bg.paste(filt_img, (filt_x, filt_y), filt_img)
                for (bx1, by1, bx2, by2, act) in filt_boxes:
                    if act in ("shelf_prev", "shelf_next"):
                        self.hud_hitboxes.append((filt_x + bx1, filt_y + by1, filt_x + bx2, filt_y + by2, act))
                    elif act == "filter_menu":
                        self._mini_filter_center_box = (filt_x + bx1, filt_y + by1, filt_x + bx2, filt_y + by2)
            except Exception:
                pass
            return

        # 0. Modo Big Picture: Píldora de Colección y Filtro arriba a la izquierda [ ▲ ▼ FAVORITOS (4) ⌄ ▼ ]
        try:
            filt_lbl = getattr(self, "ui_filter_label", "Todos")
            filt_cnt = getattr(self, "ui_filter_count", len(self.games))
            top_h = max(28, int(round(36 * scale)))
            s_idx = getattr(self, "ui_shelf_index", 0)
            s_tot = getattr(self, "ui_total_shelves", 1)
            filt_img, filt_boxes = render_filter_capsule(
                filter_label=filt_lbl,
                count=filt_cnt,
                family=fam,
                height=top_h,
                shelf_index=s_idx,
                total_shelves=s_tot,
                hovered_action=hov_act
            )
            filt_x = int(18 * scale)
            filt_y = int(14 * scale)
            self._paste_hud_with_backdrop_blur(
                bg, filt_img, filt_x, filt_y, blur_radius=12,
                cache_sig=static_backdrop_sig, fast_motion=fast_motion,
            )
            for (bx1, by1, bx2, by2, act) in filt_boxes:
                self.hud_hitboxes.append((filt_x + bx1, filt_y + by1, filt_x + bx2, filt_y + by2, act))
        except Exception:
            pass

        # 1. Modo Big Picture: Botones flotantes arriba a la derecha (wallpaper visible hasta y=0 detrás)
        try:
            top_h = max(28, int(round(36 * scale)))
            top_img, top_boxes = render_big_picture_top_hud(
                family=fam,
                battery_txt=getattr(self, "ui_battery_text", "🎮 Mando"),
                battery_col=getattr(self, "ui_battery_color", (100, 116, 139)),
                height=top_h,
                hovered_action=hov_act
            )
            hud_x = max(10, w - top_img.width - int(18 * scale))
            hud_y = int(14 * scale)
            self._paste_hud_with_backdrop_blur(
                bg, top_img, hud_x, hud_y, blur_radius=12,
                cache_sig=static_backdrop_sig, fast_motion=fast_motion,
            )
            for (bx1, by1, bx2, by2, act) in top_boxes:
                self.hud_hitboxes.append((hud_x + bx1, hud_y + by1, hud_x + bx2, hud_y + by2, act))
        except Exception:
            pass

        # 2. Modo Big Picture: Título, Monitor y botón '▶ INICIAR JUEGO' abajo (wallpaper visible hasta y=h detrás)
        try:
            bot_h = max(120, int(round(158 * scale)))
            title_y = int(round(23 * scale))
            sub_y = int(round(57 * scale))
            pill_y = int(round(76 * scale))
            pill_w = max(180, int(round(248 * scale)))
            pill_h = max(36, int(round(48 * scale)))

            b_key = (
                w,
                bot_h,
                self.ui_title,
                self.ui_status,
                self.ui_status_color,
                fam,
                bool(self._launch_hovered),
                bool(self.ui_launch_disabled)
            )
            bot_strip = self._bottom_overlay_cache.get(b_key)
            if bot_strip is None:
                bot_strip = Image.new("RGBA", (w, bot_h), (0, 0, 0, 0))
                bdraw = ImageDraw.Draw(bot_strip)
                cx = w // 2

                # Título del juego con sombra suave para legibilidad total sobre cualquier wallpaper
                if self.ui_title:
                    bdraw.text((cx + 1, title_y + 1), self.ui_title, font=self._font_title_bp, fill=(0, 0, 0, 215), anchor="mm")
                    bdraw.text((cx, title_y), self.ui_title, font=self._font_title_bp, fill=(248, 250, 252, 255), anchor="mm")

                # Subtítulo (Monitor 2 - SAMSUNG (1920x1080) • Tiempo jugado)
                # Limpiamos emojis fuera de Latin/Geometric que segoeuib.ttf en Pillow renderizaría como '□'
                if self.ui_status:
                    clean_status = clean_pillow_text(self.ui_status, mode="status")
                    bdraw.text((cx + 1, sub_y + 1), clean_status, font=self._font_sub_bp, fill=(0, 0, 0, 215), anchor="mm")
                    bdraw.text((cx, sub_y), clean_status, font=self._font_sub_bp, fill=(*self.ui_status_color, 255), anchor="mm")

                # Píldora '▶ INICIAR JUEGO (A/✕)'
                if self.games:
                    pill_img = render_launch_button_pill(
                        family=fam,
                        hovered=self._launch_hovered,
                        disabled=self.ui_launch_disabled,
                        width=pill_w,
                        height=pill_h
                    )
                    bot_strip.paste(pill_img, (cx - pill_w // 2, pill_y), pill_img)

                if len(self._bottom_overlay_cache) > 16:
                    self._bottom_overlay_cache.clear()
                self._bottom_overlay_cache[b_key] = bot_strip

            bot_y = max(0, h - bot_h - int(round(14 * scale)))
            bg.paste(bot_strip, (0, bot_y), bot_strip)
            if self.games and not self.ui_launch_disabled:
                cx = w // 2
                self.hud_hitboxes.append((cx - pill_w // 2, bot_y + pill_y, cx + pill_w // 2, bot_y + pill_y + pill_h, "launch"))
        except Exception:
            pass

    def _compute_floor_y(self, h: int, size: int) -> int:
        """Calcula la coordenada vertical del suelo de carátulas según modo y escala."""
        if getattr(self, "is_transparent_mode", False):
            return (h + size) // 2
        scale = getattr(self, "display_scale", 1.0)
        if self._is_vertical_stack_active():
            target_floor = int(round(h * 0.62))
            min_floor = size + int(round(56 * scale))
            max_floor = h - int(round(138 * scale))
            if min_floor > max_floor:
                return max(size + 10, (h + size) // 2)
            return max(min_floor, min(max_floor, target_floor))
        if self._use_reflection():
            refl_h = int(size * 0.38)
            target_floor = int(round(h * 0.63))
            min_floor = size + int(round(36 * scale))
            max_floor = h - refl_h - int(round(96 * scale))
            return max(min_floor, min(max_floor, target_floor))
        return (h + size) // 2

    def _draw_outgoing_shelf_3d(self, bg: Image.Image, w: int, floor_y: int, size: int, progress: float):
        """Dibuja el carrusel saliente rotando en 3D hacia arriba (al bajar) o hacia abajo (al subir)."""
        if progress <= 0.02 or not getattr(self, "_outgoing_covers_layer", None):
            return
        if self._outgoing_covers_layer.width != w:
            return

        trans_dir = getattr(self, "shelf_transition_dir", 0)
        body_crop = getattr(self, "_outgoing_body_crop", None)
        if trans_dir != 0 and body_crop is not None and getattr(self, "_outgoing_size", 0) == size:
            tilt_out = min(1.0, (1.0 - progress) ** 0.88)
            tilt_dir_out = -trans_dir
            alpha_out = max(0.0, min(1.0, progress ** 1.75))
            center_x_in_crop = (w / 2.0) - self._outgoing_body_x

            warped_out, mask_out, th_out = render_vertical_shelf_tilt(
                body_crop,
                tilt=tilt_out,
                tilt_dir=tilt_dir_out,
                center_x_in_crop=center_x_in_crop,
                alpha_scale=alpha_out,
                transparent_key_safe=getattr(self, "is_transparent_mode", False),
            )

            travel = (1.0 - progress) * self.shelf_distance * 0.90
            if tilt_dir_out < 0:
                y_bot_out = floor_y - int(round(travel))
                y_draw_out = y_bot_out - th_out
            else:
                y_draw_out = (floor_y - size) + int(round(travel))
                y_bot_out = y_draw_out + th_out

            refl_crop = getattr(self, "_outgoing_refl_crop", None)
            refl_mask = getattr(self, "_outgoing_refl_mask", None)
            if refl_crop is not None and refl_mask is not None and tilt_out < 0.34 and not getattr(self, "is_transparent_mode", False):
                refl_alpha = max(0.0, 1.0 - tilt_out * 3.0) * alpha_out
                if refl_alpha > 0.02:
                    bg.paste(refl_crop, (self._outgoing_body_x, y_bot_out), scale_alpha_mask(refl_mask, refl_alpha))

            bg.paste(warped_out, (self._outgoing_body_x, y_draw_out), mask_out)
            return

        # Fallback si cambió el tamaño de ventana durante la animación
        out_y = floor_y - size + int(round(self.shelf_offset_y - trans_dir * self.shelf_distance))
        if progress >= 0.98 or not self._outgoing_alpha_mask:
            bg.paste(self._outgoing_covers_layer, (0, out_y), self._outgoing_covers_layer)
        else:
            try:
                frame_mask = scale_alpha_mask(self._outgoing_alpha_mask, progress)
                bg.paste(self._outgoing_covers_layer, (0, out_y), frame_mask)
            except Exception:
                bg.paste(self._outgoing_covers_layer, (0, out_y), self._outgoing_covers_layer)

    def _get_incoming_shelf_crops(self, w: int, size: int) -> Tuple[Optional[Image.Image], int, Optional[Image.Image], Optional[Image.Image]]:
        """Construye y cachea la capa recortada de la estantería entrante durante la transición vertical."""
        has_refl = self._use_reflection()
        sig = (
            getattr(self, "_library_load_id", 0),
            getattr(self, "_cache_generation", 0),
            round(self.current_pos, 3),
            len(self.games),
            str(getattr(self, "ui_filter_label", "Todos")),
            w,
            size,
            has_refl,
        )
        cached = getattr(self, "_incoming_shelf_cache", None)
        if cached is not None and cached[0] == sig:
            return cached[1], cached[2], cached[3], cached[4]

        if not has_refl:
            cur_sid = str(getattr(self, "_current_games_shelf_id", "") or "")
            cur_sh = next(
                (sh for sh in self._shelf_stack if str(sh.get("id", "")) == cur_sid),
                None,
            )
            cur_name = str(cur_sh.get("name", "") or getattr(self, "ui_filter_label", "Todos")) if cur_sh else str(getattr(self, "ui_filter_label", "Todos"))
            aligned_int = self._is_vertical_stack_active() and abs(self.current_pos - round(self.current_pos)) <= 0.01
            if aligned_int:
                cached_mid = self._lookup_cached_shelf_mid_override(
                    cur_sid,
                    self.games,
                    int(round(self.current_pos)),
                    w,
                    size,
                    shelf_name=cur_name,
                )
                if cached_mid is not None:
                    self._incoming_shelf_mid_override = None
                    self._incoming_shelf_cache = (sig, cached_mid[0], cached_mid[1], None, None)
                    return cached_mid[0], cached_mid[1], None, None
            body_crop, bx1 = self._extract_body_crop_fast(w, size)
            if aligned_int and body_crop is not None:
                self._cache_hd_strip_from_crop(
                    cur_sid, self.games, int(round(self.current_pos)), w, size, body_crop, bx1, shelf_name=cur_name
                )
            refl_crop, refl_mask = None, None
        else:
            tot_h = int(size * 1.6) + 20
            layer = self._compose_shelf_layer(w, tot_h)
            body_crop, bx1, refl_crop, refl_mask = self._extract_shelf_crops(layer, w, size)
        self._incoming_shelf_mid_override = None
        self._incoming_shelf_cache = (sig, body_crop, bx1, refl_crop, refl_mask)
        return body_crop, bx1, refl_crop, refl_mask

    def _blend_transition_bg(self, base_bg: Image.Image, w: int, h: int, progress: float, allow_outgoing: bool = True) -> Image.Image:
        """Mezcla suavemente el fondo/wallpaper saliente con el entrante durante la transición."""
        prev_bg = getattr(self, "_outgoing_bg", None)
        if (
            allow_outgoing
            and not getattr(self, "is_transparent_mode", False)
            and prev_bg is not None
            and base_bg is not None
            and id(base_bg) != getattr(self, "_outgoing_bg_id", 0)
            and prev_bg.size == (w, h)
            and base_bg.size == (w, h)
            and progress > 0.06
        ):
            if progress >= 0.94:
                return prev_bg.copy()
            blend_t = max(0.0, min(1.0, (1.0 - progress) ** 0.9))
            return Image.blend(prev_bg, base_bg, blend_t)
        return base_bg.copy()

    def _present_frame(self, bg: Image.Image, w: int, h: int):
        """Actualiza el Tkinter Canvas reutilizando el DIB bitmap cuando las dimensiones no cambian."""
        if self.photo_ref is None or getattr(self, "_photo_w", 0) != w or getattr(self, "_photo_h", 0) != h:
            self._photo_w = w
            self._photo_h = h
            self.photo_ref = ImageTk.PhotoImage(bg)
            self.delete("all")
            self.canvas_img_id = self.create_image(0, 0, image=self.photo_ref, anchor="nw")
        else:
            self.photo_ref.paste(bg)

    def _build_stack_backdrop_sig(
        self,
        mode_tag: str,
        bg_key: Any,
        w: int,
        h: int,
        floor_y: int,
        full_size: int,
    ) -> Tuple[Any, ...]:
        """Construye la firma ligera O(1) del fondo + estanterías traseras en reposo."""
        n_shelves = len(self._shelf_stack)
        cur_idx = self._shelf_stack_idx
        rel_sigs = []
        for rel in self._get_visible_neighbor_offsets():
            sh = self._shelf_stack[(cur_idx + rel) % n_shelves]
            sh_id = str(sh.get("id", ""))
            sh_name = str(sh.get("name", "") or "Todos")
            sh_games = sh.get("games") or []
            t_idx = self._get_shelf_center_idx(sh)
            s_sig = self._get_shelf_strip_sig(sh_id, sh_games, t_idx, w, full_size, shelf_name=sh_name)
            rel_sigs.append((rel, s_sig, s_sig in self._shelf_strip_cache))
        return (mode_tag, bg_key, getattr(self, "_cache_generation", 0), w, h, floor_y, full_size, tuple(rel_sigs))

    def _draw_resting_stack_neighbors(self, target: Image.Image, w: int, h: int, floor_y: int, size: int):
        """Pinta en orden de profundidad (-2, +2, -1, +1) todas las estanterías traseras en reposo."""
        n_shelves = len(self._shelf_stack)
        cur_idx = self._shelf_stack_idx
        boxes: List[Tuple[int, int, int, int, int]] = []
        for rel in sorted(self._get_visible_neighbor_offsets(), key=lambda r: abs(r), reverse=True):
            sh = self._shelf_stack[(cur_idx + rel) % n_shelves]
            t_idx = self._get_shelf_center_idx(sh)
            slot_box = self._draw_stack_shelf_slot(
                target,
                sh,
                t_idx,
                float(rel),
                w,
                h,
                floor_y,
                size,
                is_resting=True,
                max_s=2.85,
            )
            if slot_box is not None:
                bx, by, bw, bh = slot_box
                boxes.append((bx, by, bx + bw, by + bh, rel))
        self.shelf_hitboxes = boxes

    def _draw_foreground_stack_shelf(self, target: Image.Image, w: int, floor_y: int, size: int):
        """Pinta el carrusel activo en primer plano (s=0) y registra sus zonas de clic."""
        if self.games:
            pos_y = floor_y - size
            for i, pos_x, w_img, w_w in self._iter_visible_cover_slots(w, size):
                self._composite_rgba(target, w_img, pos_x, pos_y)
                self.hitboxes.append((pos_x, pos_y, pos_x + w_w, pos_y + size, i))
        else:
            lbl = getattr(self, "ui_filter_label", "Todos")
            card, _, _ = self._get_empty_shelf_flat_card(lbl, size, has_reflection=False)
            cx = (w - card.width) // 2
            cy = floor_y - size
            self._composite_rgba(target, card, cx, cy)
            self._empty_card_hitbox = (cx, cy, cx + card.width, cy + card.height)

    def _draw_vertical_stack_frame(
        self,
        bg: Optional[Image.Image],
        w: int,
        h: int,
        floor_y: int,
        size: int,
        is_vertical_anim: bool,
        progress: float,
        dir_override: int = 0,
        bg_builder: Any = None,
    ) -> Optional[Image.Image]:
        """
        Renderiza la pila 3D vertical completa en Orden de Pintor (Z-order: fondo -> primer plano):
          - En reposo: dibuja -2, +2, -1, +1 en segundo plano cacheados (0 ms tilt), y al frente (s=0) nítido.
          - En transición vertical: desliza todas las estanterías de forma continua por el túnel 3D (s = rel + dir*progress).
          - En Modo Mini transparente: compone sobre capa RGBA limpia y aplica corte sin halos al finalizar.
        """
        n_shelves = len(self._shelf_stack)
        cur_idx = self._shelf_stack_idx
        if n_shelves <= 0:
            return bg if bg is not None else (bg_builder() if bg_builder is not None else None)

        is_trans = bool(getattr(self, "is_transparent_mode", False))

        if is_vertical_anim and progress > 0.008:
            if dir_override != 0:
                dir_sign = 1 if dir_override > 0 else -1
            else:
                trans_dir = getattr(self, "shelf_transition_dir", 0)
                dir_sign = 1 if trans_dir >= 0 else -1
            if n_shelves == 2:
                rels = [-dir_sign, 0]
                max_s = 1.85
            elif n_shelves in (3, 4):
                rels = [-2, -1, 0, 1] if dir_sign > 0 else [-1, 0, 1, 2]
                max_s = 2.0
            else:
                rels = [-3, -2, -1, 0, 1, 2] if dir_sign > 0 else [-2, -1, 0, 1, 2, 3]
                max_s = 2.85

            slots = [(rel, float(rel) + float(dir_sign) * progress) for rel in rels]
            slots.sort(key=lambda item: abs(item[1]), reverse=True)

            out_body = getattr(self, "_outgoing_body_crop", None)
            out_bx1 = getattr(self, "_outgoing_body_x", 0)
            out_valid = (out_body is not None and getattr(self, "_outgoing_size", 0) == size)
            out_override = (out_body, out_bx1) if out_valid else None

            # Precálculo paralelo multi-hilo de las proyecciones BILINEAR 1.0x HD (Pillow libera el GIL en C)
            in_crops = None
            if any(rel == 0 and abs(s) > 0.012 for rel, s in slots):
                in_crops = self._get_incoming_shelf_crops(w, size)

            warp_jobs = []
            for rel, s in slots:
                if rel == 0 and abs(s) <= 0.012:
                    continue
                scale_d, tilt, tilt_dir, alpha, bright, _ = self._eval_stack_slot_params(s, size, max_s=max_s)
                if alpha <= 0.12:
                    continue
                sh = self._shelf_stack[(cur_idx + rel) % n_shelves]
                src_strip = None
                cx_in_strip = 0.0
                strip_scale = 1.0
                if rel == 0:
                    if in_crops is not None and in_crops[0] is not None:
                        src_strip = in_crops[0]
                        cx_in_strip = (w / 2.0) - float(in_crops[1])
                elif rel == -dir_sign:
                    sh_id = str(sh.get("id", ""))
                    out_sid = getattr(self, "_outgoing_shelf_id", None)
                    use_out = out_override if (dir_override == 0 or out_sid is None or sh_id == out_sid) else None
                    if use_out is not None and use_out[0] is not None:
                        src_strip = use_out[0]
                        cx_in_strip = (w / 2.0) - float(use_out[1])
                    else:
                        t_idx = self._get_shelf_center_idx(sh)
                        s_res = self._get_bg_shelf_strip(sh, t_idx, w, size, allow_disk=False)
                        if s_res is not None:
                            src_strip, cx_in_strip, strip_scale = s_res
                else:
                    t_idx = self._get_shelf_center_idx(sh)
                    s_res = self._get_bg_shelf_strip(sh, t_idx, w, size, allow_disk=False)
                    if s_res is not None:
                        src_strip, cx_in_strip, strip_scale = s_res
                if src_strip is not None:
                    rel_scale = scale_d / max(0.1, strip_scale)
                    warp_jobs.append((rel, src_strip, cx_in_strip, rel_scale, tilt, tilt_dir, alpha, bright))

            precomputed_warps: Dict[int, Tuple[Any, int, int, float, int]] = {}
            slot_band_plans = []
            if len(warp_jobs) >= 2:
                executor = self._get_warp_executor()
                for (rel, src_strip, cx_in_strip, rel_scale, tilt, tilt_dir, alpha, bright) in warp_jobs:
                    plan = prepare_vertical_tilt_bands(
                        src_strip,
                        tilt=tilt,
                        tilt_dir=tilt_dir,
                        center_x_in_crop=cx_in_strip,
                        alpha_scale=alpha,
                        brightness_scale=bright,
                        max_angle_rad=1.15,
                        transparent_key_safe=is_trans,
                        out_scale=rel_scale,
                    )
                    if plan is None:
                        continue
                    src_rgba, out_w, th, lut, bands = plan
                    band_futs = [
                        (
                            y0_band,
                            executor.submit(
                                render_vertical_shelf_tilt_band,
                                src_rgba,
                                out_w,
                                band_h,
                                coeffs,
                                lut,
                                Image.Resampling.BILINEAR,
                            ),
                        )
                        for (y0_band, band_h, coeffs) in bands
                    ]
                    slot_band_plans.append((rel, out_w, th, cx_in_strip, src_strip.width, band_futs))

            # Construimos el lienzo base MIENTRAS los núcleos calculan los warps en paralelo (solapamiento 0 ms)
            if bg is None and bg_builder is not None:
                bg = bg_builder()
            target = Image.new("RGBA", (w, h), (8, 11, 18, 0)) if (is_trans and bg.mode != "RGBA") else bg

            for (rel, out_w, th, cx_in_strip, src_w, band_futs) in slot_band_plans:
                try:
                    bands_done = [(y0_band, fut.result()) for (y0_band, fut) in band_futs]
                    precomputed_warps[rel] = (bands_done, out_w, th, cx_in_strip, src_w)
                except Exception:
                    pass

            for rel, s in slots:
                sh = self._shelf_stack[(cur_idx + rel) % n_shelves]
                if rel == 0:
                    if not self.games:
                        if abs(s) <= 0.012:
                            lbl = str(sh.get("name", "") or getattr(self, "ui_filter_label", "Todos"))
                            card, _, _ = self._get_empty_shelf_flat_card(lbl, size, has_reflection=False)
                            self._composite_rgba(target, card, (w - card.width) // 2, floor_y - size)
                        else:
                            in_body, in_bx1, _, _ = in_crops if in_crops is not None else self._get_incoming_shelf_crops(w, size)
                            if in_body is not None:
                                self._draw_stack_shelf_slot(
                                    target,
                                    sh,
                                    0,
                                    s,
                                    w,
                                    h,
                                    floor_y,
                                    size,
                                    full_body_override=(in_body, in_bx1),
                                    is_resting=False,
                                    max_s=max_s,
                                    precomputed_warp=precomputed_warps.get(rel),
                                )
                        continue
                    if abs(s) <= 0.012:
                        pos_y = floor_y - size
                        for i, pos_x, w_img, w_w in self._iter_visible_cover_slots(w, size):
                            self._composite_rgba(target, w_img, pos_x, pos_y)
                            self.hitboxes.append((pos_x, pos_y, pos_x + w_w, pos_y + size, i))
                    else:
                        in_body, in_bx1, _, _ = in_crops if in_crops is not None else self._get_incoming_shelf_crops(w, size)
                        if in_body is None:
                            continue
                        slot_box = self._draw_stack_shelf_slot(
                            target,
                            sh,
                            int(round(self.current_pos)),
                            s,
                            w,
                            h,
                            floor_y,
                            size,
                            full_body_override=(in_body, in_bx1),
                            is_resting=False,
                            max_s=max_s,
                            precomputed_warp=precomputed_warps.get(rel),
                        )
                        if slot_box is not None:
                            _, y_draw_in, _, th_in = slot_box
                            for i, pos_x, _, w_w in self._iter_visible_cover_slots(w, size):
                                self.hitboxes.append((pos_x, y_draw_in, pos_x + w_w, y_draw_in + th_in, i))
                elif rel == -dir_sign:
                    sh_id = str(sh.get("id", ""))
                    out_sid = getattr(self, "_outgoing_shelf_id", None)
                    use_out = out_override if (dir_override == 0 or out_sid is None or sh_id == out_sid) else None
                    t_idx = self._get_shelf_center_idx(sh)
                    self._draw_stack_shelf_slot(
                        target,
                        sh,
                        t_idx,
                        s,
                        w,
                        h,
                        floor_y,
                        size,
                        full_body_override=use_out,
                        is_resting=False,
                        max_s=max_s,
                        precomputed_warp=precomputed_warps.get(rel),
                    )
                else:
                    t_idx = self._get_shelf_center_idx(sh)
                    self._draw_stack_shelf_slot(
                        target,
                        sh,
                        t_idx,
                        s,
                        w,
                        h,
                        floor_y,
                        size,
                        is_resting=False,
                        max_s=max_s,
                        precomputed_warp=precomputed_warps.get(rel),
                    )
            if target is not bg:
                bg.paste(finalize_transparent_key_frame(target), (0, 0))
            return bg

        if bg is None and bg_builder is not None:
            bg = bg_builder()

        if is_trans and bg.mode != "RGBA":
            backdrop_sig = self._build_stack_backdrop_sig("mini", 0, w, h, floor_y, size)
            cached = self._static_backdrop_cache
            if cached is not None and len(cached) == 3 and cached[0] == backdrop_sig and cached[1].size == (w, h):
                stage_rgba = cached[1]
                stage_rgb = cached[2]
                self.shelf_hitboxes = list(getattr(self, "_cached_shelf_hitboxes", []))
            else:
                stage_rgba = Image.new("RGBA", (w, h), (8, 11, 18, 0))
                self._draw_resting_stack_neighbors(stage_rgba, w, h, floor_y, size)
                self._cached_shelf_hitboxes = list(self.shelf_hitboxes)
                stage_rgb = finalize_transparent_key_frame(stage_rgba)
                self._static_backdrop_cache = (backdrop_sig, stage_rgba, stage_rgb)

            stage_work = stage_rgba.copy()
            self._draw_foreground_stack_shelf(stage_work, w, floor_y, size)
            fg_boxes = self.hitboxes or ([self._empty_card_hitbox] if self._empty_card_hitbox else [])
            if fg_boxes:
                fx1 = max(0, min(b[0] for b in fg_boxes) - 2)
                fy1 = max(0, min(b[1] for b in fg_boxes) - 2)
                fx2 = min(w, max(b[2] for b in fg_boxes) + 2)
                fy2 = min(h, max(b[3] for b in fg_boxes) + 2)
                bg.paste(stage_rgb, (0, 0))
                if fx2 > fx1 and fy2 > fy1:
                    sub_final = finalize_transparent_key_frame(stage_work.crop((fx1, fy1, fx2, fy2)))
                    bg.paste(sub_final, (fx1, fy1))
            else:
                bg.paste(stage_rgb, (0, 0))
            return

        # En reposo Big Picture: pintar fondo estático y luego frente nítido
        self._draw_resting_stack_neighbors(bg, w, h, floor_y, size)
        self._draw_foreground_stack_shelf(bg, w, floor_y, size)

    def redraw(self, force_w: Optional[int] = None, force_h: Optional[int] = None):
        w = force_w or self.winfo_width()
        h = force_h or self.winfo_height()
        if (w < 50 or h < 50) and getattr(self, "last_w", 0) > 50:
            w = self.last_w
            h = self.last_h
        if w < 50 or h < 50:
            return
        self.last_w = w
        self.last_h = h
        self._has_rendered_shelf_once = True

        size = self.base_size
        has_refl = self._use_reflection()
        is_stack = self._is_vertical_stack_active()
        is_trans = bool(getattr(self, "is_transparent_mode", False))
        v_drag_s = (
            getattr(self, "_v_drag_s", 0.0)
            if (self.is_dragging and getattr(self, "_drag_axis", None) == "v")
            else 0.0
        )
        is_v_dragging = abs(v_drag_s) > 0.008
        is_vertical_anim = (
            getattr(self, "is_shelf_animating", False) and getattr(self, "shelf_transition_dir", 0) != 0
        ) or is_v_dragging
        if is_v_dragging:
            progress = min(1.0, abs(v_drag_s))
            drag_dir_sign = -1 if v_drag_s > 0.0 else 1
            offset_y = int(round(drag_dir_sign * progress * max(1, getattr(self, "shelf_distance", 300))))
        else:
            drag_dir_sign = 0
            progress = max(0.0, min(1.0, abs(getattr(self, "shelf_offset_y", 0.0)) / max(1.0, float(getattr(self, "shelf_distance", 300)))))
            offset_y = int(round(getattr(self, "shelf_offset_y", 0.0)))

        if not self.bg_cache or self.bg_cache.size != (w, h):
            self._rebuild_background(w, h)

        floor_y = self._compute_floor_y(h, size)
        self.floor_y = floor_y
        self.hitboxes = []
        self.shelf_hitboxes = []
        self._empty_card_hitbox = None

        n = len(self.games)
        if n > 0:
            center_int = max(0, min(n - 1, int(round(self.current_pos))))
            center_game = self.games[center_int]
            base_bg = self.get_background_for_game(center_game, w, h, floor_y) or self.bg_cache
        else:
            base_bg = self.bg_cache

        if is_stack:
            backdrop_sig = None
            if is_trans:
                bg = base_bg.copy()
                self._draw_vertical_stack_frame(bg, w, h, floor_y, size, is_vertical_anim, progress, dir_override=drag_dir_sign)
                if not is_vertical_anim:
                    backdrop_sig = self._build_stack_backdrop_sig("mini", 0, w, h, floor_y, size)
            elif not is_vertical_anim:
                backdrop_sig = self._build_stack_backdrop_sig("bp", id(base_bg), w, h, floor_y, size)
                cached = self._static_backdrop_cache
                if cached is not None and len(cached) == 2 and cached[0] == backdrop_sig and cached[1].size == (w, h):
                    bg = cached[1].copy()
                    self.shelf_hitboxes = list(getattr(self, "_cached_shelf_hitboxes", []))
                else:
                    bg = base_bg.copy()
                    self._draw_resting_stack_neighbors(bg, w, h, floor_y, size)
                    self._cached_shelf_hitboxes = list(self.shelf_hitboxes)
                    self._static_backdrop_cache = (backdrop_sig, bg.copy())
                self._draw_foreground_stack_shelf(bg, w, floor_y, size)
            else:
                allow_out_bg = not (
                    is_v_dragging
                    and getattr(self, "_outgoing_from_sign", 0) != 0
                    and drag_dir_sign != self._outgoing_from_sign
                )
                bg = self._draw_vertical_stack_frame(
                    None,
                    w,
                    h,
                    floor_y,
                    size,
                    is_vertical_anim,
                    progress,
                    dir_override=drag_dir_sign,
                    bg_builder=lambda: self._blend_transition_bg(base_bg, w, h, progress, allow_outgoing=allow_out_bg),
                )
                prev_bg_ref = getattr(self, "_outgoing_bg", None)
                is_blending_bg = (
                    allow_out_bg
                    and prev_bg_ref is not None
                    and base_bg is not None
                    and id(base_bg) != getattr(self, "_outgoing_bg_id", 0)
                    and progress > 0.06
                )
                if not is_blending_bg and w >= 1200:
                    backdrop_sig = ("anim_corner_hud", id(base_bg), w, h)
            self._draw_overlays(
                bg, w, h,
                static_backdrop_sig=(backdrop_sig if not is_trans else None),
                fast_motion=is_vertical_anim,
            )
            self._present_frame(bg, w, h)
            return

        bg = self._blend_transition_bg(base_bg, w, h, progress) if is_vertical_anim else base_bg.copy()

        # 1. Capa de carátulas de la estantería saliente rotando 3D (modo fila única)
        if is_vertical_anim:
            self._draw_outgoing_shelf_3d(bg, w, floor_y, size, progress)

        # 2. Carrusel actual: en transición vertical rota en 3D hacia su posición; en reposo pinta directo
        drawn_vertical_3d = False
        if is_vertical_anim and progress > 0.008:
            in_body, in_bx1, in_refl, in_refl_mask = self._get_incoming_shelf_crops(w, size)
            if in_body is not None:
                tilt_in = progress
                tilt_dir_in = self.shelf_transition_dir
                alpha_in = 0.05 + 0.95 * ((1.0 - progress) ** 0.90)
                center_x_in_crop = (w / 2.0) - in_bx1

                warped_in, mask_in, th_in = render_vertical_shelf_tilt(
                    in_body,
                    tilt=tilt_in,
                    tilt_dir=tilt_dir_in,
                    center_x_in_crop=center_x_in_crop,
                    alpha_scale=alpha_in,
                    transparent_key_safe=is_trans,
                )

                if tilt_dir_in > 0:
                    y_draw_in = (floor_y - size) + offset_y
                    y_bot_in = y_draw_in + th_in
                else:
                    y_bot_in = floor_y + offset_y
                    y_draw_in = y_bot_in - th_in

                if has_refl and in_refl is not None and in_refl_mask is not None and tilt_in < 0.34:
                    refl_alpha_in = max(0.0, 1.0 - tilt_in * 3.0) * alpha_in
                    if refl_alpha_in > 0.02:
                        bg.paste(in_refl, (in_bx1, y_bot_in), scale_alpha_mask(in_refl_mask, refl_alpha_in))

                bg.paste(warped_in, (in_bx1, y_draw_in), mask_in)
                if n > 0:
                    for i, pos_x, _, w_w in self._iter_visible_cover_slots(w, size):
                        self.hitboxes.append((pos_x, y_draw_in, pos_x + w_w, y_draw_in + th_in, i))
                drawn_vertical_3d = True

        if not drawn_vertical_3d:
            if n == 0:
                lbl = getattr(self, "ui_filter_label", "Todos")
                card, _, _ = self._get_empty_shelf_flat_card(lbl, size, has_reflection=has_refl)
                cx = (w - card.width) // 2
                cy = floor_y - size + offset_y
                bg.paste(card, (cx, cy), card)
                self._empty_card_hitbox = (cx, cy, cx + card.width, cy + card.height)
            else:
                pos_y = floor_y - size + offset_y
                for i, pos_x, w_img, w_w in self._iter_visible_cover_slots(w, size):
                    bg.paste(w_img, (pos_x, pos_y), w_img)
                    self.hitboxes.append((pos_x, pos_y, pos_x + w_w, pos_y + size, i))

        # 3.5. Superposición de HUD superior e inferior sin barras grises (RGBA transparente)
        single_sig = ("single", id(base_bg), w, h, is_trans) if (not is_vertical_anim and not is_trans) else None
        self._draw_overlays(bg, w, h, static_backdrop_sig=single_sig, fast_motion=is_vertical_anim)

        # 4. Actualización eficiente de Tkinter Canvas (sin recrear DIB bitmaps de GDI)
        self._present_frame(bg, w, h)
