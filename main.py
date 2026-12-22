"""
Macro Maker — Desktop Auto Clicker & Macro Tool
Run: python main.py
Requires: pip install customtkinter pyautogui pynput
"""

import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox, simpledialog
import json
import os
import sys
import platform
import threading
import webbrowser
import time

from auto_clicker import AutoClicker
from macro_runner import MacroRunner, MacroStep
from macro_recorder import MacroRecorder
from mouse_jiggler import MouseJiggler
from fisher import AutoFisher, SplashMatcher, find_lines, subtitle_area
import win_input
from tray import TrayIcon, icon_path
from scripts import (ScriptManager, NEW_SCRIPT_TEMPLATE, find_engine,
                     engine_version)
from app_support import (SingleInstance, load_settings, save_settings,
                         setup_logging, log)
from hotkeys import HotkeyManager, AVAILABLE_KEYS
import autostart
import updater

# ── Windows 11 theme — (light, dark) pairs; follows the system by default ────
ctk.set_appearance_mode("system")
ctk.set_default_color_theme("blue")

BG      = ("#F3F3F3", "#202020")   # window background
NAV     = ("#EBEBEB", "#2B2B2B")   # sidebar / nav panel
CARD    = ("#FBFBFB", "#2B2B2B")   # card / input background
HOVER   = ("#E3E3E3", "#333333")   # hover state
BORDER  = ("#D9D9D9", "#3A3A3A")   # separator / border
PRIMARY = "#0078D4"                # Windows blue accent
MUTED   = ("#5F5F5F", "#8A8A8A")   # secondary text
DANGER  = "#D13438"                # stop / destructive
FG      = ("#1B1B1B", "#FFFFFF")   # primary text
ACTIVE  = "#107C10"                # running / success green
SEG_FG  = ("#333333", "#CCCCCC")   # unselected tab text
RECORD  = "#C42B1C"                # recording red

# customtkinter's blue theme uses light-grey text on every button and option
# menu, which disappears on light cards — use our text colour instead.
# (Accent-coloured buttons set white text explicitly.)
for _w in ("CTkButton", "CTkOptionMenu"):
    ctk.ThemeManager.theme[_w]["text_color"] = list(FG)
ctk.ThemeManager.theme["CTkOptionMenu"]["fg_color"] = list(CARD)
ctk.ThemeManager.theme["CTkOptionMenu"]["button_color"] = list(BORDER)


def theme_tk(widget, **colors):
    """Plain Tk widgets don't understand (light, dark) pairs — apply the right
    one now and again whenever the theme changes."""
    def apply(mode=None):
        i = 0 if (mode or ctk.get_appearance_mode()) == "Light" else 1
        try:
            widget.configure(**{k: (v[i] if isinstance(v, tuple) else v)
                                for k, v in colors.items()})
        except tk.TclError:   # widget was destroyed
            ctk.AppearanceModeTracker.remove(apply)
    apply()
    ctk.AppearanceModeTracker.add(apply, widget)

FONT_TITLE = ("Segoe UI", 20, "bold")
FONT_NAV   = ("Segoe UI", 13)
FONT_H     = ("Segoe UI", 13, "bold")
FONT_M     = ("Segoe UI", 12)
FONT_S     = ("Segoe UI", 11)
FONT_XS    = ("Segoe UI", 10)
FONT_SEC   = ("Segoe UI", 10, "bold")

def _get_save_dir() -> str:
    """Return a stable, always-writable directory for app data."""
    if platform.system() == "Windows":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            d = os.path.join(appdata, "MacroMaker")
            os.makedirs(d, exist_ok=True)
            return d
    # macOS / Linux fallback
    d = os.path.join(os.path.expanduser("~"), ".macromaker")
    os.makedirs(d, exist_ok=True)
    return d

APP_VERSION = "1.10"

SAVE_DIR  = _get_save_dir()
SAVE_FILE = os.path.join(SAVE_DIR, "macros.json")
SETTINGS_FILE = os.path.join(SAVE_DIR, "settings.json")
SCRIPTS_DIR = os.path.join(SAVE_DIR, "scripts")
LOG_FILE  = os.path.join(SAVE_DIR, "error.log")


# ── Utilities ─────────────────────────────────────────────────────────────────
def pick_position(root, callback):
    """Minimize window, let user click anywhere, capture position."""
    root.iconify()
    root.update()

    def on_click(x, y, button, pressed):
        if pressed:
            listener.stop()
            root.after(200, lambda: root.deiconify())
            root.after(300, lambda: callback(x, y))

    from pynput import mouse as pmouse
    listener = pmouse.Listener(on_click=on_click)
    listener.daemon = True
    listener.start()


# ── Reusable widgets ──────────────────────────────────────────────────────────
def section_label(master, text):
    """Windows 10 style blue section header."""
    ctk.CTkLabel(master, text=text.upper(), font=FONT_SEC,
                 text_color=PRIMARY).pack(anchor="w", padx=24, pady=(20, 4))


def separator(master):
    ctk.CTkFrame(master, height=1, fg_color=BORDER).pack(
        fill="x", padx=24, pady=8)


class SettingsRow(ctk.CTkFrame):
    """A settings-style row: label + description on left, widget on right."""
    def __init__(self, master, label, description="", **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        left = ctk.CTkFrame(self, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text=label, font=FONT_M,
                     text_color=FG, anchor="w").pack(anchor="w")
        if description:
            ctk.CTkLabel(left, text=description, font=FONT_XS,
                         text_color=MUTED, anchor="w").pack(anchor="w")

    def add_widget(self, widget):
        widget.pack(side="right", padx=(12, 0))


class W10Toggle(ctk.CTkSwitch):
    """Pre-styled toggle switch."""
    def __init__(self, master, **kwargs):
        super().__init__(master,
                         text="",
                         width=46,
                         button_color=("#5C5C5C", "#FFFFFF"),
                         button_hover_color=("#3D3D3D", "#E0E0E0"),
                         progress_color=PRIMARY,
                         fg_color=BORDER,
                         **kwargs)


class StatusBadge(ctk.CTkFrame):
    """Small status indicator pill."""
    def __init__(self, master, **kwargs):
        super().__init__(master, fg_color=CARD, corner_radius=4,
                         border_width=1, border_color=BORDER, **kwargs)
        self._dot = ctk.CTkLabel(self, text="●", font=("Segoe UI", 9),
                                  text_color=MUTED, width=14)
        self._dot.pack(side="left", padx=(8, 3), pady=5)
        self._label = ctk.CTkLabel(self, text="Stopped", font=FONT_XS,
                                    text_color=MUTED)
        self._label.pack(side="left", padx=(0, 10), pady=5)

    def set_running(self, running: bool, text="Running"):
        color = ACTIVE if running else MUTED
        self._dot.configure(text_color=color)
        self._label.configure(text=text if running else "Stopped",
                              text_color=color)

    def set_error(self, text="Error"):
        self._dot.configure(text_color=DANGER)
        self._label.configure(text=text, text_color=DANGER)


# ─────────────────────────────────────────────────────────────────────────────
#  AUTO CLICKER PANEL
# ─────────────────────────────────────────────────────────────────────────────
class AutoClickerPanel(ctk.CTkScrollableFrame):
    def __init__(self, master, hotkey_mgr: HotkeyManager, **kwargs):
        super().__init__(master, fg_color="transparent",
                         scrollbar_button_color=BORDER,
                         scrollbar_button_hover_color=HOVER, **kwargs)
        self._hk = hotkey_mgr
        self._clicker = AutoClicker(on_status_change=self._on_status)
        self._clicker.on_hold_state = self._on_hold_state
        self._hotkey_key = "f6"
        self._build_ui()
        self._rebind_hotkey()

    def _build_ui(self):
        # Title
        ctk.CTkLabel(self, text="Auto Clicker", font=FONT_TITLE,
                     text_color=FG).pack(anchor="w", padx=24, pady=(20, 2))
        ctk.CTkLabel(self,
                     text="Automatically click at a set interval, or hold a button down. "
                          "Use the hotkey to toggle from any window.",
                     font=FONT_S, text_color=MUTED,
                     wraplength=520, justify="left").pack(
            anchor="w", padx=24, pady=(0, 4))

        separator(self)

        # ── MODE ──────────────────────────────────────────────────────────────
        section_label(self, "Mode")
        mode_row = SettingsRow(self, "What to do",
                               "Click repeatedly, or hold the button down (e.g. mining in Minecraft)")
        mode_row.pack(fill="x", padx=24, pady=(0, 4))
        self._mode_var = tk.StringVar(value="Click")
        mode_row.add_widget(ctk.CTkSegmentedButton(
            mode_row, values=["Click", "Hold"], variable=self._mode_var,
            command=lambda _v: self._on_mode_change(), font=FONT_S,
            selected_color=PRIMARY, selected_hover_color="#006CBE"))
        self._mode_hint = ctk.CTkLabel(
            self, text="", font=FONT_XS, text_color=MUTED,
            wraplength=560, justify="left")
        self._mode_hint.pack(anchor="w", padx=24, pady=(0, 4))

        separator(self)

        # ── INTERVAL ──────────────────────────────────────────────────────────
        section_label(self, "Interval")

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=(0, 8))
        self._interval_var = tk.StringVar(value="1000")
        ctk.CTkLabel(row, text="Click interval", font=FONT_M,
                     text_color=FG).pack(side="left")
        ctk.CTkLabel(row, text="How long to wait between each click",
                     font=FONT_XS, text_color=MUTED).pack(side="left", padx=8)
        ctk.CTkEntry(row, textvariable=self._interval_var, width=80,
                     fg_color=CARD, border_color=BORDER,
                     font=FONT_M).pack(side="right")
        ctk.CTkLabel(row, text="ms", font=FONT_S,
                     text_color=MUTED).pack(side="right", padx=4)

        chip_row = ctk.CTkFrame(self, fg_color="transparent")
        chip_row.pack(anchor="w", padx=24, pady=(0, 4))
        for ms in [100, 250, 500, 1000, 2000, 5000]:
            ctk.CTkButton(chip_row, text=f"{ms}ms", width=60, height=28,
                          font=FONT_S, fg_color=CARD, hover_color=HOVER,
                          border_width=1, border_color=BORDER,
                          command=lambda v=ms: self._interval_var.set(str(v))
                          ).pack(side="left", padx=(0, 6))

        separator(self)

        # ── LOCATION ──────────────────────────────────────────────────────────
        section_label(self, "Location")

        self._follow_var = tk.BooleanVar(value=True)
        self._fixed_var  = tk.BooleanVar(value=False)

        follow_row = SettingsRow(self, "Follow cursor",
                                 "Click wherever the mouse currently is")
        follow_row.pack(fill="x", padx=24, pady=(0, 2))
        self._follow_toggle = W10Toggle(follow_row,
                                        variable=self._follow_var,
                                        command=self._on_follow_toggle)
        follow_row.add_widget(self._follow_toggle)

        fixed_row = SettingsRow(self, "Fixed position",
                                "Always click the same coordinates")
        fixed_row.pack(fill="x", padx=24, pady=(0, 2))
        self._fixed_toggle = W10Toggle(fixed_row,
                                       variable=self._fixed_var,
                                       command=self._on_fixed_toggle)
        fixed_row.add_widget(self._fixed_toggle)

        pos_row = ctk.CTkFrame(self, fg_color="transparent")
        pos_row.pack(anchor="w", padx=24, pady=(4, 4))
        ctk.CTkLabel(pos_row, text="X:", font=FONT_M,
                     text_color=MUTED).pack(side="left")
        self._x_var = tk.StringVar(value="500")
        self._x_entry = ctk.CTkEntry(pos_row, textvariable=self._x_var,
                                      width=72, fg_color=CARD,
                                      border_color=BORDER)
        self._x_entry.pack(side="left", padx=(4, 14))
        ctk.CTkLabel(pos_row, text="Y:", font=FONT_M,
                     text_color=MUTED).pack(side="left")
        self._y_var = tk.StringVar(value="500")
        self._y_entry = ctk.CTkEntry(pos_row, textvariable=self._y_var,
                                      width=72, fg_color=CARD,
                                      border_color=BORDER)
        self._y_entry.pack(side="left", padx=(4, 14))
        self._pick_btn = ctk.CTkButton(pos_row, text="📍 Pick", width=72,
                                        height=30, font=FONT_S,
                                        fg_color=CARD, hover_color=HOVER,
                                        border_width=1, border_color=PRIMARY,
                                        command=self._pick_position)
        self._pick_btn.pack(side="left")
        self._on_follow_toggle()

        separator(self)

        # ── BUTTON ────────────────────────────────────────────────────────────
        section_label(self, "Button")

        btn_row = SettingsRow(self, "Mouse button",
                              "Which button to click")
        btn_row.pack(fill="x", padx=24, pady=(0, 4))
        self._btn_var = tk.StringVar(value="left")
        rb_frame = ctk.CTkFrame(btn_row, fg_color="transparent")
        for label, val in [("Left", "left"), ("Right", "right"), ("Middle", "middle")]:
            ctk.CTkRadioButton(rb_frame, text=label, variable=self._btn_var,
                               value=val, font=FONT_M).pack(side="left",
                                                              padx=(0, 14))
        btn_row.add_widget(rb_frame)

        separator(self)

        # ── REPEAT ────────────────────────────────────────────────────────────
        section_label(self, "Repeat")

        self._loop_var = tk.BooleanVar(value=True)
        loop_row = SettingsRow(self, "Loop forever",
                               "Keep clicking until manually stopped")
        loop_row.pack(fill="x", padx=24, pady=(0, 2))
        self._loop_toggle = W10Toggle(loop_row, variable=self._loop_var,
                                      command=self._on_loop_toggle)
        loop_row.add_widget(self._loop_toggle)

        count_row = ctk.CTkFrame(self, fg_color="transparent")
        count_row.pack(anchor="w", padx=24, pady=(4, 4))
        ctk.CTkLabel(count_row, text="Stop after:", font=FONT_M,
                     text_color=MUTED).pack(side="left")
        self._count_var = tk.StringVar(value="10")
        self._count_entry = ctk.CTkEntry(count_row, textvariable=self._count_var,
                                          width=60, fg_color=CARD,
                                          border_color=BORDER)
        self._count_entry.pack(side="left", padx=8)
        ctk.CTkLabel(count_row, text="clicks", font=FONT_S,
                     text_color=MUTED).pack(side="left")
        self._on_loop_toggle()

        separator(self)

        # ── HOTKEY ────────────────────────────────────────────────────────────
        section_label(self, "Hotkey")

        hk_row = SettingsRow(self, "Toggle hotkey",
                             "Press this key to start/stop from any window")
        hk_row.pack(fill="x", padx=24, pady=(0, 4))
        self._hk_var = tk.StringVar(value="F6")
        hk_menu = ctk.CTkOptionMenu(hk_row, variable=self._hk_var,
                                     values=[k.upper() for k in AVAILABLE_KEYS],
                                     width=80, font=FONT_M,
                                     fg_color=CARD,
                                     button_color=BORDER,
                                     button_hover_color=HOVER,
                                     command=self._on_hotkey_change)
        hk_row.add_widget(hk_menu)

        separator(self)

        # ── CONTROLS ──────────────────────────────────────────────────────────
        ctrl = ctk.CTkFrame(self, fg_color="transparent")
        ctrl.pack(fill="x", padx=24, pady=(4, 24))
        self._toggle_btn = ctk.CTkButton(
            ctrl, text="▶   Start", font=FONT_H, height=44,
            text_color="#FFFFFF", fg_color=PRIMARY, hover_color="#006CBE",
            command=self._toggle)
        self._toggle_btn.pack(side="left", fill="x", expand=True)
        self._status = StatusBadge(ctrl)
        self._status.pack(side="left", padx=(12, 0))

    # ── Handlers ──────────────────────────────────────────────────────────────
    def _on_follow_toggle(self):
        if self._follow_var.get():
            self._fixed_var.set(False)
        self._update_pos_state()

    def _on_fixed_toggle(self):
        if self._fixed_var.get():
            self._follow_var.set(False)
        else:
            self._follow_var.set(True)
        self._update_pos_state()

    def _update_pos_state(self):
        fixed = self._fixed_var.get()
        state = "normal" if fixed else "disabled"
        self._x_entry.configure(state=state)
        self._y_entry.configure(state=state)
        self._pick_btn.configure(state=state)

    def _on_loop_toggle(self):
        state = "disabled" if self._loop_var.get() else "normal"
        self._count_entry.configure(state=state)

    def _on_mode_change(self):
        if self._mode_var.get() == "Hold":
            self._mode_hint.configure(text=(
                "Hold: start it with the hotkey from inside the game (or press Start, then "
                "click into the game). The button stays pressed while that window is in front "
                "and is let go when you switch windows or a game menu / AFK check opens. "
                "Interval, location and repeat don't apply."))
        else:
            self._mode_hint.configure(text="")

    def _on_hold_state(self, text):
        self.after(0, lambda: self._status.set_running(True, text=text[:22]))

    def _pick_position(self):
        root = self.winfo_toplevel()
        def got(x, y):
            self._x_var.set(str(x))
            self._y_var.set(str(y))
        pick_position(root, got)

    def _on_hotkey_change(self, val):
        self._rebind_hotkey()

    def _rebind_hotkey(self):
        self._hk.unbind(self._hotkey_key)
        self._hotkey_key = self._hk_var.get().lower()
        self._hk.bind(self._hotkey_key, self._toggle)

    def _apply_settings(self):
        try:
            interval = int(self._interval_var.get())
        except ValueError:
            interval = 1000
        self._clicker.interval_ms   = max(10, interval)
        self._clicker.use_cursor    = not self._fixed_var.get()
        try:
            self._clicker.fixed_x = int(self._x_var.get())
            self._clicker.fixed_y = int(self._y_var.get())
        except ValueError:
            pass
        self._clicker.button        = self._btn_var.get()
        self._clicker.mode          = "hold" if self._mode_var.get() == "Hold" else "click"
        self._clicker.repeat_forever = self._loop_var.get()
        try:
            self._clicker.repeat_count = int(self._count_var.get())
        except ValueError:
            self._clicker.repeat_count = 10

    def _toggle(self):
        if self._clicker.running:
            self._clicker.stop()
        else:
            self._apply_settings()
            self._clicker.start()

    def _on_status(self, running: bool):
        self.after(0, lambda: self._status.set_running(running))
        self.after(0, lambda: self._toggle_btn.configure(
            text="⏹   Stop" if running else "▶   Start",
            fg_color=DANGER if running else PRIMARY,
            hover_color="#B52F32" if running else "#006CBE",
        ))

    # ── Saved settings ────────────────────────────────────────────────────────
    def persist_vars(self) -> dict:
        return {"interval": self._interval_var, "follow": self._follow_var,
                "fixed": self._fixed_var, "x": self._x_var, "y": self._y_var,
                "button": self._btn_var, "loop": self._loop_var,
                "count": self._count_var, "hotkey": self._hk_var,
                "mode": self._mode_var}

    def after_restore(self):
        self._update_pos_state()
        self._on_loop_toggle()
        self._on_mode_change()
        self._rebind_hotkey()

    def cleanup(self):
        self._clicker.stop()
        self._hk.unbind(self._hotkey_key)


# ─────────────────────────────────────────────────────────────────────────────
#  MOUSE JIGGLER PANEL
# ─────────────────────────────────────────────────────────────────────────────
class JigglerPanel(ctk.CTkScrollableFrame):
    def __init__(self, master, **kwargs):
        super().__init__(master, fg_color="transparent",
                         scrollbar_button_color=BORDER,
                         scrollbar_button_hover_color=HOVER, **kwargs)
        self._jiggler = MouseJiggler(on_status_change=self._on_status,
                                     on_jiggle=self._on_jiggle)
        self._build_ui()

    def _build_ui(self):
        ctk.CTkLabel(self, text="Mouse Jiggler", font=FONT_TITLE,
                     text_color=FG).pack(anchor="w", padx=24, pady=(20, 2))
        ctk.CTkLabel(self,
                     text="Nudges the mouse back and forth so your PC doesn't "
                          "go to sleep and games like Roblox don't kick you for being idle.",
                     font=FONT_S, text_color=MUTED,
                     wraplength=520, justify="left").pack(
            anchor="w", padx=24, pady=(0, 4))

        separator(self)

        # ── INTERVAL ──────────────────────────────────────────────────────────
        section_label(self, "Interval")

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=(0, 8))
        self._interval_var = tk.StringVar(value="30")
        ctk.CTkLabel(row, text="Jiggle every", font=FONT_M,
                     text_color=FG).pack(side="left")
        ctk.CTkLabel(row, text="How long between each jiggle",
                     font=FONT_XS, text_color=MUTED).pack(side="left", padx=8)
        ctk.CTkEntry(row, textvariable=self._interval_var, width=80,
                     fg_color=CARD, border_color=BORDER,
                     font=FONT_M).pack(side="right")
        ctk.CTkLabel(row, text="sec", font=FONT_S,
                     text_color=MUTED).pack(side="right", padx=4)

        chip_row = ctk.CTkFrame(self, fg_color="transparent")
        chip_row.pack(anchor="w", padx=24, pady=(0, 4))
        for s, txt in [(10, "10s"), (30, "30s"), (60, "1 min"),
                       (120, "2 min"), (300, "5 min")]:
            ctk.CTkButton(chip_row, text=txt, width=60, height=28,
                          font=FONT_S, fg_color=CARD, hover_color=HOVER,
                          border_width=1, border_color=BORDER,
                          command=lambda v=s: self._interval_var.set(str(v))
                          ).pack(side="left", padx=(0, 6))

        separator(self)

        # ── BEHAVIOUR ─────────────────────────────────────────────────────────
        section_label(self, "Behaviour")

        dist_row = SettingsRow(self, "Jiggle distance",
                               "How far the mouse moves before coming back")
        dist_row.pack(fill="x", padx=24, pady=(0, 8))
        self._dist_var = tk.StringVar(value="2 px")
        dist_row.add_widget(ctk.CTkOptionMenu(
            dist_row, variable=self._dist_var,
            values=["1 px", "2 px", "5 px", "10 px", "25 px"],
            width=80, font=FONT_M, fg_color=CARD,
            button_color=BORDER, button_hover_color=HOVER))

        idle_row = SettingsRow(self, "Only when idle",
                               "Pause while you're using the mouse or keyboard yourself")
        idle_row.pack(fill="x", padx=24, pady=(0, 8))
        self._idle_var = tk.BooleanVar(value=True)
        idle_row.add_widget(W10Toggle(idle_row, variable=self._idle_var))

        ctk.CTkLabel(self,
                     text="While running, Windows is also told not to sleep "
                          "or turn off the screen.",
                     font=FONT_XS, text_color=MUTED,
                     wraplength=520, justify="left").pack(
            anchor="w", padx=24, pady=(0, 4))

        separator(self)

        # ── CONTROLS ──────────────────────────────────────────────────────────
        ctrl = ctk.CTkFrame(self, fg_color="transparent")
        ctrl.pack(fill="x", padx=24, pady=(4, 4))
        self._toggle_btn = ctk.CTkButton(
            ctrl, text="▶   Turn on", font=FONT_H, height=44,
            text_color="#FFFFFF", fg_color=PRIMARY, hover_color="#006CBE",
            command=self._toggle)
        self._toggle_btn.pack(side="left", fill="x", expand=True)
        self._status = StatusBadge(ctrl)
        self._status.pack(side="left", padx=(12, 0))

        self._count_label = ctk.CTkLabel(self, text="", font=FONT_XS,
                                         text_color=MUTED)
        self._count_label.pack(anchor="w", padx=24, pady=(0, 24))

    def _apply_settings(self):
        try:
            self._jiggler.interval_s = max(1, int(float(self._interval_var.get())))
        except ValueError:
            self._jiggler.interval_s = 30
            self._interval_var.set("30")
        self._jiggler.distance_px = int(self._dist_var.get().split()[0])
        self._jiggler.only_when_idle = self._idle_var.get()

    def _toggle(self):
        if self._jiggler.running:
            self._jiggler.stop()
        else:
            self._apply_settings()
            self._jiggler.start()

    def _on_status(self, running: bool):
        def _update():
            self._status.set_running(running, text="On")
            self._toggle_btn.configure(
                text="⏹   Turn off" if running else "▶   Turn on",
                fg_color=DANGER if running else PRIMARY,
                hover_color="#B52F32" if running else "#006CBE")
            self._count_label.configure(
                text="Waiting for the first jiggle…" if running else "")
        self.after(0, _update)

    def _on_jiggle(self, count: int):
        stamp = time.strftime("%H:%M:%S")
        self.after(0, lambda: self._count_label.configure(
            text=f"Jiggled {count}× — last at {stamp}"))

    # ── Saved settings ────────────────────────────────────────────────────────
    def persist_vars(self) -> dict:
        return {"interval": self._interval_var, "distance": self._dist_var,
                "only_when_idle": self._idle_var}

    def after_restore(self):
        pass

    def cleanup(self):
        self._jiggler.stop()


# ─────────────────────────────────────────────────────────────────────────────
#  SETTINGS PANEL
# ─────────────────────────────────────────────────────────────────────────────
class SettingsPanel(ctk.CTkScrollableFrame):
    def __init__(self, master, app, **kwargs):
        super().__init__(master, fg_color="transparent",
                         scrollbar_button_color=BORDER,
                         scrollbar_button_hover_color=HOVER, **kwargs)
        self._app = app
        self._build_ui()

    def _build_ui(self):
        ctk.CTkLabel(self, text="Settings", font=FONT_TITLE,
                     text_color=FG).pack(anchor="w", padx=24, pady=(20, 2))
        ctk.CTkLabel(self, text="How Macro Maker starts, looks and updates.",
                     font=FONT_S, text_color=MUTED).pack(anchor="w", padx=24, pady=(0, 4))
        separator(self)

        # ── STARTUP ───────────────────────────────────────────────────────────
        section_label(self, "Startup & closing")
        row = SettingsRow(self, "Start with Windows",
                          "Open Macro Maker in the tray when you log in")
        row.pack(fill="x", padx=24, pady=(0, 8))
        self._autostart_var = tk.BooleanVar(value=autostart.is_enabled())
        sw = W10Toggle(row, variable=self._autostart_var, command=self._on_autostart)
        if not autostart.is_supported():
            sw.configure(state="disabled")
        row.add_widget(sw)

        row = SettingsRow(self, "Close button hides to tray",
                          "Off: the X button quits the app completely")
        row.pack(fill="x", padx=24, pady=(0, 4))
        self.close_to_tray_var = tk.BooleanVar(value=True)
        row.add_widget(W10Toggle(row, variable=self.close_to_tray_var))
        separator(self)

        # ── APPEARANCE ────────────────────────────────────────────────────────
        section_label(self, "Appearance")
        row = SettingsRow(self, "Theme", "Follow Windows, or always light / dark")
        row.pack(fill="x", padx=24, pady=(0, 4))
        self.theme_var = tk.StringVar(value="System")
        row.add_widget(ctk.CTkSegmentedButton(
            row, values=["System", "Light", "Dark"], variable=self.theme_var,
            command=lambda _v: self.apply_theme(), font=FONT_S,
            selected_color=PRIMARY, selected_hover_color="#006CBE"))
        separator(self)

        # ── UPDATES ───────────────────────────────────────────────────────────
        section_label(self, "Updates")
        row = SettingsRow(self, "Check for updates on start",
                          "Looks for a newer version on GitHub")
        row.pack(fill="x", padx=24, pady=(0, 8))
        self.check_updates_var = tk.BooleanVar(value=True)
        row.add_widget(W10Toggle(row, variable=self.check_updates_var))

        upd = ctk.CTkFrame(self, fg_color=CARD, corner_radius=6,
                           border_width=1, border_color=BORDER)
        upd.pack(fill="x", padx=24, pady=(0, 4))
        inner = ctk.CTkFrame(upd, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=10)
        self._update_label = ctk.CTkLabel(
            inner, text=f"Macro Maker v{APP_VERSION}", font=FONT_M,
            text_color=FG, anchor="w", justify="left")
        self._update_label.pack(side="left", fill="x", expand=True)
        self._install_btn = ctk.CTkButton(
            inner, text="Update now", width=110, height=32, font=FONT_S,
            text_color="#FFFFFF", fg_color=PRIMARY, hover_color="#006CBE",
            command=self._app.install_update)
        self._check_btn = ctk.CTkButton(
            inner, text="Check now", width=100, height=32, font=FONT_S,
            fg_color=CARD, hover_color=HOVER, border_width=1,
            border_color=BORDER, text_color=FG,
            command=lambda: self._app.check_for_updates(manual=True))
        self._check_btn.pack(side="right")
        self._progress = ctk.CTkProgressBar(upd, height=6, progress_color=PRIMARY)
        separator(self)

        # ── ABOUT ─────────────────────────────────────────────────────────────
        section_label(self, "About")
        row = SettingsRow(self, f"Macro Maker v{APP_VERSION}",
                          "Your macros, settings and error.log live in the data folder")
        row.pack(fill="x", padx=24, pady=(0, 24))
        links = ctk.CTkFrame(row, fg_color="transparent")
        for text, cmd in [("📁 Data folder", lambda: os.startfile(SAVE_DIR)),
                          ("GitHub", lambda: webbrowser.open(updater.RELEASES_PAGE))]:
            ctk.CTkButton(links, text=text, width=100, height=30, font=FONT_S,
                          fg_color=CARD, hover_color=HOVER, border_width=1,
                          border_color=BORDER, text_color=FG,
                          command=cmd).pack(side="left", padx=(6, 0))
        row.add_widget(links)

    # ── Actions ───────────────────────────────────────────────────────────────
    def _on_autostart(self):
        try:
            autostart.set_enabled(self._autostart_var.get())
        except Exception as e:
            log.exception("Could not change start-with-Windows")
            self._autostart_var.set(autostart.is_enabled())
            messagebox.showerror("Macro Maker", f"Couldn't change this setting:\n{e}")

    def apply_theme(self):
        ctk.set_appearance_mode(self.theme_var.get().lower())

    def show_update_state(self, text, can_install=False, busy=False, progress=None):
        self._update_label.configure(text=text)
        if can_install:
            self._install_btn.pack(side="right", padx=(8, 0))
        else:
            self._install_btn.pack_forget()
        state = "disabled" if busy else "normal"
        self._check_btn.configure(state=state)
        self._install_btn.configure(state=state)
        if progress is None:
            self._progress.pack_forget()
        else:
            self._progress.pack(fill="x", padx=12, pady=(0, 10))
            self._progress.set(progress)

    # ── Saved settings ────────────────────────────────────────────────────────
    def persist_vars(self) -> dict:
        return {"theme": self.theme_var, "check_updates": self.check_updates_var,
                "close_to_tray": self.close_to_tray_var}

    def after_restore(self):
        self.apply_theme()

    def cleanup(self):
        pass


# ─────────────────────────────────────────────────────────────────────────────
#  SCRIPTS PANEL (AutoHotkey v2)
# ─────────────────────────────────────────────────────────────────────────────
class ScriptsPanel(ctk.CTkFrame):
    def __init__(self, master, hotkey_mgr: HotkeyManager, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self._hk = hotkey_mgr
        self._mgr = ScriptManager(SCRIPTS_DIR)
        self._current = None          # file name of the script in the editor
        self._dirty = False
        self._loading = False
        self._shown_output = None
        self._build_ui()
        self._reload_list()
        self.after(500, self._poll)

    # ── UI ────────────────────────────────────────────────────────────────────
    def _build_ui(self):
        ctk.CTkLabel(self, text="Scripts", font=FONT_TITLE,
                     text_color=FG).pack(anchor="w", padx=24, pady=(20, 2))
        ver = engine_version()
        engine_txt = (f"AutoHotkey v{ver} is built in" if ver else
                      "AutoHotkey v2 is built in" if find_engine() else
                      "⚠ AutoHotkey engine not found in this copy")
        ctk.CTkLabel(self,
                     text=f"Run AutoHotkey v2 scripts without installing AutoHotkey. "
                          f"{engine_txt}.",
                     font=FONT_S, text_color=MUTED).pack(anchor="w", padx=24, pady=(0, 8))

        # Packed before the body with side="bottom" so it stays visible and
        # the editor shrinks instead when the window is short.
        row = SettingsRow(self, "Pause Macro Maker's hotkeys while a script runs",
                          "Lets scripts use F6–F9 without also starting the auto clicker or macros")
        row.pack(side="bottom", fill="x", padx=24, pady=(8, 14))
        self._pause_var = tk.BooleanVar(value=True)
        row.add_widget(W10Toggle(row, variable=self._pause_var))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24)

        # Left: script list ------------------------------------------------------
        left = ctk.CTkFrame(body, fg_color="transparent", width=200)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tools = ctk.CTkFrame(left, fg_color="transparent")
        tools.pack(fill="x", pady=(0, 6))
        for i, (txt, cmd) in enumerate([("+ New", self._new), ("Import…", self._import),
                                        ("📁 Folder", self._open_folder),
                                        ("Delete", self._delete)]):
            ctk.CTkButton(tools, text=txt, height=28, font=FONT_S, fg_color=CARD,
                          hover_color=HOVER, border_width=1, border_color=BORDER,
                          command=cmd).grid(row=i // 2, column=i % 2, padx=(0, 4),
                                            pady=(0, 4), sticky="ew")
        tools.grid_columnconfigure((0, 1), weight=1)

        list_wrap = ctk.CTkFrame(left, fg_color=CARD, corner_radius=6,
                                 border_width=1, border_color=BORDER)
        list_wrap.pack(fill="both", expand=True)
        self._list = tk.Listbox(list_wrap, selectbackground=PRIMARY,
                                selectforeground="#FFFFFF", font=("Segoe UI", 10),
                                relief="flat", bd=0, highlightthickness=0,
                                activestyle="none", exportselection=False)
        self._list.pack(fill="both", expand=True, padx=4, pady=4)
        theme_tk(self._list, bg=CARD, fg=FG)
        self._list.bind("<<ListboxSelect>>", self._on_select)
        self._list.bind("<Double-Button-1>", lambda e: self._rename())
        ctk.CTkLabel(left, text="Double-click to rename", font=FONT_XS,
                     text_color=MUTED).pack(anchor="w", pady=(4, 0))

        # Right: editor + output -------------------------------------------------
        right = ctk.CTkFrame(body, fg_color="transparent")
        right.pack(side="left", fill="both", expand=True, padx=(16, 0))

        self._name_label = ctk.CTkLabel(right, text="", font=FONT_H,
                                        text_color=FG, anchor="w")
        self._name_label.pack(fill="x")

        ed_wrap = ctk.CTkFrame(right, fg_color=CARD, corner_radius=6,
                               border_width=1, border_color=BORDER)
        self._editor = tk.Text(ed_wrap, font=("Consolas", 10), wrap="none",
                               undo=True, relief="flat", bd=0, highlightthickness=0,
                               tabs=("2c",), padx=8, pady=6)
        ysb = ctk.CTkScrollbar(ed_wrap, command=self._editor.yview)
        xsb = ctk.CTkScrollbar(ed_wrap, orientation="horizontal",
                               command=self._editor.xview)
        self._editor.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        ysb.pack(side="right", fill="y", pady=4)
        xsb.pack(side="bottom", fill="x", padx=4)
        self._editor.pack(fill="both", expand=True, padx=(4, 0), pady=(4, 0))
        theme_tk(self._editor, bg=CARD, fg=FG, insertbackground=FG)
        self._editor.bind("<<Modified>>", self._on_modified)
        self._editor.bind("<Control-s>", lambda e: (self._save(), "break")[1])

        actions = ctk.CTkFrame(right, fg_color="transparent")
        self._run_btn = ctk.CTkButton(actions, text="▶   Run", font=FONT_H, height=40,
                                      text_color="#FFFFFF", fg_color=PRIMARY,
                                      hover_color="#006CBE", command=self._toggle_run)
        self._run_btn.pack(side="left", fill="x", expand=True)
        self._save_btn = ctk.CTkButton(actions, text="💾 Save", width=90, height=40,
                                       font=FONT_S, fg_color=CARD, hover_color=HOVER,
                                       border_width=1, border_color=BORDER,
                                       command=self._save)
        self._save_btn.pack(side="left", padx=(8, 0))
        self._status = StatusBadge(actions)
        self._status.pack(side="left", padx=(8, 0))

        out_label = ctk.CTkLabel(right, text="Output & errors", font=FONT_XS,
                                 text_color=MUTED)
        out_wrap = ctk.CTkFrame(right, fg_color=CARD, corner_radius=6,
                                border_width=1, border_color=BORDER)
        self._output = tk.Text(out_wrap, height=4, font=("Consolas", 9), wrap="word",
                               relief="flat", bd=0, highlightthickness=0,
                               padx=8, pady=6, state="disabled")
        self._output.pack(fill="x", padx=4, pady=4)
        theme_tk(self._output, bg=CARD, fg=MUTED)

        # Bottom-up, so the output box and buttons always get their room and
        # the editor takes whatever height is left.
        out_wrap.pack(side="bottom", fill="x")
        out_label.pack(side="bottom", anchor="w", pady=(8, 2))
        actions.pack(side="bottom", fill="x")
        ed_wrap.pack(side="top", fill="both", expand=True, pady=(4, 8))


    # ── List / editor ─────────────────────────────────────────────────────────
    def _reload_list(self, select=None):
        names = self._mgr.list_scripts()
        self._names = names
        self._list.delete(0, "end")
        for n in names:
            dot = "●  " if self._mgr.is_running(n) else "    "
            self._list.insert("end", dot + n[:-4])
        target = select or self._current
        if target in names:
            i = names.index(target)
            self._list.selection_clear(0, "end")
            self._list.selection_set(i)
            self._list.see(i)
            if target != self._current:
                self._open(target)
        elif names:
            self._list.selection_set(0)
            self._open(names[0])
        else:
            self._open(None)

    def _on_select(self, _e=None):
        sel = self._list.curselection()
        if not sel:
            return
        name = self._names[sel[0]]
        if name != self._current:
            self._save_if_dirty()
            self._open(name)

    def _open(self, name):
        self._current = name
        self._loading = True
        self._editor.configure(state="normal")
        self._editor.delete("1.0", "end")
        if name:
            try:
                self._editor.insert("1.0", self._mgr.read(name))
            except Exception as e:
                self._editor.insert("1.0", f"; Couldn't open this file: {e}")
            self._name_label.configure(text=name[:-4])
        else:
            self._editor.configure(state="disabled")
            self._name_label.configure(text="No scripts yet — click + New or Import…")
        self._editor.edit_reset()
        self._editor.edit_modified(False)
        self._dirty = False
        self._loading = False
        self._shown_output = None
        self._refresh_state()

    def _on_modified(self, _e=None):
        if self._editor.edit_modified():
            if not self._loading and self._current:
                self._dirty = True
                self._name_label.configure(text=self._current[:-4] + "  •  not saved")
            self._editor.edit_modified(False)

    def _save(self):
        if not self._current:
            return
        try:
            self._mgr.write(self._current, self._editor.get("1.0", "end-1c"))
            self._dirty = False
            self._name_label.configure(text=self._current[:-4])
        except Exception as e:
            log.exception("Could not save script")
            messagebox.showerror("Macro Maker", f"Couldn't save the script:\n{e}")

    def _save_if_dirty(self):
        if self._dirty:
            self._save()

    # ── File actions ──────────────────────────────────────────────────────────
    def _new(self):
        name = simpledialog.askstring("New script", "Name for the new script:",
                                      parent=self)
        if not name:
            return
        self._save_if_dirty()
        fname = self._mgr.unique_name(name)
        self._mgr.write(fname, NEW_SCRIPT_TEMPLATE)
        self._reload_list(select=fname)
        self._editor.focus_set()

    def _import(self):
        from tkinter import filedialog
        paths = filedialog.askopenfilenames(
            title="Import AutoHotkey scripts", parent=self,
            filetypes=[("AutoHotkey scripts", "*.ahk"), ("All files", "*.*")])
        if not paths:
            return
        self._save_if_dirty()
        last = None
        for p in paths:
            try:
                with open(p, encoding="utf-8-sig", errors="replace") as f:
                    text = f.read()
                last = self._mgr.unique_name(os.path.splitext(os.path.basename(p))[0])
                self._mgr.write(last, text)
            except Exception as e:
                messagebox.showerror("Macro Maker", f"Couldn't import {p}:\n{e}")
        if last:
            self._reload_list(select=last)

    def _open_folder(self):
        try:
            os.startfile(SCRIPTS_DIR)
        except Exception as e:
            messagebox.showerror("Macro Maker", str(e))

    def _delete(self):
        if not self._current:
            return
        if not messagebox.askyesno("Delete script",
                                   f'Delete "{self._current[:-4]}"? This can\'t be undone.',
                                   parent=self):
            return
        self._mgr.stop(self._current)
        try:
            os.remove(self._mgr.path(self._current))
        except OSError as e:
            messagebox.showerror("Macro Maker", f"Couldn't delete it:\n{e}")
            return
        self._current = None
        self._reload_list()

    def _rename(self):
        if not self._current:
            return
        if self._mgr.is_running(self._current):
            messagebox.showinfo("Rename", "Stop the script before renaming it.", parent=self)
            return
        new = simpledialog.askstring("Rename script", "New name:", parent=self,
                                     initialvalue=self._current[:-4])
        if not new or new.strip() == self._current[:-4]:
            return
        self._save_if_dirty()
        fname = self._mgr.unique_name(new)
        os.replace(self._mgr.path(self._current), self._mgr.path(fname))
        self._current = fname
        self._reload_list(select=fname)

    # ── Running ───────────────────────────────────────────────────────────────
    def _toggle_run(self):
        if not self._current:
            return
        if self._mgr.is_running(self._current):
            self._mgr.stop(self._current)
        else:
            self._save()
            try:
                self._mgr.run(self._current)
            except Exception as e:
                log.exception("Could not start script")
                messagebox.showerror("Macro Maker", f"Couldn't start the script:\n{e}")
        self._shown_output = None
        self._refresh_state()
        self._reload_list()

    def stop_all(self):
        self._mgr.stop_all()
        self._refresh_state()
        self._reload_list()

    def running_count(self) -> int:
        return len(self._mgr.running_names())

    def _refresh_state(self):
        name = self._current
        sp = self._mgr.get(name) if name else None
        running = bool(sp and sp.running)
        self._run_btn.configure(
            text="⏹   Stop" if running else "▶   Run",
            fg_color=DANGER if running else PRIMARY,
            hover_color="#B52F32" if running else "#006CBE",
            state="normal" if name else "disabled")
        if running:
            self._status.set_running(True, text="Running")
        elif sp and sp.exit_code not in (None, 0) and sp.text():
            self._status.set_error()
        else:
            self._status.set_running(False)
        text = sp.text() if sp else ""
        if not text and sp and not running:
            text = f"Script ended (exit code {sp.exit_code})."
        if text != self._shown_output:
            self._shown_output = text
            self._output.configure(state="normal")
            self._output.delete("1.0", "end")
            self._output.insert("1.0", text)
            self._output.see("end")
            self._output.configure(state="disabled")

    def _poll(self):
        try:
            before = getattr(self, "_running_before", set())
            now = set(self._mgr.running_names())
            if now != before:
                self._running_before = now
                self._reload_list()
            self._hk.paused = bool(now) and self._pause_var.get()
            self._refresh_state()
        except Exception:
            log.exception("Script status update failed")
        self.after(500, self._poll)

    # ── Saved settings ────────────────────────────────────────────────────────
    def persist_vars(self) -> dict:
        return {"pause_hotkeys": self._pause_var}

    def after_restore(self):
        pass

    def cleanup(self):
        self._save_if_dirty()
        self._mgr.stop_all()
        self._hk.paused = False


# ─────────────────────────────────────────────────────────────────────────────
#  AUTO FISHER PANEL (Minecraft)
# ─────────────────────────────────────────────────────────────────────────────
class FisherPanel(ctk.CTkScrollableFrame):
    def __init__(self, master, hotkey_mgr: HotkeyManager, **kwargs):
        super().__init__(master, fg_color="transparent",
                         scrollbar_button_color=BORDER,
                         scrollbar_button_hover_color=HOVER, **kwargs)
        self._hk = hotkey_mgr
        self.notify = None                 # set by the app: tray notification
        self._fisher = AutoFisher(on_status=self._on_fish_status,
                                  on_alert=self._on_alert,
                                  on_stopped=self._on_stopped)
        self._toggle_key = None
        self._learn_key = None
        self._preview_img = None
        self._build_ui()
        self._load_template()
        self._rebind_hotkeys()

    # ── UI ────────────────────────────────────────────────────────────────────
    def _build_ui(self):
        ctk.CTkLabel(self, text="Auto Fisher", font=FONT_TITLE,
                     text_color=FG).pack(anchor="w", padx=24, pady=(20, 2))
        ctk.CTkLabel(self,
                     text="Fishes in Minecraft for you: casts, waits for the "
                          "\u201cFishing Bobber splashes\u201d subtitle, reels in and casts again.",
                     font=FONT_S, text_color=MUTED, wraplength=560,
                     justify="left").pack(anchor="w", padx=24, pady=(0, 4))
        separator(self)

        # ── SETUP ─────────────────────────────────────────────────────────────
        section_label(self, "Setup (once)")
        self._steps = ctk.CTkLabel(self, text="", font=FONT_S, text_color=FG,
                                   wraplength=560, justify="left")
        self._steps.pack(anchor="w", padx=24, pady=(0, 8))

        row = SettingsRow(self, "Splash line", "What the fisher looks for")
        row.pack(fill="x", padx=24, pady=(0, 4))
        self._preview = ctk.CTkLabel(row, text="Not learned yet", font=FONT_S,
                                     text_color=MUTED)
        row.add_widget(self._preview)

        row = SettingsRow(self, "Learn hotkey",
                          "Press in Minecraft while the splash subtitle is showing")
        row.pack(fill="x", padx=24, pady=(0, 4))
        self._learn_var = tk.StringVar(value="F4")
        row.add_widget(ctk.CTkOptionMenu(
            row, variable=self._learn_var, values=[k.upper() for k in AVAILABLE_KEYS],
            width=80, font=FONT_M, command=lambda _v: self._rebind_hotkeys()))
        separator(self)

        # ── FISHING ───────────────────────────────────────────────────────────
        section_label(self, "Fishing")
        row = SettingsRow(self, "Pause & beep when a menu or chat opens",
                          "So you can do the server's AFK check yourself — it carries on after")
        row.pack(fill="x", padx=24, pady=(0, 8))
        self._menu_var = tk.BooleanVar(value=True)
        row.add_widget(W10Toggle(row, variable=self._menu_var))

        row = SettingsRow(self, "Cast again if nothing bites within",
                          "Reels in and casts again (stops after 4 times in a row)")
        row.pack(fill="x", padx=24, pady=(0, 8))
        box = ctk.CTkFrame(row, fg_color="transparent")
        self._timeout_var = tk.StringVar(value="45")
        ctk.CTkEntry(box, textvariable=self._timeout_var, width=60, fg_color=CARD,
                     border_color=BORDER, font=FONT_M).pack(side="left")
        ctk.CTkLabel(box, text="sec", font=FONT_S, text_color=MUTED).pack(side="left", padx=(4, 0))
        row.add_widget(box)

        row = SettingsRow(self, "Start / stop hotkey", "Press in Minecraft to start or stop fishing")
        row.pack(fill="x", padx=24, pady=(0, 4))
        self._toggle_var = tk.StringVar(value="F10")
        row.add_widget(ctk.CTkOptionMenu(
            row, variable=self._toggle_var, values=[k.upper() for k in AVAILABLE_KEYS],
            width=80, font=FONT_M, command=lambda _v: self._rebind_hotkeys()))
        separator(self)

        # ── CONTROLS ──────────────────────────────────────────────────────────
        ctrl = ctk.CTkFrame(self, fg_color="transparent")
        ctrl.pack(fill="x", padx=24, pady=(4, 4))
        self._toggle_btn = ctk.CTkButton(
            ctrl, text="▶   Start fishing", font=FONT_H, height=44, text_color="#FFFFFF",
            fg_color=PRIMARY, hover_color="#006CBE", command=self._toggle)
        self._toggle_btn.pack(side="left", fill="x", expand=True)
        self._badge = StatusBadge(ctrl)
        self._badge.pack(side="left", padx=(12, 0))
        self._status_label = ctk.CTkLabel(self, text="", font=FONT_XS, text_color=MUTED,
                                          wraplength=560, justify="left")
        self._status_label.pack(anchor="w", padx=24, pady=(0, 24))
        self._update_steps()

    def _update_steps(self):
        self._steps.configure(text=(
            "1.  In Minecraft: Options \u2192 Music & Sounds \u2192 Show Subtitles: ON\n"
            f"2.  Cast your rod. When \u201cFishing Bobber splashes\u201d appears in the bottom-right, "
            f"press {self._learn_var.get()}\n"
            "3.  Pick that line in the window that opens. Done \u2014 "
            f"now press {self._toggle_var.get()} in Minecraft to start fishing.\n"
            "Learn it again if you change Minecraft's GUI scale or window size."))

    # ── Hotkeys ───────────────────────────────────────────────────────────────
    def _rebind_hotkeys(self):
        for k in (self._toggle_key, self._learn_key):
            if k:
                self._hk.unbind(k)
        self._toggle_key = self._toggle_var.get().lower()
        self._learn_key = self._learn_var.get().lower()
        self._hk.bind(self._toggle_key, lambda: self.after(0, self._toggle))
        self._hk.bind(self._learn_key, lambda: self.after(0, self._learn))
        self._update_steps()

    # ── Learning the splash line ──────────────────────────────────────────────
    def _template_path(self):
        return os.path.join(SAVE_DIR, "fisher_splash.png")

    def _load_template(self):
        try:
            from PIL import Image
            img = Image.open(self._template_path()).convert("RGB")
            self._set_template(img, save=False)
        except FileNotFoundError:
            pass
        except Exception:
            log.exception("Could not load the learned splash line")

    def _set_template(self, img, save=True):
        self._fisher.matcher = SplashMatcher(img)
        if save:
            img.save(self._template_path())
        scale = max(1, min(3, 260 // max(1, img.width)))
        self._preview_img = ctk.CTkImage(light_image=img, dark_image=img,
                                         size=(img.width * scale, img.height * scale))
        self._preview.configure(image=self._preview_img, text="")

    def _learn(self):
        hwnd = win_input.foreground_window()
        if not hwnd or win_input.is_own_window(hwnd):
            messagebox.showinfo("Auto Fisher",
                                f"Press {self._learn_var.get()} inside Minecraft while the "
                                "\u201cFishing Bobber splashes\u201d subtitle is showing.")
            return
        rect = win_input.client_rect(hwnd)
        img = win_input.grab(*subtitle_area(rect)) if rect else None
        lines = find_lines(img) if img is not None else []
        log.info("Auto fisher learn: %d subtitle line(s) found in %s",
                 len(lines), win_input.window_exe(hwnd))
        if not lines:
            messagebox.showwarning("Auto Fisher",
                                   "I couldn't find any subtitles. Check that Show Subtitles is on "
                                   f"and press {self._learn_var.get()} while the splash line is visible.")
            return
        self._pick_line(lines)

    def _pick_line(self, lines):
        win = ctk.CTkToplevel(self)
        win.title("Which line says \u201cFishing Bobber splashes\u201d?")
        win.configure(fg_color=BG)
        win.attributes("-topmost", True)
        ctk.CTkLabel(win, text="Click the line that says \u201cFishing Bobber splashes\u201d:",
                     font=FONT_H, text_color=FG).pack(padx=20, pady=(16, 8))
        win._imgs = []
        for line in lines:
            img = line["image"]
            scale = max(1, min(3, 420 // max(1, img.width)))
            cimg = ctk.CTkImage(light_image=img, dark_image=img,
                                size=(img.width * scale, img.height * scale))
            win._imgs.append(cimg)

            def choose(im=img):
                try:
                    self._set_template(im)
                    self._status_label.configure(
                        text=f"Learned! Press {self._toggle_var.get()} in Minecraft to start fishing.")
                except Exception as e:
                    messagebox.showerror("Auto Fisher", f"That line didn't work: {e}", parent=win)
                    return
                win.destroy()
            ctk.CTkButton(win, image=cimg, text="", fg_color="#111111", hover_color=PRIMARY,
                          command=choose).pack(padx=20, pady=4, fill="x")
        ctk.CTkButton(win, text="None of these \u2014 try again", fg_color=CARD, hover_color=HOVER,
                      border_width=1, border_color=BORDER, command=win.destroy).pack(pady=(8, 16))
        win.after(100, lambda: (win.lift(), win.focus_force()))

    # ── Running ───────────────────────────────────────────────────────────────
    def _toggle(self):
        if self._fisher.running:
            self._fisher.stop()
            return
        if self._fisher.matcher is None:
            messagebox.showinfo("Auto Fisher", "First teach it the splash line (see Setup).")
            return
        try:
            self._fisher.bite_timeout_s = max(10, float(self._timeout_var.get().replace(",", ".")))
        except ValueError:
            self._fisher.bite_timeout_s = 45
            self._timeout_var.set("45")
        self._fisher.pause_on_menu = self._menu_var.get()
        self._fisher.start()
        self._toggle_btn.configure(text="⏹   Stop fishing", fg_color=DANGER, hover_color="#B52F32")
        self._badge.set_running(True, text="Fishing")

    def _on_fish_status(self, text):
        self.after(0, lambda: self._status_label.configure(text=text))

    def _on_alert(self, text):
        def do():
            try:
                import winsound
                for f in (880, 660, 880):
                    winsound.Beep(f, 180)
            except Exception:
                self.bell()
            if self.notify:
                self.notify(text)
        threading.Thread(target=do, daemon=True).start()

    def _on_stopped(self, reason):
        def do():
            self._toggle_btn.configure(text="▶   Start fishing", fg_color=PRIMARY,
                                       hover_color="#006CBE")
            self._badge.set_running(False)
            self._status_label.configure(
                text=f"{reason}. Caught {self._fisher.catches} this time.")
        self.after(0, do)

    def is_running(self) -> bool:
        return self._fisher.running

    # ── Saved settings ────────────────────────────────────────────────────────
    def persist_vars(self) -> dict:
        return {"pause_on_menu": self._menu_var, "timeout": self._timeout_var,
                "toggle_hotkey": self._toggle_var, "learn_hotkey": self._learn_var}

    def after_restore(self):
        self._rebind_hotkeys()

    def cleanup(self):
        self._fisher.stop()
        for k in (self._toggle_key, self._learn_key):
            if k:
                self._hk.unbind(k)


# ─────────────────────────────────────────────────────────────────────────────
#  ADD/EDIT STEP DIALOG
# ─────────────────────────────────────────────────────────────────────────────
class AddStepDialog(ctk.CTkToplevel):
    def __init__(self, master, step=None, callback=None, **kwargs):
        super().__init__(master, **kwargs)
        self.title("Edit Step" if step else "Add Step")
        self.geometry("440x460")
        self.resizable(False, False)
        self.configure(fg_color=BG)
        self.grab_set()
        self._callback = callback
        self._step = step
        self._build(step)

    def _build(self, step):
        ctk.CTkLabel(self, text="Step Type", font=FONT_M,
                     text_color=MUTED).pack(anchor="w", padx=20, pady=(16, 0))
        self._type_var = tk.StringVar(value=step.type if step else "click")
        types = [("Mouse Click", "click"), ("Mouse Move", "move"),
                 ("Key Press", "keypress"), ("Delay", "delay"),
                 ("Scroll", "scroll")]
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=4)
        for label, val in types:
            ctk.CTkRadioButton(row, text=label, variable=self._type_var,
                               value=val, font=FONT_S,
                               command=self._update_fields).pack(
                side="left", padx=(0, 10))

        self._fields_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._fields_frame.pack(fill="x", padx=20, pady=8)

        self._x_var   = tk.StringVar(value=str(step.data.get("x", 500)) if step else "500")
        self._y_var   = tk.StringVar(value=str(step.data.get("y", 500)) if step else "500")
        self._btn_var = tk.StringVar(value=step.data.get("button", "left") if step else "left")
        self._keys_var = tk.StringVar(value=step.data.get("keys", "") if step else "")
        self._dur_var = tk.StringVar(value=str(step.data.get("duration_ms", 50)) if step else "50")
        self._ms_var  = tk.StringVar(value=str(step.data.get("ms", 500)) if step else "500")
        self._dir_var = tk.StringVar(value=step.data.get("direction", "up") if step else "up")
        self._amt_var = tk.StringVar(value=str(step.data.get("amount", 3)) if step else "3")

        self._update_fields()

        ctk.CTkFrame(self, height=1, fg_color=BORDER).pack(fill="x", padx=20, pady=10)
        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=(0, 16))
        ctk.CTkButton(btn_row, text="Cancel", fg_color=CARD, hover_color=HOVER,
                      font=FONT_M, command=self.destroy).pack(
            side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(btn_row, text="Save Step", text_color="#FFFFFF", fg_color=PRIMARY,
                      hover_color="#006CBE", font=FONT_M,
                      command=self._save).pack(side="left", fill="x", expand=True)

    def _clear_fields(self):
        for w in self._fields_frame.winfo_children():
            w.destroy()

    def _lbl(self, text):
        ctk.CTkLabel(self._fields_frame, text=text, font=FONT_S,
                     text_color=MUTED).pack(anchor="w")

    def _update_fields(self):
        self._clear_fields()
        t = self._type_var.get()

        if t in ("click", "move", "scroll"):
            self._lbl("Position")
            pos = ctk.CTkFrame(self._fields_frame, fg_color="transparent")
            pos.pack(fill="x", pady=4)
            ctk.CTkLabel(pos, text="X:", font=FONT_M,
                         text_color=MUTED).pack(side="left")
            ctk.CTkEntry(pos, textvariable=self._x_var, width=70,
                         fg_color=CARD, border_color=BORDER).pack(
                side="left", padx=(4, 12))
            ctk.CTkLabel(pos, text="Y:", font=FONT_M,
                         text_color=MUTED).pack(side="left")
            ctk.CTkEntry(pos, textvariable=self._y_var, width=70,
                         fg_color=CARD, border_color=BORDER).pack(
                side="left", padx=(4, 12))
            ctk.CTkButton(pos, text="📍 Pick", width=70, height=28,
                          font=FONT_S, fg_color=CARD, hover_color=HOVER,
                          border_width=1, border_color=PRIMARY,
                          command=self._pick).pack(side="left")

        if t == "click":
            self._lbl("Mouse Button")
            br = ctk.CTkFrame(self._fields_frame, fg_color="transparent")
            br.pack(fill="x", pady=4)
            for label, val in [("Left", "left"), ("Right", "right"),
                                ("Middle", "middle")]:
                ctk.CTkRadioButton(br, text=label, variable=self._btn_var,
                                   value=val, font=FONT_S).pack(
                    side="left", padx=(0, 12))

        if t == "keypress":
            self._lbl("Key(s) — use + for combos: ctrl+c, alt+f4, enter…")
            ctk.CTkEntry(self._fields_frame, textvariable=self._keys_var,
                         width=260, fg_color=CARD,
                         border_color=BORDER).pack(anchor="w", pady=4)
            self._lbl("Hold duration (ms) — how long the key stays pressed")
            dur_row = ctk.CTkFrame(self._fields_frame, fg_color="transparent")
            dur_row.pack(fill="x", pady=4)
            ctk.CTkEntry(dur_row, textvariable=self._dur_var, width=80,
                         fg_color=CARD, border_color=BORDER).pack(side="left")
            for v in [30, 50, 100, 200, 500]:
                ctk.CTkButton(dur_row, text=str(v), width=46, height=26,
                              font=FONT_S, fg_color=CARD, hover_color=HOVER,
                              border_width=1, border_color=BORDER,
                              command=lambda x=v: self._dur_var.set(str(x))
                              ).pack(side="left", padx=3)

        if t == "delay":
            self._lbl("Duration (ms)")
            row = ctk.CTkFrame(self._fields_frame, fg_color="transparent")
            row.pack(fill="x", pady=4)
            ctk.CTkEntry(row, textvariable=self._ms_var, width=80,
                         fg_color=CARD, border_color=BORDER).pack(side="left")
            for v in [100, 250, 500, 1000, 2000]:
                ctk.CTkButton(row, text=str(v), width=46, height=26,
                              font=FONT_S, fg_color=CARD, hover_color=HOVER,
                              border_width=1, border_color=BORDER,
                              command=lambda x=v: self._ms_var.set(str(x))
                              ).pack(side="left", padx=3)

        if t == "scroll":
            self._lbl("Direction & Amount")
            sr = ctk.CTkFrame(self._fields_frame, fg_color="transparent")
            sr.pack(fill="x", pady=4)
            ctk.CTkRadioButton(sr, text="Up", variable=self._dir_var,
                               value="up", font=FONT_S).pack(side="left")
            ctk.CTkRadioButton(sr, text="Down", variable=self._dir_var,
                               value="down", font=FONT_S).pack(
                side="left", padx=12)
            ctk.CTkEntry(sr, textvariable=self._amt_var, width=50,
                         fg_color=CARD, border_color=BORDER).pack(side="left")
            ctk.CTkLabel(sr, text="clicks", font=FONT_S,
                         text_color=MUTED).pack(side="left", padx=6)

    def _pick(self):
        root = self.winfo_toplevel()

        def got(x, y):
            self._x_var.set(str(x))
            self._y_var.set(str(y))
            self.deiconify()

        root.iconify()
        self.iconify()
        root.update()
        from pynput import mouse as pmouse

        def on_click(x, y, button, pressed):
            if pressed:
                listener.stop()
                self.after(200, lambda: got(x, y))

        listener = pmouse.Listener(on_click=on_click)
        listener.daemon = True
        listener.start()

    def _save(self):
        t = self._type_var.get()
        try:
            data = {}
            if t in ("click", "move", "scroll"):
                data["x"] = int(self._x_var.get())
                data["y"] = int(self._y_var.get())
            if t == "click":
                data["button"] = self._btn_var.get()
            if t == "keypress":
                data["keys"] = self._keys_var.get().strip()
                try:
                    data["duration_ms"] = max(0, int(self._dur_var.get()))
                except ValueError:
                    data["duration_ms"] = 50
            if t == "delay":
                data["ms"] = int(self._ms_var.get())
            if t == "scroll":
                data["direction"] = self._dir_var.get()
                data["amount"]    = int(self._amt_var.get())
            step = MacroStep(t, **data)
            if self._callback:
                self._callback(step)
            self.destroy()
        except Exception as e:
            messagebox.showerror("Error", str(e), parent=self)


# ─────────────────────────────────────────────────────────────────────────────
#  LOAD MACRO DIALOG
# ─────────────────────────────────────────────────────────────────────────────
class LoadMacroDialog(ctk.CTkToplevel):
    """Browse saved macros, see a step preview, then load or delete one."""

    def __init__(self, master, all_macros: dict, callback, **kwargs):
        super().__init__(master, **kwargs)
        self.title("Load Macro")
        self.geometry("640x460")
        self.resizable(False, False)
        self.configure(fg_color=BG)
        self.grab_set()
        self._macros   = all_macros        # {name: [step_dicts]}
        self._callback = callback          # called with chosen name or None
        self._selected = None
        self._build()

    def _build(self):
        # ── Header ──────────────────────────────────────────────────────────
        ctk.CTkLabel(self, text="Select a macro to load", font=FONT_H,
                     text_color=FG).pack(anchor="w", padx=20, pady=(16, 4))
        ctk.CTkFrame(self, height=1, fg_color=BORDER).pack(fill="x", padx=20)

        # ── Buttons packed FIRST at the bottom so they are never cropped ────
        ctk.CTkFrame(self, height=1, fg_color=BORDER).pack(
            fill="x", padx=20, side="bottom")
        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=(8, 16), side="bottom")

        ctk.CTkButton(btn_row, text="Cancel", width=90, font=FONT_M,
                      fg_color=CARD, hover_color=HOVER,
                      command=self.destroy).pack(side="left")
        self._del_btn = ctk.CTkButton(btn_row, text="🗑 Delete", width=90,
                                       font=FONT_M, fg_color=CARD,
                                       hover_color=DANGER, text_color=DANGER,
                                       state="disabled",
                                       command=self._delete)
        self._del_btn.pack(side="left", padx=(8, 0))
        self._load_btn = ctk.CTkButton(btn_row, text="✔  Load Selected Macro",
                                        font=FONT_M, text_color="#FFFFFF", fg_color=PRIMARY,
                                        hover_color="#006CBE",
                                        state="disabled",
                                        command=self._load)
        self._load_btn.pack(side="right")

        # ── Body (fills remaining space between header and buttons) ──────────
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=20, pady=10)

        # Left panel — fixed 190 px wide, full height
        left = ctk.CTkFrame(body, fg_color=CARD, corner_radius=6,
                            border_width=1, border_color=BORDER, width=190)
        left.pack(side="left", fill="y", padx=(0, 8))
        left.pack_propagate(False)

        ctk.CTkLabel(left, text="SAVED MACROS", font=FONT_SEC,
                     text_color=PRIMARY).pack(anchor="w", padx=10, pady=(8, 4))

        self._listbox = tk.Listbox(
            left,
            selectbackground=PRIMARY, selectforeground="#FFFFFF",
            font=("Segoe UI", 11),
            relief="flat", bd=0, highlightthickness=0, activestyle="none",
        )
        theme_tk(self._listbox, bg=CARD, fg=FG)
        self._listbox.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self._listbox.bind("<<ListboxSelect>>", self._on_select)

        for name in sorted(self._macros.keys()):
            self._listbox.insert("end", f"  {name}")

        # Right panel — takes all remaining width
        right = ctk.CTkFrame(body, fg_color=CARD, corner_radius=6,
                             border_width=1, border_color=BORDER)
        right.pack(side="left", fill="both", expand=True)

        ctk.CTkLabel(right, text="PREVIEW", font=FONT_SEC,
                     text_color=PRIMARY).pack(anchor="w", padx=10, pady=(8, 4))

        preview_wrap = ctk.CTkFrame(right, fg_color="transparent")
        preview_wrap.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        scroll = tk.Scrollbar(preview_wrap, orient="vertical")
        scroll.pack(side="right", fill="y")

        self._preview = tk.Text(
            preview_wrap,
            font=("Courier New", 10),
            relief="flat", bd=0, highlightthickness=0,
            state="disabled", wrap="none",
            yscrollcommand=scroll.set,
        )
        theme_tk(self._preview, bg=CARD, fg=FG)
        scroll.configure(command=self._preview.yview)
        self._preview.pack(fill="both", expand=True)

        self._placeholder = ctk.CTkLabel(right,
                                          text="← Select a macro to preview",
                                          font=FONT_S, text_color=MUTED)
        self._placeholder.place(relx=0.5, rely=0.5, anchor="center")

    def _on_select(self, _=None):
        sel = self._listbox.curselection()
        if not sel:
            return
        name = self._listbox.get(sel[0]).strip()
        self._selected = name
        self._load_btn.configure(state="normal")
        self._del_btn.configure(state="normal")
        self._placeholder.place_forget()

        steps = self._macros.get(name, [])
        lines = [f"  {i+1:>2}.  {MacroStep.from_dict(dict(s)).label()}"
                 for i, s in enumerate(steps)]
        preview_text = "\n".join(lines) if lines else "  (no steps)"

        self._preview.configure(state="normal")
        self._preview.delete("1.0", "end")
        self._preview.insert("end", preview_text)
        self._preview.configure(state="disabled")

    def _load(self):
        if self._selected:
            self._callback(self._selected)
            self.destroy()

    def _delete(self):
        if not self._selected:
            return
        if messagebox.askyesno("Delete", f'Delete macro "{self._selected}"?',
                               parent=self):
            del self._macros[self._selected]
            # Persist deletion
            try:
                if os.path.exists(SAVE_FILE):
                    with open(SAVE_FILE) as f:
                        data = json.load(f)
                    data.get("macros", {}).pop(self._selected, None)
                    with open(SAVE_FILE, "w") as f:
                        json.dump(data, f, indent=2)
            except Exception:
                pass
            self._selected = None
            self._load_btn.configure(state="disabled")
            self._del_btn.configure(state="disabled")
            self._listbox.delete(0, "end")
            for name in sorted(self._macros.keys()):
                self._listbox.insert("end", f"  {name}")
            self._preview.configure(state="normal")
            self._preview.delete("1.0", "end")
            self._preview.configure(state="disabled")
            self._placeholder.place(relx=0.5, rely=0.5, anchor="center")


# ─────────────────────────────────────────────────────────────────────────────
#  MACRO PANEL
# ─────────────────────────────────────────────────────────────────────────────
class MacroPanel(ctk.CTkScrollableFrame):
    def __init__(self, master, hotkey_mgr: HotkeyManager, **kwargs):
        super().__init__(master, fg_color="transparent",
                         scrollbar_button_color=BORDER,
                         scrollbar_button_hover_color=HOVER, **kwargs)
        self._hk = hotkey_mgr
        self._runner = MacroRunner(
            on_status_change=self._on_status,
            on_step_change=self._on_step,
            on_wait=self._on_wait,
        )
        self._recorder = MacroRecorder(
            on_status_change=self._on_record_status,
        )
        self._steps: list[MacroStep] = []
        self._start_hk  = "f7"
        self._stop_hk   = "f8"
        self._record_hk = "f9"
        self._editing_index = None
        self._current_macro_name = "My Macro"
        self._build_ui()
        self._rebind_hotkeys()
        self._load_macros()

    def _build_ui(self):
        # Title + toolbar
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(20, 4))
        ctk.CTkLabel(hdr, text="Macro Maker", font=FONT_TITLE,
                     text_color=FG).pack(side="left")
        for label, cmd in [
            ("🗑 Clear", self._clear_steps),
            ("📂 Load", self._load_preset),
            ("💾 Save", self._save_preset),
        ]:
            ctk.CTkButton(hdr, text=label, width=80, height=30, font=FONT_S,
                          fg_color=CARD, hover_color=HOVER, border_width=1,
                          border_color=BORDER, command=cmd).pack(
                side="right", padx=(6, 0))

        ctk.CTkLabel(self,
                     text="Record or build a sequence of actions, then replay with a hotkey.",
                     font=FONT_S, text_color=MUTED).pack(
            anchor="w", padx=24, pady=(0, 4))

        ctk.CTkFrame(self, height=1, fg_color=BORDER).pack(
            fill="x", padx=24, pady=8)

        # ── RECORD CONTROLS ──────────────────────────────────────────────────
        section_label(self, "Record")

        rec_outer = ctk.CTkFrame(self, fg_color=CARD, corner_radius=6,
                                  border_width=1, border_color=BORDER)
        rec_outer.pack(fill="x", padx=24, pady=(4, 0))

        rec_inner = ctk.CTkFrame(rec_outer, fg_color="transparent")
        rec_inner.pack(fill="x", padx=12, pady=10)

        # Record button
        self._rec_btn = ctk.CTkButton(
            rec_inner,
            text="⏺   Record",
            font=FONT_H,
            height=38,
            width=160,
            text_color="#FFFFFF", fg_color=RECORD,
            hover_color="#A32318",
            command=self._toggle_record,
        )
        self._rec_btn.pack(side="left")

        # Recording status badge
        self._rec_status = ctk.CTkFrame(rec_inner, fg_color="transparent")
        self._rec_status.pack(side="left", padx=(14, 0))
        self._rec_dot = ctk.CTkLabel(self._rec_status, text="●",
                                      font=("Segoe UI", 9), text_color=MUTED, width=14)
        self._rec_dot.pack(side="left")
        self._rec_label = ctk.CTkLabel(self._rec_status, text="Not recording",
                                        font=FONT_XS, text_color=MUTED)
        self._rec_label.pack(side="left", padx=(2, 0))

        # Hotkey label (right-aligned)
        self._rec_hk_label = ctk.CTkLabel(rec_inner, text="Hotkey: F9",
                                            font=FONT_XS, text_color=MUTED)
        self._rec_hk_label.pack(side="right")

        # Record options row
        rec_opts = ctk.CTkFrame(rec_outer, fg_color="transparent")
        rec_opts.pack(fill="x", padx=12, pady=(0, 10))

        ctk.CTkLabel(rec_opts, text="When done recording:",
                     font=FONT_S, text_color=MUTED).pack(side="left")

        self._rec_append_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(rec_opts,
                         text="Append to existing steps",
                         variable=self._rec_append_var,
                         font=FONT_S,
                         checkbox_width=16, checkbox_height=16,
                         border_color=BORDER,
                         hover_color=PRIMARY).pack(side="left", padx=(14, 0))

        ctk.CTkFrame(self, height=1, fg_color=BORDER).pack(
            fill="x", padx=24, pady=8)

        # Steps list
        section_label(self, "Steps")
        list_outer = ctk.CTkFrame(self, fg_color=CARD, corner_radius=6,
                                   border_width=1, border_color=BORDER)
        list_outer.pack(fill="both", expand=True, padx=24, pady=(4, 0))

        self._listbox = tk.Listbox(
            list_outer,
            selectbackground=PRIMARY, selectforeground="#FFFFFF",
            font=("Courier New", 11),
            relief="flat", bd=0, highlightthickness=0, activestyle="none",
        )
        theme_tk(self._listbox, bg=CARD, fg=FG)
        sb = tk.Scrollbar(list_outer, orient="vertical",
                          command=self._listbox.yview)
        self._listbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(0, 2), pady=2)
        self._listbox.pack(fill="both", expand=True, padx=2, pady=2)
        self._listbox.bind("<Double-Button-1>", lambda e: self._edit_step())

        # Add step buttons
        add_row = ctk.CTkFrame(self, fg_color="transparent")
        add_row.pack(fill="x", padx=24, pady=(6, 0))
        for label, t in [
            ("+ Click", "click"), ("+ Key", "keypress"),
            ("+ Delay", "delay"), ("+ Move", "move"), ("+ Scroll", "scroll"),
        ]:
            ctk.CTkButton(add_row, text=label, width=74, height=30, font=FONT_S,
                          fg_color=CARD, hover_color=HOVER, border_width=1,
                          border_color=BORDER,
                          command=lambda x=t: self._add_step(x)).pack(
                side="left", padx=(0, 6))

        # Edit/delete/reorder
        edit_row = ctk.CTkFrame(self, fg_color="transparent")
        edit_row.pack(fill="x", padx=24, pady=(4, 0))
        for label, cmd in [
            ("✎ Edit", self._edit_step),
            ("✕ Delete", self._delete_step),
            ("↑ Up", lambda: self._move_step(-1)),
            ("↓ Down", lambda: self._move_step(1)),
        ]:
            ctk.CTkButton(edit_row, text=label, width=74, height=28,
                          font=FONT_S, fg_color=CARD, hover_color=HOVER,
                          border_width=1, border_color=BORDER,
                          command=cmd).pack(side="left", padx=(0, 6))

        ctk.CTkFrame(self, height=1, fg_color=BORDER).pack(
            fill="x", padx=24, pady=10)

        # Repeat
        section_label(self, "Repeat")
        rep = ctk.CTkFrame(self, fg_color="transparent")
        rep.pack(fill="x", padx=24, pady=(0, 4))
        self._repeat_var = tk.StringVar(value="once")
        for label, val in [("Once", "once"), ("N times", "count"),
                            ("Forever", "forever")]:
            ctk.CTkRadioButton(rep, text=label, variable=self._repeat_var,
                               value=val, font=FONT_M,
                               command=self._on_repeat_change).pack(
                side="left", padx=(0, 16))
        self._rep_n_var = tk.StringVar(value="5")
        self._rep_n_entry = ctk.CTkEntry(rep, textvariable=self._rep_n_var,
                                          width=55, fg_color=CARD,
                                          border_color=BORDER)
        self._rep_n_entry.pack(side="left")
        ctk.CTkLabel(rep, text="times", font=FONT_S,
                     text_color=MUTED).pack(side="left", padx=6)

        gap_row = SettingsRow(self, "Wait between repeats",
                              "Pause after each run before starting the next (0 = straight away)")
        gap_row.pack(fill="x", padx=24, pady=(8, 4))
        gap_box = ctk.CTkFrame(gap_row, fg_color="transparent")
        self._gap_var = tk.StringVar(value="0")
        self._gap_entry = ctk.CTkEntry(gap_box, textvariable=self._gap_var,
                                       width=70, fg_color=CARD,
                                       border_color=BORDER, font=FONT_M)
        self._gap_entry.pack(side="left")
        ctk.CTkLabel(gap_box, text="sec", font=FONT_S,
                     text_color=MUTED).pack(side="left", padx=(4, 0))
        gap_row.add_widget(gap_box)
        self._on_repeat_change()

        ctk.CTkFrame(self, height=1, fg_color=BORDER).pack(
            fill="x", padx=24, pady=10)

        # Playback
        section_label(self, "Playback")
        speed_row = SettingsRow(self, "Speed",
                                "Speeds up or slows down all delays in the macro")
        speed_row.pack(fill="x", padx=24, pady=(0, 8))
        self._speed_var = tk.StringVar(value="1×")
        speed_row.add_widget(ctk.CTkOptionMenu(
            speed_row, variable=self._speed_var,
            values=["0.25×", "0.5×", "0.75×", "1×", "1.5×", "2×", "4×"],
            width=80, font=FONT_M, fg_color=CARD,
            button_color=BORDER, button_hover_color=HOVER))

        jit_row = SettingsRow(self, "Random timing variation",
                              "Varies every delay a little so repeats look less robotic")
        jit_row.pack(fill="x", padx=24, pady=(0, 4))
        self._jitter_var = tk.StringVar(value="Off")
        jit_row.add_widget(ctk.CTkOptionMenu(
            jit_row, variable=self._jitter_var,
            values=["Off", "±5%", "±10%", "±20%", "±30%"],
            width=80, font=FONT_M, fg_color=CARD,
            button_color=BORDER, button_hover_color=HOVER))

        ctk.CTkFrame(self, height=1, fg_color=BORDER).pack(
            fill="x", padx=24, pady=10)

        # Hotkeys
        section_label(self, "Hotkeys")
        hk = ctk.CTkFrame(self, fg_color="transparent")
        hk.pack(fill="x", padx=24, pady=(0, 4))
        ctk.CTkLabel(hk, text="Start:", font=FONT_M,
                     text_color=MUTED).pack(side="left")
        self._start_hk_var = tk.StringVar(value="F7")
        ctk.CTkOptionMenu(hk, variable=self._start_hk_var, width=80,
                          values=[k.upper() for k in AVAILABLE_KEYS],
                          font=FONT_M, fg_color=CARD, button_color=BORDER,
                          button_hover_color=HOVER,
                          command=self._on_hotkeys_change).pack(
            side="left", padx=(6, 18))
        ctk.CTkLabel(hk, text="Stop:", font=FONT_M,
                     text_color=MUTED).pack(side="left")
        self._stop_hk_var = tk.StringVar(value="F8")
        ctk.CTkOptionMenu(hk, variable=self._stop_hk_var, width=80,
                          values=[k.upper() for k in AVAILABLE_KEYS],
                          font=FONT_M, fg_color=CARD, button_color=BORDER,
                          button_hover_color=HOVER,
                          command=self._on_hotkeys_change).pack(
            side="left", padx=(6, 18))
        ctk.CTkLabel(hk, text="Record:", font=FONT_M,
                     text_color=MUTED).pack(side="left")
        self._record_hk_var = tk.StringVar(value="F9")
        ctk.CTkOptionMenu(hk, variable=self._record_hk_var, width=80,
                          values=[k.upper() for k in AVAILABLE_KEYS],
                          font=FONT_M, fg_color=CARD, button_color=BORDER,
                          button_hover_color=HOVER,
                          command=self._on_hotkeys_change).pack(
            side="left", padx=(6, 10))
        ctk.CTkLabel(hk, text="(work in other windows)", font=FONT_XS,
                     text_color=MUTED).pack(side="left")

        ctk.CTkFrame(self, height=1, fg_color=BORDER).pack(
            fill="x", padx=24, pady=10)

        # Controls
        ctrl = ctk.CTkFrame(self, fg_color="transparent")
        ctrl.pack(fill="x", padx=24, pady=(0, 20))
        self._run_btn = ctk.CTkButton(
            ctrl, text="▶   Run Macro", font=FONT_H, height=44,
            text_color="#FFFFFF", fg_color=PRIMARY, hover_color="#006CBE", command=self._toggle)
        self._run_btn.pack(side="left", fill="x", expand=True)
        self._status = StatusBadge(ctrl)
        self._status.pack(side="left", padx=(12, 0))

    # ── Step management ───────────────────────────────────────────────────────
    def _refresh_list(self):
        self._listbox.delete(0, "end")
        for i, step in enumerate(self._steps):
            self._listbox.insert("end", f"  {i+1:>2}.  {step.label()}")
        self._runner.steps = self._steps

    def _default_data(self, t):
        if t == "click":    return {"x": 500, "y": 500, "button": "left"}
        if t == "move":     return {"x": 500, "y": 500}
        if t == "keypress": return {"keys": "", "duration_ms": 50}
        if t == "delay":    return {"ms": 500}
        if t == "scroll":   return {"x": 500, "y": 500, "direction": "up", "amount": 3}
        return {}

    def _add_step(self, step_type):
        self._editing_index = None
        AddStepDialog(self, step=MacroStep(step_type, **self._default_data(step_type)),
                      callback=self._on_step_saved)

    def _on_step_saved(self, step):
        sel = self._listbox.curselection()
        if self._editing_index is not None:
            self._steps[self._editing_index] = step
            self._editing_index = None
        else:
            idx = sel[0] + 1 if sel else len(self._steps)
            self._steps.insert(idx, step)
        self._refresh_list()

    def _edit_step(self):
        sel = self._listbox.curselection()
        if not sel:
            return
        self._editing_index = sel[0]
        AddStepDialog(self, step=self._steps[sel[0]],
                      callback=self._on_step_saved)

    def _delete_step(self):
        sel = self._listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        self._steps.pop(idx)
        self._refresh_list()
        if self._steps:
            self._listbox.selection_set(max(0, idx - 1))

    def _move_step(self, direction: int):
        sel = self._listbox.curselection()
        if not sel:
            return
        idx     = sel[0]
        new_idx = idx + direction
        if 0 <= new_idx < len(self._steps):
            self._steps[idx], self._steps[new_idx] = (
                self._steps[new_idx], self._steps[idx])
            self._refresh_list()
            self._listbox.selection_set(new_idx)

    def _clear_steps(self):
        if messagebox.askyesno("Clear", "Remove all steps?"):
            self._steps.clear()
            self._refresh_list()

    # ── Persistence ───────────────────────────────────────────────────────────
    def _read_save_file(self) -> dict:
        """Load the save file and normalise to {"macros": {name: [dicts]}}."""
        if not os.path.exists(SAVE_FILE):
            return {"macros": {}}
        try:
            with open(SAVE_FILE, encoding="utf-8") as f:
                data = json.load(f)
            # Migrate old single-macro format
            if "steps" in data and "macros" not in data:
                return {"macros": {"Default": data["steps"]},
                        "last_used": "Default"}
            if "macros" in data:
                return data
        except Exception:
            pass
        return {"macros": {}}

    def _write_save_file(self, data: dict):
        with open(SAVE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def _load_macros(self):
        """Auto-load the last-used macro on startup."""
        data = self._read_save_file()
        last = data.get("last_used", "")
        macros = data.get("macros", {})
        # Fall back to first macro if last_used is gone
        if last not in macros and macros:
            last = next(iter(macros))
        if last and last in macros:
            self._current_macro_name = last
            self._steps = [MacroStep.from_dict(dict(s)) for s in macros[last]]
            self._refresh_list()

    def _save_preset(self):
        if not self._steps:
            messagebox.showwarning("No Steps", "Add steps before saving.")
            return
        default_name = getattr(self, "_current_macro_name", "My Macro")
        name = simpledialog.askstring(
            "Save Macro",
            "Enter a name for this macro:",
            initialvalue=default_name,
            parent=self.winfo_toplevel(),
        )
        if not name or not name.strip():
            return
        name = name.strip()
        data = self._read_save_file()
        data.setdefault("macros", {})[name] = [s.to_dict() for s in self._steps]
        data["last_used"] = name
        self._write_save_file(data)
        self._current_macro_name = name
        messagebox.showinfo("Saved", f'Macro "{name}" saved.')

    def _load_preset(self):
        data = self._read_save_file()
        macros = data.get("macros", {})
        if not macros:
            messagebox.showinfo("Load Macro",
                                "No saved macros found.\n"
                                "Save a macro first with the Save button.")
            return

        def on_chosen(name: str):
            steps_data = macros.get(name, [])
            self._steps = [MacroStep.from_dict(dict(s)) for s in steps_data]
            self._current_macro_name = name
            self._refresh_list()
            # Update last_used
            d = self._read_save_file()
            d["last_used"] = name
            self._write_save_file(d)

        LoadMacroDialog(self, dict(macros), on_chosen)

    # ── Controls ──────────────────────────────────────────────────────────────
    def _on_repeat_change(self):
        mode = self._repeat_var.get()
        self._rep_n_entry.configure(state="normal" if mode == "count" else "disabled")
        if hasattr(self, "_gap_entry"):
            self._gap_entry.configure(state="disabled" if mode == "once" else "normal")

    def _on_hotkeys_change(self, _=None):
        self._rebind_hotkeys()

    def _rebind_hotkeys(self):
        self._hk.unbind(self._start_hk)
        if self._stop_hk != self._start_hk:
            self._hk.unbind(self._stop_hk)
        self._hk.unbind(self._record_hk)

        self._start_hk  = self._start_hk_var.get().lower()
        self._stop_hk   = self._stop_hk_var.get().lower()
        self._record_hk = self._record_hk_var.get().lower()

        self._hk.bind(self._start_hk,  self._start_macro)
        if self._stop_hk != self._start_hk:
            self._hk.bind(self._stop_hk, self._stop_macro)
        self._hk.bind(self._record_hk, self._toggle_record)

        # Tell the recorder which keys to ignore so it doesn't capture hotkeys
        ignored = {self._start_hk, self._stop_hk, self._record_hk}
        self._recorder._ignored_hk_names = ignored

        # Update label in the record card
        if hasattr(self, "_rec_hk_label"):
            self._rec_hk_label.configure(
                text=f"Hotkey: {self._record_hk_var.get()}")

    # ── Recording ─────────────────────────────────────────────────────────────
    def _toggle_record(self):
        if self._recorder.recording:
            self._stop_record()
        else:
            self._start_record()

    def _start_record(self):
        if self._runner.running:
            messagebox.showwarning("Recording",
                                   "Stop the macro before recording.",
                                   parent=self.winfo_toplevel())
            return
        self._recorder.clear()
        self._recorder.start()

    def _stop_record(self):
        self._recorder.stop()
        new_steps = self._recorder.get_steps()
        if not new_steps:
            messagebox.showinfo("Recording", "No actions were recorded.",
                                parent=self.winfo_toplevel())
            return
        if self._rec_append_var.get() and self._steps:
            self._steps.extend(new_steps)
        else:
            self._steps = new_steps
        self._refresh_list()

    def _on_record_status(self, recording: bool):
        """Called from recorder thread — update UI on main thread."""
        def _update():
            if recording:
                self._rec_dot.configure(text_color=RECORD)
                self._rec_label.configure(text="Recording…", text_color=RECORD)
                self._rec_btn.configure(
                    text="⏹   Stop Recording",
                    fg_color="#8B1A14",
                    hover_color="#6E1410",
                )
            else:
                self._rec_dot.configure(text_color=MUTED)
                self._rec_label.configure(text="Not recording", text_color=MUTED)
                self._rec_btn.configure(
                    text="⏺   Record",
                    fg_color=RECORD,
                    hover_color="#A32318",
                )
        self.after(0, _update)

    def _apply_settings(self):
        self._runner.steps = self._steps
        self._runner.repeat_mode = self._repeat_var.get()
        try:
            self._runner.repeat_count = int(self._rep_n_var.get())
        except ValueError:
            self._runner.repeat_count = 1
        try:
            self._runner.cycle_delay_s = max(0.0, float(self._gap_var.get().replace(",", ".")))
        except ValueError:
            self._runner.cycle_delay_s = 0.0
            self._gap_var.set("0")
        self._runner.speed = float(self._speed_var.get().rstrip("×"))
        jit = self._jitter_var.get()
        self._runner.jitter_pct = 0 if jit == "Off" else int(jit.strip("±%"))

    def _toggle(self):
        if self._runner.running:
            self._stop_macro()
        else:
            self._start_macro()

    def _start_macro(self):
        if not self._steps:
            messagebox.showwarning("No Steps", "Add steps before running.")
            return
        self._apply_settings()
        self._runner.start()

    def _stop_macro(self):
        self._runner.stop()

    def _on_status(self, running: bool):
        self.after(0, lambda: self._status.set_running(running))
        self.after(0, lambda: self._run_btn.configure(
            text="⏹   Stop Macro" if running else "▶   Run Macro",
            fg_color=DANGER if running else PRIMARY,
            hover_color="#B52F32" if running else "#006CBE",
        ))

    def _on_wait(self, seconds_left):
        def _do():
            if not self._runner.running:
                return
            if seconds_left is None:
                self._status.set_running(True)
            else:
                self._status.set_running(True, text=f"Next run in {seconds_left}s")
        self.after(0, _do)

    def _on_step(self, idx: int):
        def _do():
            self._listbox.selection_clear(0, "end")
            if idx >= 0:
                self._listbox.selection_set(idx)
                self._listbox.see(idx)
        self.after(0, _do)

    # ── Saved settings ────────────────────────────────────────────────────────
    def persist_vars(self) -> dict:
        return {"repeat": self._repeat_var, "repeat_n": self._rep_n_var,
                "wait_between": self._gap_var, "speed": self._speed_var,
                "variation": self._jitter_var, "append_recording": self._rec_append_var,
                "start_hotkey": self._start_hk_var, "stop_hotkey": self._stop_hk_var,
                "record_hotkey": self._record_hk_var}

    def after_restore(self):
        self._on_repeat_change()
        self._rebind_hotkeys()

    def cleanup(self):
        self._recorder.stop()
        self._runner.stop()
        self._hk.unbind(self._start_hk)
        if self._stop_hk != self._start_hk:
            self._hk.unbind(self._stop_hk)
        self._hk.unbind(self._record_hk)


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN WINDOW  — Windows 10 Settings style with left nav sidebar
# ─────────────────────────────────────────────────────────────────────────────
class App(ctk.CTk):
    def __init__(self, instance: "SingleInstance | None" = None,
                 start_hidden: bool = False):
        super().__init__()
        self._instance = instance
        self._error_shown = False
        self._update_info = None      # latest release info once checked
        self._update_notified = False
        self.title("Macro Maker")
        self.geometry("860x720")
        self.minsize(720, 560)
        self.configure(fg_color=BG)

        self._hk = HotkeyManager()
        self._hk.start()

        self._build_ui()

        # ── System tray: X and minimise hide the window; Quit lives in the tray ──
        self._tray_hint_shown = False
        self._tray = TrayIcon(
            schedule=lambda fn: self.after(0, fn),
            on_show=self._show_from_tray,
            on_quit=self._quit,
            toggles=[
                ("Auto Clicker", lambda: self._ac_panel._clicker.running,
                 self._ac_panel._toggle),
                ("Mouse Jiggler", lambda: self._jiggle_panel._jiggler.running,
                 self._jiggle_panel._toggle),
                ("Auto Fisher", self._fisher_panel.is_running,
                 self._fisher_panel._toggle),
            ],
            extra_items=[
                ("Stop all scripts", self._scripts_panel.stop_all,
                 lambda: self._scripts_panel.running_count() > 0),
            ],
            status_extra=self._scripts_status)
        self._tray.start()
        self._fisher_panel.notify = self._tray.notify
        self._tray_state = None
        self._current_tab = "Auto Clicker"

        self.protocol("WM_DELETE_WINDOW", self._on_close_button)
        self.bind("<Unmap>", self._on_unmap)
        # customtkinter sets its own window icon shortly after start-up,
        # so apply ours a moment later.
        self.after(300, self._set_window_icon)

        self._restore_settings()
        self._last_saved = self._collect_settings()

        # A second launch of the .exe signals us to come out of the tray.
        if self._instance:
            self._instance.listen(lambda: self.after(0, self._show_from_tray))

        if start_hidden:          # launched by "Start with Windows"
            self.withdraw()
            self._tray_hint_shown = True

        # Housekeeping that may touch the disk/registry, off the start-up path
        try:
            updater.cleanup_old_exe()
            autostart.refresh_path()
        except Exception:
            log.exception("Start-up housekeeping failed")
        if self._settings_panel.check_updates_var.get():
            self.after(3000, self.check_for_updates)

    def _build_ui(self):
        # ── Title bar area ────────────────────────────────────────────────────
        title_bar = ctk.CTkFrame(self, fg_color=BG, height=50, corner_radius=0)
        title_bar.pack(fill="x")
        title_bar.pack_propagate(False)
        ctk.CTkLabel(title_bar, text="⚡  Macro Maker", font=("Segoe UI", 15),
                     text_color=FG).pack(side="left", padx=20, pady=14)
        # Shown only when a newer version is available
        self._update_btn = ctk.CTkButton(
            title_bar, text="", height=28, font=FONT_S,
            text_color="#FFFFFF", fg_color=PRIMARY, hover_color="#006CBE",
            command=lambda: self._select_nav("Settings"))

        # ── Footer (packed BEFORE body so it is never squeezed out) ──────────
        footer = ctk.CTkFrame(self, fg_color=NAV, corner_radius=0, height=28)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)
        ctk.CTkLabel(footer,
                     text=f"Emergency stop: move mouse to top-left  |  "
                          f"Closing hides to the tray  |  "
                          f"Macros saved to: {SAVE_FILE}",
                     font=("Segoe UI", 9), text_color=MUTED).pack(pady=6)

        # ── Body: nav sidebar + content ───────────────────────────────────────
        body = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        body.pack(fill="both", expand=True)

        # Left nav
        nav = ctk.CTkFrame(body, fg_color=NAV, width=200, corner_radius=0)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)

        ctk.CTkLabel(nav, text="⚡ Macro Maker", font=("Segoe UI", 13, "bold"),
                     text_color=FG).pack(anchor="w", padx=16, pady=(20, 4))
        ctk.CTkLabel(nav, text=f"v{APP_VERSION}", font=FONT_XS,
                     text_color=MUTED).pack(anchor="w", padx=16, pady=(0, 14))

        ctk.CTkFrame(nav, height=1, fg_color=BORDER).pack(
            fill="x", padx=8, pady=4)

        self._nav_btns: list[ctk.CTkButton] = []

        for icon, label in [("🖱", "Auto Clicker"), ("⌨", "Macro Maker"), ("↔", "Mouse Jiggler"),
                            ("🎣", "Auto Fisher"), ("📜", "Scripts"), ("⚙", "Settings")]:
            btn = ctk.CTkButton(
                nav,
                text=f"  {icon}  {label}",
                font=FONT_NAV,
                anchor="w",
                fg_color="transparent",
                hover_color=HOVER,
                text_color=FG,
                height=40,
                corner_radius=4,
                command=lambda lbl=label: self._select_nav(lbl),
            )
            btn.pack(fill="x", padx=8, pady=2)
            self._nav_btns.append(btn)

        # Right content area
        self._content = ctk.CTkFrame(body, fg_color=BG, corner_radius=0)
        self._content.pack(side="left", fill="both", expand=True)

        # Build both panels, hide one
        self._hk_mgr = self._hk
        self._ac_panel = AutoClickerPanel(self._content, self._hk_mgr)
        self._macro_panel = MacroPanel(self._content, self._hk_mgr)
        self._jiggle_panel = JigglerPanel(self._content)
        self._fisher_panel = FisherPanel(self._content, self._hk_mgr)
        self._scripts_panel = ScriptsPanel(self._content, self._hk_mgr)
        self._settings_panel = SettingsPanel(self._content, self)
        self._panels = {
            "Auto Clicker": self._ac_panel,
            "Macro Maker": self._macro_panel,
            "Mouse Jiggler": self._jiggle_panel,
            "Auto Fisher": self._fisher_panel,
            "Scripts": self._scripts_panel,
            "Settings": self._settings_panel,
        }

        self._select_nav("Auto Clicker")

    def _select_nav(self, label: str):
        for btn in self._nav_btns:
            name = btn.cget("text").strip().split("  ", 1)[-1]
            if name == label:
                btn.configure(fg_color=PRIMARY, hover_color="#006CBE",
                              text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", hover_color=HOVER,
                              text_color=FG)

        for name, panel in self._panels.items():
            if name != label:
                panel.pack_forget()
        self._panels[label].pack(fill="both", expand=True)
        self._current_tab = label

    # ── Tray behaviour ────────────────────────────────────────────────────────
    def _set_window_icon(self):
        # .ico holds every size Windows needs (title bar 16px, taskbar 32/48px…)
        try:
            self.iconbitmap(default=icon_path())
        except Exception:
            pass

    def _on_close_button(self):
        if self._settings_panel.close_to_tray_var.get():
            self._hide_to_tray()
        else:
            self._quit()

    def _on_unmap(self, event):
        # <Unmap> also fires for child widgets; only react to the window itself
        # being minimised.
        if (event.widget is self and self.state() == "iconic"
                and self._settings_panel.close_to_tray_var.get()):
            self.after(0, self._hide_to_tray)

    def _hide_to_tray(self):
        self.withdraw()
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self._tray.notify("Still running in the system tray. "
                              "Right-click the icon to quit.")

    def _show_from_tray(self):
        self.deiconify()
        self.state("normal")
        self.lift()
        self.focus_force()

    # ── Updates ───────────────────────────────────────────────────────────────
    def check_for_updates(self, manual: bool = False):
        sp = self._settings_panel
        sp.show_update_state("Checking for updates…", busy=True)

        def work():
            try:
                info = updater.check_latest()
                self.after(0, lambda: self._on_update_checked(info, manual))
            except Exception as e:
                log.warning("Update check failed: %s", e)
                msg = f"Macro Maker v{APP_VERSION} — couldn't reach GitHub"
                if manual:
                    msg += f"\n{e}"
                self.after(0, lambda: sp.show_update_state(msg))
        threading.Thread(target=work, name="update-check", daemon=True).start()

    def _on_update_checked(self, info: dict, manual: bool):
        sp = self._settings_panel
        if info["version"] and updater.is_newer(info["version"], APP_VERSION):
            self._update_info = info
            sp.show_update_state(
                f"Version {info['version']} is available (you have {APP_VERSION})"
                + (f"\n{info['notes']}" if info["notes"] else ""),
                can_install=True)
            self._update_btn.configure(text=f"⬆  Update to v{info['version']}")
            self._update_btn.pack(side="right", padx=16)
            if not self._update_notified:
                self._update_notified = True
                self._tray.notify(f"Version {info['version']} is available — "
                                  "open Settings to update.")
        else:
            self._update_info = None
            self._update_btn.pack_forget()
            sp.show_update_state(f"You're up to date (v{APP_VERSION})")

    def install_update(self):
        info = self._update_info
        if not info:
            return
        if not updater.can_self_update() or not info.get("url"):
            webbrowser.open(updater.RELEASES_PAGE)
            return
        if not messagebox.askyesno(
                "Update Macro Maker",
                f"Download version {info['version']} and restart Macro Maker now?\n\n"
                "Anything running (auto clicker, macro, jiggler) will stop."):
            return
        sp = self._settings_panel

        def progress(frac):
            self.after(0, lambda: sp.show_update_state(
                f"Downloading v{info['version']}… {int(frac * 100)}%",
                busy=True, progress=frac))

        def work():
            try:
                exe = updater.download_and_install(info["url"], progress)
                log.info("Updated to v%s, restarting", info["version"])
                self.after(0, lambda: self._restart_into(exe))
            except Exception as e:
                log.exception("Update failed")
                err = str(e)
                self.after(0, lambda: (
                    sp.show_update_state(f"Update failed: {err}", can_install=True),
                    messagebox.showerror("Macro Maker", f"Update failed:\n{err}")))
        sp.show_update_state(f"Downloading v{info['version']}…", busy=True, progress=0)
        threading.Thread(target=work, name="update-install", daemon=True).start()

    def _restart_into(self, exe: str):
        self._quit(before_destroy=lambda: updater.launch_new(exe))

    def _scripts_status(self) -> str:
        n = self._scripts_panel.running_count()
        return "" if not n else f"{n} script{'s' if n > 1 else ''} running"

    def _tick(self):
        # Once a second: refresh the tray (hotkeys toggle things from other
        # threads) and save settings if anything changed since the last save.
        try:
            state = (self._ac_panel._clicker.running,
                     self._jiggle_panel._jiggler.running,
                     self._fisher_panel.is_running(),
                     self._scripts_panel.running_count())
            if state != self._tray_state:
                self._tray_state = state
                self._tray.refresh()
            self._save_settings_if_changed()
        except Exception:
            log.exception("Periodic update failed")
        self.after(1000, self._tick)

    # ── Saved settings ────────────────────────────────────────────────────────
    def _collect_settings(self) -> dict:
        data = {"tab": self._current_tab}
        for name, panel in self._panels.items():
            data[name] = {k: v.get() for k, v in panel.persist_vars().items()}
        return data

    def _restore_settings(self):
        data = load_settings(SETTINGS_FILE)
        for name, panel in self._panels.items():
            saved = data.get(name, {})
            for key, var in panel.persist_vars().items():
                if key in saved:
                    try:
                        var.set(saved[key])
                    except Exception:
                        log.warning("Ignoring bad saved value %s.%s=%r", name, key, saved[key])
            panel.after_restore()
        if data.get("tab") in self._panels:
            self._select_nav(data["tab"])
        self.after(1000, self._tick)

    def _save_settings_if_changed(self):
        data = self._collect_settings()
        if data != self._last_saved:
            save_settings(SETTINGS_FILE, data)
            self._last_saved = data

    # ── Errors ────────────────────────────────────────────────────────────────
    def report_callback_exception(self, exc_type, exc, tb):
        log.error("Error in UI callback", exc_info=(exc_type, exc, tb))
        if not self._error_shown:
            self._error_shown = True
            messagebox.showerror(
                "Macro Maker",
                f"Something went wrong: {exc}\n\n"
                f"Details were saved to:\n{LOG_FILE}")

    def _quit(self, before_destroy=None):
        self._save_settings_if_changed()
        if self._instance:
            self._instance.close()
        if before_destroy:
            try:
                before_destroy()
            except Exception:
                log.exception("Could not start the new version")
        log.info("Macro Maker closed")
        self._tray.stop()
        self._ac_panel.cleanup()
        self._macro_panel.cleanup()
        self._jiggle_panel.cleanup()
        self._scripts_panel.cleanup()
        self._fisher_panel.cleanup()
        self._hk.stop()
        self.destroy()


if __name__ == "__main__":
    # Give the app its own taskbar identity so Windows shows our icon (not
    # Python's) and pinning to the taskbar keeps it.
    if platform.system() == "Windows":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "KFCJanssen.MacroMaker")
        except Exception:
            pass
    setup_logging(LOG_FILE, APP_VERSION)
    instance = SingleInstance()
    if "--after-update" in sys.argv:
        # The old version may still be closing; wait for it to let go.
        for _ in range(30):
            if instance.is_primary:
                break
            instance.close()
            time.sleep(0.5)
            instance = SingleInstance()
    if not instance.is_primary:
        # Already running (probably hidden in the tray): bring it forward.
        instance.notify_primary()
        sys.exit(0)
    app = App(instance, start_hidden="--tray" in sys.argv)
    app.mainloop()
