from __future__ import annotations

from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable
import customtkinter as ctk

from app.settings import AppSettings
from ui.browser_window import BrowserManager, get_cookie_file_path
from app.license import license_mgr
from app.updater import (
    CORE_REQUIREMENTS,
    check_for_updates,
    check_requirements_updates,
    get_installed_package_versions,
    update_all_requirements,
    update_core_engine_ytdlp,
)
from app.version import APP_NAME, APP_EDITION, APP_VERSION, AUTHOR
from ui.update_modal import UpdateModal

# Settings Dialog Theme Palette
SET_BG = ("#F8FAFC", "#0C111C")
SET_SIDEBAR = ("#0F172A", "#0A0F1D")
SET_CARD = ("#FFFFFF", "#141D2E")
SET_BORDER = ("#E2E8F0", "#212E46")
SET_INK = ("#0F172A", "#F8FAFC")
SET_MUTED = ("#64748B", "#94A3B8")
SET_BTN_SEC = ("#EEF2F6", "#192438")
SET_BTN_SEC_HOVER = ("#E2E8F0", "#24334E")


def is_platform_cookie_authenticated(platform: str, path_or_src: str | Path | None) -> bool:
    """Verifies that a cookie file actually contains valid authentication session cookies rather than guest/anonymous cookies."""
    if not path_or_src:
        return False
    src_str = str(path_or_src).strip()
    if src_str.lower() in {"chrome", "firefox", "edge", "opera", "brave", "safari"}:
        return True

    p = Path(src_str)
    if not p.is_file() or p.stat().st_size < 30:
        return False

    try:
        content = p.read_text(encoding="utf-8", errors="ignore")
        p_lower = platform.lower()
        if "instagram" in p_lower:
            return any(k in content for k in ["sessionid", "ds_user_id", "csrftoken"])
        elif "youtube" in p_lower or "google" in p_lower:
            return any(k in content for k in [
                "SAPISID", "SSID", "LOGIN_INFO", "__Secure-3PSID", "__Secure-1PSID",
                "__Secure-3PAPISID", "SIDCC", "\tSID\t", "\tHSID\t", "\tAPISID\t"
            ])
        elif "tiktok" in p_lower:
            return any(k in content for k in [
                "sessionid", "sid_tt", "sessionid_ss", "sid_guard", "uid_tt", "passport_csrf_token"
            ])
        elif "facebook" in p_lower:
            return any(k in content for k in [
                "c_user", "xs", "fr", "datr"
            ])
        elif "twitter" in p_lower or p_lower == "x":
            return any(k in content for k in [
                "auth_token", "ct0", "twid"
            ])
        return p.stat().st_size > 300
    except Exception:
        return False


class SettingsDialog(ctk.CTkToplevel):
    def __init__(
        self,
        parent: ctk.CTk,
        settings: AppSettings,
        on_save: Callable[[AppSettings], None],
        initial_tab: str = "basic",
    ) -> None:
        super().__init__(parent)
        self.main_app = parent
        self.settings = settings
        self.on_save = on_save

        self.title("Settings")
        self.geometry("760x560")
        self.resizable(False, False)
        self.configure(fg_color=SET_BG)
        self.transient(parent)
        self.grab_set()

        # Main Layout: Left Sidebar + Right Content
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Left Tabs Sidebar
        self.sidebar = ctk.CTkFrame(self, width=160, corner_radius=0, fg_color=SET_SIDEBAR)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)

        # Right Content Container
        self.content_area = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self.content_area.grid(row=0, column=1, sticky="nsew", padx=20, pady=20)
        self.content_area.grid_columnconfigure(0, weight=1)
        self.content_area.grid_rowconfigure(0, weight=1)

        # Sidebar Buttons
        self.nav_btns: dict[str, ctk.CTkButton] = {}
        items = [
            ("basic", "📋", "Basic"),
            ("download", "⬇", "Download"),
            ("auth", "👤", "Authorization"),
            ("license", "👑", "License & Pro"),
            ("updates", "🔄", "Updates & Deps"),
            ("about", "ℹ", "About"),
        ]

        ctk.CTkLabel(
            self.sidebar,
            text="Settings",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=SET_INK,
        ).pack(anchor="w", padx=16, pady=(20, 16))

        for key, icon, name in items:
            btn = ctk.CTkButton(
                self.sidebar,
                text=f"  {icon}  {name}",
                anchor="w",
                height=38,
                corner_radius=6,
                fg_color="transparent",
                hover_color="#2563EB",
                text_color="#94A3B8",
                font=ctk.CTkFont(size=13),
                command=lambda k=key: self.switch_tab(k),
            )
            btn.pack(fill="x", padx=10, pady=3)
            self.nav_btns[key] = btn

        # Build Tab Pages
        self.pages: dict[str, ctk.CTkFrame] = {}
        self._build_basic_tab()
        self._build_download_tab()
        self._build_auth_tab()
        self._build_license_tab()
        self._build_updates_tab()
        self._build_about_tab()

        self.switch_tab(initial_tab)

    def switch_tab(self, key: str) -> None:
        for k, page in self.pages.items():
            page.grid_forget()
        for k, btn in self.nav_btns.items():
            if k == key:
                btn.configure(fg_color="#2563EB", text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", text_color="#94A3B8")

        if key in self.pages:
            self.pages[key].grid(row=0, column=0, sticky="nsew")

    def _build_basic_tab(self) -> None:
        page = ctk.CTkFrame(self.content_area, fg_color="transparent")
        self.pages["basic"] = page

        ctk.CTkLabel(page, text="Basic Settings", font=ctk.CTkFont(size=18, weight="bold"), text_color=SET_INK).pack(
            anchor="w", pady=(0, 16)
        )

        card = ctk.CTkFrame(page, fg_color=SET_CARD, border_width=1, border_color=SET_BORDER, corner_radius=10)
        card.pack(fill="x", pady=6)

        # Language
        lang_row = ctk.CTkFrame(card, fg_color="transparent")
        lang_row.pack(fill="x", padx=16, pady=12)
        ctk.CTkLabel(lang_row, text="Language", text_color=SET_INK, font=ctk.CTkFont(size=13, weight="bold")).pack(
            side="left"
        )
        ctk.CTkOptionMenu(
            lang_row,
            values=["English", "Urdu", "Hindi", "Spanish", "French"],
            width=140,
            fg_color="#2D3A4F",
            button_color="#3B82F6",
        ).pack(side="right")

        # Appearance Mode (Dark / Light / System)
        theme_row = ctk.CTkFrame(card, fg_color="transparent")
        theme_row.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(theme_row, text="Appearance Mode", text_color=SET_INK, font=ctk.CTkFont(size=13, weight="bold")).pack(
            side="left"
        )
        self.theme_var = ctk.StringVar(value=self.settings.appearance_mode.title())
        ctk.CTkOptionMenu(
            theme_row,
            values=["Dark", "Light", "System"],
            variable=self.theme_var,
            width=140,
            fg_color="#2D3A4F",
            button_color="#3B82F6",
            command=self._on_theme_changed,
        ).pack(side="right")

        # App Settings checkboxes
        app_set = ctk.CTkFrame(page, fg_color=SET_CARD, border_width=1, border_color=SET_BORDER, corner_radius=10)
        app_set.pack(fill="x", pady=12)

        ctk.CTkLabel(app_set, text="App Settings", text_color=SET_INK, font=ctk.CTkFont(size=13, weight="bold")).pack(
            anchor="w", padx=16, pady=(12, 8)
        )

        self.float_var = ctk.BooleanVar(value=self.settings.display_floating_window)
        ctk.CTkCheckBox(
            app_set,
            text="Display floating download window",
            variable=self.float_var,
            text_color="#CBD5E1",
            fg_color="#3B82F6",
            command=self._save_basic,
        ).pack(anchor="w", padx=16, pady=6)

        self.bg_var = ctk.BooleanVar(value=self.settings.run_in_background)
        ctk.CTkCheckBox(
            app_set,
            text="Run in the background after closing",
            variable=self.bg_var,
            text_color="#CBD5E1",
            fg_color="#3B82F6",
            command=self._save_basic,
        ).pack(anchor="w", padx=16, pady=6)

        self.clip_var = ctk.BooleanVar(value=getattr(self.settings, "monitor_clipboard", True))
        ctk.CTkCheckBox(
            app_set,
            text="Smart clipboard auto-detector (prompt when video link copied)",
            variable=self.clip_var,
            text_color="#CBD5E1",
            fg_color="#3B82F6",
            command=self._save_basic,
        ).pack(anchor="w", padx=16, pady=6)

        self.sound_var = ctk.BooleanVar(value=getattr(self.settings, "play_sound_on_complete", True))
        ctk.CTkCheckBox(
            app_set,
            text="Play audio sound when video download completes (Chime)",
            variable=self.sound_var,
            text_color="#CBD5E1",
            fg_color="#3B82F6",
            command=self._save_basic,
        ).pack(anchor="w", padx=16, pady=(6, 16))

        # Browser Engine Configuration (Dedicated Isolated App Profile)
        browser_card = ctk.CTkFrame(page, fg_color=SET_CARD, border_width=1, border_color=SET_BORDER, corner_radius=10)
        browser_card.pack(fill="x", pady=6)

        header_row = ctk.CTkFrame(browser_card, fg_color="transparent")
        header_row.pack(fill="x", padx=16, pady=(12, 4))
        ctk.CTkLabel(
            header_row,
            text="In-App Browser Engine & Extension",
            text_color=SET_INK,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        ).pack(side="left")

        # Detect installed browsers
        from ui.browser_window import BrowserManager, get_installed_browsers, launch_isolated_browser, install_or_open_browser_extension
        installed_dict = get_installed_browsers()
        browser_names = ["Built-in Browser (WebView)"] + [k for k in installed_dict.keys() if k != "Built-in Browser (WebView)"]
        if len(browser_names) == 1:
            browser_names.extend(["Google Chrome", "Microsoft Edge", "Brave Browser", "Mozilla Firefox"])

        curr_pref = getattr(self.settings, "preferred_browser", "Google Chrome")
        if curr_pref not in browser_names and browser_names:
            curr_pref = browser_names[0]

        self.browser_var = ctk.StringVar(value=curr_pref)

        sel_row = ctk.CTkFrame(browser_card, fg_color="transparent")
        sel_row.pack(fill="x", padx=16, pady=(4, 6))

        ctk.CTkLabel(
            sel_row,
            text="Select Browser:",
            text_color="#94A3B8",
            font=ctk.CTkFont(family="Segoe UI", size=12),
        ).pack(side="left")

        browser_menu = ctk.CTkOptionMenu(
            sel_row,
            values=browser_names,
            variable=self.browser_var,
            width=180,
            fg_color="#2D3A4F",
            button_color="#3B82F6",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._on_browser_changed,
        )
        browser_menu.pack(side="right")

        # Test launch & Extension row
        def _test_launch():
            chosen = self.browser_var.get()
            BrowserManager.open_browser("https://www.youtube.com", browser_name=chosen)

        def _manage_extension():
            chosen = self.browser_var.get()
            install_or_open_browser_extension(chosen)
            # Show guidance dialog
            info_win = ctk.CTkToplevel(self)
            info_win.title("Browser Extension Setup Guide")
            info_win.geometry("520x340")
            info_win.transient(self)
            info_win.grab_set()
            info_win.configure(fg_color="#0F172A")

            ctk.CTkLabel(
                info_win,
                text="Add HQ Downloader Extension to Browser",
                font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"),
                text_color="#38BDF8",
            ).pack(anchor="w", padx=20, pady=(20, 10))

            steps_text = (
                "Extension folder Explorer ma open ho gaya hay or browser ka Extension Page b khul gaya hay.\n\n"
                "1. Browser k top-right par 'Developer Mode' toggle ON karein.\n"
                "2. 'Load unpacked' button par click karein.\n"
                "3. Jo folder Explorer ma khula hay (extension folder) usay select karein.\n\n"
                "Is k baad YouTube, TikTok, Facebook, Instagram, Twitter/X or har video par "
                "Download button or Extension Popup active ho jayega!"
            )
            ctk.CTkLabel(
                info_win,
                text=steps_text,
                font=ctk.CTkFont(family="Segoe UI", size=13),
                text_color="#E2E8F0",
                justify="left",
                wraplength=470,
            ).pack(anchor="w", padx=20, pady=10)

            ctk.CTkButton(
                info_win,
                text="Theek hay / Done",
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                fg_color="#2563EB",
                hover_color="#1D4ED8",
                width=130,
                command=info_win.destroy,
            ).pack(anchor="center", pady=(15, 20))

        test_row = ctk.CTkFrame(browser_card, fg_color="transparent")
        test_row.pack(fill="x", padx=16, pady=(2, 12))

        ctk.CTkLabel(
            test_row,
            text="Dedicated Isolated Profile & Custom MV3 Browser Extension.",
            text_color="#64748B",
            font=ctk.CTkFont(family="Segoe UI", size=11, slant="italic"),
            wraplength=270,
            justify="left",
        ).pack(side="left")

        ctk.CTkButton(
            test_row,
            text="Install Extension",
            width=135,
            height=28,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            command=_manage_extension,
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            test_row,
            text="Test Launch",
            width=88,
            height=28,
            fg_color="#334155",
            hover_color="#475569",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            command=_test_launch,
        ).pack(side="right")

    def _on_theme_changed(self, new_mode: str) -> None:
        self.settings.appearance_mode = new_mode
        self._save_basic()
        if hasattr(self.main_app, "_set_appearance_mode"):
            self.main_app._set_appearance_mode(new_mode)
        else:
            ctk.set_appearance_mode(new_mode.lower())

    def _on_browser_changed(self, new_browser: str) -> None:
        self.settings.preferred_browser = new_browser
        self._save_basic()

    def _save_basic(self) -> None:
        self.settings.display_floating_window = self.float_var.get()
        self.settings.run_in_background = self.bg_var.get()
        self.settings.monitor_clipboard = self.clip_var.get()
        if hasattr(self, "sound_var"):
            self.settings.play_sound_on_complete = self.sound_var.get()
        if hasattr(self, "theme_var"):
            self.settings.appearance_mode = self.theme_var.get()
        if hasattr(self, "browser_var"):
            self.settings.preferred_browser = self.browser_var.get()
        self.on_save(self.settings)

    def _build_download_tab(self) -> None:
        page = ctk.CTkFrame(self.content_area, fg_color="transparent")
        self.pages["download"] = page

        ctk.CTkLabel(page, text="Download Preferences", font=ctk.CTkFont(size=18, weight="bold"), text_color=SET_INK).pack(
            anchor="w", pady=(0, 16)
        )

        card = ctk.CTkFrame(page, fg_color=SET_CARD, border_width=1, border_color=SET_BORDER, corner_radius=10)
        card.pack(fill="x", pady=6)

        # Folder row
        f_row = ctk.CTkFrame(card, fg_color="transparent")
        f_row.pack(fill="x", padx=16, pady=12)
        ctk.CTkLabel(f_row, text="Save location :", text_color="#94A3B8").pack(side="left")
        self.folder_var = ctk.StringVar(value=str(self.settings.resolved_download_folder()))
        ctk.CTkEntry(f_row, textvariable=self.folder_var, height=30, fg_color="#111827", text_color=SET_INK).pack(
            side="left", fill="x", expand=True, padx=8
        )
        ctk.CTkButton(
            f_row,
            text="Browse",
            width=80,
            height=30,
            fg_color="#334155",
            hover_color="#3B82F6",
            command=self._browse_dl_folder,
        ).pack(side="right")

        # Preferred Audio Language
        lang_row = ctk.CTkFrame(card, fg_color="transparent")
        lang_row.pack(fill="x", padx=16, pady=8)
        ctk.CTkLabel(lang_row, text="Preferred Audio Language :", text_color="#94A3B8").pack(side="left")
        self.pref_audio_lang_var = ctk.StringVar(value=getattr(self.settings, "preferred_audio_language", "Default / Original"))
        ctk.CTkOptionMenu(
            lang_row,
            values=[
                "Default / Original",
                "Hindi",
                "Urdu",
                "English",
                "Spanish",
                "Arabic",
                "French",
                "German",
                "Russian",
                "All Languages (Multi-Track)",
            ],
            variable=self.pref_audio_lang_var,
            width=180,
            height=30,
            fg_color="#1E293B",
            button_color="#2563EB",
            button_hover_color="#1D4ED8",
            text_color=SET_INK,
        ).pack(side="right")

        # Concurrency
        c_row = ctk.CTkFrame(card, fg_color="transparent")
        c_row.pack(fill="x", padx=16, pady=8)
        ctk.CTkLabel(c_row, text="Simultaneous downloads :", text_color="#94A3B8").pack(side="left")
        self.simul_var = ctk.IntVar(value=self.settings.simultaneous_downloads)
        ctk.CTkOptionMenu(
            c_row,
            values=["1", "2", "3", "5", "8", "10"],
            variable=ctk.StringVar(value=str(self.settings.simultaneous_downloads)),
            width=80,
            fg_color="#2D3A4F",
            command=lambda v: self._set_simul(int(v)),
        ).pack(side="right")

        # Speed limit
        s_row = ctk.CTkFrame(card, fg_color="transparent")
        s_row.pack(fill="x", padx=16, pady=(8, 14))
        ctk.CTkLabel(s_row, text="Speed limit :", text_color="#94A3B8").pack(side="left")
        self.speed_var = ctk.StringVar(value=self.settings.default_speed_limit)
        ctk.CTkOptionMenu(
            s_row,
            values=["Unlimited", "5 MB/s", "2 MB/s", "1 MB/s", "500 KB/s"],
            variable=self.speed_var,
            width=120,
            fg_color="#2D3A4F",
            command=self._set_speed,
        ).pack(side="right")

    def _browse_dl_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.folder_var.get())
        if chosen:
            self.folder_var.set(chosen)
            self.settings.download_folder = chosen
            self.on_save(self.settings)

    def _set_simul(self, val: int) -> None:
        self.settings.simultaneous_downloads = val
        self.on_save(self.settings)

    def _set_speed(self, val: str) -> None:
        self.settings.default_speed_limit = val
        self.on_save(self.settings)

    def _build_auth_tab(self) -> None:
        page = ctk.CTkFrame(self.content_area, fg_color="transparent")
        self.pages["auth"] = page

        ctk.CTkLabel(page, text="Authorization", font=ctk.CTkFont(size=18, weight="bold"), text_color=SET_INK).pack(
            anchor="w", pady=(0, 4)
        )

        ctk.CTkLabel(
            page,
            text="Account authorization is only used for video downloads. After authorization, you can download some private or members-only content.",
            text_color="#94A3B8",
            font=ctk.CTkFont(size=11),
            wraplength=520,
            justify="left",
        ).pack(anchor="w", pady=(0, 14))

        # Platform list card
        card = ctk.CTkFrame(page, fg_color=SET_CARD, border_width=1, border_color=SET_BORDER, corner_radius=10)
        card.pack(fill="both", expand=True)

        platforms = [
            ("youtube", "YouTube", "▶", "#EF4444"),
            ("instagram", "Instagram", "📷", "#E1306C"),
            ("facebook", "Facebook", "f", "#1877F2"),
            ("tiktok", "TikTok", "♪", "#00F2FE"),
            ("x", "X / Twitter", "𝕏", "#FFFFFF"),
        ]

        self.auth_labels: dict[str, ctk.CTkLabel] = {}
        self.auth_btns: dict[str, ctk.CTkButton] = {}

        for key, name, icon, color in platforms:
            row = ctk.CTkFrame(card, fg_color="transparent", height=48)
            row.pack(fill="x", padx=16, pady=4)
            row.pack_propagate(False)

            # Icon badge
            icon_lbl = ctk.CTkLabel(
                row,
                text=icon,
                width=28,
                height=28,
                corner_radius=6,
                fg_color="#0F172A",
                text_color=color,
                font=ctk.CTkFont(size=14, weight="bold"),
            )
            icon_lbl.pack(side="left")

            name_lbl = ctk.CTkLabel(
                row,
                text=f"  {name}",
                font=ctk.CTkFont(size=13, weight="bold"),
                text_color=SET_INK,
            )
            name_lbl.pack(side="left")

            source = self.settings.authorized_accounts.get(key)
            b_cookie = get_cookie_file_path(key)
            is_authed = False
            display_source = source

            if source and source in {"chrome", "firefox", "edge", "opera", "brave"}:
                is_authed = True
            elif source and is_platform_cookie_authenticated(key, source):
                is_authed = True
            elif is_platform_cookie_authenticated(key, b_cookie):
                is_authed = True
                display_source = "Built-in Browser"
                self.settings.authorized_accounts[key] = str(b_cookie)
            elif source and Path(str(source)).is_file():
                is_authed = True
                display_source = "Cookie File"
            else:
                is_authed = False
                display_source = None

            status_text = f"Authorized ({display_source})" if is_authed else "Not logged in or expired"
            status_color = "#34D399" if is_authed else "#F59E0B"

            status_lbl = ctk.CTkLabel(
                row,
                text=status_text,
                font=ctk.CTkFont(size=11),
                text_color=status_color,
            )
            status_lbl.pack(side="left", padx=24)
            self.auth_labels[key] = status_lbl

            # Action button
            btn_text = "Log Out" if is_authed else "Log In"
            btn_color = "#475569" if is_authed else "#2563EB"
            btn = ctk.CTkButton(
                row,
                text=btn_text,
                width=80,
                height=28,
                corner_radius=6,
                fg_color=btn_color,
                hover_color="#1D4ED8",
                font=ctk.CTkFont(size=12, weight="bold"),
                command=lambda k=key, n=name: self._handle_auth_click(k, n),
            )
            btn.pack(side="right")
            self.auth_btns[key] = btn

    def _handle_auth_click(self, key: str, name: str) -> None:
        existing = self.settings.authorized_accounts.get(key)
        b_cookie = get_cookie_file_path(key)
        is_authed = (
            (existing and existing in {"chrome", "firefox", "edge", "opera", "brave"})
            or is_platform_cookie_authenticated(key, existing)
            or is_platform_cookie_authenticated(key, b_cookie)
            or (existing and Path(str(existing)).is_file())
        )
        if is_authed:
            # Logout
            if messagebox.askyesno("Log Out", f"Remove authorization for {name}?"):
                self.settings.authorized_accounts.pop(key, None)
                p = get_cookie_file_path(key)
                if p.is_file():
                    try:
                        p.unlink()
                    except Exception:
                        pass
                self.on_save(self.settings)
                self.auth_labels[key].configure(text="Not logged in or expired", text_color="#F59E0B")
                self.auth_btns[key].configure(text="Log In", fg_color="#2563EB")
            return

        # Offer login options
        choice_win = ctk.CTkToplevel(self)
        choice_win.title(f"Authorize {name}")
        choice_win.geometry("440x350")
        choice_win.resizable(False, False)
        choice_win.configure(fg_color=SET_CARD)
        choice_win.transient(self)
        choice_win.grab_set()

        ctk.CTkLabel(
            choice_win,
            text=f"Authorize {name}",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=SET_INK,
        ).pack(pady=(16, 6))

        ctk.CTkLabel(
            choice_win,
            text="Choose how you'd like to link your account:\n(Built-in Browser keeps your session permanently saved)",
            font=ctk.CTkFont(size=11),
            text_color="#94A3B8",
            justify="center",
        ).pack(pady=(0, 12))

        def _use_browser(browser_name: str) -> None:
            self.settings.authorized_accounts[key] = browser_name
            self.on_save(self.settings)
            self.auth_labels[key].configure(text=f"Authorized ({browser_name})", text_color="#34D399")
            self.auth_btns[key].configure(text="Log Out", fg_color="#475569")
            choice_win.destroy()
            messagebox.showinfo(
                "Success",
                f"{name} authorized successfully using {browser_name.title()} session!\nNote: Ensure {browser_name.title()} is closed when downloading so cookies can be accessed.",
            )

        def _import_file() -> None:
            file_path = filedialog.askopenfilename(
                title=f"Select {name} Cookies File",
                filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
            )
            if file_path:
                authed = is_platform_cookie_authenticated(key, file_path)
                if not authed:
                    if not messagebox.askyesno("Warning", f"This cookies file doesn't seem to have logged-in session cookies for {name}. Use it anyway?"):
                        return
                self.settings.authorized_accounts[key] = file_path
                self.on_save(self.settings)
                self.auth_labels[key].configure(text="Authorized (File)", text_color="#34D399")
                self.auth_btns[key].configure(text="Log Out", fg_color="#475569")
                choice_win.destroy()
                messagebox.showinfo("Success", f"Cookies imported for {name}!")

        def _use_in_app_browser() -> None:
            login_urls = {
                "instagram": "https://www.instagram.com/accounts/login/",
                "youtube": "https://www.youtube.com/signin",
                "tiktok": "https://www.tiktok.com/login",
                "facebook": "https://www.facebook.com/login/",
                "x": "https://x.com/i/flow/login",
            }
            target_url = login_urls.get(key, "https://www.google.com")
            port = None
            if hasattr(self, "main_app") and hasattr(self.main_app, "ipc_server") and self.main_app.ipc_server:
                port = self.main_app.ipc_server.port
            preferred = getattr(self.settings, "preferred_browser", "Google Chrome")
            BrowserManager.open_browser(target_url, port, browser_name=preferred)
            choice_win.destroy()
            messagebox.showinfo(
                "Browser Opened",
                f"The In-App Browser has opened for {name}.\n\nPlease log into your account in the browser window.\nOnce logged in, your session is saved automatically and permanently!",
            )

        btn_box = ctk.CTkFrame(choice_win, fg_color="transparent")
        btn_box.pack(fill="x", padx=28)

        ctk.CTkButton(
            btn_box,
            text="Log In via Built-in Browser (Automatic & Permanent)",
            height=36,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=_use_in_app_browser,
        ).pack(fill="x", pady=(4, 6))

        ctk.CTkButton(
            btn_box,
            text="Import cookies.txt File",
            height=32,
            fg_color="#334155",
            hover_color="#475569",
            font=ctk.CTkFont(size=12),
            command=_import_file,
        ).pack(fill="x", pady=4)

        ctk.CTkButton(
            btn_box,
            text="Use Google Chrome Session",
            height=32,
            fg_color="#334155",
            hover_color="#475569",
            command=lambda: _use_browser("chrome"),
        ).pack(fill="x", pady=4)

        ctk.CTkButton(
            btn_box,
            text="Use Microsoft Edge Session",
            height=32,
            fg_color="#334155",
            hover_color="#475569",
            command=lambda: _use_browser("edge"),
        ).pack(fill="x", pady=4)

        ctk.CTkButton(
            btn_box,
            text="Use Firefox Session",
            height=32,
            fg_color="#1E2230",
            hover_color="#2D3548",
            command=lambda: _use_browser("firefox"),
        ).pack(fill="x", pady=4)

    def _build_license_tab(self) -> None:
        page = ctk.CTkFrame(self.content_area, fg_color="transparent")
        self.pages["license"] = page
        self._build_license_tab_content(page)

    def _build_license_tab_content(self, page: ctk.CTkFrame) -> None:
        ctk.CTkLabel(page, text="License & Pro Edition", font=ctk.CTkFont(size=18, weight="bold"), text_color=SET_INK).pack(
            anchor="w", pady=(0, 16)
        )

        card = ctk.CTkFrame(page, fg_color=SET_CARD, border_width=1, border_color=SET_BORDER, corner_radius=10)
        card.pack(fill="x", pady=6)

        # Current Status
        s_row = ctk.CTkFrame(card, fg_color="transparent")
        s_row.pack(fill="x", padx=16, pady=(14, 6))
        ctk.CTkLabel(s_row, text="Status:", font=ctk.CTkFont(size=12, weight="bold"), text_color="#94A3B8").pack(side="left")
        
        status_col = "#34D399" if license_mgr.is_pro() else "#F59E0B"
        self.settings_lic_status = ctk.CTkLabel(
            s_row,
            text=license_mgr.get_status_text(),
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=status_col,
        )
        self.settings_lic_status.pack(side="left", padx=8)

        # Machine ID
        m_row = ctk.CTkFrame(card, fg_color="transparent")
        m_row.pack(fill="x", padx=16, pady=6)
        ctk.CTkLabel(m_row, text="Machine ID:", font=ctk.CTkFont(size=12, weight="bold"), text_color="#94A3B8").pack(side="left")
        ctk.CTkLabel(m_row, text=license_mgr.machine_id, font=ctk.CTkFont(family="Consolas", size=12, weight="bold"), text_color="#38BDF8").pack(side="left", padx=8)

        def copy_mid():
            self.clipboard_clear()
            self.clipboard_append(license_mgr.machine_id)
            messagebox.showinfo("Copied", "Machine ID copied to clipboard!")

        ctk.CTkButton(m_row, text="Copy ID", width=80, height=26, fg_color="#334155", hover_color="#475569", command=copy_mid).pack(side="right")

        if license_mgr.is_pro():
            # Action buttons for Pro user
            actions_box = ctk.CTkFrame(page, fg_color="transparent")
            actions_box.pack(fill="x", pady=12)

            def change_key_action():
                if messagebox.askyesno("Change Key", "This will deactivate the current key on this machine and let you enter a new one. Continue?"):
                    license_mgr.deactivate_key()
                    # Rebuild license tab
                    for w in page.winfo_children():
                        w.destroy()
                    self._build_license_tab_content(page)

            def logout_action():
                if messagebox.askyesno("Logout / Deactivate", "Are you sure you want to deactivate this Pro license on this machine?"):
                    license_mgr.deactivate_key()
                    for w in page.winfo_children():
                        w.destroy()
                    self._build_license_tab_content(page)

            def open_pricing():
                self.destroy()
                from ui.pricing_modal import PricingModal
                PricingModal(self.master)

            ctk.CTkButton(
                actions_box,
                text="Change Key",
                height=38,
                fg_color="#334155",
                hover_color="#475569",
                font=ctk.CTkFont(size=12, weight="bold"),
                command=change_key_action,
            ).pack(side="left", fill="x", expand=True, padx=(0, 6))

            ctk.CTkButton(
                actions_box,
                text="Logout / Deactivate",
                height=38,
                fg_color="#451A1A",
                hover_color="#7F1D1D",
                text_color="#FCA5A5",
                font=ctk.CTkFont(size=12, weight="bold"),
                command=logout_action,
            ).pack(side="left", fill="x", expand=True, padx=(0, 6))

            ctk.CTkButton(
                actions_box,
                text="View Pricing & Status",
                height=38,
                fg_color="#F97316",
                hover_color="#EA580C",
                text_color="#FFFFFF",
                font=ctk.CTkFont(size=12, weight="bold"),
                command=open_pricing,
            ).pack(side="left", fill="x", expand=True)

        else:
            # License Key entry for Trial users
            k_card = ctk.CTkFrame(page, fg_color=SET_CARD, border_width=1, border_color=SET_BORDER, corner_radius=10)
            k_card.pack(fill="x", pady=10)

            ctk.CTkLabel(k_card, text="Enter License Key:", font=ctk.CTkFont(size=12, weight="bold"), text_color=SET_INK).pack(anchor="w", padx=16, pady=(12, 4))

            key_input_row = ctk.CTkFrame(k_card, fg_color="transparent")
            key_input_row.pack(fill="x", padx=16, pady=(0, 14))

            self.lic_entry_var = ctk.StringVar(value="")
            entry = ctk.CTkEntry(
                key_input_row,
                textvariable=self.lic_entry_var,
                placeholder_text="DXVP-XXXX-XXXX-XXXX-XXXX",
                font=ctk.CTkFont(family="Consolas", size=12),
                height=34,
                fg_color="#0F172A",
            )
            entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

            def activate_action():
                k = self.lic_entry_var.get().strip().upper()
                if not k:
                    messagebox.showwarning("Enter Key", "Please enter a license key.")
                    return
                ok, msg = license_mgr.activate_key(k)
                if ok:
                    messagebox.showinfo("License Activated", msg)
                    for w in page.winfo_children():
                        w.destroy()
                    self._build_license_tab_content(page)
                else:
                    messagebox.showerror("Error", msg)

            ctk.CTkButton(key_input_row, text="Activate", width=95, height=34, fg_color="#2563EB", hover_color="#1D4ED8", font=ctk.CTkFont(size=12, weight="bold"), command=activate_action).pack(side="left")

            # Buy Plans Button
            btn_box = ctk.CTkFrame(page, fg_color="transparent")
            btn_box.pack(fill="x", pady=6)

            def open_pricing():
                self.destroy()
                from ui.pricing_modal import PricingModal
                PricingModal(self.master)

            ctk.CTkButton(
                btn_box,
                text="View Licensing Plans",
                height=38,
                fg_color="#F97316",
                hover_color="#EA580C",
                text_color="#FFFFFF",
                font=ctk.CTkFont(size=12, weight="bold"),
                command=open_pricing,
            ).pack(fill="x")

    def _build_updates_tab(self) -> None:
        page = ctk.CTkFrame(self.content_area, fg_color="transparent")
        self.pages["updates"] = page

        ctk.CTkLabel(page, text="Requirements & Engine Updates", font=ctk.CTkFont(size=18, weight="bold"), text_color=SET_INK).pack(
            anchor="w", pady=(0, 6)
        )
        ctk.CTkLabel(
            page,
            text="Check and manually update yt-dlp, FFmpeg, WebView, and core dependencies.",
            font=ctk.CTkFont(size=12),
            text_color=SET_MUTED,
        ).pack(anchor="w", pady=(0, 12))

        card = ctk.CTkFrame(page, fg_color=SET_CARD, border_width=1, border_color=SET_BORDER, corner_radius=10)
        card.pack(fill="both", expand=True, padx=2, pady=2)

        # Action Bar
        top_bar = ctk.CTkFrame(card, fg_color="transparent")
        top_bar.pack(fill="x", padx=14, pady=(12, 8))

        btn_check = ctk.CTkButton(
            top_bar,
            text="🔍 Check Updates",
            height=34,
            width=145,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        btn_check.pack(side="left", padx=(0, 8))

        btn_update_all = ctk.CTkButton(
            top_bar,
            text="⚡ Update All Requirements",
            height=34,
            fg_color="#10B981",
            hover_color="#059669",
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        btn_update_all.pack(side="left", fill="x", expand=True)

        lbl_status = ctk.CTkLabel(
            card,
            text="Click 'Check Updates' to compare with PyPI, or 'Update All Requirements' to upgrade now.",
            font=ctk.CTkFont(size=11),
            text_color=SET_MUTED,
            anchor="w",
            wraplength=460,
            justify="left",
        )
        lbl_status.pack(fill="x", padx=14, pady=(0, 8))

        # Table Header
        hdr = ctk.CTkFrame(card, fg_color="#0F172A", height=30, corner_radius=6)
        hdr.pack(fill="x", padx=14, pady=(0, 4))
        hdr.pack_propagate(False)
        ctk.CTkLabel(hdr, text="PACKAGE", width=140, anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(side="left", padx=(10, 4))
        ctk.CTkLabel(hdr, text="INSTALLED", width=95, anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(side="left", padx=4)
        ctk.CTkLabel(hdr, text="LATEST", width=95, anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(side="left", padx=4)
        ctk.CTkLabel(hdr, text="STATUS", anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(side="left", fill="x", expand=True, padx=4)

        scroll_list = ctk.CTkScrollableFrame(card, fg_color="transparent")
        scroll_list.pack(fill="both", expand=True, padx=10, pady=(0, 12))

        row_widgets: dict[str, tuple[ctk.CTkLabel, ctk.CTkLabel, ctk.CTkLabel]] = {}

        def _populate_initial():
            for w in scroll_list.winfo_children():
                w.destroy()
            row_widgets.clear()
            installed = get_installed_package_versions()
            for idx, (dist_name, _, _) in enumerate(CORE_REQUIREMENTS):
                r = ctk.CTkFrame(scroll_list, fg_color=("#F1F5F9", "#0F172A") if idx % 2 == 0 else "transparent", height=30, corner_radius=6)
                r.pack(fill="x", pady=1)
                r.pack_propagate(False)
                ctk.CTkLabel(r, text=dist_name, width=140, anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color=SET_INK).pack(side="left", padx=(10, 4))
                lbl_inst = ctk.CTkLabel(r, text=installed.get(dist_name, "Unknown"), width=95, anchor="w", font=ctk.CTkFont(size=11), text_color=SET_MUTED)
                lbl_inst.pack(side="left", padx=4)
                lbl_lat = ctk.CTkLabel(r, text="—", width=95, anchor="w", font=ctk.CTkFont(size=11), text_color=SET_MUTED)
                lbl_lat.pack(side="left", padx=4)
                lbl_st = ctk.CTkLabel(r, text="Ready", anchor="w", font=ctk.CTkFont(size=11), text_color=SET_MUTED)
                lbl_st.pack(side="left", fill="x", expand=True, padx=4)
                row_widgets[dist_name] = (lbl_inst, lbl_lat, lbl_st)

        _populate_initial()

        def on_check_deps():
            btn_check.configure(state="disabled", text="Checking…")
            lbl_status.configure(text="Checking latest package versions on PyPI...", text_color="#38BDF8")

            def _worker():
                results = check_requirements_updates()

                def _ui():
                    outdated_count = 0
                    for item in results:
                        name = item["name"]
                        if name in row_widgets:
                            lbl_inst, lbl_lat, lbl_st = row_widgets[name]
                            lbl_inst.configure(text=item["installed"])
                            lbl_lat.configure(text=item["latest"])
                            if item["outdated"]:
                                outdated_count += 1
                                lbl_st.configure(text="⬆ Update Available", text_color="#F59E0B")
                            elif item["latest"] in ("Error", "Offline"):
                                lbl_st.configure(text="⚠ Check Failed", text_color="#EF4444")
                            else:
                                lbl_st.configure(text="✓ Up-to-date", text_color="#10B981")
                    if outdated_count > 0:
                        lbl_status.configure(
                            text=f"{outdated_count} update(s) available! Click 'Update All Requirements' to upgrade.",
                            text_color="#F59E0B",
                        )
                    else:
                        lbl_status.configure(text="All checked requirements are up-to-date!", text_color="#10B981")
                    btn_check.configure(state="normal", text="🔍 Check Updates")

                self.after(0, _ui)

            import threading
            threading.Thread(target=_worker, daemon=True).start()

        def on_update_all_deps():
            btn_check.configure(state="disabled")
            btn_update_all.configure(state="disabled", text="Updating…")
            lbl_status.configure(text="Updating requirements... Please wait (may take 30-90 seconds).", text_color="#38BDF8")

            def _prog(msg: str):
                self.after(0, lambda m=msg: lbl_status.configure(text=m, text_color="#38BDF8"))

            def _worker():
                ok, msg = update_all_requirements(on_progress=_prog)

                def _ui():
                    _populate_initial()
                    btn_check.configure(state="normal")
                    btn_update_all.configure(state="normal", text="⚡ Update All Requirements")
                    lbl_status.configure(text=msg, text_color="#10B981" if ok else "#EF4444")
                    if ok:
                        messagebox.showinfo("Requirements Updated", msg, parent=self)
                    else:
                        messagebox.showwarning("Update Notice", msg, parent=self)

                self.after(0, _ui)

            import threading
            threading.Thread(target=_worker, daemon=True).start()

        btn_check.configure(command=on_check_deps)
        btn_update_all.configure(command=on_update_all_deps)

    def _build_about_tab(self) -> None:
        page = ctk.CTkFrame(self.content_area, fg_color="transparent")
        self.pages["about"] = page

        ctk.CTkLabel(page, text="About", font=ctk.CTkFont(size=18, weight="bold"), text_color=SET_INK).pack(
            anchor="w", pady=(0, 16)
        )

        card = ctk.CTkFrame(page, fg_color=SET_CARD, border_width=1, border_color=SET_BORDER, corner_radius=10)
        card.pack(fill="both", expand=True, padx=4, pady=4)

        ctk.CTkLabel(
            card,
            text=APP_NAME,
            font=ctk.CTkFont(size=17, weight="bold"),
            text_color=SET_INK,
        ).pack(pady=(20, 2))

        ctk.CTkLabel(card, text=f"Version {APP_VERSION} ({APP_EDITION})", text_color="#38BDF8", font=ctk.CTkFont(size=12, weight="bold")).pack(
            pady=(0, 6)
        )
        ctk.CTkLabel(card, text=f"Created by {AUTHOR}", text_color="#94A3B8", font=ctk.CTkFont(size=12)).pack(
            pady=(0, 10)
        )
        ctk.CTkLabel(
            card,
            text="High-speed 8K/4K video & audio downloader, batch extractor,\ncreator folder organizer, and multi-platform media converter.",
            text_color="#64748B",
            font=ctk.CTkFont(size=11),
            justify="center",
        ).pack(pady=(0, 16))

        # Update Buttons Frame
        up_box = ctk.CTkFrame(card, fg_color="#0F172A", corner_radius=8, border_width=1, border_color="#334155")
        up_box.pack(fill="x", padx=20, pady=(0, 16))

        ctk.CTkLabel(up_box, text="Software & Engine Updates", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(anchor="w", padx=12, pady=(10, 6))

        b_row = ctk.CTkFrame(up_box, fg_color="transparent")
        b_row.pack(fill="x", padx=12, pady=(0, 12))

        lbl_up_status = ctk.CTkLabel(up_box, text="", font=ctk.CTkFont(size=11), text_color="#38BDF8")
        lbl_up_status.pack(pady=(0, 8))

        def on_check_update():
            lbl_up_status.configure(text="Checking for updates...", text_color="#94A3B8")
            def _check():
                has_up, manifest, msg = check_for_updates()
                def _ui():
                    import webbrowser
                    import tkinter.messagebox as mb
                    if has_up and manifest:
                        lbl_up_status.configure(text=f"New version v{manifest.version} available!", text_color="#10B981")
                        UpdateModal(self, manifest)
                    elif manifest:
                        lbl_up_status.configure(text=msg, text_color="#38BDF8")
                        ans = mb.askyesnocancel(
                            "DeepX Vision Downloader - Update Check",
                            f"{msg}\n\n"
                            f"• Click [Yes] to auto re-download & reinstall v{manifest.version}\n"
                            f"• Click [No] to open GitHub Releases page in your web browser (Chrome)\n"
                            f"• Click [Cancel] to close",
                        )
                        if ans is True:
                            UpdateModal(self, manifest)
                        elif ans is False:
                            webbrowser.open("https://github.com/junaidali123ik2018/DeepX-Vision-Downloader/releases")
                    else:
                        lbl_up_status.configure(text=msg, text_color="#EF4444")
                        if mb.askyesno("Update Check", f"{msg}\n\nWould you like to open GitHub Releases in browser?"):
                            webbrowser.open("https://github.com/junaidali123ik2018/DeepX-Vision-Downloader/releases")
                self.after(0, _ui)
            import threading
            threading.Thread(target=_check, daemon=True).start()

        def on_update_engine():
            lbl_up_status.configure(text="Updating extraction engine (yt-dlp)...", text_color="#94A3B8")
            def _eng():
                ok, msg = update_core_engine_ytdlp()
                col = "#10B981" if ok else "#EF4444"
                self.after(0, lambda: lbl_up_status.configure(text=msg, text_color=col))
            import threading
            threading.Thread(target=_eng, daemon=True).start()

        import webbrowser
        ctk.CTkButton(b_row, text="Check for App Updates", height=32, fg_color="#2563EB", hover_color="#1D4ED8", font=ctk.CTkFont(size=11, weight="bold"), command=on_check_update).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(b_row, text="GitHub Releases", height=32, fg_color="#0284C7", hover_color="#0369A1", font=ctk.CTkFont(size=11, weight="bold"), command=lambda: webbrowser.open("https://github.com/junaidali123ik2018/DeepX-Vision-Downloader/releases")).pack(side="left", padx=(0, 6))
        ctk.CTkButton(b_row, text="Update yt-dlp", height=32, fg_color="#334155", hover_color="#475569", font=ctk.CTkFont(size=11), command=on_update_engine).pack(side="right")
