import os
from typing import List, Dict, Any, Optional
import tkinter as tk
from tkinter import filedialog
from ui.dialogs.glass_message_box import show_warning, show_error, ask_yes_no
from ui.dialogs.glass_folder_browser import browse_file
import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from core.config import sanitize_game_filename
from core.coverflow_engine import create_procedural_album, create_jewel_case
from core.cover_resolver import resolve_game_cover
from ui.dropdowns import GlassDropdownButton
from ui.controller_hud import get_button_icon_ctk
from ui.dialogs.base_dialog import BaseGlassDialog
from ui.theme import (
    COLOR_TRANS_KEY, COLOR_BG_CARD, COLOR_BG_CARD_SECONDARY, COLOR_BG_DARK,
    COLOR_GLASS_BORDER, COLOR_GLASS_HOVER, COLOR_BORDER_CARD,
    COLOR_CYAN_ACCENT, COLOR_CYAN_BORDER, COLOR_CYAN_GLOW,
    COLOR_IOS_BLUE, COLOR_IOS_BLUE_HOVER, COLOR_IOS_BLUE_BORDER,
    COLOR_BTN_SECONDARY_BG, COLOR_BTN_SECONDARY_HOVER, COLOR_BTN_SECONDARY_BORDER,
    COLOR_BTN_DANGER_BG, COLOR_BTN_DANGER_HOVER, COLOR_BTN_DANGER_BORDER,
    COLOR_TEXT_MAIN, COLOR_TEXT_WHITE, COLOR_TEXT_BRIGHT, COLOR_TEXT_MUTED_LIGHT,
    font_button, font_body, apply_gamepad_focus
)

class AddEditGameDialog(BaseGlassDialog):
    def __init__(self, parent, monitors: List[Dict[str, Any]], game_data: Optional[Dict[str, Any]] = None, callback=None, delete_callback=None, on_close_callback=None):
        title = "Editar Juego" if game_data else "Agregar Juego"
        super().__init__(parent, title=title, width=680, height=640, corner_radius=16)
        self.callback = callback
        self.delete_callback = delete_callback
        self.on_close_callback = on_close_callback
        self.monitors = monitors
        self.game_data = game_data
        self.family = getattr(parent, "_current_controller_family", "xbox")
        
        self.current_cover_path = game_data.get("cover", "") if game_data else ""
        self.current_wallpaper_path = game_data.get("wallpaper", "") if game_data else ""
        self.current_wallpaper_opacity = float(game_data.get("wallpaper_opacity", 0.25)) if game_data else 0.25
        self.current_wallpaper_blur = float(game_data.get("wallpaper_blur", 1.5)) if game_data else 1.5
        self.current_favorite = bool(game_data.get("favorite", False)) if game_data else False
        self.current_status = str(game_data.get("status", "Por jugar") or "Por jugar") if game_data else "Por jugar"
        self.current_platform = str(game_data.get("platform", "PC") or "PC") if game_data else "PC"
        self.current_genre = str(game_data.get("genre", "") or "") if game_data else ""
        self.preview_image_ref = None
        
        self.create_widgets()

    def _start_drag(self, event):
        for dd_name in ("monitor_dropdown", "status_dropdown"):
            if hasattr(self, dd_name) and getattr(getattr(self, dd_name), "_active_dropdown", None):
                try:
                    getattr(self, dd_name)._active_dropdown.destroy()
                    getattr(self, dd_name)._active_dropdown = None
                except Exception:
                    pass
        super()._start_drag(event)

    def destroy(self):
        self._cleanup_temp_preview()
        for dd_name in ("monitor_dropdown", "status_dropdown"):
            if hasattr(self, dd_name) and getattr(getattr(self, dd_name), "_active_dropdown", None):
                try:
                    getattr(self, dd_name)._active_dropdown.destroy()
                    getattr(self, dd_name)._active_dropdown = None
                except Exception:
                    pass
        try:
            self.grab_release()
        except Exception:
            pass
        cb = getattr(self, "on_close_callback", None)
        master = self.master
        super().destroy()
        if cb and master:
            try:
                master.after(50, cb)
            except Exception:
                pass

    def create_widgets(self):
        # Tarjeta principal Apple Glassmorphism con borde sutil 1px y radio 16px
        self.main_card = ctk.CTkFrame(
            self,
            fg_color=COLOR_BG_CARD,
            border_color=COLOR_GLASS_BORDER,
            border_width=1,
            corner_radius=16
        )
        self.main_card.pack(fill="both", expand=True, padx=4, pady=4)
        
        # Cabecera integrada arrastrable
        header_bar = ctk.CTkFrame(self.main_card, fg_color="transparent", height=42)
        header_bar.pack(fill="x", padx=20, pady=(14, 4))
        
        title_text = "⚙  Editar Juego" if self.game_data else "＋  Agregar Juego a la Biblioteca"
        lbl_title = ctk.CTkLabel(
            header_bar,
            text=title_text,
            font=font_button(17),
            text_color=COLOR_TEXT_WHITE
        )
        lbl_title.pack(side="left")

        btn_close_top = ctk.CTkButton(
            header_bar,
            text="✕",
            width=28,
            height=28,
            corner_radius=14,
            fg_color="#242432",
            hover_color="#38384c",
            border_color=COLOR_GLASS_BORDER,
            border_width=1,
            text_color=COLOR_TEXT_MUTED_LIGHT,
            font=font_button(11),
            command=self.destroy
        )
        btn_close_top.pack(side="right")
        
        for w in (header_bar, lbl_title, self.main_card):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._on_drag)

        content_frame = ctk.CTkFrame(self.main_card, fg_color="transparent")
        content_frame.pack(fill="both", expand=True, padx=16, pady=4)
        content_frame.grid_columnconfigure(0, weight=1)
        content_frame.grid_columnconfigure(1, weight=2)
        content_frame.grid_rowconfigure(0, weight=1)
        
        # Panel izquierdo: Previsualización de carátula
        left_frame = ctk.CTkFrame(content_frame, fg_color=COLOR_BG_CARD_SECONDARY, border_color=COLOR_BORDER_CARD, border_width=1.0, corner_radius=16)
        left_frame.grid(row=0, column=0, padx=(0, 10), pady=8, sticky="nsew")
        
        ctk.CTkLabel(left_frame, text="Carátula 3D", font=font_button(14), text_color=COLOR_TEXT_BRIGHT).pack(pady=(12, 4))
        
        sf = max(1.0, min(1.35, getattr(self, "scale_factor", 1.0)))
        self._cover_canvas_w = int(round(180 * sf))
        self._cover_canvas_h = int(round(220 * sf))
        self.cover_canvas = tk.Canvas(
            left_frame,
            width=self._cover_canvas_w,
            height=self._cover_canvas_h,
            bg=COLOR_BG_DARK,
            highlightthickness=0,
            cursor="hand2",
        )
        self.cover_canvas.pack(pady=4)
        self.cover_canvas.bind("<Button-1>", lambda e: self.download_online_hd_cover())

        ctk.CTkLabel(left_frame, text="Clic para cambiar arte", font=font_body(10), text_color="#64748b").pack(pady=(0, 4))

        self.btn_online = ctk.CTkButton(
            left_frame, text="🎨 Arte / Wallpaper ", image=get_button_icon_ctk("x", self.family, size=18), compound="right",
            width=180, height=34,
            fg_color=COLOR_IOS_BLUE, hover_color=COLOR_IOS_BLUE_HOVER, border_color=COLOR_IOS_BLUE_BORDER, border_width=1.0,
            corner_radius=17, text_color=COLOR_TEXT_WHITE, font=font_button(11),
            command=self.download_online_hd_cover
        )
        self.btn_online.pack(pady=(4, 4))

        self.btn_cover = ctk.CTkButton(
            left_frame, text="📁 Archivo local... ", width=180, height=32,
            fg_color="#1e2434", hover_color="#2a3348", border_color="#333d52", border_width=1.0,
            corner_radius=16, text_color=COLOR_TEXT_MUTED_LIGHT, font=font_button(11),
            command=self.browse_cover
        )
        self.btn_cover.pack(pady=(2, 4))

        self.btn_auto_wallpaper = ctk.CTkButton(
            left_frame, text="⚡ Fondo 16:9 Auto ", width=180, height=30,
            fg_color="#142838", hover_color="#1e3d54", border_color="#2b597b", border_width=1.0,
            corner_radius=15, text_color="#38bdf8", font=font_button(11),
            command=self.download_auto_wallpaper
        )
        self.btn_auto_wallpaper.pack(pady=(2, 6))

        # Panel derecho: Configuración del juego
        right_frame = ctk.CTkFrame(content_frame, fg_color=COLOR_BG_CARD_SECONDARY, border_color=COLOR_BORDER_CARD, border_width=1.0, corner_radius=16)
        right_frame.grid(row=0, column=1, padx=(6, 0), pady=8, sticky="nsew")
        right_frame.grid_columnconfigure(1, weight=1)
        
        # Título del juego
        ctk.CTkLabel(right_frame, text="Nombre:").grid(row=0, column=0, padx=12, pady=(15, 8), sticky="w")
        self.name_entry = ctk.CTkEntry(
            right_frame, placeholder_text="Ej. Assassin's Creed",
            fg_color=COLOR_BG_DARK, border_color=COLOR_GLASS_HOVER, corner_radius=12, text_color=COLOR_TEXT_MAIN
        )
        self.name_entry.grid(row=0, column=1, padx=(0, 12), pady=(15, 8), sticky="ew")
        
        # Ruta del ejecutable
        ctk.CTkLabel(right_frame, text="Ejecutable:").grid(row=1, column=0, padx=12, pady=8, sticky="w")
        self.path_entry = ctk.CTkEntry(
            right_frame, placeholder_text="C:/Juegos/.../game.exe",
            fg_color=COLOR_BG_DARK, border_color=COLOR_GLASS_HOVER, corner_radius=12, text_color=COLOR_TEXT_MAIN
        )
        self.path_entry.grid(row=1, column=1, padx=(0, 12), pady=8, sticky="ew")
        
        self.btn_browse_exe = ctk.CTkButton(
            right_frame, text="Explorar .exe... ", image=get_button_icon_ctk("y", self.family, size=16), compound="right",
            width=135, height=30,
            fg_color="#222838", hover_color="#2d354a", border_color="#343f55", border_width=1.0,
            corner_radius=15, text_color=COLOR_TEXT_BRIGHT, font=font_body(12),
            command=self.browse_exe
        )
        self.btn_browse_exe.grid(row=2, column=1, padx=(0, 12), pady=(0, 8), sticky="e")

        # Argumentos opcionales de lanzamiento
        ctk.CTkLabel(right_frame, text="Argumentos:").grid(row=3, column=0, padx=12, pady=6, sticky="w")
        self.args_entry = ctk.CTkEntry(
            right_frame, placeholder_text="Opcional: ej. -dx11 -skipintro",
            fg_color=COLOR_BG_DARK, border_color=COLOR_GLASS_HOVER, corner_radius=12, text_color=COLOR_TEXT_MAIN
        )
        self.args_entry.grid(row=3, column=1, padx=(0, 12), pady=6, sticky="ew")
        
        # Monitor
        ctk.CTkLabel(right_frame, text="Monitor:").grid(row=4, column=0, padx=12, pady=8, sticky="w")
        monitor_options = [
            f"Monitor {m['id']} - {m['name']} ({m['rect'][2]-m['rect'][0]}x{m['rect'][3]-m['rect'][1]})" 
            for m in self.monitors
        ]
        if not monitor_options:
            monitor_options = ["Monitor 0 - Predeterminado"]
            
        initial_monitor = monitor_options[0]
        if self.game_data:
            target_id = self.game_data.get("monitor", 0)
            for opt in monitor_options:
                if f"Monitor {target_id} " in opt or f"Monitor {target_id}-" in opt:
                    initial_monitor = opt
                    break
        else:
            lib = getattr(self.master, "library", None)
            master_games = getattr(lib, "games", None) or getattr(self.master, "games", [])
            if master_games:
                pref_id = master_games[0].get("monitor", 0)
                for opt in monitor_options:
                    if f"Monitor {pref_id} " in opt or f"Monitor {pref_id}-" in opt:
                        initial_monitor = opt
                        break
                    
        self.monitor_var = ctk.StringVar(value=initial_monitor)
        self.monitor_dropdown = GlassDropdownButton(
            right_frame,
            values=monitor_options,
            variable=self.monitor_var,
            width=240,
            height=32,
            item_icon="🖥  "
        )
        self.monitor_dropdown.grid(row=4, column=1, padx=(0, 12), pady=8, sticky="ew")
        
        # Estado del juego
        ctk.CTkLabel(right_frame, text="Estado:").grid(row=5, column=0, padx=12, pady=5, sticky="w")
        status_options = ["Por jugar", "Jugando", "Completado", "Abandonado"]
        init_st = self.current_status if self.current_status in status_options else "Por jugar"
        self.status_var = ctk.StringVar(value=init_st)
        self.status_dropdown = GlassDropdownButton(
            right_frame,
            values=status_options,
            variable=self.status_var,
            width=240,
            height=30,
            item_icon="⏳  "
        )
        self.status_dropdown.grid(row=5, column=1, padx=(0, 12), pady=5, sticky="ew")

        # Género del juego
        ctk.CTkLabel(right_frame, text="Género:").grid(row=6, column=0, padx=12, pady=5, sticky="w")
        self.genre_entry = ctk.CTkEntry(
            right_frame, placeholder_text="Ej. Acción, RPG, Aventura...",
            fg_color=COLOR_BG_DARK, border_color=COLOR_GLASS_HOVER, corner_radius=12, text_color=COLOR_TEXT_MAIN
        )
        if self.current_genre:
            self.genre_entry.insert(0, self.current_genre)
        self.genre_entry.grid(row=6, column=1, padx=(0, 12), pady=5, sticky="ew")

        # Plataforma del juego
        ctk.CTkLabel(right_frame, text="Plataforma:").grid(row=7, column=0, padx=12, pady=5, sticky="w")
        self.platform_entry = ctk.CTkEntry(
            right_frame, placeholder_text="Ej. PC, Steam, Epic, GOG...",
            fg_color=COLOR_BG_DARK, border_color=COLOR_GLASS_HOVER, corner_radius=12, text_color=COLOR_TEXT_MAIN
        )
        self.platform_entry.insert(0, self.current_platform or "PC")
        self.platform_entry.grid(row=7, column=1, padx=(0, 12), pady=5, sticky="ew")

        # Listas y Colecciones
        ctk.CTkLabel(right_frame, text="Listas/Colección:").grid(row=8, column=0, padx=12, pady=5, sticky="w")
        from core.collections_service import get_game_collections
        self.collections_entry = ctk.CTkEntry(
            right_frame, placeholder_text="Ej. Cooperativos, Backlog...",
            fg_color=COLOR_BG_DARK, border_color=COLOR_GLASS_HOVER, corner_radius=12, text_color=COLOR_TEXT_MAIN
        )
        cur_colls = ", ".join(get_game_collections(self.game_data)) if self.game_data else ""
        self.collections_entry.insert(0, cur_colls)
        self.collections_entry.grid(row=8, column=1, padx=(0, 12), pady=5, sticky="ew")

        # Opciones y Favorito
        check_box = ctk.CTkFrame(right_frame, fg_color="transparent")
        check_box.grid(row=9, column=0, columnspan=2, padx=12, pady=6, sticky="w")

        self.favorite_var = ctk.BooleanVar(value=self.current_favorite)
        self.favorite_check = ctk.CTkCheckBox(check_box, text="⭐ Favorito", variable=self.favorite_var)
        self.favorite_check.pack(side="left", padx=(0, 16))

        self.priority_var = ctk.BooleanVar(value=self.game_data.get("high_priority", True) if self.game_data else True)
        self.priority_check = ctk.CTkCheckBox(check_box, text="Prioridad 'Alta' (Win32)", variable=self.priority_var)
        self.priority_check.pack(side="left")
        
        # Botones inferiores Glassmorphism (Píldoras iOS emblemáticas)
        btn_frame = ctk.CTkFrame(self.main_card, fg_color="transparent")
        btn_frame.pack(fill="x", padx=20, pady=(8, 18))
        
        self.btn_delete = None
        if self.game_data and self.delete_callback:
            self.btn_delete = ctk.CTkButton(
                btn_frame, text="🗑  Eliminar Juego ", image=get_button_icon_ctk("a", self.family, size=18), compound="right",
                width=160, height=38,
                fg_color=COLOR_BTN_DANGER_BG, hover_color=COLOR_BTN_DANGER_HOVER, border_color=COLOR_BTN_DANGER_BORDER, border_width=1.2,
                corner_radius=19, text_color=COLOR_TEXT_WHITE, font=font_button(12),
                command=self.confirm_delete
            )
            self.btn_delete.pack(side="left")

        self.btn_cancel = ctk.CTkButton(
            btn_frame, text="Cancelar ", image=get_button_icon_ctk("b", self.family, size=20), compound="right",
            width=125, height=38,
            fg_color=COLOR_BTN_SECONDARY_BG, hover_color=COLOR_BTN_SECONDARY_HOVER, border_color=COLOR_BTN_SECONDARY_BORDER, border_width=1.0,
            corner_radius=19, text_color=COLOR_TEXT_MUTED_LIGHT, font=font_body(12),
            command=self.destroy
        )
        self.btn_cancel.pack(side="right", padx=(10, 0))
        
        self.btn_save = ctk.CTkButton(
            btn_frame, text="Guardar ", image=get_button_icon_ctk("start", self.family, size=20), compound="right",
            width=135, height=38,
            fg_color=COLOR_IOS_BLUE, hover_color=COLOR_IOS_BLUE_HOVER, border_color=COLOR_IOS_BLUE_BORDER, border_width=1.2,
            corner_radius=19, text_color=COLOR_TEXT_WHITE, font=font_button(12),
            command=self.save
        )
        self.btn_save.pack(side="right")

        self._nav_controls = [
            ("btn", self.btn_online, lambda: self.download_online_hd_cover()),
            ("btn", self.btn_cover, lambda: self.browse_cover()),
            ("btn", self.btn_auto_wallpaper, lambda: self.download_auto_wallpaper()),
            ("entry", self.name_entry, lambda: self._open_keyboard_for_entry(self.name_entry, "Nombre del Juego")),
            ("entry", self.path_entry, lambda: self._open_keyboard_for_entry(self.path_entry, "Ruta del Ejecutable")),
            ("btn", self.btn_browse_exe, lambda: self.browse_exe()),
            ("entry", self.args_entry, lambda: self._open_keyboard_for_entry(self.args_entry, "Parámetros de Ejecución")),
            ("dropdown", self.monitor_dropdown, lambda: self.monitor_dropdown._toggle_dropdown()),
            ("dropdown", self.status_dropdown, lambda: self.status_dropdown._toggle_dropdown()),
            ("entry", self.genre_entry, lambda: self._open_keyboard_for_entry(self.genre_entry, "Género del Juego")),
            ("entry", self.platform_entry, lambda: self._open_keyboard_for_entry(self.platform_entry, "Plataforma")),
            ("entry", self.collections_entry, lambda: self._open_keyboard_for_entry(self.collections_entry, "Listas y Colecciones")),
            ("check", self.favorite_check, lambda: self.favorite_check.toggle()),
            ("check", self.priority_check, lambda: self.priority_check.toggle()),
            ("btn", self.btn_save, lambda: self.save()),
            ("btn", self.btn_cancel, lambda: self.destroy()),
        ]
        if self.btn_delete is not None:
            self._nav_controls.append(("btn", self.btn_delete, lambda: self.confirm_delete()))
        self._focused_idx = 0
        self._update_focus_visuals()
        self.after(50, self._update_focus_visuals)
        
        if self.game_data:
            self.name_entry.insert(0, self.game_data.get("name", ""))
            self.path_entry.insert(0, self.game_data.get("path", ""))
            if self.game_data.get("launch_args"):
                self.args_entry.insert(0, self.game_data.get("launch_args", ""))
            
        self._temp_preview_cover = None
        self.update_cover_preview()
        
    def update_cover_preview(self):
        size = 140
        refl_h = 60
        tot_h = size + refl_h
        
        if self.current_cover_path and os.path.isfile(self.current_cover_path):
            try:
                with Image.open(self.current_cover_path) as im_raw:
                    raw_img = im_raw.copy().convert("RGBA")
            except Exception:
                raw_img = create_procedural_album(self.name_entry.get() or "Juego", size=200)
        else:
            raw_img = create_procedural_album(self.name_entry.get() or "Juego", size=200)
            
        jewel = create_jewel_case(raw_img, size=size)
        refl = jewel.transpose(Image.Transpose.FLIP_TOP_BOTTOM).resize((size, refl_h), Image.Resampling.BILINEAR)
        mask = Image.new('L', (size, refl_h), 0)
        m_draw = ImageDraw.Draw(mask)
        for y in range(refl_h):
            m_draw.line([(0, y), (size, y)], fill=int(((1.0 - (y / refl_h)) ** 1.6) * 115))
        refl.putalpha(mask)
        
        preview = Image.new('RGBA', (180, 220), (13, 15, 20, 255))
        preview.paste(jewel, (20, 10))
        preview.paste(refl, (20, 10 + size), refl)

        target_w = getattr(self, "_cover_canvas_w", 180)
        target_h = getattr(self, "_cover_canvas_h", 220)
        if (target_w, target_h) != (180, 220):
            preview = preview.resize((target_w, target_h), Image.Resampling.BILINEAR)

        self.preview_image_ref = ImageTk.PhotoImage(preview)
        self.cover_canvas.delete("all")
        self.cover_canvas.create_image(0, 0, image=self.preview_image_ref, anchor="nw")

    def auto_fill_name_from_exe(self):
        exe_path = self.path_entry.get().strip()
        if not exe_path:
            return
        from core.emulator_service import detect_system_for_file, clean_rom_name, get_emulator_for_system
        sys_info = detect_system_for_file(exe_path)
        if sys_info:
            clean_name = clean_rom_name(exe_path)
            if not self.name_entry.get().strip():
                self.name_entry.insert(0, clean_name)
            if hasattr(self, "platform_entry"):
                self.platform_entry.delete(0, 'end')
                self.platform_entry.insert(0, sys_info["name"])
            if hasattr(self, "genre_entry") and not self.genre_entry.get().strip():
                self.genre_entry.insert(0, sys_info.get("default_genre", "Acción y Aventura"))
            if hasattr(self, "args_entry") and not self.args_entry.get().strip():
                emu_info = get_emulator_for_system(sys_info["id"])
                if emu_info and emu_info.get("args_template"):
                    self.args_entry.insert(0, emu_info["args_template"])
        else:
            if not self.name_entry.get().strip():
                base = os.path.basename(exe_path)
                name = os.path.splitext(base)[0]
                self.name_entry.insert(0, name)
        if not self.current_cover_path or not os.path.isfile(self.current_cover_path):
            self.autodetect_cover()

    def browse_exe(self):
        cur_p = self.path_entry.get().strip()
        from core.emulator_service import get_all_supported_rom_extensions
        rom_exts = get_all_supported_rom_extensions()
        allowed_exts = [".exe", ".bat", ".cmd", ".lnk"] + rom_exts
        filename = browse_file(parent=self, title="Seleccionar Ejecutable o ROM de Juego", initial_dir=cur_p, file_extensions=allowed_exts)
        if filename:
            self.path_entry.delete(0, 'end')
            self.path_entry.insert(0, filename)
            self.auto_fill_name_from_exe()

    def download_auto_wallpaper(self):
        """Descarga automáticamente el fondo oficial 16:9 en alta resolución desde SteamGridDB o web."""
        name = self.name_entry.get().strip()
        if not name:
            show_warning("Fondo Automático", "Escribe primero el nombre del juego.", parent=self)
            return

        from core.steamgriddb_client import fetch_steamgriddb_best_assets
        from core.cover_downloader import download_and_save_wallpaper, search_wallpaper_candidates
        from core.config import WALLPAPERS_DIR, sanitize_game_filename

        safe_name = sanitize_game_filename(name)
        target_wp = os.path.join(WALLPAPERS_DIR, f"{safe_name}_wallpaper.png")

        self.btn_auto_wallpaper.configure(text="Descargando...", state="disabled")
        self.update_idletasks()
        self.start_bg_task()

        def _worker():
            success = False
            try:
                # 1. SteamGridDB Hero oficial
                assets = fetch_steamgriddb_best_assets(name)
                if assets and assets.get("hero_url"):
                    if download_and_save_wallpaper(assets["hero_url"], target_wp):
                        success = True

                # 2. Fallback: búsqueda de wallpapers 1080p
                if not success:
                    cands = search_wallpaper_candidates(name, max_results=3)
                    for c in cands:
                        p_url = c.get("poster_url")
                        if p_url and download_and_save_wallpaper(p_url, target_wp):
                            success = True
                            break
            except Exception:
                success = False
            finally:
                def _on_done(ok=success):
                    if not self.winfo_exists():
                        return
                    if ok and os.path.isfile(target_wp):
                        self.current_wallpaper_path = target_wp
                        self.btn_auto_wallpaper.configure(text="✓ Fondo Aplicado", state="normal")
                        from ui.dialogs.glass_message_box import show_info
                        show_info("Fondo 16:9 Descargado", f"Se descargó y aplicó un fondo panorámico en alta definición para '{name}'.", parent=self)
                    else:
                        self.btn_auto_wallpaper.configure(text="⚡ Fondo 16:9 Auto", state="normal")
                        show_warning("Fondo No Encontrado", f"No se encontró un fondo 16:9 automático para '{name}'. Puedes buscarlo con 'Arte / Wallpaper'.", parent=self)

                self.finish_bg_task(_on_done)

        import threading
        threading.Thread(target=_worker, daemon=True).start()

    def browse_cover(self):
        cur_c = self.current_cover_path
        filename = browse_file(
            parent=self,
            title="Seleccionar Imagen de Carátula",
            initial_dir=cur_c,
            file_extensions=[".png", ".jpg", ".jpeg", ".ico", ".webp"]
        )
        if filename:
            self.current_cover_path = filename
            self.update_cover_preview()

    def autodetect_cover(self):
        from core.config import COVERS_DIR
        exe_path = self.path_entry.get().strip()
        name = self.name_entry.get().strip() or "Juego"
        safe_name = "".join(c for c in name if c.isalnum() or c in (' ', '_', '-')).strip() or "game"
        preview_target = os.path.join(COVERS_DIR, f"_preview_{safe_name}.png")
        fake_game = {"name": name, "path": exe_path}
        detected = resolve_game_cover(fake_game, force_rescan=True, target_path=preview_target)
        if detected and os.path.isfile(detected):
            self._temp_preview_cover = detected
            self.current_cover_path = detected
            self.update_cover_preview()

    def download_online_hd_cover(self):
        """Abre el selector interactivo de carátulas y wallpapers 16:9 encontrados en Google, Steam y GOG."""
        name = self.name_entry.get().strip()
        if not name:
            show_warning("Descargar Carátula", "Escribe primero el nombre del juego en el campo 'Nombre'.", parent=self)
            return

        def _on_cover_chosen(new_path: str):
            if new_path and os.path.isfile(new_path):
                self.current_cover_path = new_path
                self._temp_preview_cover = None
                self.update_cover_preview()

        def _on_wp_chosen(new_wp: str, wp_op: float, wp_blur: float = 1.5):
            self.current_wallpaper_path = new_wp or ""
            self.current_wallpaper_opacity = float(wp_op)
            self.current_wallpaper_blur = float(wp_blur)

        from ui.dialogs.cover_picker_dialog import CoverPickerDialog
        CoverPickerDialog(
            self,
            initial_query=name,
            game_name=name,
            on_selected_callback=_on_cover_chosen,
            on_wallpaper_selected_callback=_on_wp_chosen,
            initial_wallpaper_opacity=self.current_wallpaper_opacity,
            initial_wallpaper_blur=self.current_wallpaper_blur,
            current_wallpaper_path=self.current_wallpaper_path
        )

    def _update_focus_visuals(self):
        controls = getattr(self, "_nav_controls", [])
        for i, (kind, widget, _) in enumerate(controls):
            if not widget or not widget.winfo_exists():
                continue
            is_foc = (i == self._focused_idx)
            if self.btn_delete is not None and widget == self.btn_delete:
                apply_gamepad_focus(widget, is_foc, role="danger")
            elif widget in (self.btn_online, self.btn_save):
                apply_gamepad_focus(widget, is_foc, role="primary")
            elif kind == "dropdown":
                apply_gamepad_focus(widget, is_foc, role="dropdown")
            elif kind == "btn":
                apply_gamepad_focus(widget, is_foc, role="secondary")
            elif kind == "entry":
                apply_gamepad_focus(widget, is_foc, role="entry")
            elif kind == "check":
                apply_gamepad_focus(widget, is_foc, role="check")

    def _get_nav_target(self, cur_idx: int, direction: str) -> int:
        """Navegación espacial 2D bidireccional optimizada para mando de consola."""
        has_del = (self.btn_delete is not None)
        save_idx = 14
        cancel_idx = 15
        del_idx = 16 if has_del else -1
        last_right = 13

        if direction == "up":
            if cur_idx == 0:
                return del_idx if has_del else cancel_idx
            elif cur_idx in (1, 2):
                return cur_idx - 1
            elif cur_idx == 3:
                return save_idx
            elif 4 <= cur_idx <= last_right:
                return cur_idx - 1
            elif cur_idx in (save_idx, cancel_idx, del_idx):
                return last_right

        elif direction == "down":
            if cur_idx in (0, 1):
                return cur_idx + 1
            elif cur_idx == 2:
                return del_idx if has_del else cancel_idx
            elif 3 <= cur_idx < last_right:
                return cur_idx + 1
            elif cur_idx == last_right:
                return save_idx
            elif cur_idx in (save_idx, cancel_idx, del_idx):
                return 3

        elif direction == "left":
            if cur_idx in (0, 1, 2):
                return cur_idx
            elif 3 <= cur_idx <= 5:
                return 0
            elif 6 <= cur_idx <= 9:
                return 1
            elif 10 <= cur_idx <= last_right:
                return 2
            elif cur_idx == save_idx:
                return del_idx if has_del else 2
            elif cur_idx == cancel_idx:
                return save_idx
            elif cur_idx == del_idx:
                return del_idx

        elif direction == "right":
            if cur_idx == 0:
                return 3
            elif cur_idx == 1:
                return 6
            elif cur_idx == 2:
                return 10
            elif 3 <= cur_idx <= last_right:
                return cur_idx
            elif cur_idx == save_idx:
                return cancel_idx
            elif cur_idx == cancel_idx:
                return cancel_idx
            elif cur_idx == del_idx:
                return save_idx

        return cur_idx

    def handle_gamepad_input(self, inputs: Dict[str, Any], prev_inputs: Dict[str, Any]) -> bool:
        if (inputs.get("b", False) and not prev_inputs.get("b", False)) or \
           (inputs.get("back", False) and not prev_inputs.get("back", False)):
            self._cleanup_temp_preview()
            self.destroy()
            return True
        if inputs.get("start", False) and not prev_inputs.get("start", False):
            self.save()
            return True
        if inputs.get("x", False) and not prev_inputs.get("x", False):
            self.download_online_hd_cover()
            return True
        if inputs.get("y", False) and not prev_inputs.get("y", False):
            self.browse_exe()
            return True

        controls = getattr(self, "_nav_controls", [])
        if not controls:
            return False

        moved = False
        new_idx = self._focused_idx

        if inputs.get("up", False) and not prev_inputs.get("up", False):
            new_idx = self._get_nav_target(self._focused_idx, "up")
            moved = True
        elif inputs.get("down", False) and not prev_inputs.get("down", False):
            new_idx = self._get_nav_target(self._focused_idx, "down")
            moved = True
        elif inputs.get("left", False) and not prev_inputs.get("left", False):
            new_idx = self._get_nav_target(self._focused_idx, "left")
            moved = True
        elif inputs.get("right", False) and not prev_inputs.get("right", False):
            new_idx = self._get_nav_target(self._focused_idx, "right")
            moved = True

        if moved:
            if 0 <= new_idx < len(controls):
                self._focused_idx = new_idx
                self._update_focus_visuals()
                try:
                    from core.feedback import feedback_click
                    feedback_click()
                except Exception:
                    pass
            return True

        if inputs.get("a", False) and not prev_inputs.get("a", False):
            _, widget, action = controls[self._focused_idx]
            if action:
                action()
            elif widget:
                try:
                    widget.focus_set()
                except Exception:
                    pass
            return True
        return False

    def _cleanup_temp_preview(self):
        tmp = getattr(self, "_temp_preview_cover", None)
        if tmp and os.path.isfile(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
            self._temp_preview_cover = None

    def _open_keyboard_for_entry(self, entry_widget: ctk.CTkEntry, title: str):
        from ui.dialogs.on_screen_keyboard import prompt_on_screen_keyboard
        def _on_confirm(new_val: str):
            entry_widget.delete(0, "end")
            entry_widget.insert(0, new_val)
            if entry_widget == self.path_entry:
                self.auto_fill_name_from_exe()
        prompt_on_screen_keyboard(self, title=title, initial_text=entry_widget.get(), on_confirm=_on_confirm)

    def save(self):
        from core.config import COVERS_DIR
        name = self.name_entry.get().strip()
        path = self.path_entry.get().strip()
        launch_args = self.args_entry.get().strip() if hasattr(self, "args_entry") else ""
        monitor_str = self.monitor_var.get()
        high_priority = self.priority_var.get()
        
        if not name or not path:
            show_error("Error de Validación", "Debes ingresar un nombre y la ruta del ejecutable.", parent=self)
            return
            
        monitor_index = 0
        if "Monitor " in monitor_str:
            try:
                monitor_index = int(monitor_str.split("Monitor ")[1].split(" - ")[0].split(" ")[0])
            except Exception:
                pass
                
        if not self.current_cover_path:
            self.autodetect_cover()

        # 1. Asegurar persistencia de la carátula en la carpeta covers/
        safe_name = sanitize_game_filename(name)
        if getattr(self, "_temp_preview_cover", None) and self.current_cover_path == self._temp_preview_cover:
            final_cover = os.path.join(COVERS_DIR, f"{safe_name}.png")
            try:
                if os.path.isfile(self._temp_preview_cover):
                    os.replace(self._temp_preview_cover, final_cover)
                    self.current_cover_path = final_cover
                    self._temp_preview_cover = None
            except Exception:
                pass
        elif self.current_cover_path and os.path.isfile(self.current_cover_path):
            final_cover = os.path.join(COVERS_DIR, f"{safe_name}.png")
            if os.path.normcase(os.path.abspath(self.current_cover_path)) != os.path.normcase(os.path.abspath(final_cover)):
                try:
                    import shutil
                    shutil.copy2(self.current_cover_path, final_cover)
                    self.current_cover_path = final_cover
                except Exception:
                    pass

        # 2. Asegurar persistencia del wallpaper en la carpeta wallpapers/
        from core.config import WALLPAPERS_DIR
        if self.current_wallpaper_path and os.path.isfile(self.current_wallpaper_path):
            final_wp = os.path.join(WALLPAPERS_DIR, f"{safe_name}_wallpaper.png")
            if os.path.normcase(os.path.abspath(self.current_wallpaper_path)) != os.path.normcase(os.path.abspath(final_wp)):
                try:
                    import shutil
                    shutil.copy2(self.current_wallpaper_path, final_wp)
                    self.current_wallpaper_path = final_wp
                except Exception:
                    pass
            
        fav_val = bool(self.favorite_var.get()) if hasattr(self, "favorite_var") else False
        st_val = self.status_var.get().strip() if hasattr(self, "status_var") else "Por jugar"
        gen_val = self.genre_entry.get().strip() if hasattr(self, "genre_entry") else ""
        plat_val = self.platform_entry.get().strip() if hasattr(self, "platform_entry") else "PC"

        colls_raw = self.collections_entry.get().strip() if hasattr(self, "collections_entry") else ""
        colls_list = [c.strip() for c in colls_raw.split(",") if c.strip()]
        if self.game_data:
            from core.collections_service import set_game_collections
            set_game_collections(self.game_data, colls_list)
            from core.emulator_service import detect_system_for_file
            sys_info = detect_system_for_file(path)
            if sys_info:
                self.game_data["is_rom"] = True
                self.game_data["system_id"] = sys_info["id"]

        if self.callback:
            try:
                self.callback(
                    name, path, monitor_index, high_priority, self.current_cover_path, launch_args,
                    self.current_wallpaper_path, self.current_wallpaper_opacity, self.current_wallpaper_blur,
                    fav_val, st_val, gen_val, plat_val, colls_list
                )
            except TypeError:
                try:
                    self.callback(
                        name, path, monitor_index, high_priority, self.current_cover_path, launch_args,
                        self.current_wallpaper_path, self.current_wallpaper_opacity, self.current_wallpaper_blur,
                        fav_val, st_val, gen_val, plat_val
                    )
                except TypeError:
                    try:
                        self.callback(
                            name, path, monitor_index, high_priority, self.current_cover_path, launch_args,
                            self.current_wallpaper_path, self.current_wallpaper_opacity, self.current_wallpaper_blur
                        )
                    except TypeError:
                        try:
                            self.callback(name, path, monitor_index, high_priority, self.current_cover_path, launch_args)
                        except TypeError:
                            self.callback(name, path, monitor_index, high_priority, self.current_cover_path)
        self.destroy()

    def confirm_delete(self):
        name = self.game_data.get("name", "este juego") if self.game_data else "este juego"
        if ask_yes_no("Confirmar Eliminación", f"¿Estás seguro de que deseas eliminar '{name}' de la biblioteca?", parent=self, confirm_text="Eliminar", is_destructive=True):
            self._cleanup_temp_preview()
            if self.delete_callback:
                self.delete_callback()
            self.destroy()
